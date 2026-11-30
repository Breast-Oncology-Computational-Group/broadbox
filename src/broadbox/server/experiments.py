"""The path of one `run_experiment` request (contract 7.5), with every ending of 7.3.

Steps 3 to 8 can only refuse. Creator code runs at step 6 (`validate_request`), step 8 (`cost`) and step 10
(`oracle`) and nowhere else. An experiment is charged at exactly one moment: when write 2 has stored a valid
report for it. Every other ending is free.
"""

from __future__ import annotations

import hashlib
import json
import traceback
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
from .store import dec, dtext, dumps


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
        limit = self.variant.experiment.limit
        if limit is not None and row["experiments_run"] >= limit:
            gates.append(("limit_reached", words.limit_reached_message(limit),
                          words.limit_reached_problem(limit, row["experiments_run"])))
        if self._has_experiments and self._store.value("SELECT COUNT(*) FROM notebook") == 0:
            gates.append(("notebook_required", words.notebook_first_message(), words.notebook_first_problem()))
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

        # Step 7: repeats and retries answer from the log, before any creator code that could charge.
        canonical = self.rt.canonical_request(request)
        digest = "sha256:" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        replay = {"arguments": args, "tolerated": tolerated, "client": client, "now": now}
        if request_id is not None:
            r = self._store.one("SELECT * FROM experiments WHERE status = 'charged' AND request_id = ?",
                                (request_id,))
            if r is not None and r["request"] != canonical:
                problems = [words.request_id_reused_problem(request_id)]
                return self._refused("invalid_request", refusal_message(1), problems, **common)
            if r is not None:
                self._repeat_row(r, replayed=True, gone=self._gone(client_gone), **replay)
                return self._stored(r, now, replayed=True)
        r = self._store.one("SELECT * FROM experiments WHERE status = 'charged' AND delivered = 0 AND "
                            "request_digest = ? ORDER BY number DESC LIMIT 1", (digest,))
        if r is not None and r["request"] == canonical:
            self._repeat_row(r, replayed=True, gone=self._gone(client_gone), **replay)
            return self._stored(r, now, replayed=True)
        if self.variant.repeats == "same":
            r = self._store.one("SELECT * FROM experiments WHERE status = 'charged' AND request_digest = ? AND "
                                "hidden_version = ? ORDER BY number LIMIT 1", (digest, row["hidden_version"]))
            if r is not None and r["request"] == canonical:
                self._repeat_row(r, replayed=False, **replay)
                return self._stored(r, now, repeat_of=r["number"], cost=0)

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
                     dumps({"request_key": kid, "count": self._counts.get(kid, 0)}), run["hidden_version"],
                     dumps(mark), stamp(now), dumps(client) if client else None))
                seq = cur.lastrowid
                n = self._note_call("run_experiment", False, "running", client=client, ref=seq, db=db, at=stamp(now))
                db.execute("UPDATE experiments SET ord = ? WHERE seq = ?", (n, seq))
                db.execute("UPDATE run SET reserved = ? WHERE id = 1", (dtext(reserved + price),))
        if not fits:
            left = self._budget - spent - reserved
            return self._refused("over_budget", words.over_budget_message(price, left),
                                 [words.over_budget_problem(price, left)], **common)

        # Steps 10 to 12. If the box server itself fails in here, this call gives back its own reservation and
        # nobody else's; the failure then ends as a free `server_fault` (7.3).
        try:
            charged = self._measure_and_charge(seq, request, price, kid, now)
        except Exception:
            self._give_back(seq)
            raise
        if isinstance(charged, ToolResult):
            return charged
        number, cost, report_text = charged
        shown = parse_json(canonical)
        self._charged.append({"experiment": number, "request": shown, "rationale": rationale, "notes": None,
                              "report": json.loads(report_text), "cost": cost})

        # Step 13: deliver. The reply is built only after write 2 has committed. A result whose client has
        # already left is recorded as undelivered here, while this call still holds the queue, so that a retry
        # waiting behind it replays this result and is not charged again (7.8).
        try:
            self._lab.write_experiment(number, shown, json.loads(report_text), self._file_bytes(number))
            self._lab.append_log(self._jsonl_line(number, mark["at"], shown, rationale, cost, report_text))
        except OSError:
            self._operator({"tool": "run_experiment", "reason": "lab_write", "detail": traceback.format_exc()})
        if self._gone(client_gone):
            with self._store.tx() as db:
                db.execute("UPDATE experiments SET delivered = 0 WHERE seq = ?", (seq,))
        body = {"experiment": number, "cost": cost}
        body.update(self._report_body(number, json.loads(report_text)))
        return self._ok(body, now)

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

    def _measure_and_charge(self, seq: int, request, price: Decimal, kid: str, now):
        """Steps 10 to 12 for a reserved row: measure, check the report, then write 2. Returns the refusal or
        fault as a `ToolResult`, or (number, cost, report text) once the charge has committed."""
        # Step 10: measure, outside any transaction, within the oracle's time limit.
        out = self.rt.oracle(self.world, request, Call(mode="experiment", log=list(self._charged),
                                                       counts=dict(self._counts)), state=self._hidden_state)

        # Step 11: the report check.
        refusal_problems = fault = None
        if isinstance(out, Refusal):
            refusal_problems = self._validator_problems(out.problems, request)
        elif isinstance(out, Fault):
            fault = out
        elif isinstance(out, PendingReport):
            fault = make_fault("not_available", "`oracle` returned `Pending`; the pending path is not available in "
                                                "this version", "oracle")
        elif isinstance(out, Report):
            detail, stored = self._report_defect(out, price)
            if detail:
                fault = make_fault("report_check", detail, "oracle")
        else:
            fault = make_fault("bad_return", f"the runtime returned {type(out).__name__}", "oracle")

        # Step 12, write 2: store and charge, or release the reservation. One transaction either way.
        finished = stamp(self._now())
        if refusal_problems is None and fault is None:
            files = report_files.files_in(stored)
            stashed = report_files.stash(self.run_dir, files) if files else []      # outside the transaction
            cost = price if out.cost is None else out.cost
            with self._store.tx() as db:
                run = db.execute("SELECT * FROM run WHERE id = 1").fetchone()
                mine = db.execute("SELECT status, quote FROM experiments WHERE seq = ?", (seq,)).fetchone()
                spent = dec(run["spent"]) + cost
                reserved = dec(run["reserved"]) - price
                # The charge is committed only for a row that still holds its reservation, and only when it
                # keeps spent plus reserved within the budget. Write 1 and the run lock make both true; this
                # is the last line of defence if anything else ever released the reservation.
                if mine is None or mine["status"] != "running" or reserved < 0 or spent + reserved > self._budget:
                    fault = make_fault("charge_refused",
                                       f"write 2 refused: row {seq} is `{mine['status'] if mine else 'gone'}`, "
                                       f"spent {run['spent']} + cost {cost}, reserved {run['reserved']} - quote "
                                       f"{price}, budget {self._budget}. Nothing was charged.")
                else:
                    number = run["experiments_run"] + 1
                    folder = labfiles.experiment_folder(number)
                    report_text = compact(plain(report_files.with_paths(stored, folder)))
                    rows = report_files.rows(stashed, folder)
                    version = run["hidden_version"]
                    before = {k: self._counts.get(k, 0) for k in out.draws}
                    db.execute("UPDATE experiments SET status = 'charged', number = ?, report = ?, report_digest = ?, "
                               "report_path = ?, files = ?, cost = ?, spent_after = ?, reserved_after = ?, noise = ?, "
                               "finished_at = ? WHERE seq = ?",
                               (number, report_text, report_files.report_digest(report_text, rows),
                                labfiles.report_path(number), dumps(rows) if rows else None, dtext(cost),
                                dtext(spent), dtext(reserved),
                                dumps({"request_key": kid, "draws": out.draws, "counts_before": before}), finished,
                                seq))
                    for k, n in out.draws.items():
                        db.execute("INSERT INTO noise_counts (key_id, draws) VALUES (?, ?) ON CONFLICT(key_id) DO "
                                   "UPDATE SET draws = draws + excluded.draws", (k, int(n)))
                    if out.hidden is not None:
                        version += 1
                        state_text = dumps(wire.hidden_to_plain(out.hidden))
                        db.execute("INSERT INTO hidden_states (version, seq, state, digest) VALUES (?,?,?,?)",
                                   (version, seq, state_text,
                                    "sha256:" + hashlib.sha256(state_text.encode("utf-8")).hexdigest()))
                    db.execute("UPDATE run SET spent = ?, reserved = ?, experiments_run = ?, hidden_version = ?, "
                               "faults_in_a_row = 0 WHERE id = 1", (dtext(spent), dtext(reserved), number, version))
                    db.execute("UPDATE calls SET ok = 1, code = NULL WHERE tool = 'run_experiment' AND ref = ?",
                               (seq,))
            if fault is None:
                for k, n in out.draws.items():
                    self._counts[k] = self._counts.get(k, 0) + int(n)
                if out.hidden is not None:
                    self._hidden_state = out.hidden
                return number, cost, report_text
            # The charge was refused: the box server's own books are off, which is no fault of the sandbox.
            self._operator({"fault_id": fault.fault_id, "tool": "run_experiment", "function": "box server",
                            "reason": fault.reason, "detail": fault.detail})
            self._give_back(seq)
            return self._fail("server_fault", words.server_fault_message(fault.fault_id), [],
                              extra={"fault_id": fault.fault_id}, now=now)

        code = "server_fault" if fault else "invalid_request"
        ended = False
        with self._store.tx() as db:
            run = db.execute("SELECT * FROM run WHERE id = 1").fetchone()
            mine = db.execute("SELECT status FROM experiments WHERE seq = ?", (seq,)).fetchone()
            if mine is not None and mine["status"] == "running":   # give back this row's reservation, once
                reserved = max(Decimal(0), dec(run["reserved"]) - price)
                db.execute("UPDATE experiments SET status = ?, code = ?, problems = ?, fault_id = ?, "
                           "fault_detail = ?, spent_after = ?, reserved_after = ?, finished_at = ? WHERE seq = ?",
                           ("faulted" if fault else "refused", code, dumps(stored_problems(refusal_problems or [])),
                            fault.fault_id if fault else None, fault.detail if fault else None, run["spent"],
                            dtext(reserved), finished, seq))
                db.execute("UPDATE run SET reserved = ? WHERE id = 1", (dtext(reserved),))
            db.execute("UPDATE calls SET ok = 0, code = ? WHERE tool = 'run_experiment' AND ref = ?", (code, seq))
            if fault:
                ended = self._count_fault(db, run)
        if fault:
            self._operator({"fault_id": fault.fault_id, "tool": "run_experiment", "function": fault.function,
                            "reason": fault.reason, "detail": fault.detail})
            result = self._fail("server_fault", words.server_fault_message(fault.fault_id), [],
                                extra={"fault_id": fault.fault_id}, now=now)
            if ended:
                self._end("sandbox_error")
            return result
        return self._fail("invalid_request", refusal_message(len(refusal_problems)), refusal_problems, now=now)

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
