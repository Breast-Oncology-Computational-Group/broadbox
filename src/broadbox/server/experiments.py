"""The path of one `run_experiment` request (contract 7.5), with every ending of 7.3.

Steps 3 to 8 can only refuse. Creator code runs at step 6 (`validate_request`), step 8 (`cost`) and step 10
(`oracle`) and nowhere else. An experiment is charged at exactly one moment: when write 2 has stored a valid
report for it. Every other ending is free.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import secrets
import threading
import traceback
from dataclasses import dataclass
from decimal import Decimal

from broadbox.config import parse_json
from broadbox.runtime import Call, Fault, PendingReport, Problems, Refusal, Report, wire
from broadbox.runtime.context import key_id, request_material
from broadbox.text import refusal_message, schema_problems
from broadbox.text import results as words
from broadbox.text.tools import experiment_argument_problems

from . import lab as labfiles
from . import report_files
from .clock import stamp
from .envelope import ToolResult, compact, plain, stored_problems
from .platform import INLINE_LIMIT, MAX_DEPTH, REFUSED_REQUEST_BYTES
from .reading import (
    RESERVED_ARGUMENTS,
    Unreadable,
    check_bounds,
    coerce_numbers,
    exact,
    make_fault,
    parse_text,
    without_nulls,
)
from .store import dec, dtext, dumps, next_ord


def _next_number(db) -> int:
    """The next experiment number. Numbers are given in the order experiments were answered: an instant
    experiment at its charge, a slow or pending one when its call replied `running`. A slow experiment that then
    faulted keeps its number, so numbers can have gaps (7.11: numbers are stable because the log only grows)."""
    return int(db.execute("SELECT COALESCE(MAX(number), 0) FROM experiments WHERE status != 'repeat'")
               .fetchone()[0]) + 1


class _Job:
    """One reserved experiment being measured in its own thread."""

    def __init__(self, seq, request, price, kid, at, rationale, canonical):
        self.seq, self.request, self.price, self.kid = seq, request, price, kid
        self.at, self.rationale, self.canonical = at, rationale, canonical
        self.lock = threading.Lock()
        self.done = threading.Event()
        self.answered = False      # its call replied `state: running`; this job announces its own ending
        self.number = None
        self.ending = None
        self.pending = False       # `oracle` returned `Pending`; the report is delivered from outside
        self.reference = None
        self.error = None          # a BaseException that stopped the measuring thread


@dataclass
class _Ending:
    """How one measured experiment ended: `charged`, `refused`, `fault`, or `late` (its row was abandoned)."""

    kind: str
    number: int | None = None
    cost: Decimal | None = None
    report_text: str | None = None
    problems: list | None = None
    fault: Fault | None = None
    ended: bool = False
    at: str | None = None
    canonical: str | None = None
    rationale: str | None = None


class ExperimentPath:
    """The `run_experiment` half of `BoxServer`. It is a mixin: the state it uses is set in `BoxServer`."""

    def _read_experiment(self, arguments):
        """Step 4: tolerant reading (7.1). Returns (arguments, problems, tolerated readings)."""
        tolerated: list = []
        if isinstance(arguments, Unreadable):
            return None, arguments.problems, tolerated
        if arguments is None:
            arguments = {}
        if not isinstance(arguments, dict):
            return None, [words.unreadable_problem("arguments", words.ARGUMENTS_RULE, arguments)], tolerated
        args = without_nulls(arguments, ("request_id", "notes", "request_file"))
        known = set((self._request_schema or {}).get("properties") or {})
        if "request" not in args:
            lifted = {k: v for k, v in args.items() if k not in RESERVED_ARGUMENTS}
            if lifted and any(k in known for k in lifted):
                args = {k: v for k, v in args.items() if k in RESERVED_ARGUMENTS}
                args["request"] = lifted
                tolerated.append("request_at_top_level")
        elif isinstance(args["request"], str):
            try:
                parsed = parse_text(args["request"])
            except RecursionError:
                return None, [words.bounds_problem("request", words.nesting_rule(MAX_DEPTH), "nested deeper")], tolerated
            except ValueError:
                parsed = None
            # What the text held is as much the agent's as what it sent directly: the same bounds apply.
            problems = check_bounds(parsed, "request") if parsed is not None else []
            if problems:
                return None, problems, tolerated
            if isinstance(parsed, dict):
                args["request"] = parsed
                tolerated.append("request_as_text")
        if "request" in args:
            try:
                args["request"] = coerce_numbers(exact(args["request"]), self._request_schema or {}, tolerated)
            except (TypeError, ValueError, RecursionError):
                return None, [words.unreadable_problem("request", words.REQUEST_STRING_RULE,
                                                       str(args["request"]))], tolerated
        return args, [], tolerated

    def _raw(self, arguments) -> str | None:
        """A refused request as sent, up to 4 KB (7.9)."""
        if isinstance(arguments, Unreadable):
            return arguments.shown
        try:
            value = arguments.get("request", arguments) if isinstance(arguments, dict) else arguments
            return dumps(plain(value))[:REFUSED_REQUEST_BYTES]
        except Exception:  # noqa: BLE001
            return None

    def _refused(self, code, message, problems, *, arguments, tolerated, client, now, fault: Fault | None = None,
                 extra=None) -> ToolResult:
        """A call that ends before the reserve write: one log row, nothing charged, no number, no noise draw."""
        rationale = arguments.get("rationale") if isinstance(arguments, dict) else None
        request_id = arguments.get("request_id") if isinstance(arguments, dict) else None
        status = "faulted" if fault is not None else "refused"
        ended = False
        with self._store.tx() as db:
            run = db.execute("SELECT * FROM run WHERE id = 1").fetchone()
            cur = db.execute(
                "INSERT INTO experiments (ord, status, code, problems, fault_id, fault_detail, request, rationale, "
                "request_id, tolerated, spent_before, spent_after, reserved_after, stamp, arrived_at, finished_at, "
                "client) VALUES (0,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (status, code, dumps(stored_problems(problems)), fault.fault_id if fault else None,
                 fault.detail if fault else None, self._raw(arguments),
                 rationale[:4000] if isinstance(rationale, str) else None,
                 request_id[:64] if isinstance(request_id, str) else None, dumps(tolerated),
                 run["spent"], run["spent"], run["reserved"], dumps(self._stamp(now, run)), stamp(now), stamp(now),
                 dumps(client) if client else None))
            n = self._note_call("run_experiment", False, code, client=client, ref=cur.lastrowid, db=db, at=stamp(now))
            db.execute("UPDATE experiments SET ord = ? WHERE seq = ?", (n, cur.lastrowid))
            if fault is not None:
                ended = self._count_fault(db, run)
        if fault is not None:
            self._operator({"fault_id": fault.fault_id, "tool": "run_experiment", "function": fault.function,
                            "reason": fault.reason, "detail": fault.detail})
        result = self._fail(code, message, problems, extra=extra, now=now)
        if ended:
            self._end("sandbox_error")
        return result

    def _count_fault(self, db, run) -> bool:
        """One more sandbox fault in a row. True when the sandbox has now failed so often that the run ends
        with the reason `sandbox_error` (6.10, 7.9)."""
        n = run["faults_in_a_row"] + 1
        db.execute("UPDATE run SET faults_in_a_row = ? WHERE id = 1", (n,))
        return self._fault_limit is not None and n >= self._fault_limit and run["state"] == "open"

    def _fault_result(self, fault: Fault, **kw) -> ToolResult:
        return self._refused("server_fault", words.server_fault_message(fault.fault_id), [], fault=fault,
                             extra={"fault_id": fault.fault_id}, **kw)

    def _validator_problems(self, problems, request, root="request") -> list:
        out = []
        for p in problems:
            where = str(p.get("field") or "request") if isinstance(p, dict) else "request"
            value, about = self._at(request, where)
            if root != "request":
                where = root + where[len("request"):] if where.startswith("request") else f"{root}.{where}"
            out.append(words.validator_problem({"field": where, "message": p.get("message", "")}
                                               if isinstance(p, dict) else p, where, about, value))
        return out

    def _at(self, request, path: str):
        """(the agent's value, the creator's description) at `request.a.b` of a request; ("", "") if absent."""
        node, schema = request, self._request_schema or {}
        parts = [p for p in path.replace("]", "").replace("[", ".").split(".") if p]
        if parts[:1] == ["request"]:
            parts = parts[1:]
        if not parts:
            return "", ""
        for part in parts:
            if isinstance(node, dict) and part in node:
                node = node[part]
                schema = (schema.get("properties") or {}).get(part, {}) if isinstance(schema, dict) else {}
            elif isinstance(node, list) and part.isdigit() and int(part) < len(node):
                node = node[int(part)]
                schema = schema.get("items", {}) if isinstance(schema, dict) else {}
            else:
                return "", ""
        return node, schema.get("description", "") if isinstance(schema, dict) else ""

    def _held_out_problems(self, request, root="request"):
        matches = self._matcher.match(request)
        problems, labels = [], []
        for m in matches:
            items = self.world.public.get(m.list_name)
            count = len(items) if isinstance(items, list) else 0
            if str(m.label) not in labels:
                labels.append(str(m.label))
            for f in m.fields:
                where = f["field"] if root == "request" else root + f["field"][len("request"):]
                problems.append(words.problem(where, words.held_out_rule(f["field"], m.list_name, count, m.case_id),
                                              f["got"], f.get("about", "")))
        return problems, labels

    def _stored(self, r, now, **marks) -> ToolResult:
        """A stored report again (7.8): the experiment's original number, at no new charge."""
        body = {"experiment": r["number"], "cost": marks.pop("cost", dec(r["cost"]))}
        body.update(self._report_body(r["number"], json.loads(r["report"])))
        body.update(marks)
        return self._ok(body, now)

    def _report_body(self, number: int, report: dict) -> dict:
        """The inline rule (7.15): the whole report when the result fits, else a summary and the file path. The
        files the report holds are listed after `report.json`."""
        path = labfiles.report_path(number)
        files = [path, *self._file_paths(number)]
        if len(compact(plain(report))) <= INLINE_LIMIT - 600:
            return {"report": report, "files": files}
        return {"report": {"too_large_to_show": True, "characters": len(compact(plain(report))), "file": path,
                           "summary": labfiles.summarise(report)},
                "files": files, "message": words.report_too_large_note(path, number)}

    def _file_rows(self, number: int) -> list[dict]:
        """The files inside charged experiment `number`'s report (report_files), in the report's order."""
        text = self._store.value("SELECT files FROM experiments WHERE status = 'charged' AND number = ?", (number,))
        return json.loads(text) if text else []

    def _file_paths(self, number: int) -> list[str]:
        return [row["path"] for row in self._file_rows(number)]

    @staticmethod
    def _gone(client_gone) -> bool:
        """Whether the transport already knows this call's client has left. Asked once, inside the queue."""
        if client_gone is None:
            return False
        try:
            return bool(client_gone())
        except Exception:  # noqa: BLE001 - a transport's bookkeeping never fails a call
            return False

    def _repeat_row(self, r, *, arguments, tolerated, client, now, replayed: bool, gone: bool = False) -> None:
        rationale = arguments.get("rationale")
        with self._store.tx() as db:
            run = db.execute("SELECT * FROM run WHERE id = 1").fetchone()
            cur = db.execute(
                "INSERT INTO experiments (ord, status, number, request, request_digest, rationale, request_id, "
                "tolerated, cost, spent_before, spent_after, reserved_after, report_path, repeat_of, replayed, stamp, "
                "arrived_at, finished_at, client) VALUES (0,'repeat',?,?,?,?,?,?,'0',?,?,?,?,?,?,?,?,?,?)",
                (r["number"], r["request"], r["request_digest"], rationale, arguments.get("request_id"),
                 dumps(tolerated), run["spent"], run["spent"], run["reserved"], r["report_path"], r["number"],
                 1 if replayed else 0, dumps(self._stamp(now, run)), stamp(now), stamp(now),
                 dumps(client) if client else None))
            n = self._note_call("run_experiment", True, "repeat", client=client, ref=cur.lastrowid, db=db,
                                at=stamp(now))
            db.execute("UPDATE experiments SET ord = ? WHERE seq = ?", (n, cur.lastrowid))
            if replayed:
                # A replay delivers the stored result, unless this client has left as well.
                db.execute("UPDATE experiments SET delivered = ? WHERE seq = ?", (0 if gone else 1, r["seq"]))

    def _run_experiment(self, arguments, client, client_gone=None) -> ToolResult:
        now = self._now()
        row = self._store.run()
        common = {"arguments": arguments, "tolerated": [], "client": client, "now": now}

        # Step 3: run state and gates. Every unmet gate is named; the code is the first one's.
        gates = []
        why = self._closed(row)
        if why:
            gates.append(("run_closed", words.run_closed_message(why), words.run_closed_problem(why)))
        if not self._has_experiments:
            gates.append(("experiments_closed", words.NO_EXPERIMENTS, words.no_experiments_problem()))
        elif self._experiments_closed_by_stage(row):
            gates.append(("experiments_closed", words.EXPERIMENTS_CLOSED_BY_STAGE,
                          words.experiments_closed_problem(self._stage_number(row))))
        running = [r["number"] for r in self._store.all(
            "SELECT number FROM experiments WHERE status = 'running' ORDER BY seq")]
        limit = self.variant.experiment.limit
        # A running experiment holds one place against the limit (7.5, 14.2).
        held = row["experiments_run"] + len(running)
        if limit is not None and held >= limit:
            gates.append(("limit_reached", words.limit_reached_message(limit),
                          words.limit_reached_problem(limit, held)))
        if self._has_experiments and self._store.value("SELECT COUNT(*) FROM notebook") == 0:
            gates.append(("notebook_required", words.notebook_first_message(), words.notebook_first_problem()))
        if self.variant.experiment.one_at_a_time and running:
            gates.append(("experiment_running", words.experiment_running_message(running[0]),
                          words.experiment_running_problem(running[0])))
        if gates:
            return self._refused(gates[0][0], gates[0][1], [g[2] for g in gates], **common)

        # Steps 4 and 5: read the request, then the schema, the rationale and the reserved arguments.
        args, problems, tolerated = self._read_experiment(arguments)
        common["tolerated"] = tolerated
        if not problems:
            problems = experiment_argument_problems(args, self._request_schema or {"type": "object"})
        if problems:
            return self._refused("invalid_request", refusal_message(len(problems)), problems, **common)
        common["arguments"] = args
        request, rationale, request_id = args["request"], args["rationale"], args.get("request_id")

        # Step 6: public rules, then the same-case rule of every listed held-out set.
        verdict = self.rt.validate_request(request, self._public, self._history())
        if isinstance(verdict, Fault):
            return self._fault_result(verdict, **common)
        rule_problems = self._validator_problems(verdict.problems, request)
        held_problems, labels = self._held_out_problems(request)
        if rule_problems:
            problems = rule_problems + held_problems
            return self._refused("invalid_request", refusal_message(len(problems)), problems, **common)
        if held_problems:
            return self._refused("held_out", words.held_out_message(labels), held_problems, **common)

        # Step 7: repeats and retries answer from the log, before any creator code that could charge. An
        # experiment still running answers too: with its number and `state: running`, free (7.8, 14.2).
        canonical = self.rt.canonical_request(request)
        digest = "sha256:" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        replay = {"arguments": args, "tolerated": tolerated, "client": client, "now": now}
        if request_id is not None:
            r = self._store.one("SELECT * FROM experiments WHERE status IN ('charged', 'running') AND "
                                "request_id = ? ORDER BY seq DESC LIMIT 1", (request_id,))
            if r is not None and r["request"] != canonical:
                problems = [words.request_id_reused_problem(request_id)]
                return self._refused("invalid_request", refusal_message(1), problems, **common)
            if r is not None and r["status"] == "running":
                self._repeat_row(r, replayed=True, gone=self._gone(client_gone), **replay)
                return self._running_result(r["number"], now, replayed=True)
            if r is not None:
                self._repeat_row(r, replayed=True, gone=self._gone(client_gone), **replay)
                return self._stored(r, now, replayed=True)
        r = self._store.one("SELECT * FROM experiments WHERE status IN ('charged', 'running') AND delivered = 0 "
                            "AND request_digest = ? ORDER BY seq DESC LIMIT 1", (digest,))
        if r is not None and r["request"] == canonical:
            self._repeat_row(r, replayed=True, gone=self._gone(client_gone), **replay)
            if r["status"] == "running":
                return self._running_result(r["number"], now, replayed=True)
            return self._stored(r, now, replayed=True)
        if self.variant.repeats == "same":
            r = self._store.one("SELECT * FROM experiments WHERE status = 'charged' AND request_digest = ? AND "
                                "hidden_version = ? ORDER BY number LIMIT 1", (digest, row["hidden_version"]))
            if r is not None and r["request"] == canonical:
                self._repeat_row(r, replayed=False, **replay)
                return self._stored(r, now, repeat_of=r["number"], cost=0)
            # The same request is being measured right now: the agent waits for that one, free.
            r = self._store.one("SELECT * FROM experiments WHERE status = 'running' AND number IS NOT NULL AND "
                                "request_digest = ? AND hidden_version = ? ORDER BY seq LIMIT 1",
                                (digest, row["hidden_version"]))
            if r is not None and r["request"] == canonical:
                self._repeat_row(r, replayed=False, **replay)
                return self._running_result(r["number"], now, repeat_of=r["number"])

        # Step 8: the quote.
        quote = self.rt.cost(request, self._public)
        if isinstance(quote, Fault):
            return self._fault_result(quote, **common)
        if isinstance(quote, Problems):
            problems = self._validator_problems(quote.problems, request)
            return self._refused("invalid_request", refusal_message(len(problems)), problems, **common)
        price = quote.price

        # Step 9, write 1: reserve. The budget test and the reservation are one transaction.
        kid = key_id(request_material(canonical))
        with self._books:
            counted = self._counts.get(kid, 0)
        with self._store.tx() as db:
            run = db.execute("SELECT * FROM run WHERE id = 1").fetchone()
            spent, reserved = dec(run["spent"]), dec(run["reserved"])
            fits = spent + reserved + price <= self._budget
            if fits:
                mark = self._stamp(now, run)
                cur = db.execute(
                    "INSERT INTO experiments (ord, status, request, request_digest, rationale, request_id, tolerated, "
                    "quote, spent_before, noise, hidden_version, stamp, arrived_at, client) "
                    "VALUES (0,'running',?,?,?,?,?,?,?,?,?,?,?,?)",
                    (canonical, digest, rationale, request_id, dumps(tolerated), dtext(price), run["spent"],
                     dumps({"request_key": kid, "count": counted}), run["hidden_version"],
                     dumps(mark), stamp(now), dumps(client) if client else None))
                seq = cur.lastrowid
                n = self._note_call("run_experiment", False, "running", client=client, ref=seq, db=db, at=stamp(now))
                db.execute("UPDATE experiments SET ord = ? WHERE seq = ?", (n, seq))
                db.execute("UPDATE run SET reserved = ? WHERE id = 1", (dtext(reserved + price),))
        if not fits:
            left = self._budget - spent - reserved
            return self._refused("over_budget", words.over_budget_message(price, left),
                                 [words.over_budget_problem(price, left)], **common)

        # Steps 10 to 12 run in their own thread: the measurement goes on after this call has answered when it
        # takes longer than the reply limit (7.5, slow experiments; 14.2, pending experiments). If the box server
        # itself fails before the measurement starts, this call gives back its own reservation and nobody else's.
        job = _Job(seq, request, price, kid, mark["at"], rationale, canonical)
        try:
            self._start_measurement(job)
        except Exception:
            self._line.leave(seq)
            self._jobs.pop(seq, None)
            self._give_back(seq)
            raise
        if self._reply_seconds is None:
            job.done.wait()
        else:
            job.done.wait(self._reply_seconds)
        with job.lock:
            if job.error is not None and job.ending is None and not job.answered:
                raise job.error     # the process is stopping: the row stays `running` for `reopen_run`
            ending = job.ending
            if ending is None:
                number = self._answer_running(job)
        if ending is None:
            # Not finished yet: the agent gets the experiment's number now and the report later (7.5, 14.2).
            if self._gone(client_gone):
                with self._store.tx() as db:
                    db.execute("UPDATE experiments SET delivered = 0 WHERE seq = ?", (seq,))
            return self._running_result(number, now)
        return self._deliver_now(job, ending, now, client_gone)

    def _running_result(self, number: int, now, **marks) -> ToolResult:
        """An experiment that has its number and no report yet: an ordinary success with `state: running`."""
        body = {"experiment": number, "state": "running"}
        body.update(marks)
        if marks.get("repeat_of") is not None:
            body["cost"] = 0
        body["message"] = words.running_message(number, waiting_for_same="repeat_of" in marks)
        return self._ok(body, now)

    def _deliver_now(self, job, ending, now, client_gone) -> ToolResult:
        """Step 13 for an experiment that ended while its call was still waiting (the first 30 seconds)."""
        if ending.kind == "charged":
            # A result whose client has already left is recorded as undelivered here, while this call still
            # holds the queue, so that a retry waiting behind it replays this result and is not charged again.
            if self._gone(client_gone):
                with self._store.tx() as db:
                    db.execute("UPDATE experiments SET delivered = 0 WHERE seq = ?", (job.seq,))
            body = {"experiment": ending.number, "cost": ending.cost}
            body.update(self._report_body(ending.number, json.loads(ending.report_text)))
            return self._ok(body, now)
        if ending.kind == "refused":
            return self._fail("invalid_request", refusal_message(len(ending.problems)), ending.problems, now=now)
        fault = ending.fault or make_fault("platform", f"row {job.seq} ended `{ending.kind}` before its reply")
        result = self._fail("server_fault", words.server_fault_message(fault.fault_id), [],
                            extra={"fault_id": fault.fault_id}, now=now)
        if ending.ended:
            self._end("sandbox_error")
        return result

    def _answer_running(self, job) -> int:
        """Give a still-measuring experiment its number and mark it as answered with `state: running`. Call
        under `job.lock`, inside the queue."""
        with self._store.tx() as db:
            r = db.execute("SELECT number FROM experiments WHERE seq = ?", (job.seq,)).fetchone()
            number = r["number"] if r is not None and r["number"] is not None else _next_number(db)
            db.execute("UPDATE experiments SET number = ?, slow = 1 WHERE seq = ?", (number, job.seq))
        job.answered, job.number = True, number
        if job.pending:
            self._watch_inbox()
        self.publish_state()
        return number

    def _file_bytes(self, number: int) -> list[tuple[str, bytes]]:
        return [(row["name"], report_files.read_kept(self.run_dir, row)) for row in self._file_rows(number)]

    def _give_back(self, seq: int) -> None:
        """Release the reservation of this call's own row after the box server failed between the two writes.
        The row is marked `abandoned`; nothing was charged and no result exists for it."""
        with self._store.tx() as db:
            r = db.execute("SELECT status, quote FROM experiments WHERE seq = ?", (seq,)).fetchone()
            if r is None or r["status"] != "running":
                return
            reserved = max(Decimal(0), dec(db.execute("SELECT reserved FROM run WHERE id = 1").fetchone()[0])
                           - dec(r["quote"] or "0"))
            db.execute("UPDATE experiments SET status = 'abandoned', finished_at = ?, reserved_after = ? "
                       "WHERE seq = ?", (stamp(self._now()), dtext(reserved), seq))
            db.execute("UPDATE calls SET ok = 0, code = 'abandoned' WHERE tool = 'run_experiment' AND ref = ?", (seq,))
            db.execute("UPDATE run SET reserved = ? WHERE id = 1", (dtext(reserved),))

    # --- the measurement (steps 10 to 12), in its own thread -------------------------------------------------------

    def _ordered(self) -> bool:
        """Whether experiments must be measured one at a time, in the order they were reserved. Their outcome
        then depends on the experiments before them: `repeats: fresh` counts noise draws across experiments
        (11.3), and in a world that changes each experiment sees the state the one before it left."""
        return self.variant.repeats == "fresh" or self._world_changes

    def _start_measurement(self, job) -> None:
        self._jobs[job.seq] = job
        self._line.join(job.seq)
        thread = threading.Thread(target=self._measure, args=(job,), name=f"broadbox-measure-{job.seq}",
                                  daemon=True)
        thread.start()

    def _measure(self, job) -> None:
        try:
            while True:
                ordered = self._ordered()
                if not ordered:
                    self._line.leave(job.seq)
                with self._line.turn(job.seq) if ordered else contextlib.nullcontext():
                    if self._closing:
                        return
                    status = self._store.value("SELECT status FROM experiments WHERE seq = ?", (job.seq,))
                    if status != "running":
                        # Ended (the lock or the end of the run) before its measurement began: never measured.
                        self._conclude(job, None, None)
                        return
                    if self._measure_gate is not None:
                        self._measure_gate.wait()
                    with self._books:
                        log, counts, state, version = (list(self._charged), dict(self._counts), self._hidden_state,
                                                       self._version)
                    with self._store.tx() as db:
                        db.execute("UPDATE experiments SET hidden_version = ? WHERE seq = ?", (version, job.seq))
                    out = self.rt.oracle(self.world, job.request, Call(mode="experiment", log=log, counts=counts),
                                         state=state)
                    if self._closing:
                        return
                    if not self._conclude(job, out, version):
                        # Another experiment changed the world while this one was measured on the old state
                        # (`_conclude` checks under the books lock): measure it again, in order, on the state it
                        # now finds.
                        continue
                    return
        except Exception:  # noqa: BLE001 - a failure of the box server itself: give back, end as a free fault
            if self._closing:
                return
            detail = traceback.format_exc()
            fault = make_fault("platform", detail)
            self._operator({"fault_id": fault.fault_id, "tool": "run_experiment", "function": "box server",
                            "reason": "platform", "detail": detail})
            with job.lock:
                self._give_back(job.seq)
                job.ending = _Ending("fault", number=job.number, fault=fault)
                answered = job.answered
                job.done.set()
            if answered:
                self._announce(1)
        except BaseException as stop:  # noqa: BLE001 - the process is stopping: nothing is cleaned up (7.5)
            with job.lock:
                job.error = stop
                job.done.set()
        finally:
            self._line.leave(job.seq)
            self._jobs.pop(job.seq, None)

    def _conclude(self, job, out, version) -> None:
        """Write 2 for one measured experiment, under the books lock (so charges, numbers, the log order and the
        caches agree) and the job's own lock (so the call waiting on it sees one outcome)."""
        ended_by_fault = False
        with self._books:
            if (version is not None and isinstance(out, Report) and self._world_changes
                    and version != self._version):
                # Another experiment changed the world while this one was measured on the old state. Checked
                # here, under the books lock, so no change can land between the check and the charge: the
                # caller measures it again, in order, on the state it now finds (code review, 2026-12-01).
                return False
            with job.lock:
                if isinstance(out, PendingReport):
                    problem = self._keep_pending(job, out)
                    if problem is None:
                        job.pending = True
                        if job.answered:
                            self._watch_inbox()
                        job.done.set()
                        return True
                    out = problem
                ending = self._write_two(job, out, version)
                job.ending = ending
                if ending.kind == "charged":
                    # Before the waiting call can answer: the report's files are in the lab folder when it does.
                    self._write_lab_experiment(ending)
                answered = job.answered
                job.done.set()
        if answered and ending.kind != "late":
            self._announce(1)
            ended_by_fault = ending.ended
        if ended_by_fault:
            # Enough sandbox faults in a row end the run (6.10); the end waits for the queue in its own thread.
            threading.Thread(target=self._end_outside, args=("sandbox_error",), daemon=True).start()
        return True

    def _keep_pending(self, job, out: PendingReport):
        """`oracle` returned `Pending` (14.2): the row stays `running` with its reference, written before anything
        is sent anywhere, and listed with it under `pending` in `host/state.json`. `Pending()` with no reference
        gets one issued here. A reference another experiment of the run already has, or one over 200 characters,
        could never be delivered to this experiment: the experiment ends instead as a free fault, which this
        returns (code review, 2026-12-01). None when the experiment is kept pending."""
        given = out.reference
        text = None
        if given is not None:
            text = given if isinstance(given, str) else dumps(plain(given))
        if text is not None and len(text) > 200:
            return Fault("bad_return", f"`oracle` returned Pending with a reference of {len(text)} characters; a "
                                       "reference is at most 200", "oracle")
        with self._store.tx() as db:
            if text is not None:
                other = db.execute("SELECT number, seq FROM experiments WHERE reference = ?", (text,)).fetchone()
                if other is not None:
                    holder = f"experiment {other['number']}" if other["number"] is not None else "another experiment"
                    return Fault("bad_return", f"`oracle` returned Pending({text!r}), a reference {holder} of this "
                                               "run already has; a report delivered under it could only reach one "
                                               "of them", "oracle")
            else:
                text = "p_" + secrets.token_hex(8)
            db.execute("UPDATE experiments SET reference = ? WHERE seq = ?", (text, job.seq))
        job.reference = text
        return None

    def _write_two(self, job, out, version):
        """Steps 11 and 12 for a measured (or delivered) experiment. Returns an `_Ending`. Call under the books
        lock and `job.lock`."""
        now = self._now()
        finished = stamp(now)
        mine = self._store.one("SELECT * FROM experiments WHERE seq = ?", (job.seq,))
        if not job.answered and (mine is None or mine["status"] != "running"):
            # The call is still waiting and nothing in this box server ends its row: the books were changed
            # underneath it. Nothing is charged (the last line of defence, as in write 2 below).
            fault = make_fault("charge_refused", f"write 2 refused: row {job.seq} is "
                                                 f"`{mine['status'] if mine else 'gone'}` before its report was "
                                                 "stored. Nothing was charged.")
            self._operator({"fault_id": fault.fault_id, "tool": "run_experiment", "function": "box server",
                            "reason": fault.reason, "detail": fault.detail})
            return _Ending("fault", fault=fault)
        if mine is None:
            return _Ending("late")
        late = mine["status"] != "running"
        if not late and job.answered and self._time_is_up(now):
            # The run's time ran out while this experiment was running: it ends with the run, uncharged (14.2).
            self._abandon_rows([job.seq])
            late = True
        if late:
            if isinstance(out, Report):
                try:
                    text = compact(plain(report_files.with_paths(out.report, labfiles.experiment_folder(0))))
                except (TypeError, ValueError):
                    text = None
                if text is not None and len(text.encode("utf-8")) <= (self._report_bytes or 5_000_000):
                    with self._store.tx() as db:
                        db.execute("UPDATE experiments SET late_report = ? WHERE seq = ?", (text, job.seq))
            return _Ending("late")
        if out is None:
            return _Ending("late")

        # Step 11: the report check.
        refusal_problems = fault = None
        if isinstance(out, Refusal):
            refusal_problems = self._validator_problems(out.problems, job.request)
        elif isinstance(out, Fault):
            fault = out
        elif isinstance(out, Report):
            detail, stored = self._report_defect(out, job.price)
            if detail:
                fault = make_fault("report_check", detail, "oracle")
        else:
            fault = make_fault("bad_return", f"the runtime returned {type(out).__name__}", "oracle")

        # Step 12, write 2: store and charge, or release the reservation. One transaction either way.
        price = job.price
        if refusal_problems is None and fault is None:
            files = report_files.files_in(stored)
            stashed = report_files.stash(self.run_dir, files) if files else []      # outside the transaction
            cost = price if out.cost is None else out.cost
            with self._store.tx() as db:
                run = db.execute("SELECT * FROM run WHERE id = 1").fetchone()
                row = db.execute("SELECT status, quote FROM experiments WHERE seq = ?", (job.seq,)).fetchone()
                spent = dec(run["spent"]) + cost
                reserved = dec(run["reserved"]) - price
                # The charge is committed only for a row that still holds its reservation, and only when it
                # keeps spent plus reserved within the budget. Write 1 and the run lock make both true; this
                # is the last line of defence if anything else ever released the reservation.
                if row is None or row["status"] != "running" or reserved < 0 or spent + reserved > self._budget:
                    fault = make_fault("charge_refused",
                                       f"write 2 refused: row {job.seq} is `{row['status'] if row else 'gone'}`, "
                                       f"spent {run['spent']} + cost {cost}, reserved {run['reserved']} - quote "
                                       f"{price}, budget {self._budget}. Nothing was charged.")
                else:
                    number = job.number if job.answered else _next_number(db)
                    folder = labfiles.experiment_folder(number)
                    report_text = compact(plain(report_files.with_paths(stored, folder)))
                    rows = report_files.rows(stashed, folder)
                    new_version = run["hidden_version"]
                    before = {k: self._counts.get(k, 0) for k in out.draws}
                    finish_ord = next_ord(db) if job.answered else None
                    db.execute("UPDATE experiments SET status = 'charged', number = ?, report = ?, report_digest = ?, "
                               "report_path = ?, files = ?, cost = ?, spent_after = ?, reserved_after = ?, noise = ?, "
                               "finished_at = ?, finish_ord = ? WHERE seq = ?",
                               (number, report_text, report_files.report_digest(report_text, rows),
                                labfiles.report_path(number), dumps(rows) if rows else None, dtext(cost),
                                dtext(spent), dtext(reserved),
                                dumps({"request_key": job.kid, "draws": out.draws, "counts_before": before}),
                                finished, finish_ord, job.seq))
                    for k, n in out.draws.items():
                        db.execute("INSERT INTO noise_counts (key_id, draws) VALUES (?, ?) ON CONFLICT(key_id) DO "
                                   "UPDATE SET draws = draws + excluded.draws", (k, int(n)))
                    if out.hidden is not None:
                        new_version += 1
                        state_text = dumps(wire.hidden_to_plain(out.hidden))
                        db.execute("INSERT INTO hidden_states (version, seq, state, digest) VALUES (?,?,?,?)",
                                   (new_version, job.seq, state_text,
                                    "sha256:" + hashlib.sha256(state_text.encode("utf-8")).hexdigest()))
                    db.execute("UPDATE run SET spent = ?, reserved = ?, experiments_run = ?, hidden_version = ?, "
                               "faults_in_a_row = 0 WHERE id = 1",
                               (dtext(spent), dtext(reserved), run["experiments_run"] + 1, new_version))
                    db.execute("UPDATE calls SET ok = 1, code = NULL WHERE tool = 'run_experiment' AND ref = ?",
                               (job.seq,))
            if fault is None:
                for k, n in out.draws.items():
                    self._counts[k] = self._counts.get(k, 0) + int(n)
                if out.hidden is not None:
                    self._hidden_state = out.hidden
                    self._version = new_version
                    self._world_changes = True
                self._charged.append({"experiment": number, "request": parse_json(job.canonical),
                                      "rationale": job.rationale, "notes": None,
                                      "report": json.loads(report_text), "cost": cost})
                return _Ending("charged", number=number, cost=cost, report_text=report_text, at=job.at,
                               canonical=job.canonical, rationale=job.rationale)
            # The charge was refused: the box server's own books are off, which is no fault of the sandbox.
            self._operator({"fault_id": fault.fault_id, "tool": "run_experiment", "function": "box server",
                            "reason": fault.reason, "detail": fault.detail})
            self._give_back(job.seq)
            return _Ending("fault", number=job.number, fault=fault)

        code = "server_fault" if fault else "invalid_request"
        ended = False
        with self._store.tx() as db:
            run = db.execute("SELECT * FROM run WHERE id = 1").fetchone()
            row = db.execute("SELECT status FROM experiments WHERE seq = ?", (job.seq,)).fetchone()
            if row is not None and row["status"] == "running":   # give back this row's reservation, once
                reserved = max(Decimal(0), dec(run["reserved"]) - price)
                finish_ord = next_ord(db) if job.answered else None
                db.execute("UPDATE experiments SET status = ?, code = ?, problems = ?, fault_id = ?, "
                           "fault_detail = ?, spent_after = ?, reserved_after = ?, finished_at = ?, finish_ord = ? "
                           "WHERE seq = ?",
                           ("faulted" if fault else "refused", code, dumps(stored_problems(refusal_problems or [])),
                            fault.fault_id if fault else None, fault.detail if fault else None, run["spent"],
                            dtext(reserved), finished, finish_ord, job.seq))
                db.execute("UPDATE run SET reserved = ? WHERE id = 1", (dtext(reserved),))
            db.execute("UPDATE calls SET ok = 0, code = ? WHERE tool = 'run_experiment' AND ref = ?", (code, job.seq))
            if fault:
                ended = self._count_fault(db, run)
        if fault:
            self._operator({"fault_id": fault.fault_id, "tool": "run_experiment", "function": fault.function,
                            "reason": fault.reason, "detail": fault.detail})
            return _Ending("fault", number=job.number, fault=fault, ended=ended)
        return _Ending("refused", number=job.number, problems=refusal_problems)

    def _write_lab_experiment(self, ending) -> None:
        """The report into the lab folder, and its line into `lab/experiments.jsonl`, in the order of charging."""
        try:
            shown = parse_json(ending.canonical)
            self._lab.write_experiment(ending.number, shown, json.loads(ending.report_text),
                                       self._file_bytes(ending.number))
            self._lab.append_log(self._jsonl_line(ending.number, ending.at, shown, ending.rationale, ending.cost,
                                                  ending.report_text))
        except OSError:
            self._operator({"tool": "run_experiment", "reason": "lab_write", "detail": traceback.format_exc()})

    def _abandon_rows(self, seqs=None) -> int:
        """Mark running rows `abandoned` and release their reservations: every running row (the lock or the end
        of the run, 14.2), or the rows `seqs`. Nothing is charged; a report that arrives later is kept for the
        record only. Returns how many rows were abandoned."""
        with self._store.tx() as db:
            if seqs is None:
                rows = db.execute("SELECT seq, quote FROM experiments WHERE status = 'running'").fetchall()
            else:
                marks = ",".join("?" * len(seqs))
                rows = db.execute(f"SELECT seq, quote FROM experiments WHERE status = 'running' AND seq IN ({marks})",
                                  tuple(seqs)).fetchall()
            if not rows:
                return 0
            reserved = dec(db.execute("SELECT reserved FROM run WHERE id = 1").fetchone()[0])
            now = stamp(self._now())
            for r in rows:
                reserved = max(Decimal(0), reserved - dec(r["quote"] or "0"))
                db.execute("UPDATE experiments SET status = 'abandoned', finished_at = ?, reserved_after = ? "
                           "WHERE seq = ?", (now, dtext(reserved), r["seq"]))
                db.execute("UPDATE calls SET ok = 0, code = 'abandoned' WHERE tool = 'run_experiment' AND ref = ?",
                           (r["seq"],))
            db.execute("UPDATE run SET reserved = ? WHERE id = 1", (dtext(reserved),))
        self._announce(0)
        return len(rows)

    def _report_defect(self, out: Report, quote: Decimal):
        """(why the report fails its check (7.5 step 11), for the operator, or None; the report as it will be
        stored). The runtime has already checked that it is a JSON object of finite numbers with a cost of 0 or
        more. The report format describes what `oracle` returned, with each `File` read as its path. What is
        stored then has each declared bulk field turned into a file (7.15), and the size cap applies to it."""
        folder = labfiles.experiment_folder(999999)   # the number is not known yet: measured at its widest
        if self._report_schema:
            problems = schema_problems(report_files.with_paths(out.report, folder), self._report_schema,
                                       root="report")
            if problems:
                return "the report does not match `experiment.report_schema`: " + dumps(problems)[:2000], None
        try:
            stored = report_files.bulk(out.report, self._bulk_fields)
        except report_files.BulkError as e:
            return f"a bulk field cannot be written as its format says: {e}", None
        file_problems = report_files.problems(report_files.files_in(stored))
        if file_problems:
            return "; ".join(file_problems), None
        try:
            text = compact(plain(report_files.with_paths(stored, folder)))
        except (TypeError, ValueError) as e:
            return f"the report is not JSON: {e}", None
        cap = self._report_bytes
        size = len(text.encode("utf-8"))
        if cap is not None and size > cap:
            return f"the report holds {size} bytes; `limits.report_bytes` is {cap}", None
        if out.cost is not None and not (Decimal(0) <= out.cost <= quote):
            return f"the actual cost {out.cost} is not from 0 up to the quote {quote}", None
        return None, stored

    def _jsonl_line(self, number, at, request, rationale, cost, report_text) -> dict:
        line = {"experiment": number, "at": at, "request": request, "rationale": rationale, "cost": cost}
        paths = self._file_paths(number)
        if paths:
            line["files"] = paths
        if len(report_text) <= INLINE_LIMIT:
            line["report"] = json.loads(report_text)
        else:
            line["report_file"] = labfiles.report_path(number)
        return line
