"""Final submissions (contract 8.2, 8.3, 8.12): `check_submission` and `submit` as one pipeline, the lock with
its digest and receipt, and the final collection when a run ends without `submit`.

A refused answer never locks, is not an attempt and may be sent again. Everything about format is decided before
the lock, from public information.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import traceback
from pathlib import Path

from broadbox.config import canonical_json, parse_json
from broadbox.runtime import Fault, wire
from broadbox.text import results as words
from broadbox.text import schema_problems
from broadbox.text.tools import argument_problems

from . import formats
from .collect import CollectedFolder, FolderCollector, collect_folder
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


class RunChecks:
    """The run checks of one answer's program fields (8.7)."""

    def __init__(self):
        self.ok = True
        self.notes: list = []
        self.problems: list = []
        self.records: dict = {}
        self.fault = None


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

    def _collect_files(self, root: Path | None = None) -> tuple[dict, list, list]:
        """Step 1 of the pipeline (8.2, 8.5, 8.7): copy each declared file and each program folder out of
        `submission/` (or `root`, a folder of the same layout) and read it. Returns ({field: FileAnswer} for the
        files and folders found, the collected copies, tolerated codes)."""
        out: dict = {}
        collected: list = []
        root = self.submission_dir if root is None else Path(root)
        collector = self._collector if root == self.submission_dir else FolderCollector(root)
        for name, f in self._program_fields.items():
            got = collect_folder(root, f, self._files, self.variant.executor)
            if isinstance(got, CollectedFolder):
                out[name] = answers.FileAnswer(collected=got, problems=self._entry_problems(f, got))
                collected.append(got)
            elif got is not None:
                out[name] = answers.FileAnswer(problems=got)
        if not self._file_fields:
            return out, collected, []
        found, problems = collector.collect(self._file_fields, self._files)
        tolerated: list = []
        for name, f in self._file_fields.items():
            if name in problems:
                out[name] = answers.FileAnswer(collected=found.get(name), problems=problems[name])
            elif name in found:
                c = found[name]
                if f.type == "file":
                    out[name] = answers.FileAnswer(collected=c)
                    continue
                value, read_problems, read_tolerated = formats.read(f, self._files.read(c.sha256), self.world.public)
                out[name] = answers.FileAnswer(collected=c, value=value, problems=read_problems)
                tolerated += [t for t in read_tolerated if t not in tolerated]
        return out, collected + [found[n] for n in self._file_fields if n in found], tolerated

    def _checked_files_dir(self) -> Path:
        return self.run_dir / "host" / "candidate" / "submission"

    def _keep_checked_files(self, collected: list) -> None:
        """The files of the answer being checked, rebuilt from their frozen copies in `submission/`'s layout,
        replacing the previous ones: what run-end collection takes when the run ends without a lock."""
        import shutil

        from .collect import materialize

        target = self._checked_files_dir()
        tmp = target.with_name(target.name + ".new")
        shutil.rmtree(tmp, ignore_errors=True)
        tmp.mkdir(parents=True)
        for c in collected:
            if isinstance(c, CollectedFolder):
                materialize(self._files, c.sha256, tmp / c.name)
            else:
                out = tmp / c.name
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_bytes(self._files.read(c.sha256))
        shutil.rmtree(target, ignore_errors=True)
        tmp.replace(target)

    def _example_programs(self) -> dict:
        """The digest of the sandbox's example program for each program field (8.10: an answer equal to it is a
        placeholder), computed once."""
        if self._example_program_digests is None:
            from broadbox.runtime.examples import example_path

            from .collect import FileStore

            out = {}
            store = FileStore(self.run_dir / "host" / "example_programs")
            for name, f in self._program_fields.items():
                folder = Path(example_path(self.rt.folder, self.variant.name, "submission"))
                got = collect_folder(folder, f, store, self.variant.executor) if folder.is_dir() else None
                if isinstance(got, CollectedFolder):
                    out[name] = got.canonical()["manifest"]
            self._example_program_digests = out
        return self._example_program_digests

    def _run_checks(self, canonical: dict) -> "RunChecks":
        """Step 4 of the pipeline for a program answer (8.7): each program field's run check. A failure of the
        executor itself is the platform's (`fault`); a program that fails is `problems`."""
        from broadbox.runtime import Fault

        from . import programs

        out = RunChecks()
        for name, f in self._program_fields.items():
            value = canonical.get(name)
            if not isinstance(value, dict):
                continue
            try:
                verdict = programs.run_check(self, f, value)
            except Exception:  # noqa: BLE001 - any failure of the host is the platform's
                out.fault = Fault("executor_error", traceback.format_exc(), "executor")
                return out
            if any(r.get("status") == "executor_error" for r in verdict.record.get("runs", [])):
                out.fault = Fault("executor_error", json.dumps(verdict.record.get("runs"))[:4000], "executor")
                return out
            out.ok = out.ok and verdict.ok
            out.notes += verdict.notes
            out.problems += verdict.problems
            out.records[name] = verdict.record
        return out

    @staticmethod
    def _entry_problems(field, folder) -> list:
        """The entry file must sit at the top of the program folder (8.7); a free problem before any run."""
        entry_file = (field.declaration.get("entry") or "").split(":")[0]
        if entry_file and not any(path == entry_file for path, *_ in folder.files):
            return [words.file_problem(field, words.program_rule(f"a program folder with {entry_file} at its top"),
                                       f"submission/{folder.name}/{entry_file} is missing")]
        return []

    def stage_answer(self, answer):
        """For BroadBox's own callers that hold a whole answer in memory (`check`, a scripted strategy): write each
        field the declaration hands in as a file to `submission/`, as an agent would, delete the file of each such
        field the answer leaves out, and return the inline part to send as `answer`. Not a tool. Raises
        `formats.Unwritable` for a value the field's file format cannot express. A `program` field's value is the
        path of a folder on this computer, copied to `submission/<folder>/`."""
        if not (self._file_fields or self._program_fields) or not isinstance(answer, dict):
            return answer
        self.submission_dir.mkdir(parents=True, exist_ok=True)
        for name, f in self._program_fields.items():
            target = self.submission_dir / f.folder_name
            if target.is_symlink() or target.is_file():
                target.unlink()
            elif target.exists():
                shutil.rmtree(target)
            if answer.get(name) is not None:
                shutil.copytree(Path(answer[name]), target, symlinks=True,
                                ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        if not self._file_fields:
            return {k: v for k, v in answer.items() if k not in self._program_fields}
        writes = {name: formats.write(f, answer[name], self.world.public)
                  for name, f in self._file_fields.items() if answer.get(name) is not None}
        for name, f in self._file_fields.items():
            target = self.submission_dir / f.file_name
            if name in writes:
                tmp = target.with_name(f".{target.name}.part")
                tmp.write_bytes(writes[name])
                tmp.replace(target)
            elif target.is_symlink() or target.exists():
                target.unlink()
        return {k: v for k, v in answer.items() if k not in self._file_fields and k not in self._program_fields}

    def _for_creator(self, canonical: dict) -> dict:
        """The submission as creator code receives it: a `file` field becomes its frozen copy (6.6)."""
        out = dict(canonical)
        for name, f in self._file_fields.items():
            if f.type == "file" and isinstance(out.get(name), dict):
                ref = out[name]
                out[name] = wire.Upload(ref["file"], ref["sha256"], ref["bytes"], self._files.read(ref["sha256"]))
        return out

    def _check_answer(self, answer, files=None) -> answers.Checked:
        """Steps 2 and 3 of the pipeline (8.2): the built-in checks, then `validate_submission` on an answer
        that passed them. Raises `SandboxFault` when a validator crashes or runs out of time."""
        checked = answers.check_answer(answer, self.variant, self.world.public,
                                       check_request=self._check_request_field, files=files)
        if checked.ok:
            verdict = self.rt.validate_submission(self._for_creator(checked.canonical), self._public, self._history())
            if isinstance(verdict, Fault):
                raise SandboxFault(verdict)
            checked.problems.extend(words.validator_problem(p, "answer") for p in verdict.problems)
            checked.placeholder, checked.placeholder_fields = answers.placeholder_tag(
                checked.canonical, self.variant, self.world.public, self._example_request, self._example_programs())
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
                            verdict="refused", candidate=None, collected=None) -> ToolResult:
        if digest is None and candidate is not None:
            digest = "sha256:" + hashlib.sha256(candidate.encode("utf-8")).hexdigest()
        if candidate is not None and collected is not None:
            self._keep_checked_files(collected)      # with the candidate it belongs to (D35)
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
        # The last answer sent to check_submission or to a refused submit is what run-end collection takes (8.12),
        # with its files as they were checked (Kevin, 2026-11-26): every path below records this candidate.
        candidate = dumps(plain(answer))
        gate = self._gate_unmet(row)
        files, collected, file_tolerated = self._collect_files()
        tolerated = tolerated + [t for t in file_tolerated if t not in tolerated]
        try:
            checked = self._check_answer(answer, files)
        except SandboxFault as e:
            fault = e.fault
            self._operator({"fault_id": fault.fault_id, "tool": tool, "function": fault.function,
                            "reason": fault.reason, "detail": fault.detail})
            result = self._submission_refusal(tool, "server_fault",
                                              words.server_fault_message(fault.fault_id, submission=True), [], now,
                                              client, extra={"fault_id": fault.fault_id}, verdict="fault",
                                              candidate=candidate, collected=collected)
            with self._store.tx() as db:
                ended = self._count_fault(db, db.execute("SELECT * FROM run WHERE id = 1").fetchone())
            if ended:
                self._end("sandbox_error")
            return result
        after = self._has_experiments and row["experiments_run"] > 0
        if tool == "submit" and gate is not None:
            problems = [gate] + checked.problems
            return self._submission_refusal(tool, "notebook_required", words.notebook_final_message(after), problems,
                                            now, client, candidate=candidate, collected=collected)
        if not checked.ok:
            return self._submission_refusal(tool, "invalid_submission",
                                            words.submission_refusal_message(len(checked.problems)), checked.problems,
                                            now, client, candidate=candidate, collected=collected)
        verdict = self._run_checks(checked.canonical)
        if verdict.fault is not None:
            fault = verdict.fault
            self._operator({"fault_id": fault.fault_id, "tool": tool, "function": "executor",
                            "reason": fault.reason, "detail": fault.detail})
            return self._submission_refusal(tool, "server_fault", words.executor_fault_message(fault.fault_id), [],
                                            now, client, extra={"fault_id": fault.fault_id}, verdict="fault",
                                            candidate=candidate, collected=collected)
        if not verdict.ok:
            return self._submission_refusal(tool, "run_check_failed",
                                            words.run_check_failed_message(len(verdict.problems)), verdict.problems,
                                            now, client, candidate=candidate, collected=collected)
        text, digest = self._digest(checked.canonical)
        notes = verdict.notes + [words.TOLERATED[t] for t in tolerated + checked.tolerated]
        if tool == "check_submission":
            tag = words.placeholder_note(checked.placeholder, checked.placeholder_fields)
            notes = ([tag] if tag else []) + ([words.notebook_gate_note(after)] if gate is not None else []) + notes
            self._keep_checked_files(collected)      # with the candidate it belongs to (D35)
            with self._store.tx() as db:
                self._attempt(db, tool, "valid", now, digest=digest, client=client)
                db.execute("UPDATE run SET candidate = ?, candidate_at = ? WHERE id = 1", (candidate, stamp(now)))
            return self._ok({"locked": False, "message": words.VALID, "notes": notes}, now)

        # Step 8: the lock. Validation, the lock and the official submission are one database write (8.3). An
        # experiment still running is stopped first and never charged; the receipt counts them (14.2).
        stopped = self._abandon_rows()
        with self._store.tx() as db:
            run = db.execute("SELECT * FROM run WHERE id = 1").fetchone()
            entry = self._submission_entry(db, source="agent_submitted", before_end=True, locked_at=stamp(now),
                                           digest=digest, validity="valid", checked=checked, run=run,
                                           notes=notes, checks_extra=0, files=collected, run_checks=verdict.records)
            receipt = {"digest": digest, "fields": answers.summary(self.variant, checked.canonical,
                                                                   {c.field: c.size for c in collected}),
                       "experiments_at_lock": run["experiments_run"]}
            if stopped:
                receipt["stopped_running"] = stopped
            db.execute("INSERT INTO submission (stage, canonical, entry, receipt) VALUES ('final',?,?,?)",
                       (text, dumps(entry), dumps(receipt)))
            db.execute("UPDATE run SET state = 'locked', end_reason = 'agent_finished', ended_at = ?, "
                       "faults_in_a_row = 0 WHERE id = 1", (stamp(now),))
            self._attempt(db, tool, "locked", now, digest=digest, client=client)
        self._write_records_safely()
        message = words.LOCKED if self._has_experiments else words.LOCKED_NO_EXPERIMENTS
        if stopped:
            message += " " + words.stopped_running_note(stopped)
        return self._ok({"locked": True, "stage": STAGE, "stages": STAGES, "message": message, "receipt": receipt},
                        now)

    def _after_lock(self, answer, problems, now, client) -> ToolResult:
        """`submit` after the lock: the same content returns the stored receipt, marked `replayed`; different
        content is refused with `run_closed` (8.3)."""
        sub = self._store.one("SELECT * FROM submission WHERE stage = 'final'")
        same = False
        if answer is not None and not problems:
            try:
                files = self._collect_files()[0]
                checked = answers.check_answer(answer, self.variant, self.world.public,
                                               check_request=self._check_request_field, files=files)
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
                          checks_extra=0, collected_by=None, problems=(), reason=None, files=(),
                          run_checks=None) -> dict:
        """The `outcome.submission` entry of 8.14 for the one stage, `final`."""
        checks = db.execute("SELECT COUNT(*) FROM attempts WHERE tool = 'check_submission'").fetchone()[0]
        refused = db.execute("SELECT COUNT(*) FROM attempts WHERE tool = 'submit' AND verdict IN "
                             "('refused', 'fault')").fetchone()[0]
        entry = {"source": source}
        if reason is not None:
            entry["reason"] = reason
        entry.update({
            "collected_by": collected_by, "before_end": before_end, "locked_at": locked_at, "digest": digest,
            "files": [c.entry() for c in files], "validity": validity, "problems": stored_problems(problems),
            "placeholder": checked.placeholder if checked else "none",
            "completion": checked.completion if checked else 0.0,
            "checks": checks + checks_extra, "refused_attempts": refused,
            "experiments_at_lock": run["experiments_run"], "credits_at_lock": run["spent"], "notes": list(notes),
        })
        if checked and checked.placeholder == "partial":
            entry["placeholder_fields"] = list(checked.placeholder_fields)
        if run_checks:
            # 8.7: where the program passed its run check; scoring refuses to run it anywhere else.
            entry["run_checks"] = {name: {"key": r.get("key"), "executor": r.get("executor")}
                                   for name, r in run_checks.items()}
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
        run_checks = None
        # The last checked candidate with the files it was checked with; with no candidate, the files as they
        # stand in `submission/` now (8.12, step 1; Kevin, 2026-11-26).
        checked_files = self._checked_files_dir() if candidate is not None else None
        if checked_files is not None and not checked_files.is_dir():
            checked_files = None
        try:
            files, collected, file_tolerated = self._collect_files(checked_files)
        except OSError:
            self._operator({"tool": "collection", "reason": "platform", "detail": traceback.format_exc()})
            files, collected, file_tolerated = {}, [], []
        notes += [words.TOLERATED[t] for t in file_tolerated]
        if candidate is not None or files:
            gate = self._gate_unmet(row)
            if gate is not None:
                notes.append("unmet at collection: notebook_required (" + gate["rule"] + ")")
            try:
                answer = exact(json.loads(candidate)) if candidate is not None else {}
                try:
                    checked = self._check_answer(answer, files)
                except SandboxFault as e:
                    self._operator({"fault_id": e.fault.fault_id, "tool": "collection", "function": e.fault.function,
                                    "reason": e.fault.reason, "detail": e.fault.detail})
                    notes.append("the sandbox's validator failed at collection; only the built-in checks were run")
                    checked = answers.check_answer(answer, self.variant, self.world.public,
                                                   check_request=lambda n, v: ([], v), files=files)
            except Exception:  # noqa: BLE001 - a candidate that cannot be checked is recorded as invalid
                self._operator({"tool": "collection", "reason": "platform", "detail": traceback.format_exc()})
                checked = answers.Checked(problems=[words.unreadable_problem("answer", words.REQUEST_STRING_RULE, "")])
            run_checks = None
            if checked.ok:
                verdict = self._run_checks(checked.canonical)
                if verdict.fault is not None:
                    self._operator({"fault_id": verdict.fault.fault_id, "tool": "collection", "function": "executor",
                                    "reason": verdict.fault.reason, "detail": verdict.fault.detail})
                    notes.append("the executor failed at collection; the program's run check did not run")
                    checked.problems = [words.problem("answer", "a program that passed its run check",
                                                      "the run check could not run")]
                elif not verdict.ok:
                    checked.problems = list(verdict.problems)
                else:
                    run_checks = verdict.records
                    notes += verdict.notes
            if checked.ok:
                canonical_text, digest = self._digest(checked.canonical)
                validity = "valid"
            else:
                validity, problems = "invalid", checked.problems
        # Experiments still running end with the run, uncharged (14.2).
        self._abandon_rows()
        with self._store.tx() as db:
            run = db.execute("SELECT * FROM run WHERE id = 1").fetchone()
            if run["state"] != "open":
                return
            if candidate is None and not files:
                entry = self._submission_entry(db, source="none", reason=reason, before_end=False, locked_at=None,
                                               digest=None, validity=None, checked=None, run=run, notes=notes)
            else:
                entry = self._submission_entry(
                    db, source="platform_collected",
                    collected_by="last_checked_candidate" if checked_files is not None or not collected
                    else self._collector.kind, before_end=False,
                    locked_at=stamp(now) if validity == "valid" else None, digest=digest, validity=validity,
                    checked=checked, run=run, notes=notes, problems=problems, files=collected, run_checks=run_checks)
            db.execute("INSERT INTO submission (stage, canonical, entry, receipt) VALUES ('final',?,?,NULL)",
                       (canonical_text, dumps(entry)))
            db.execute("UPDATE run SET state = 'ended', end_reason = ?, ended_at = ? WHERE id = 1",
                       (reason, stamp(now)))
        self._write_records_safely()
