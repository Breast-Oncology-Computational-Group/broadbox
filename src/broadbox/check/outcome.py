"""What one test found (contract 13.2): findings, statuses, and how findings roll up to one status per test.

A finding is one thing a test found on one variant: a failure with its measured values and what to change, a
pass, or the reason the test did not run. A test's status is the worst status among its findings.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

from .policy import FLAG, HARD_FAILURE, INFO, Policy

PASS, SKIPPED, UNCHECKED, ERROR, NOT_RUN = "pass", "skipped", "unchecked", "error", "not_run"
# Worst first. `not_run` is this package's addition for a test this version of BroadBox does not build; it is
# never counted as a pass (see AGENTS.md in this folder).
STATUS_ORDER = (ERROR, HARD_FAILURE, FLAG, UNCHECKED, SKIPPED, PASS, NOT_RUN)
COUNTED = (PASS, HARD_FAILURE, FLAG, SKIPPED, UNCHECKED, ERROR, NOT_RUN)

ERROR_SENTENCE = ("This is a problem in BroadBox itself, which you cannot fix. Keep the report "
                  "(.broadbox/check-report.json) and send it to BroadBox.")


def name_world(text):
    """A sentence names the check world it is about in brackets, as "(seed 2)". A sandbox with one fixed hidden
    instance has one world, labelled "fixed"; in brackets that reads as "already fixed", so it is left out."""
    if not text:
        return text
    text = re.sub(r"\(fixed; ", "(", text)
    return re.sub(r"\s*\(fixed\)", "", text)


REFERENCE_WORDS = {"true_answer": "the true answer", "best_known": "the best answer known so far",
                   "sample": "the sample answer"}


class _Words(dict):
    def __missing__(self, key):     # a name the finding did not fill in stays readable
        return "this"


def worst(statuses) -> str:
    statuses = [s for s in statuses if s]
    return min(statuses, key=STATUS_ORDER.index) if statuses else PASS


def clean(value):
    """Measured values as plain JSON: floats rounded to 6 significant digits, so a report repeats exactly."""
    if isinstance(value, bool) or value is None or isinstance(value, (int, str)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            return None
        return 0.0 if abs(value) < 1e-12 else float(f"{value:.6g}")
    if isinstance(value, dict):
        return {str(k): clean(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [clean(v) for v in value]
    try:
        return clean(float(value))
    except (TypeError, ValueError):
        return str(value)


@dataclass
class Finding:
    test: str
    status: str
    severity: str
    task: str | None = None
    variant: str | None = None
    world: str | None = None
    part: str | None = None
    result: str | None = None      # the result name, for tests computed per result
    message: str | None = None     # what was found, with the measured values, in plain words
    fix: str | None = None         # one sentence: what to change
    where: str | None = None       # the file and entry to change
    reason: str | None = None      # why a test was skipped or left unchecked
    # For a flag: values that are the same in quick and in full mode (the first failing world's numbers, no
    # count that grows with the number of check worlds), because a note is compared with them later (13.8).
    measured: dict | None = None
    question: str | None = None    # the flag's fixed question for the scientist
    answered_by: str | None = None  # for a flag: who answers it, "scientist" or "assistant" (policy `answered_by`)
    # The creator's note from `check_notes`: on a flag its answer, on a hard failure an exception request.
    note: dict | None = None
    # "answered"; "changed" (measured values differ from the note's); "needs_scientist" (a note by the assistant
    # on a flag the scientist answers, or on a hard failure); or None.
    note_state: str | None = None
    advisory: bool = False         # scientific characterization; a flag whose note is optional

    @property
    def note_by(self) -> str | None:
        """Who answered the note: "assistant" when it says `"by": "assistant"`, else the scientist confirmed it."""
        if self.note is None:
            return None
        return "assistant" if self.note.get("by") == "assistant" else "scientist"

    def to_dict(self) -> dict:
        out = {"id": self.test, "severity": self.severity, "status": self.status}
        for key in ("part", "world", "result", "reason", "where", "message", "fix", "question", "answered_by"):
            value = getattr(self, key)
            if value is not None:
                out[key] = value
        if self.advisory:
            out["advisory"] = True
        if self.measured is not None:
            out["measured"] = clean(self.measured)
        if self.note is not None:
            out["note"] = self.note.get("note")
            out["note_by"] = self.note_by
            out["note_state"] = self.note_state
        if self.status == HARD_FAILURE:
            out["exception_request"] = self.note is not None and self.note_state == "answered"
        return out


@dataclass
class Recorder:
    """Collects the findings of one `check` run."""

    policy: Policy
    findings: list = field(default_factory=list)

    def _add(self, test, status, *, severity=None, part=None, reference_kind=None, **kw) -> Finding:
        t = self.policy.test(test)
        severity = severity or t.severity_for(part, reference_kind)
        if severity not in (HARD_FAILURE, FLAG, INFO):
            severity = INFO
        words = kw.pop("question_words", None) or {}
        for key in ("message", "reason"):
            if kw.get(key):
                kw[key] = name_world(kw[key])
        f = Finding(test=test, status=status, severity=severity, part=part, **kw)
        if status == FLAG and f.question is None:
            f.question = self.question(test, part, reference_kind, **words)
        if status == FLAG:
            f.answered_by = t.answered_by_for(part, reference_kind)
            f.advisory = self.policy.advisory_flag(test, part, reference_kind)
        self.findings.append(f)
        return f

    def question(self, test, part=None, reference_kind=None, **words) -> str | None:
        """The flag's fixed question (from the policy file), with the words of this finding filled in."""
        template = self.policy.test(test).question_for(part)
        if template is None:
            return None
        values = _Words({"reference": REFERENCE_WORDS.get(reference_kind or "true_answer", "the true answer")})
        values.update(words)
        return template.format_map(values)

    def passed(self, test, **kw) -> Finding:
        return self._add(test, PASS, **kw)

    def fail(self, test, message, fix, *, part=None, reference_kind=None, **kw) -> Finding:
        """The test's condition did not hold. The status follows the policy's severity for this part: a hard
        failure, a flag, an `error` for a guarantee the box server enforces by construction, `unchecked` where
        the policy says so, or a pass with its measured values for an `info` test."""
        t = self.policy.test(test)
        if t.is_by_construction(part):
            return self.error(test, message, part=part, **kw)
        severity = t.severity_for(part, reference_kind)
        if severity == "unchecked":
            return self.unchecked(test, message, part=part, **kw)
        status = {HARD_FAILURE: HARD_FAILURE, FLAG: FLAG}.get(severity, PASS)
        return self._add(test, status, part=part, reference_kind=reference_kind, message=message, fix=fix, **kw)

    def info(self, test, message, **kw) -> Finding:
        """An `info` result: the test ran and reports its measured values (status `pass`, contract 13.2)."""
        return self._add(test, PASS, severity=INFO, message=message, **kw)

    def skipped(self, test, reason, **kw) -> Finding:
        return self._add(test, SKIPPED, reason=reason, **kw)

    def unchecked(self, test, reason, **kw) -> Finding:
        kw.pop("question_words", None)
        return self._add(test, UNCHECKED, reason=reason, **kw)

    def error(self, test, message, **kw) -> Finding:
        kw.pop("fix", None)
        kw.pop("question_words", None)
        return self._add(test, ERROR, message=message, fix=ERROR_SENTENCE, **kw)

    # --- reading -------------------------------------------------------------------------------------------

    def for_test(self, test, variant=None, task=None) -> list:
        return [f for f in self.findings if f.test == test
                and (variant is None or f.variant in (variant, None))
                and (task is None or f.task in (task, None))]

    def status(self, test, variant=None, task=None) -> str | None:
        found = self.for_test(test, variant, task)
        return worst(f.status for f in found) if found else None

    def failed(self, test, variant=None, task=None) -> bool:
        return self.status(test, variant, task) in (HARD_FAILURE, ERROR)
