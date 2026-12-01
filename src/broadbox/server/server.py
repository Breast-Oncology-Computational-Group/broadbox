"""The box server for one run (contract 7 and 8): the six tools, the request path, charging, the experiment
log, the notebook, the submission pipeline and the lock. See `AGENTS.md` in this folder.

One `BoxServer` serves one run. Each tool method takes the raw arguments as an MCP call would deliver them and
returns a `ToolResult`; no exception escapes one. Transport, credentials and the agent's container are someone
else's: this object is plain Python and safe to call from several threads.
"""

from __future__ import annotations

import bisect
import json
import math
import os
import secrets
import threading
import time as clock_time
import traceback
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path

from broadbox.config import parse_json, read_rubric, stage_view
from broadbox.runtime import wire
from broadbox.runtime.examples import example_path
from broadbox.spec import read_specification
from broadbox.text import RunLimits, describe_sections, read_instructions_file, refusal_message
from broadbox.text import results as words
from broadbox.text.platform import SUBMISSION_FOLDER
from broadbox.text.tools import argument_problems, tool_definitions

from . import lab as labfiles
from .clock import parse_stamp, stamp
from .collect import FileStore, FolderCollector
from .envelope import ToolResult, compact, failure, plain, success
from .experiments import ExperimentPath
from .handin import HandIn
from .platform import (
    INBOX_POLL_SECONDS,
    INLINE_LIMIT,
    QUEUE_LIMIT,
    RECENT_EXPERIMENTS,
    REFUSED_REQUEST_BYTES,
    SLOW_REPLY_SECONDS,
)
from .queue import RunQueue
from .reading import RunStateError, Unreadable, check_bounds, exact, load, make_fault, preview, without_nulls
from .store import dec, dtext, dumps, next_ord

__all__ = ["BoxServer", "RunStateError", "new_run_id"]

INBOX = "inbox"     # under `host/`: deliveries of pending experiments (14.2), one JSON file each
STATE_FILE = "state.json"   # under `host/`: what a runner polls (12.4 waking, 12.1); never in the lab folder
STATE_VERSION = 2


class MeasureLine:
    """Measurements one at a time, in the order their experiments were reserved (the log's `seq`). Every
    experiment joins the line when it is reserved, in the call's own thread, so the order cannot depend on which
    measuring thread starts first; one measured out of order (a world that does not depend on order) leaves it."""

    def __init__(self):
        self._cond = threading.Condition()
        self._waiting: list = []
        self._busy = False

    def join(self, seq: int) -> None:
        with self._cond:
            if seq not in self._waiting:
                bisect.insort(self._waiting, seq)

    def leave(self, seq: int) -> None:
        with self._cond:
            if seq in self._waiting:
                self._waiting.remove(seq)
                self._cond.notify_all()

    @contextmanager
    def turn(self, seq: int):
        with self._cond:
            if seq not in self._waiting:
                bisect.insort(self._waiting, seq)
            while self._busy or self._waiting[0] != seq:
                self._cond.wait()
            self._waiting.pop(0)
            self._busy = True
        try:
            yield
        finally:
            with self._cond:
                self._busy = False
                self._cond.notify_all()


class BoxServer(ExperimentPath, HandIn):
    def __init__(self, *, runtime, world, store, lab_dir, run_dir, clock, owns_runtime: bool, host_secret=None,
                 lock=None):
        self.rt = runtime
        self.world = world
        self.variant = runtime.variant
        self.run_dir = Path(run_dir)
        self._store = store
        self._clock = clock
        self._owns_runtime = owns_runtime
        self._host_secret = host_secret
        self._lock = lock          # the run lock: held from `open_run` or `reopen_run` until `shutdown`
        self._queue = RunQueue(QUEUE_LIMIT)
        self._eval_lock = threading.Lock()
        self._operator_lock = threading.Lock()
        row = store.run()
        self.run_id = row["run_id"]
        self._settings = json.loads(row["settings"])
        self._budget = dec(row["budget"])
        self._started = parse_stamp(row["started_at"])
        self._run_minutes = self._settings["limits"].get("run_minutes")
        self._fault_limit = self._settings.get("fault_limit")
        self.purpose = self._settings.get("purpose", "creator_local")
        self._has_experiments = self._budget > 0
        self._public = runtime.public(world)                       # what public-only functions receive
        self._agent_public = {**world.public, **self.variant.settings}  # what `describe` shows: no task name
        self._request_schema = runtime.request_schema()
        self._report_schema = self.variant.experiment.report_schema
        self._report_bytes = self.variant.effective.get("limits", {}).get("report_bytes")
        self._bulk_fields = self.variant.effective.get("experiment", {}).get("bulk_fields") or ()
        self._matcher = runtime.matcher(world)
        examples = runtime.example_requests()
        self._example_request = examples[0] if examples else None
        self._lab = labfiles.LabFolder(lab_dir)
        # File answers (8.5): the agent's `submission/` sits beside `lab/` in its working folder, and frozen copies
        # of what was collected sit in the run folder's `files/`.
        self.submission_dir = Path(lab_dir).parent / SUBMISSION_FOLDER
        self._files = FileStore(self.run_dir / "files")
        self._collector = FolderCollector(self.submission_dir)
        self._executor_obj = None
        self._example_program_digests = None
        # Stages (5.10, 8.6): the answer fields, the answer format and the evaluation text are the current stage's.
        self._stages = tuple(self.variant.stages)
        self._stage_cache: tuple | None = None
        if self.variant.final_submission.file_fields or self.variant.final_submission.program_fields:
            self.submission_dir.mkdir(parents=True, exist_ok=True)
        self._description = self._describe_sections()
        self._charged: list = []
        self._counts: dict = {}
        self._hidden_state = None
        # Slow and pending experiments (7.5, 14.2): each measurement runs in its own thread. `_books` keeps the
        # charges, the numbers, the caches and the lab log in one order; `_line` measures experiments one at a
        # time where their order matters; `_finished` wakes a `status` that waits.
        reply = self._settings.get("reply_seconds", SLOW_REPLY_SECONDS)
        self._reply_seconds = None if reply is None else float(reply)
        self._books = threading.RLock()
        self._line = MeasureLine()
        self._jobs: dict = {}
        self._closing = False
        self._measure_gate: threading.Event | None = None   # a test hook: a measurement waits on it when set
        self._finished = threading.Condition()
        self._unannounced = 0
        self._version = 0
        self._world_changes = False
        self._inbox_thread: threading.Thread | None = None
        self._inbox_stop = threading.Event()
        self._state_lock = threading.Lock()
        self._state_serial = 0
        self._load_caches()

    # --- what the transport needs -----------------------------------------------------------------------------

    @property
    def tools(self) -> tuple:
        """The names of the tools this run offers: a variant with a budget of 0 has no `run_experiment` (7.1)."""
        return tuple(t["name"] for t in self.tool_definitions())

    def tool_definitions(self) -> list:
        return tool_definitions(self.variant, self._request_schema)

    def mark_undelivered(self, experiment: int) -> None:
        """Record that the reply of a charged experiment, or the `running` reply of a slow one, could not be sent
        (7.5 step 13). The next call with the identical request then gets the stored result, or the running
        experiment's number, marked `replayed`, at no new charge (7.8)."""
        with self._store.tx() as db:
            db.execute("UPDATE experiments SET delivered = 0 WHERE number = ? AND status IN ('charged', 'running')",
                       (int(experiment),))

    @property
    def state(self) -> str:
        """`open`, `locked` (the agent locked its final submission) or `ended`."""
        return self._store.run()["state"]

    def time_is_up(self) -> bool:
        """Whether the run's wall-clock limit has passed. Always False for a run with no limit."""
        return self._time_is_up()

    def refused_calls(self) -> list:
        """Every tool call that was refused or faulted, counted by tool and code, in order of first arrival:
        `[{"tool", "code", "count"}]`. An experiment still running is not a refusal."""
        rows = self._store.all("SELECT tool, code, COUNT(*) AS n, MIN(ord) AS first FROM calls "
                               "WHERE ok = 0 AND code IS NOT NULL AND code != 'running' GROUP BY tool, code "
                               "ORDER BY first")
        return [{"tool": r["tool"], "code": r["code"], "count": r["n"]} for r in rows]

    # --- the six tools ----------------------------------------------------------------------------------------

    def describe(self, arguments=None, *, client=None) -> ToolResult:
        return self._call("describe", arguments, client, self._describe, queued=False)

    def status(self, arguments=None, *, client=None) -> ToolResult:
        return self._call("status", arguments, client, self._status, queued=False)

    def run_experiment(self, arguments=None, *, client=None, client_gone=None) -> ToolResult:
        """`client_gone`: a function the transport supplies, true once it knows the client has left. It is asked
        once, at step 13 and still inside the queue: a result that cannot reach its client is recorded as
        undelivered there, so the retry already waiting behind it replays it and is not charged (7.8)."""
        return self._call("run_experiment", arguments, client,
                          lambda a, c: self._run_experiment(a, c, client_gone), queued=True)

    def write_notebook(self, arguments=None, *, client=None) -> ToolResult:
        return self._call("write_notebook", arguments, client, self._write_notebook, queued=True)

    def check_submission(self, arguments=None, *, client=None) -> ToolResult:
        return self._call("check_submission", arguments, client,
                          lambda a, c: self._submission("check_submission", a, c), queued=True)

    def submit(self, arguments=None, *, client=None) -> ToolResult:
        return self._call("submit", arguments, client, lambda a, c: self._submission("submit", a, c), queued=True)

    # --- shared machinery -------------------------------------------------------------------------------------

    def _call(self, tool, arguments, client, handler, *, queued) -> ToolResult:
        return self._with_finished(self._handle(tool, arguments, client, handler, queued=queued))

    def _handle(self, tool, arguments, client, handler, *, queued) -> ToolResult:
        entered = False
        try:
            # Before anything reads them: arguments of any size or shape are answered in bounded time (7.2).
            unreadable = check_bounds(arguments)
            if unreadable:
                arguments = Unreadable(unreadable, preview(arguments, REFUSED_REQUEST_BYTES))
            if queued:
                entered = self._queue.enter()
                if not entered:
                    self._note_call(tool, False, "busy", client=client)
                    return self._fail("busy", words.busy_message(QUEUE_LIMIT), [words.busy_problem(QUEUE_LIMIT)],
                                      locked=False if tool in ("submit", "check_submission") else None)
                self._expire_in_queue()
            elif self._time_is_up():
                self._expire()
            return handler(arguments, client)
        except Exception:  # noqa: BLE001 - a platform failure is a `server_fault`, never an exception (7.2)
            return self._platform_fault(tool, traceback.format_exc(), client)
        finally:
            if entered:
                self._queue.leave()

    # --- finished experiments (7.1) -------------------------------------------------------------------------------

    def _announce(self, count: int) -> None:
        """`count` slow experiments have finished (stored or faulted): wake every `status` that waits. With 0,
        something else changed what is running (the lock, the end of the run)."""
        with self._finished:
            self._unannounced += count
            self._finished.notify_all()
        self.publish_state()

    # --- the host's state file (12.1, 12.4) -------------------------------------------------------------------

    @property
    def state_path(self) -> Path:
        return self.run_dir / "host" / STATE_FILE

    def state_snapshot(self) -> dict:
        """What a runner needs to decide whether to wake a sleeping agent or end the run (12.4, decision D24),
        read from the database. Host only: it names no hidden value, and it is never in the lab folder."""
        run = self._store.run()
        running = self._store.all("SELECT number, reference FROM experiments WHERE status = 'running' AND "
                                  "number IS NOT NULL ORDER BY number")
        finished = self._store.all("SELECT number, status, finished_at FROM experiments WHERE slow = 1 AND "
                                   "finish_ord IS NOT NULL ORDER BY finish_ord")
        ends_at = None
        if self._run_minutes is not None:
            from datetime import timedelta

            ends_at = stamp(self._started + timedelta(minutes=float(self._run_minutes)))
        sub = self._store.one("SELECT entry FROM submission WHERE stage = 'final'")
        handed_in = run["state"] == "locked"
        last = finished[-1] if finished else None
        return {
            "state_version": STATE_VERSION, "run_id": self.run_id, "state": run["state"],
            "closed": run["state"] != "open", "handed_in": handed_in,
            "submission_source": json.loads(sub["entry"]).get("source") if sub is not None else None,
            "end_reason": run["end_reason"], "started_at": run["started_at"], "ends_at": ends_at,
            "ended_at": run["ended_at"], "time_is_up": self._time_is_up(),
            "experiments_run": run["experiments_run"],
            "running": [r["number"] for r in running],
            # Each pending experiment with the reference its report is delivered under (`broadbox deliver`):
            # the issued `p_...` one too, which nothing else shows (state version 2, code review 2026-12-01).
            "pending": [{"experiment": r["number"], "reference": r["reference"]}
                        for r in running if r["reference"] is not None],
            "finished": [{"experiment": r["number"], "outcome": r["status"], "at": r["finished_at"]}
                         for r in finished],
            "wake_message": words.wake_message(last["number"], len(running)) if last is not None else None,
            # Stages (8.6, 12.1 step 7): the stage the agent's next answer is for, of how many, and, from stage 2
            # on, the one message a runner delivers when the agent program stops while that stage is open.
            "stage": self._stage_number(run), "stages": self._stage_count,
            "stage_message": (self.stage_message(self._stage_number(run))
                              if self._stages and self._stage_number(run) > 1 and run["state"] == "open" else None),
        }

    def publish_state(self) -> None:
        """Write `host/state.json` again, atomically (a reader never sees half a file), readable by the host user
        only. Called on every change a runner acts on: an experiment answered `running`, finished, stopped; the
        lock; the end of the run. Best effort: a failure is logged for the operator and changes nothing else."""
        if self._closing:
            return
        try:
            with self._state_lock:
                self._state_serial += 1
                data = {**self.state_snapshot(), "serial": self._state_serial, "written_at": stamp(self._now())}
                path = self.state_path
                tmp = path.with_name(f".{STATE_FILE}.{os.getpid()}.{threading.get_ident()}.tmp")
                fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    f.write(dumps(plain(data)) + "\n")
                os.replace(tmp, path)
        except Exception:  # noqa: BLE001
            if not self._closing:
                self._operator({"tool": "state_file", "reason": "platform", "detail": traceback.format_exc()})

    def _claim_finished(self) -> list:
        """The slow experiments that finished since the run's previous tool result, each listed once (7.1)."""
        with self._finished:
            if self._unannounced <= 0:
                return []
            with self._store.tx() as db:
                rows = db.execute("SELECT seq, number, status, code, fault_id FROM experiments WHERE slow = 1 AND "
                                  "announced = 0 AND status IN ('charged', 'faulted', 'refused') "
                                  "ORDER BY finish_ord, seq").fetchall()
                for r in rows:
                    db.execute("UPDATE experiments SET announced = 1 WHERE seq = ?", (r["seq"],))
            self._unannounced = 0
        return rows

    def _with_finished(self, result: ToolResult) -> ToolResult:
        """Every tool result carries `finished`: the experiments that finished since the previous one, with one
        line each in `message`. An empty list is left out (7.1)."""
        try:
            rows = self._claim_finished()
        except Exception:  # noqa: BLE001 - announcing is best effort; `status` still lists every experiment
            self._operator({"tool": "finished", "reason": "platform", "detail": traceback.format_exc()})
            return result
        if not rows:
            return result
        content = {}
        for key, value in result.content.items():
            if key == "budget":
                content["finished"] = [r["number"] for r in rows]
            content[key] = value
        content.setdefault("finished", [r["number"] for r in rows])
        lines = " ".join(words.finished_line(r["number"], r["status"], labfiles.experiment_folder(r["number"]))
                         for r in rows)
        content["message"] = (content["message"] + " " + lines) if content.get("message") else lines
        return ToolResult(content, result.is_error)

    def _wait_for_finish(self, seconds: float) -> None:
        """`status` with `wait_seconds`: return as soon as a running experiment of this run is stored or
        faulted, or when the time is up; at once when nothing is running or an experiment already finished
        since the previous result (7.11). Holds no queue: the run's other calls go on."""
        deadline = clock_time.monotonic() + seconds
        with self._finished:
            while True:
                if self._unannounced > 0:
                    return
                running = self._store.value("SELECT COUNT(*) FROM experiments WHERE status = 'running'")
                if not running or self._closing:
                    return
                left = deadline - clock_time.monotonic()
                if left <= 0:
                    return
                self._finished.wait(left)

    def _end_outside(self, reason: str) -> None:
        """End the run from a measuring thread: wait for the queue like any host call, then end it."""
        try:
            self._queue.enter(wait=True)
            try:
                self._end(reason)
            finally:
                self._queue.leave()
        except Exception:  # noqa: BLE001
            if not self._closing:
                self._operator({"tool": "end", "reason": "platform", "detail": traceback.format_exc()})

    # --- pending experiments delivered from outside (14.2) -----------------------------------------------------

    def deliver(self, reference: str, report=None, *, cost=None, fault: str | None = None) -> dict:
        """Hand the report of a pending experiment to the box server (14.2, step 5). Host only: no agent tool
        reaches it. `report` is a JSON object; `cost`, the actual cost (at most the quote); `fault`, why the job
        failed instead (then nothing is charged). Returns `{"ok", "experiment", "status", "detail"}`."""
        from broadbox.runtime import Fault as RuntimeFault
        from broadbox.runtime import Report as RuntimeReport

        from .experiments import _Job

        with self._books:
            r = self._store.one("SELECT * FROM experiments WHERE reference = ?", (str(reference),))
            if r is None:
                # Possibly not yet: an outside job may finish before `oracle` has returned its Pending. `retry`
                # keeps the delivery in the inbox while the run is open.
                return {"ok": False, "experiment": None, "status": None, "retry": True,
                        "detail": f"no experiment of this run has the reference `{reference}` (yet)"}
            job = self._jobs.get(r["seq"])
            if job is None:
                noise = json.loads(r["noise"]) if r["noise"] else {}
                job = _Job(r["seq"], parse_json(r["request"]) if r["request"] else None, dec(r["quote"] or "0"),
                           noise.get("request_key"), json.loads(r["stamp"])["at"] if r["stamp"] else None,
                           r["rationale"], r["request"])
                job.answered, job.number = True, r["number"]
            if fault is not None:
                out = RuntimeFault("delivered_fault", str(fault), "delivery")
            elif not isinstance(report, dict):
                out = RuntimeFault("bad_return", "a delivered report is one JSON object, got "
                                                 f"{type(report).__name__}", "delivery")
            else:
                try:
                    actual = None if cost is None else Decimal(str(cost))
                    if actual is not None and not actual.is_finite():
                        raise ValueError(f"the cost {cost} is not a finite number")
                    out = RuntimeReport(report=exact(report), cost=actual)
                except (TypeError, ValueError, ArithmeticError) as e:
                    out = RuntimeFault("bad_return", f"the delivered report is not usable: {e}", "delivery")
            with job.lock:
                if not job.answered:
                    return {"ok": False, "experiment": None, "status": "running", "retry": True,
                            "detail": "the experiment's call has not answered yet; deliver again in a moment"}
                ending = self._write_two(job, out, None)
                job.ending = ending
                if ending.kind == "charged":
                    self._write_lab_experiment(ending)
        if ending.kind != "late":
            self._announce(1)
        if ending.ended:
            threading.Thread(target=self._end_outside, args=("sandbox_error",), daemon=True).start()
        status = self._store.value("SELECT status FROM experiments WHERE seq = ?", (r["seq"],))
        detail = {"charged": "stored and charged", "late": "the experiment had already ended; the report is kept "
                  "for the record and never charged", "refused": "refused", "fault": "ended in a fault; nothing "
                  "was charged"}[ending.kind]
        return {"ok": ending.kind == "charged", "experiment": r["number"], "status": status, "detail": detail}

    def process_inbox(self) -> int:
        """Deliver every report waiting in `host/inbox/` (written by `broadbox deliver`). Each file is moved to
        `host/inbox/done/` with what happened, except one that may still find its experiment (its reference is not
        stored yet, or its call has not answered): that stays in the inbox and is tried again while the run is
        open (code review, 2026-12-01). Returns how many were processed."""
        folder = self.run_dir / "host" / INBOX
        if not folder.is_dir():
            return 0
        done = folder / "done"
        n = 0
        for path in sorted(folder.glob("*.json")):
            try:
                item = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if not isinstance(item, dict) or "reference" not in item:
                outcome = {"ok": False, "detail": "a delivery names its `reference`"}
            else:
                outcome = self.deliver(item["reference"], item.get("report"), cost=item.get("cost"),
                                       fault=item.get("fault"))
                if outcome.get("retry") and self._store.run()["state"] == "open":
                    continue
            done.mkdir(parents=True, exist_ok=True)
            try:
                (done / path.name).write_text(dumps({**item, "outcome": outcome}), encoding="utf-8")
                path.unlink()
            except OSError:
                pass
            n += 1
        return n

    def _watch_inbox(self) -> None:
        """Start looking for deliveries, once a pending experiment exists. Stops with `shutdown`."""
        if self._inbox_thread is not None:
            return

        def watch():
            while not self._inbox_stop.wait(INBOX_POLL_SECONDS):
                try:
                    self.process_inbox()
                except Exception:  # noqa: BLE001
                    if self._closing:
                        return
                    self._operator({"tool": "inbox", "reason": "platform", "detail": traceback.format_exc()})

        self._inbox_thread = threading.Thread(target=watch, name="broadbox-inbox", daemon=True)
        self._inbox_thread.start()

    def _now(self):
        return self._clock.now()

    def _time(self, now=None) -> dict:
        now = now or self._now()
        used = max(0, int((now - self._started).total_seconds() // 60))
        if self._run_minutes is None:
            return {"used_min": used, "left_min": None}
        return {"used_min": used, "left_min": max(0, math.ceil(self._run_minutes) - used)}

    def _time_is_up(self, now=None) -> bool:
        if self._run_minutes is None:
            return False
        return ((now or self._now()) - self._started).total_seconds() >= float(self._run_minutes) * 60

    def _budget_object(self, row=None) -> dict:
        """`spent` and `left` in credits, and the two experiment counts. When every experiment has cost one
        credit only the counts are shown (7.2)."""
        row = row or self._store.run()
        spent, reserved, made = dec(row["spent"]), dec(row["reserved"]), row["experiments_run"]
        left = self._budget - spent - reserved
        price = self.variant.experiment.price
        price = Decimal(1) if price is None else price
        fixed = "cost" not in self.rt.functions
        experiments_left = None
        if fixed and price > 0:
            experiments_left = max(0, int(left // price))
        limit = self.variant.experiment.limit
        if limit is not None:
            running = self._store.value("SELECT COUNT(*) FROM experiments WHERE status = 'running'")
            by_limit = max(0, int(limit) - made - running)
            experiments_left = by_limit if experiments_left is None else min(experiments_left, by_limit)
        out = {}
        if not (fixed and price == 1 and spent == made):
            out.update({"spent": spent, "left": left})
        out.update({"experiments_run": made, "experiments_left": experiments_left})
        return out

    def _ok(self, body: dict, now=None, *, time: bool = False) -> ToolResult:
        """A success. Only `status` passes `time`: minutes used and left are shown when the agent asks, never
        on every result (decision D36, 2026-11-26: as little time urgency as possible)."""
        return success(body, self._budget_object(), self._time(now) if time else None)

    def _fail(self, code, message, problems, *, extra=None, locked=None, now=None, time: bool = False) -> ToolResult:
        return failure(code, message, problems, self._budget_object(), self._time(now) if time else None,
                       extra=extra, locked=locked)

    def _stamp(self, now, row=None) -> dict:
        row = row or self._store.run()
        return {"at": stamp(now), "experiments_run": row["experiments_run"], "spent": plain(dec(row["spent"])),
                "stage": self._stage_number(row)}

    def _note_call(self, tool, ok, code=None, *, client=None, ref=None, db=None, at=None) -> int:
        at = at or stamp(self._now())

        def write(conn):
            n = next_ord(conn)
            conn.execute("INSERT INTO calls (ord, at, tool, ok, code, ref, client) VALUES (?,?,?,?,?,?,?)",
                         (n, at, tool, 1 if ok else 0, code, ref, dumps(client) if client else None))
            return n

        if db is not None:
            return write(db)
        with self._store.tx() as conn:
            return write(conn)

    def _operator(self, entry: dict) -> None:
        """One line in the operator's log (host only). Never the seed; fault details go nowhere else."""
        try:
            path = self.run_dir / "host" / "operator.log"
            with self._operator_lock, path.open("a", encoding="utf-8") as f:
                f.write(dumps({"at": stamp(self._now()), "run": self.run_id, **entry}) + "\n")
        except OSError:
            pass

    def _unreadable(self, tool, arguments: Unreadable, client, *, code="invalid_request", locked=None) -> ToolResult:
        """Arguments that failed the bounds: a free refusal that names each place (7.2)."""
        self._note_call(tool, False, code, client=client)
        message = words.submission_refusal_message(len(arguments.problems)) if code == "invalid_submission" \
            else refusal_message(len(arguments.problems), "call")
        return self._fail(code, message, arguments.problems, locked=locked)

    def _platform_fault(self, tool, detail, client) -> ToolResult:
        fault = make_fault("platform", detail)
        self._operator({"fault_id": fault.fault_id, "tool": tool, "function": "box server", "reason": "platform",
                        "detail": detail})
        submission = tool in ("submit", "check_submission")
        message = words.server_fault_message(fault.fault_id, submission=submission)
        try:
            self._note_call(tool, False, "server_fault", client=client)
            return self._fail("server_fault", message, [], extra={"fault_id": fault.fault_id},
                              locked=False if submission else None)
        except Exception:  # noqa: BLE001 - the database itself is failing; still answer in the fixed form
            return failure("server_fault", message, [], {"experiments_run": None, "experiments_left": None},
                           extra={"fault_id": fault.fault_id}, locked=False if submission else None)

    def _load_caches(self) -> None:
        with self._books:
            # In the order they were charged: a slow experiment is charged when its report arrives.
            self._charged = [self._log_item(r) for r in self._store.all(
                "SELECT * FROM experiments WHERE status = 'charged' ORDER BY COALESCE(finish_ord, ord)")]
            self._counts = {r["key_id"]: r["draws"] for r in self._store.all("SELECT * FROM noise_counts")}
            row = self._store.one("SELECT state FROM hidden_states ORDER BY version DESC LIMIT 1")
            self._hidden_state = wire.restore(json.loads(row["state"])) if row is not None else None
            self._version = int(self._store.run()["hidden_version"])
            self._world_changes = self._version > 0
        with self._finished:
            self._unannounced = self._store.value(
                "SELECT COUNT(*) FROM experiments WHERE slow = 1 AND announced = 0 AND "
                "status IN ('charged', 'faulted', 'refused')") or 0

    @staticmethod
    def _log_item(r) -> dict:
        """One charged experiment as `context.log` holds it (6.6)."""
        return {"experiment": r["number"], "request": parse_json(r["request"]), "rationale": r["rationale"],
                "notes": load(r["notes"]), "report": json.loads(r["report"]), "cost": dec(r["cost"])}

    def _history(self) -> list:
        """This run's charged experiments as public-only validators receive them: no reports (6.6)."""
        return [{"experiment": i["experiment"], "request": i["request"], "notes": i["notes"], "cost": i["cost"]}
                for i in self._charged]

    def _release_stale(self) -> int:
        """Settle every `running` row of a run that has just been reopened under the run lock (7.5, 14.2): no
        other box server is alive and this one has run nothing yet. A row with a pending reference stays
        `running`: its job is out and can still be delivered. A row already answered with `state: running`, whose
        oracle call died with the old box server, becomes `faulted` (not the agent's fault; listed in the next
        `finished`). Any other row is one whose box server stopped between the two writes and sent no result: it
        is marked `abandoned`. Reservations are released for both. Returns the rows marked `abandoned`. Never
        called while the run is being served: a `running` row then belongs to a live call. A pending row whose
        call never answered (the box server stopped right after `oracle` returned `Pending`) has no number the
        agent knows of: it is abandoned too, and a report delivered for it later is kept for the record only."""
        with self._store.tx() as db:
            rows = db.execute("SELECT seq, quote, slow FROM experiments WHERE status = 'running' AND "
                              "(reference IS NULL OR number IS NULL)").fetchall()
            if not rows:
                return 0
            run = db.execute("SELECT reserved FROM run WHERE id = 1").fetchone()
            reserved = dec(run["reserved"])
            now = stamp(self._now())
            abandoned = 0
            for r in rows:
                reserved -= dec(r["quote"] or "0")
                kept = dtext(max(reserved, Decimal(0)))
                if r["slow"]:
                    fault = make_fault("worker_lost", "the box server restarted while this experiment was measured",
                                       "oracle")
                    db.execute("UPDATE experiments SET status = 'faulted', code = 'server_fault', fault_id = ?, "
                               "fault_detail = ?, problems = '[]', finished_at = ?, reserved_after = ?, "
                               "finish_ord = ?, announced = 0 WHERE seq = ?",
                               (fault.fault_id, fault.detail, now, kept, next_ord(db), r["seq"]))
                    db.execute("UPDATE calls SET ok = 0, code = 'server_fault' WHERE tool = 'run_experiment' AND "
                               "ref = ?", (r["seq"],))
                else:
                    abandoned += 1
                    db.execute("UPDATE experiments SET status = 'abandoned', finished_at = ?, reserved_after = ? "
                               "WHERE seq = ?", (now, kept, r["seq"]))
                    db.execute("UPDATE calls SET ok = 0, code = 'abandoned' WHERE tool = 'run_experiment' AND "
                               "ref = ? AND code = 'running'", (r["seq"],))
            db.execute("UPDATE run SET reserved = ? WHERE id = 1", (dtext(max(reserved, Decimal(0))),))
            return abandoned

    # --- describe (7.11) --------------------------------------------------------------------------------------

    def _rubrics(self) -> dict:
        out = {}
        for r in self.variant.results:
            spec = r.declaration.get("rubric")
            if r.method == "judged" and spec:
                rubric, _ = read_rubric(spec, self.rt.folder, self.variant.name)
                if rubric is not None:
                    out[r.name] = rubric
        return out

    def _describe_sections(self) -> dict:
        folder = self.rt.folder
        spec = read_specification(folder) if (folder / "SPECIFICATION.md").is_file() else None
        example_report = None
        path = example_path(folder, self.variant.name, "report.json")
        if path.is_file():
            try:
                example_report = parse_json(path.read_text(encoding="utf-8"))
            except ValueError:
                example_report = None
        limits = self._settings["limits"]
        view = self._answer_variant()
        sections = describe_sections(
            view, instructions=read_instructions_file(folder, self.variant), spec=spec,
            public_lists=self.world.public, request_schema=self._request_schema, report_schema=self._report_schema,
            example_request=self._example_request if example_report is not None else None,
            example_report=example_report, limits=RunLimits(**limits),
            rubrics={name: dict(r.raw) for name, r in self._rubrics().items()},
            example_requests=self.rt.example_requests() if self._program_fields else None)
        if self._stages:
            n = self._stage_number()
            sections["task"] = sections.get("task", "") + "\n\n" + self._stage_line(n) + (
                "\n\n" + self._stage_instructions(n) if n > 1 and self._stage_instructions(n) else "")
        return sections

    # --- stages (5.10, 8.6) -------------------------------------------------------------------------------

    @property
    def _stage_count(self) -> int:
        return len(self._stages) or 1

    def _stage_number(self, row=None) -> int:
        """The current stage, 1-based: the stage the agent's next answer is for."""
        if not self._stages:
            return 1
        row = row or self._store.run()
        try:
            return int(row["stage"] or 1)
        except (IndexError, KeyError):
            return 1

    def _answer_variant(self, number: int | None = None):
        """The variant as the agent sees it at a stage: that stage's answer fields and the results shown so far."""
        n = number or self._stage_number()
        if self._stage_cache is None or self._stage_cache[0] != n:
            self._stage_cache = (n, stage_view(self.variant, n))
        return self._stage_cache[1]

    @property
    def _file_fields(self) -> dict:
        return self._answer_variant().final_submission.file_fields

    @property
    def _program_fields(self) -> dict:
        return self._answer_variant().final_submission.program_fields

    def _stage_line(self, n: int) -> str:
        return words.stage_line(n, self._stage_count)

    def _stage_instructions(self, n: int) -> str:
        """The instruction text of stage `n` (its own file), with its variables filled; "" for the first stage."""
        stage = self._stages[n - 1]
        if n == 1 or not stage.instructions:
            return ""
        path = self.rt.folder / stage.instructions
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            return ""
        from broadbox.text import fill_variables

        filled, _ = fill_variables(text, self._answer_variant(n), where=stage.instructions)
        return filled.strip()

    def _experiments_closed_by_stage(self, row=None) -> bool:
        """A stage with a budget of 0 closes experiments from that stage to the end of the run (8.6 rule 2)."""
        if not self._stages:
            return False
        n = self._stage_number(row)
        return any(s.closes_experiments for s in self._stages[:n])

    def description(self) -> dict:
        """What `describe` returns with no argument, without the budget and time: the four sections and the
        public description. Also the content of `lab/description.json`."""
        return {**self._description, "public": plain(self._agent_public)}

    def _describe(self, arguments, client) -> ToolResult:
        if isinstance(arguments, Unreadable):
            return self._unreadable("describe", arguments, client)
        arguments = {} if arguments is None else without_nulls(arguments)
        problems = argument_problems("describe", arguments)
        if problems:
            self._note_call("describe", False, "invalid_request", client=client)
            return self._fail("invalid_request", refusal_message(len(problems), "call"), problems)
        section = arguments.get("section")
        body = dict(self._description) if section is None else {section: self._description[section]}
        if section in (None, "experiments"):
            body["public"] = plain(self._agent_public)
        body["files"] = {"description": f"{labfiles.MOUNT}/description.json", "public": f"{labfiles.MOUNT}/public/"}
        self._note_call("describe", True, client=client)
        result = self._ok(body)
        if len(result.text) <= INLINE_LIMIT:
            return result
        texts = [k for k in body if isinstance(body[k], str)]
        share = max(200, (INLINE_LIMIT - 2500) // max(1, len(texts) + (1 if "public" in body else 0)))
        for k in texts:
            if len(body[k]) > share:
                body[k] = body[k][:share] + " ..."
        if "public" in body and len(compact(body["public"])) > share:
            body["public"] = {k: labfiles._short(v, 1) for k, v in list(body["public"].items())[:40]}
        body["message"] = words.description_too_large_note(f"{labfiles.MOUNT}/description.json")
        return self._ok(body)

    # --- status (7.11) ----------------------------------------------------------------------------------------

    def _experiment_view(self, r, *, with_report=True) -> dict:
        out = {"experiment": r["number"], "request": parse_json(r["request"]), "rationale": r["rationale"],
               "cost": dec(r["cost"])}
        if with_report and len(r["report"]) <= INLINE_LIMIT // 2:
            out["report"] = json.loads(r["report"])
        else:
            out["report_file"] = labfiles.report_path(r["number"])
        if r["files"]:
            out["files"] = [labfiles.report_path(r["number"])] + [f["path"] for f in json.loads(r["files"])]
        return out

    def _status(self, arguments, client) -> ToolResult:
        if isinstance(arguments, Unreadable):
            return self._unreadable("status", arguments, client)
        arguments = {} if arguments is None else without_nulls(arguments)
        problems = argument_problems("status", arguments)
        if not problems and "offset" in arguments and "experiment" not in arguments:
            problems = [words.problem("offset", "used together with experiment", arguments["offset"])]
        if problems:
            self._note_call("status", False, "invalid_request", client=client)
            return self._fail("invalid_request", refusal_message(len(problems), "call"), problems, time=True)
        if arguments.get("wait_seconds"):
            self._wait_for_finish(float(arguments["wait_seconds"]))
        self._note_call("status", True, client=client)
        row = self._store.run()
        made = row["experiments_run"]
        entries = self._store.value("SELECT COUNT(*) FROM notebook")
        body = {
            "stage": self._stage_number(row), "stages": self._stage_count, "stage_locked": row["state"] != "open",
            "refused_calls": self._store.value("SELECT COUNT(*) FROM experiments WHERE status = 'refused'"),
            "checks": self._store.value("SELECT COUNT(*) FROM attempts WHERE tool = 'check_submission'"),
            "refused_submits": self._store.value(
                "SELECT COUNT(*) FROM attempts WHERE tool = 'submit' AND verdict IN ('refused', 'fault')"),
            "notebook_entries": entries,
            "running": [self._running_view(r) for r in self._store.all(
                "SELECT * FROM experiments WHERE status = 'running' AND number IS NOT NULL ORDER BY number")],
        }
        not_charged = [self._not_charged_view(r) for r in self._store.all(
            "SELECT * FROM experiments WHERE slow = 1 AND status IN ('faulted', 'refused') ORDER BY number")]
        if not_charged:
            body["not_charged"] = not_charged
        recent = self._store.all("SELECT * FROM experiments WHERE status = 'charged' ORDER BY number DESC LIMIT ?",
                                 (RECENT_EXPERIMENTS,))[::-1]
        body["recent"] = [self._experiment_view(r) for r in recent]
        body["files"] = {"experiments": f"{labfiles.MOUNT}/experiments.jsonl",
                         "notebook": f"{labfiles.MOUNT}/notebook.md"}
        notes = []
        if "experiments" in arguments:
            lo, hi = arguments["experiments"]["from"], arguments["experiments"]["to"]
            rows = self._store.all("SELECT * FROM experiments WHERE status = 'charged' AND number BETWEEN ? AND ? "
                                   "ORDER BY number", (lo, hi))
            body["experiments"] = [self._experiment_view(r) for r in rows]
        if "notebook" in arguments:
            lo, hi = arguments["notebook"]["from"], arguments["notebook"]["to"]
            rows = self._store.all("SELECT * FROM notebook WHERE entry BETWEEN ? AND ? ORDER BY entry", (lo, hi))
            body["notebook"] = [{"entry": r["entry"], "stamp": json.loads(r["stamp"]), "text": r["text"]}
                                for r in rows]
        if "experiment" in arguments:
            self._one_experiment(body, arguments["experiment"], arguments.get("offset"))
        results = self.released_results()
        if results is not None:
            body["results"] = results
        self._fit_status(body, notes, made, entries)
        if notes:
            body["message"] = " ".join(notes)
        return self._ok(body, time=True)

    @staticmethod
    def _short_request(text):
        """A request in short form (14.2): whole when short, else cut."""
        if text is None:
            return None
        return parse_json(text) if len(text) <= 400 else text[:397] + "..."

    def _running_view(self, r) -> dict:
        """One experiment still running, in `status` (7.11, 14.2): its number, the request in short form, when it
        was asked and the quote reserved for it."""
        return {"experiment": r["number"], "request": self._short_request(r["request"]), "since": r["arrived_at"],
                "quote": dec(r["quote"])}

    def _not_charged_view(self, r) -> dict:
        """A slow experiment that ended without a report: a fault that was not the agent's, or refused by the
        sandbox. Nothing was charged (14.2)."""
        out = {"experiment": r["number"], "request": self._short_request(r["request"]), "code": r["code"]}
        if r["status"] == "faulted":
            out["fault_id"] = r["fault_id"]
        else:
            out["problems"] = json.loads(r["problems"] or "[]")
        return out

    def _one_experiment(self, body, number, offset) -> None:
        r = self._store.one("SELECT * FROM experiments WHERE status = 'charged' AND number = ?", (number,))
        if r is None:
            other = self._store.one("SELECT * FROM experiments WHERE number = ? AND status IN ('running', 'faulted', "
                                    "'refused', 'abandoned') ORDER BY seq LIMIT 1", (number,))
            if other is None:
                body["experiment"] = None
            elif other["status"] == "running":
                body["experiment"] = {**self._running_view(other), "state": "running"}
                body["recent"] = []
            elif other["status"] == "abandoned":
                body["experiment"] = {"experiment": number, "state": "stopped",
                                      "request": self._short_request(other["request"])}
                body["recent"] = []
            else:
                body["experiment"] = {**self._not_charged_view(other), "state": other["status"]}
                body["recent"] = []
            return
        view = {"experiment": r["number"], "request": parse_json(r["request"]), "rationale": r["rationale"],
                "cost": dec(r["cost"]), "files": [labfiles.report_path(r["number"]), *self._file_paths(r["number"])]}
        text = r["report"]
        chunk = INLINE_LIMIT - 3000
        if len(text) <= chunk and not offset:
            view["report"] = json.loads(text)
        else:
            start = min(int(offset or 0), len(text))
            piece = text[start:start + chunk]
            view.update({"report_text": piece, "offset": start, "report_characters": len(text),
                         "next_offset": start + len(piece) if start + len(piece) < len(text) else None})
        body["experiment"] = view
        body["recent"] = []

    def _fit_status(self, body, notes, made, entries) -> None:
        """Never more than the inline limit, and say which range was returned (7.11)."""
        def size():
            return len(compact(plain(body))) + 200

        if size() > INLINE_LIMIT:
            body["recent"] = [{k: v for k, v in item.items() if k != "report"}
                              | {"report_file": labfiles.report_path(item["experiment"])} for item in body["recent"]]
        for key, total, what in (("experiments", made, "experiments"), ("notebook", entries, "notebook entries")):
            if key not in body:
                continue
            items = body[key]
            asked = len(items)
            if key == "notebook":
                room = INLINE_LIMIT // 2
                for item in items:
                    if len(item["text"]) > room:
                        item["text"], item["text_cut_at"] = item["text"][:room], room
                        notes.append(f"Entry {item['entry']} is cut short here; the whole entry is in "
                                     f"{labfiles.MOUNT}/notebook.md.")
            while len(items) > 1 and size() > INLINE_LIMIT:
                items.pop()
            if key == "experiments" and size() > INLINE_LIMIT:
                body[key] = items = [{k: v for k, v in i.items() if k != "report"}
                                     | {"report_file": labfiles.report_path(i["experiment"])} for i in items]
            number = "experiment" if key == "experiments" else "entry"
            first = items[0][number] if items else None
            last = items[-1][number] if items else None
            body.setdefault("range", {})[key] = {"from": first, "to": last, "of": total}
            if len(items) < asked or not items:
                notes.append(words.range_note(what, first, last, total))

    # --- the notebook (7.12) ----------------------------------------------------------------------------------

    def _notebook_entries(self) -> list:
        return [{"entry": r["entry"], "stamp": json.loads(r["stamp"]), "text": r["text"]}
                for r in self._store.all("SELECT * FROM notebook ORDER BY entry")]

    def _closed(self, row):
        """None while the run is open; otherwise why it takes no more calls: `locked` or `ended`."""
        return {"open": None, "locked": "locked"}.get(row["state"], "ended")

    def _write_notebook(self, arguments, client) -> ToolResult:
        now = self._now()
        row = self._store.run()
        why = self._closed(row)
        if why:
            self._note_call("write_notebook", False, "run_closed", client=client)
            return self._fail("run_closed", words.run_closed_message(why), [words.run_closed_problem(why)], now=now)
        if isinstance(arguments, Unreadable):
            return self._unreadable("write_notebook", arguments, client)
        arguments = {} if arguments is None else arguments
        problems = argument_problems("write_notebook", arguments)
        if not problems and not arguments["entry"].strip():
            problems = [{**p, "got": arguments["entry"][:80]}
                        for p in argument_problems("write_notebook", {**arguments, "entry": ""})]
        if problems:
            self._note_call("write_notebook", False, "invalid_request", client=client)
            return self._fail("invalid_request", refusal_message(len(problems), "entry"), problems, now=now)
        text = arguments["entry"]
        last = self._store.one("SELECT * FROM notebook ORDER BY entry DESC LIMIT 1")
        if last is not None and last["text"] == text \
                and json.loads(last["stamp"])["experiments_run"] == row["experiments_run"]:
            # The same entry twice in a row with no experiment between is stored once (7.8).
            self._note_call("write_notebook", True, client=client, ref=last["entry"])
            return self._ok({"entry": last["entry"], "stamp": json.loads(last["stamp"])}, now)
        mark = self._stamp(now, row)
        with self._store.tx() as db:
            entry = db.execute("SELECT COUNT(*) FROM notebook").fetchone()[0] + 1
            n = self._note_call("write_notebook", True, client=client, ref=entry, db=db, at=mark["at"])
            db.execute("INSERT INTO notebook (entry, ord, text, stamp) VALUES (?,?,?,?)",
                       (entry, n, text, dumps(mark)))
        try:
            self._lab.write_notebook(self._notebook_entries())
        except OSError:
            self._operator({"tool": "write_notebook", "reason": "lab_write", "detail": traceback.format_exc()})
        return self._ok({"entry": entry, "stamp": mark}, now)

    # --- how a run ends (8.12, 11.6) ----------------------------------------------------------------------------

    def close(self, reason: str = "agent_finished") -> dict:
        """End the run for `reason` (an `end.reason` of 11.6). A run that the agent already locked keeps its end;
        an open run gets the final collection of 8.12 first. Returns the run record. Idempotent."""
        from broadbox.records import END_REASONS

        if reason not in END_REASONS:
            raise ValueError(f"`{reason}` is not an end reason; use one of: " + ", ".join(END_REASONS))
        self._queue.enter(wait=True)
        try:
            self._end(reason)
        finally:
            self._queue.leave()
        return self.run_record()

    def _expire(self) -> None:
        self._queue.enter(wait=True)
        try:
            self._expire_in_queue()
        finally:
            self._queue.leave()

    def _expire_in_queue(self) -> None:
        if self._time_is_up() and self._store.run()["state"] == "open":
            self._end("time_limit")

    # --- records, evaluation and what the agent may see after the lock -------------------------------------------

    def _write_records_safely(self) -> None:
        try:
            self.write_records()
        except Exception:  # noqa: BLE001 - records are rebuilt from the database; a failed write loses nothing
            self._operator({"tool": "records", "reason": "platform", "detail": traceback.format_exc()})
        self.publish_state()

    def write_records(self) -> None:
        from . import recording

        recording.write_records(self)

    def run_record(self) -> dict:
        from . import recording

        return recording.run_record(self)

    def reasoning_record(self) -> dict:
        from . import recording

        return recording.reasoning(self)

    def locked_submission(self) -> dict | None:
        """The locked submission in canonical form, every field, or None when nothing valid was locked."""
        sub = self._store.one("SELECT canonical FROM submission WHERE stage = 'final'")
        return parse_json(sub["canonical"]) if sub is not None and sub["canonical"] is not None else None

    def evaluate(self, *, result_set=None, sample: bool = False, retry: bool = False) -> dict:
        """Run the final evaluation (10.5) and return its record. It is its own step after the lock or the end
        of the run, never part of `submit`. See `evaluation.evaluate`."""
        from . import evaluation

        with self._eval_lock:
            return evaluation.evaluate(self, result_set=result_set, sample=sample, retry=retry)

    def released_results(self):
        """What `status` shows the agent after the final lock (9.7), or None when it shows nothing."""
        from . import evaluation

        return evaluation.released_to_agent(self)

    def _sync_lab(self) -> None:
        """Make the lab folder equal the database: the description, the public lists, every charged
        experiment's files, the log and the notebook."""
        self._write_lab(self._lab)

    def _write_lab(self, lab) -> None:
        """Write the lab folder's content from the database into `lab` (a `LabFolder`): the agent's own, or the
        copy a program sees in the executor (8.7)."""
        lab.write_description(self.description())
        lab.write_public(plain(self._agent_public))
        lines = []
        for r in self._store.all("SELECT * FROM experiments WHERE status = 'charged' ORDER BY COALESCE(finish_ord, ord)"):
            request = parse_json(r["request"])
            if not lab.has_experiment(r["number"]):
                lab.write_experiment(r["number"], request, json.loads(r["report"]), self._file_bytes(r["number"]))
            lines.append(self._jsonl_line(r["number"], json.loads(r["stamp"])["at"], request, r["rationale"],
                                          dec(r["cost"]), r["report"]))
        lab.write_log(lines)
        lab.write_notebook(self._notebook_entries())

    def _executor(self):
        """The executor of this run's program answers (8.7), made on first use."""
        if self._executor_obj is None:
            from broadbox.executor import Policy

            from . import programs

            kind = self._settings.get("executor") or programs.default_kind(self._settings.get("backend", "worker"))
            self._executor_obj = programs.make_executor(kind, Policy.from_config(self.variant.executor),
                                                        self._settings.get("executor_image"))
        return self._executor_obj

    def recover(self) -> int:
        """After a restart (7.5): release what a stopped box server left reserved, and write the lab folder and
        the records again from the database. Returns the number of rows marked `abandoned`. `reopen_run` calls
        it once, under the run lock, before the box server takes any call."""
        self._queue.enter(wait=True)
        try:
            released = self._release_stale()
            self._load_caches()
            self._sync_lab()
        finally:
            self._queue.leave()
        # Deliveries that arrived while no box server was serving the run, then the watch for later ones.
        if self._store.value("SELECT COUNT(*) FROM experiments WHERE status = 'running' AND reference IS NOT NULL"):
            self.process_inbox()
            self._watch_inbox()
        self._write_records_safely()
        return released

    def shutdown(self) -> None:
        """Let go of the database, and of the runtime when this object opened it. The run's state is untouched;
        `reopen_run` picks it up again. An experiment still being measured is left as it is: its row stays
        `running` and `reopen_run` settles it (7.5)."""
        self._closing = True
        self._inbox_stop.set()
        self._announce(0)
        if self._measure_gate is not None:
            self._measure_gate.set()
        with self._books:
            self._store.close()
        if self._lock is not None:
            self._lock.release()
        if self._owns_runtime:
            self.rt.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.shutdown()


def new_run_id() -> str:
    return "r_" + secrets.token_hex(6)
