"""The policy file (contract 13.3): every test's name, level, modes and severity, every sample size and every
threshold. It ships inside the package and a creator cannot change it.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

POLICY_FILE = Path(__file__).with_name("check-policy.json")

HARD_FAILURE, FLAG, INFO = "hard_failure", "flag", "info"
# Who answers a flag (2026-11-21): the scientist, for a flag that turns on the science, or the coding assistant,
# for a technical one, with a note that says `"by": "assistant"`.
SCIENTIST, ASSISTANT = "scientist", "assistant"
GROUPS = {"A": "Experimental calls", "B": "Input and output formats", "C": "Reference answer and evaluation",
          "D": "Baseline performance", "E": "Shortcuts and leaks", "F": "Instructions", "G": "Run rules",
          "H": "Agreement between the specification and the configuration"}


def id_order(test_id: str) -> tuple:
    return (test_id[0], int(test_id[1:]))


@dataclass(frozen=True)
class CheckEntry:
    id: str
    name: str
    level: str
    modes: tuple
    severity: object          # a severity, or a mapping by part or by reference kind
    severity_by: str | None   # "part", "reference_kind" or None
    built: bool
    by_construction: object   # True, a list of parts, or None
    question: object          # the flag's question for the scientist, or a mapping from part to question
    answered_by: object = None    # SCIENTIST or ASSISTANT, or a mapping like `severity`'s

    def question_for(self, part: str | None = None) -> str | None:
        """The question of one part of the test. A question may hold `{names}` that the test fills in."""
        if isinstance(self.question, dict):
            return self.question.get(part) or (next(iter(self.question.values())) if part is None else None)
        return self.question

    def _key(self, part, reference_kind):
        return part if self.severity_by == "part" else (reference_kind or "true_answer")

    def answered_by_for(self, part: str | None = None, reference_kind: str | None = None) -> str:
        """Who answers a flag of this part: the scientist, unless the policy routes it to the assistant. A part
        the mapping does not name, such as D5's shortcut findings, which carry no part name, takes the mapping's
        one value when all agree, else the scientist."""
        routed = self.answered_by
        if isinstance(routed, dict):
            key = part if part in routed else self._key(part, reference_kind)
            if key in routed:
                return routed[key]
            values = set(routed.values())
            return values.pop() if len(values) == 1 else SCIENTIST
        return routed or SCIENTIST

    def severity_for(self, part: str | None = None, reference_kind: str | None = None) -> str:
        """The severity of one part of the test, or of the test under one kind of reference answer."""
        if isinstance(self.severity, str):
            return self.severity
        key = self._key(part, reference_kind)
        if key in self.severity:
            return self.severity[key]
        order = (HARD_FAILURE, FLAG, INFO)
        found = [s for s in self.severity.values() if s in order]
        return min(found, key=order.index) if found else INFO

    @property
    def worst_severity(self) -> str:
        return self.severity_for(None) if isinstance(self.severity, str) else min(
            (s for s in self.severity.values() if s in (HARD_FAILURE, FLAG, INFO)),
            key=(HARD_FAILURE, FLAG, INFO).index, default=INFO)

    def is_by_construction(self, part: str | None = None) -> bool:
        if self.by_construction is True:
            return True
        return bool(self.by_construction) and part in self.by_construction


@dataclass(frozen=True)
class Policy:
    version: str
    profile: str
    sampling: dict
    thresholds: dict
    probes: dict
    release: dict
    creator_bounds: dict
    tests: dict   # id -> CheckEntry, in the order of contract 13.7
    raw: dict

    def test(self, test_id: str) -> CheckEntry:
        return self.tests[test_id]

    def advisory_flag(self, test_id: str, part: str | None = None, reference_kind: str | None = None) -> bool:
        """Only named flag findings are advisory; no hard failure is exempted by this classification. An entry is
        `true` (every flag of the test), a list of parts, or parts mapped to the kinds of reference answer under
        which they are advisory: C12 `cannot_separate` stays required against the true answer (Kevin, 2026-11-24)."""
        entry = self.raw.get("advisory_flags", {}).get(test_id, False)
        if isinstance(entry, dict):
            kinds = entry.get(part, False)
            return kinds is True or (isinstance(kinds, list) and (reference_kind or "true_answer") in kinds)
        return entry is True or (isinstance(entry, list) and part in entry)

    def threshold(self, name: str):
        return self.thresholds[name]

    def check_seeds(self, mode: str) -> list[int]:
        n = self.sampling["check_worlds_full" if mode == "full" else "check_worlds_quick"]
        return list(self.sampling["check_seeds"][:n])


@lru_cache(maxsize=4)
def load_policy(path: str | None = None) -> Policy:
    raw = json.loads(Path(path or POLICY_FILE).read_text(encoding="utf-8"))
    tests = {}
    for test_id in sorted(raw["checks"], key=id_order):
        c = raw["checks"][test_id]
        tests[test_id] = CheckEntry(
            id=test_id, name=c["name"], level=c["level"], modes=tuple(c["mode"]), severity=c["severity"],
            severity_by=c.get("severity_by"), built=bool(c.get("built", False)),
            by_construction=c.get("by_construction"), question=c.get("question"), answered_by=c.get("answered_by"))
    return Policy(version=raw["version"], profile=raw["profile"], sampling=raw["sampling"],
                  thresholds=raw["thresholds"], probes=raw["probes"], release=raw["release"],
                  creator_bounds=raw["creator_bounds"], tests=tests, raw=raw)
