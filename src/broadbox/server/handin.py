"""Final submissions (contract 8.2, 8.3, 8.12): `check_submission` and `submit` as one pipeline, the lock with
its digest and receipt, and the final collection when a run ends without `submit`.

A refused answer never locks, is not an attempt and may be sent again. Everything about format is decided before
the lock, from public information.
"""

from __future__ import annotations

import hashlib
import json
import traceback

from broadbox.config import canonical_json, parse_json
from broadbox.runtime import Fault
from broadbox.text import results as words
from broadbox.text import schema_problems
from broadbox.text.tools import argument_problems

from . import submission as answers
from .clock import stamp
from .envelope import ToolResult, compact, plain, stored_problems
from .platform import MAX_DEPTH, TYPED_LIMIT_BYTES
from .reading import (
    SandboxFault,
    Unreadable,
    check_bounds,
    coerce_numbers,
    exact,
    parse_text,
    without_nulls,
)
from .store import dumps

STAGE, STAGES = 1, 1


class HandIn:
    """The final-submission half of `BoxServer`. It is a mixin: the state it uses is set in `BoxServer`."""

    def _gate_unmet(self, row) -> dict | None:
        """The hand-in gate (change 2 of 2026-11-18): an entry written after the last charged experiment; with a
        budget of 0, at least one entry. Returns the gate's problem, or None when it is met."""
        entries = self._notebook_entries()
        made = row["experiments_run"]
        if any(e["stamp"]["experiments_run"] == made for e in entries):
            return None
        return words.notebook_final_problem(self._has_experiments and made > 0, len(entries), made)

    def _check_request_field(self, name, value):
        """A `request` field is checked like an experiment request: steps 5 and 6 of the request path (8.1)."""
        tolerated: list = []
        try:
            value = coerce_numbers(exact(value), self._request_schema or {}, tolerated)
        except (TypeError, ValueError, RecursionError):
            return [words.unreadable_problem(name, words.REQUEST_STRING_RULE, str(value))], None
        problems = schema_problems(value, self._request_schema or {"type": "object"}, root=name)
        if problems:
            return problems, None
        verdict = self.rt.validate_request(value, self._public, self._history())
        if isinstance(verdict, Fault):
            raise SandboxFault(verdict)
        problems = self._validator_problems(verdict.problems, value, root=name)
        problems += self._held_out_problems(value, root=name)[0]
        return problems, parse_json(self.rt.canonical_request(value))

    def _read_answer(self, arguments, tool="submit"):
        """(answer, problems, tolerated). The answer may arrive as text that holds the JSON object (8.2)."""
        tolerated: list = []
        if isinstance(arguments, Unreadable):
            return None, arguments.problems, tolerated
        if arguments is None:
            arguments = {}
        if not isinstance(arguments, dict):
            return None, [words.unreadable_problem("arguments", words.ARGUMENTS_RULE, arguments)], tolerated
        args = without_nulls(arguments, ("files",))
        if "files" in args:
            return None, [words.problem("files", words.FILES_RULE, "sent")], tolerated
        if isinstance(args.get("answer"), str):
            try:
                parsed = parse_text(args["answer"])
            except RecursionError:
                return None, [words.bounds_problem("answer", words.nesting_rule(MAX_DEPTH), "nested deeper")], tolerated
            except ValueError:
                parsed = None
            # What the text held is as much the agent's as what it sent directly: the same bounds apply.
            problems = check_bounds(parsed, whole="answer") if parsed is not None else []
            if problems:
                return None, problems, tolerated
            if isinstance(parsed, dict):
                args["answer"] = parsed
                tolerated.append("answer_as_text")
        problems = argument_problems(tool, args)
        if problems:
            return None, problems, tolerated
        try:
            answer = exact(args["answer"])
            size = len(compact(plain(answer)).encode("utf-8"))
        except (TypeError, ValueError, RecursionError):
            return None, [words.unreadable_problem("answer", words.REQUEST_STRING_RULE, str(args["answer"]))], tolerated
        if size > TYPED_LIMIT_BYTES:
            return None, [words.typed_limit_problem(size, TYPED_LIMIT_BYTES)], tolerated
        return answer, [], tolerated

    def _check_answer(self, answer) -> answers.Checked:
        """Steps 2 and 3 of the pipeline (8.2): the built-in checks, then `validate_submission` on an answer
        that passed them. Raises `SandboxFault` when a validator crashes or runs out of time."""
        checked = answers.check_answer(answer, self.variant, self.world.public,
                                       check_request=self._check_request_field)
        if checked.ok:
            verdict = self.rt.validate_submission(checked.canonical, self._public, self._history())
            if isinstance(verdict, Fault):
                raise SandboxFault(verdict)
            checked.problems.extend(words.validator_problem(p, "answer") for p in verdict.problems)
            checked.placeholder, checked.placeholder_fields = answers.placeholder_tag(
                checked.canonical, self.variant, self.world.public, self._example_request)
        return checked

    @staticmethod
    def _digest(canonical: dict) -> tuple[str, str]:
        text = canonical_json(canonical)
        return text, "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()

    def _attempt(self, db, tool, verdict, now, *, code=None, problems=(), digest=None, client=None) -> None:
        run = db.execute("SELECT * FROM run WHERE id = 1").fetchone()
        cur = db.execute("INSERT INTO attempts (ord, at, tool, verdict, code, problems, digest, stamp) "
                         "VALUES (0,?,?,?,?,?,?,?)", (stamp(now), tool, verdict, code, dumps(stored_problems(problems)),
                                                      digest, dumps(self._stamp(now, run))))
        n = self._note_call(tool, verdict in ("valid", "locked", "replayed"), code, client=client,
                            ref=cur.lastrowid, db=db, at=stamp(now))
        db.execute("UPDATE attempts SET ord = ? WHERE id = ?", (n, cur.lastrowid))

    def _submission_refusal(self, tool, code, message, problems, now, client, *, digest=None, extra=None,
                            verdict="refused", candidate=None) -> ToolResult:
        if digest is None and candidate is not None:
            digest = "sha256:" + hashlib.sha256(candidate.encode("utf-8")).hexdigest()
        with self._store.tx() as db:
            self._attempt(db, tool, verdict, now, code=code, problems=problems, digest=digest, client=client)
            if candidate is not None:
                db.execute("UPDATE run SET candidate = ?, candidate_at = ? WHERE id = 1", (candidate, stamp(now)))
        return self._fail(code, message, problems, extra=extra, locked=False, now=now)

    def _submission(self, tool, arguments, client) -> ToolResult:
        now = self._now()
        row = self._store.run()
        why = self._closed(row)
        if why == "ended" or (why == "locked" and tool == "check_submission"):
            return self._submission_refusal(tool, "run_closed", words.run_closed_message(why),
                                            [words.run_closed_problem(why)], now, client)
        answer, problems, tolerated = self._read_answer(arguments, tool)
        if why == "locked":
            return self._after_lock(answer, problems, now, client)
        if problems:
            return self._submission_refusal(tool, "invalid_submission", words.submission_refusal_message(len(problems)),
                                            problems, now, client)
        # The last answer sent to check_submission or to a refused submit is what run-end collection takes (8.12).
        candidate = dumps(plain(answer))
        gate = self._gate_unmet(row)
        try:
            checked = self._check_answer(answer)
        except SandboxFault as e:
            fault = e.fault
            self._operator({"fault_id": fault.fault_id, "tool": tool, "function": fault.function,
                            "reason": fault.reason, "detail": fault.detail})
            result = self._submission_refusal(tool, "server_fault",
                                              words.server_fault_message(fault.fault_id, submission=True), [], now,
                                              client, extra={"fault_id": fault.fault_id}, verdict="fault",
                                              candidate=candidate)
            with self._store.tx() as db:
                ended = self._count_fault(db, db.execute("SELECT * FROM run WHERE id = 1").fetchone())
            if ended:
                self._end("sandbox_error")
            return result
        after = self._has_experiments and row["experiments_run"] > 0
        if tool == "submit" and gate is not None:
            problems = [gate] + checked.problems
            return self._submission_refusal(tool, "notebook_required", words.notebook_final_message(after), problems,
                                            now, client, candidate=candidate)
        if not checked.ok:
            return self._submission_refusal(tool, "invalid_submission",
                                            words.submission_refusal_message(len(checked.problems)), checked.problems,
                                            now, client, candidate=candidate)
        text, digest = self._digest(checked.canonical)
        notes = [words.TOLERATED[t] for t in tolerated + checked.tolerated]
        if tool == "check_submission":
            tag = words.placeholder_note(checked.placeholder, checked.placeholder_fields)
            notes = ([tag] if tag else []) + ([words.notebook_gate_note(after)] if gate is not None else []) + notes
            with self._store.tx() as db:
                self._attempt(db, tool, "valid", now, digest=digest, client=client)
                db.execute("UPDATE run SET candidate = ?, candidate_at = ? WHERE id = 1", (candidate, stamp(now)))
            return self._ok({"locked": False, "message": words.VALID, "notes": notes}, now)

        # Step 8: the lock. Validation, the lock and the official submission are one database write (8.3).
        with self._store.tx() as db:
            run = db.execute("SELECT * FROM run WHERE id = 1").fetchone()
            entry = self._submission_entry(db, source="agent_submitted", before_end=True, locked_at=stamp(now),
                                           digest=digest, validity="valid", checked=checked, run=run,
                                           notes=notes, checks_extra=0)
            receipt = {"digest": digest, "fields": answers.summary(self.variant, checked.canonical),
                       "experiments_at_lock": run["experiments_run"]}
            db.execute("INSERT INTO submission (stage, canonical, entry, receipt) VALUES ('final',?,?,?)",
                       (text, dumps(entry), dumps(receipt)))
            db.execute("UPDATE run SET state = 'locked', end_reason = 'agent_finished', ended_at = ?, "
                       "faults_in_a_row = 0 WHERE id = 1", (stamp(now),))
            self._attempt(db, tool, "locked", now, digest=digest, client=client)
        self._write_records_safely()
        return self._ok({"locked": True, "stage": STAGE, "stages": STAGES,
                         "message": words.LOCKED if self._has_experiments else words.LOCKED_NO_EXPERIMENTS,
                         "receipt": receipt}, now)

    def _after_lock(self, answer, problems, now, client) -> ToolResult:
        """`submit` after the lock: the same content returns the stored receipt, marked `replayed`; different
        content is refused with `run_closed` (8.3)."""
        sub = self._store.one("SELECT * FROM submission WHERE stage = 'final'")
        same = False
        if answer is not None and not problems:
            try:
                checked = answers.check_answer(answer, self.variant, self.world.public,
                                               check_request=self._check_request_field)
                same = checked.ok and self._digest(checked.canonical)[0] == sub["canonical"]
            except SandboxFault:
                same = False
        if not same:
            return self._submission_refusal("submit", "run_closed",
                                            words.run_closed_message("locked", different_answer=True),
                                            [words.run_closed_problem("locked")], now, client)
        with self._store.tx() as db:
            self._attempt(db, "submit", "replayed", now, digest=json.loads(sub["entry"])["digest"], client=client)
        return self._ok({"locked": True, "stage": STAGE, "stages": STAGES,
                         "message": words.LOCKED if self._has_experiments else words.LOCKED_NO_EXPERIMENTS,
                         "receipt": json.loads(sub["receipt"]), "replayed": True}, now)

    def _submission_entry(self, db, *, source, before_end, locked_at, digest, validity, checked, run, notes,
                          checks_extra=0, collected_by=None, problems=(), reason=None) -> dict:
        """The `outcome.submission` entry of 8.14 for the one stage, `final`."""
        checks = db.execute("SELECT COUNT(*) FROM attempts WHERE tool = 'check_submission'").fetchone()[0]
        refused = db.execute("SELECT COUNT(*) FROM attempts WHERE tool = 'submit' AND verdict IN "
                             "('refused', 'fault')").fetchone()[0]
        entry = {"source": source}
        if reason is not None:
            entry["reason"] = reason
        entry.update({
            "collected_by": collected_by, "before_end": before_end, "locked_at": locked_at, "digest": digest,
            "files": [], "validity": validity, "problems": stored_problems(problems),
            "placeholder": checked.placeholder if checked else "none",
            "completion": checked.completion if checked else 0.0,
            "checks": checks + checks_extra, "refused_attempts": refused,
            "experiments_at_lock": run["experiments_run"], "credits_at_lock": run["spent"], "notes": list(notes),
        })
        if checked and checked.placeholder == "partial":
            entry["placeholder_fields"] = list(checked.placeholder_fields)
        return entry

    def _end(self, reason: str) -> None:
        """End an open run: collect the last checked candidate, run the same pipeline on it and record the
        outcome (8.12). Call inside the queue."""
        row = self._store.run()
        if row["state"] != "open":
            return
        now = self._now()
        candidate = row["candidate"]
        notes, checked, canonical_text, digest, validity, problems = [], None, None, None, None, []
        if candidate is not None:
            gate = self._gate_unmet(row)
            if gate is not None:
                notes.append("unmet at collection: notebook_required (" + gate["rule"] + ")")
            try:
                answer = exact(json.loads(candidate))
                try:
                    checked = self._check_answer(answer)
                except SandboxFault as e:
                    self._operator({"fault_id": e.fault.fault_id, "tool": "collection", "function": e.fault.function,
                                    "reason": e.fault.reason, "detail": e.fault.detail})
                    notes.append("the sandbox's validator failed at collection; only the built-in checks were run")
                    checked = answers.check_answer(answer, self.variant, self.world.public,
                                                   check_request=lambda n, v: ([], v))
            except Exception:  # noqa: BLE001 - a candidate that cannot be checked is recorded as invalid
                self._operator({"tool": "collection", "reason": "platform", "detail": traceback.format_exc()})
                checked = answers.Checked(problems=[words.unreadable_problem("answer", words.REQUEST_STRING_RULE, "")])
            if checked.ok:
                canonical_text, digest = self._digest(checked.canonical)
                validity = "valid"
            else:
                validity, problems = "invalid", checked.problems
        with self._store.tx() as db:
            run = db.execute("SELECT * FROM run WHERE id = 1").fetchone()
            if run["state"] != "open":
                return
            if candidate is None:
                entry = self._submission_entry(db, source="none", reason=reason, before_end=False, locked_at=None,
                                               digest=None, validity=None, checked=None, run=run, notes=notes)
            else:
                entry = self._submission_entry(
                    db, source="platform_collected", collected_by="last_checked_candidate", before_end=False,
                    locked_at=stamp(now) if validity == "valid" else None, digest=digest, validity=validity,
                    checked=checked, run=run, notes=notes, problems=problems)
            db.execute("INSERT INTO submission (stage, canonical, entry, receipt) VALUES ('final',?,?,NULL)",
                       (canonical_text, dumps(entry)))
            db.execute("UPDATE run SET state = 'ended', end_reason = ?, ended_at = ? WHERE id = 1",
                       (reason, stamp(now)))
        self._write_records_safely()
