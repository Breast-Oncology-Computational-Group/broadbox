"""The sandbox worker (contract 6.1, 7.5): JSON lines over standard input and output.

    python -m broadbox.runtime.worker --sandbox DIR --task T --variant V --role sandbox|public --access full|experiment|none
        [--no-fork | --in-process]

Protocol (one JSON object per line, UTF-8). Replies carry the request's `id` and may come back in any order:
several calls can run at once (slow experiments, decision D24).

    -> {"id": 1, "op": "hello"}
    <- {"id": 1, "functions": [...], "supplied": {...}, "load_faults": {...}, "pid": 123, "fork": true,
        "mode": "fork"}
    -> {"id": 2, "op": "call", "function": "oracle", "args": {...}, "context": {...}, "limit": 60}
    -> {"id": 3, "op": "call", ...}
    <- {"id": 3, "outcome": {...}}
    <- {"id": 2, "outcome": {...}}
    -> {"id": 4, "op": "shutdown"}

The worker imports the sandbox's code once, at start (so a model loaded at import is loaded once). How it runs a
call depends on its mode:

- `fork` (the default where `fork` exists): each call runs in a forked child, which writes its outcome to a pipe.
  Calls run side by side; the worker kills a child when its time limit passes and answers with a `timeout`
  fault. Nothing a call changes in memory survives it. The worker itself is single-threaded, so forking is safe.
- `spawn` (`--no-fork`, or where `fork` does not exist): each call runs in a fresh `spawn`ed process that imports
  the code again. One call at a time, in arrival order.
- `in_process` (`--in-process`, for a sandbox whose model sits on a GPU): calls run in the worker's own process,
  one at a time, in arrival order, because a CUDA context does not survive a fork and a GPU usually runs one
  model call at a time anyway. A call's time limit counts from its arrival at the worker. A call still running
  at its limit cannot be stopped inside the process, so the worker answers it with a `timeout` fault, answers
  every call still waiting with a `worker_lost` fault, and exits; the backend starts a new worker (which loads
  the model again) on the next call. What a call changes in memory does survive it in this mode.

Anything creator code prints goes to standard error, never into the protocol stream.
"""

from __future__ import annotations

import argparse
import collections
import json
import os
import select
import signal
import sys
import threading
import time
import traceback

from . import wire
from .core import WorkerCore, fault

CAN_FORK = hasattr(os, "fork")
MODES = ("fork", "spawn", "in_process")


def timeout_fault(function: str, limit: float) -> dict:
    return fault("timeout", f"`{function}` ran past its time limit of {limit:g} seconds and was stopped")


def run_in_child(core: WorkerCore, function: str, args, ctx, limit: float, *, use_fork: bool = CAN_FORK) -> dict:
    """One call in a child process, waited for. Used by the `spawn` mode and by callers that need one call."""
    if use_fork:
        pid, read_fd = _fork_call(core, function, args, ctx)
        return _wait_forked(pid, read_fd, function, limit)
    return _spawned(core, function, args, ctx, limit)


def _fork_call(core, function, args, ctx) -> tuple[int, int]:
    """Start one call in a forked child. Returns (pid, the read end of the pipe its outcome comes back on)."""
    read_fd, write_fd = os.pipe()
    pid = os.fork()
    if pid == 0:  # the child
        code = 0
        try:
            os.close(read_fd)
            outcome = core.run(function, args, ctx)
            try:
                data = wire.dumps(outcome).encode("utf-8")
            except (TypeError, ValueError):
                data = wire.dumps(fault("bad_return", traceback.format_exc())).encode("utf-8")
            view = memoryview(data)
            while view:
                n = os.write(write_fd, view)
                view = view[n:]
        except BaseException:  # noqa: BLE001
            code = 1
        finally:
            os._exit(code)
    os.close(write_fd)
    return pid, read_fd


def _outcome(pid: int, chunks: list, function: str) -> dict:
    """What a finished child left on its pipe."""
    try:
        _, status = os.waitpid(pid, 0)
    except ChildProcessError:
        status = None
    if not chunks:
        return fault("crashed", f"the process running `{function}` ended without an answer (status {status})")
    try:
        return json.loads(b"".join(chunks).decode("utf-8"))
    except ValueError:
        return fault("crashed", f"the process running `{function}` sent an unreadable answer")


def _wait_forked(pid, read_fd, function, limit) -> dict:
    chunks, deadline, timed_out = [], time.monotonic() + limit, False
    try:
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                timed_out = True
                break
            ready, _, _ = select.select([read_fd], [], [], left)
            if not ready:
                continue
            chunk = os.read(read_fd, 1 << 16)
            if not chunk:
                break
            chunks.append(chunk)
    finally:
        os.close(read_fd)
    if timed_out:
        _kill(pid)
        return timeout_fault(function, limit)
    return _outcome(pid, chunks, function)


def _kill(pid: int) -> None:
    try:
        os.kill(pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    try:
        os.waitpid(pid, 0)
    except ChildProcessError:
        pass


def _spawn_target(spec, function, args, ctx, conn):  # pragma: no cover - runs in the spawned child
    core = WorkerCore(**spec)
    conn.send(wire.dumps(core.run(function, args, ctx)))
    conn.close()


def _spawned(core, function, args, ctx, limit) -> dict:
    import multiprocessing as mp

    mpc = mp.get_context("spawn")
    parent, child = mpc.Pipe(duplex=False)
    spec = {"sandbox_dir": str(core.sandbox_dir), "task": core.task, "variant": core.variant_name,
            "role": core.role, "access": core.access}
    proc = mpc.Process(target=_spawn_target, args=(spec, function, args, ctx, child), daemon=True)
    proc.start()
    child.close()
    if not parent.poll(limit):
        proc.kill()
        proc.join()
        return timeout_fault(function, limit)
    try:
        text = parent.recv()
    except EOFError:
        proc.join()
        return fault("crashed", f"the process running `{function}` ended without an answer")
    proc.join()
    return json.loads(text)


class _Lines:
    """Lines read from a file descriptor without blocking past what `select` said is there."""

    def __init__(self, fd: int):
        self.fd = fd
        self.buffer = b""
        self.eof = False

    def read(self) -> list[str]:
        data = os.read(self.fd, 1 << 16)
        if not data:
            self.eof = True
            data, self.buffer = self.buffer + b"\n", b""
            return [line.decode("utf-8", "replace") for line in data.split(b"\n") if line.strip()]
        self.buffer += data
        *lines, self.buffer = self.buffer.split(b"\n")
        return [line.decode("utf-8", "replace") for line in lines if line.strip()]


class Worker:
    """One worker: reads requests, runs calls in its mode and writes replies."""

    def __init__(self, core: WorkerCore, protocol, mode: str):
        self.core = core
        self.protocol = protocol
        self.mode = mode
        self._write = threading.Lock()

    def reply(self, obj: dict) -> None:
        text = wire.dumps(obj) + "\n"
        with self._write:
            self.protocol.write(text)
            self.protocol.flush()

    def hello(self, mid) -> None:
        self.reply({"id": mid, **self.core.hello(), "pid": os.getpid(), "fork": self.mode == "fork",
                    "mode": self.mode})

    def parse(self, line: str):
        try:
            msg = json.loads(line)
        except ValueError:
            self.reply({"id": None, "error": "unreadable message"})
            return None
        if not isinstance(msg, dict):
            self.reply({"id": None, "error": "unreadable message"})
            return None
        return msg

    def serve(self, stdin_fd: int) -> int:
        if self.mode == "fork":
            return self._serve_forking(stdin_fd)
        if self.mode == "in_process":
            return self._serve_in_process(stdin_fd)
        return self._serve_one_at_a_time(stdin_fd)

    # --- fork: calls side by side ------------------------------------------------------------------------------

    def _serve_forking(self, stdin_fd: int) -> int:
        lines = _Lines(stdin_fd)
        running: dict = {}   # read fd -> [mid, pid, function, limit, deadline, chunks]
        while True:
            now = time.monotonic()
            for fd, call in list(running.items()):
                if call[4] <= now:
                    os.close(fd)
                    del running[fd]
                    _kill(call[1])
                    self.reply({"id": call[0], "outcome": timeout_fault(call[2], call[3])})
            if lines.eof:
                for fd, call in list(running.items()):
                    os.close(fd)
                    _kill(call[1])
                return 0
            wait = min((c[4] for c in running.values()), default=None)
            wait = None if wait is None else max(0.0, wait - time.monotonic())
            try:
                ready, _, _ = select.select([stdin_fd, *running], [], [], wait)
            except InterruptedError:  # pragma: no cover
                continue
            for fd in ready:
                if fd == stdin_fd:
                    for line in lines.read():
                        msg = self.parse(line)
                        if msg is None:
                            continue
                        op, mid = msg.get("op"), msg.get("id")
                        if op == "hello":
                            self.hello(mid)
                        elif op == "call":
                            function = msg.get("function", "")
                            limit = float(msg.get("limit") or 60)
                            pid, read_fd = _fork_call(self.core, function, msg.get("args") or {},
                                                      msg.get("context") or {})
                            running[read_fd] = [mid, pid, function, limit, time.monotonic() + limit, []]
                        elif op == "shutdown":
                            for rfd, call in list(running.items()):
                                os.close(rfd)
                                _kill(call[1])
                            self.reply({"id": mid, "ok": True})
                            return 0
                        else:
                            self.reply({"id": mid, "error": f"unknown op {op!r}"})
                    continue
                call = running.get(fd)
                if call is None:
                    continue
                chunk = os.read(fd, 1 << 16)
                if chunk:
                    call[5].append(chunk)
                    continue
                os.close(fd)
                del running[fd]
                self.reply({"id": call[0], "outcome": _outcome(call[1], call[5], call[2])})

    # --- spawn: one call at a time -------------------------------------------------------------------------------

    def _serve_one_at_a_time(self, stdin_fd: int) -> int:
        with os.fdopen(os.dup(stdin_fd), "r", encoding="utf-8") as stream:
            for line in stream:
                if not line.strip():
                    continue
                msg = self.parse(line)
                if msg is None:
                    continue
                op, mid = msg.get("op"), msg.get("id")
                if op == "hello":
                    self.hello(mid)
                elif op == "call":
                    limit = float(msg.get("limit") or 60)
                    outcome = run_in_child(self.core, msg.get("function", ""), msg.get("args") or {},
                                           msg.get("context") or {}, limit, use_fork=False)
                    self.reply({"id": mid, "outcome": outcome})
                elif op == "shutdown":
                    self.reply({"id": mid, "ok": True})
                    return 0
                else:
                    self.reply({"id": mid, "error": f"unknown op {op!r}"})
        return 0

    # --- in process: one call at a time, in this process ---------------------------------------------------------

    def _serve_in_process(self, stdin_fd: int) -> int:
        lines = _Lines(stdin_fd)
        waiting: collections.deque = collections.deque()   # [mid, function, args, ctx, limit, deadline]
        state = {"current": None}
        lock = threading.Condition()

        def runner():
            while True:
                with lock:
                    while not waiting:
                        lock.wait()
                    item = waiting.popleft()
                    if item is None:
                        return
                    if item[5] <= time.monotonic():
                        self.reply({"id": item[0], "outcome": timeout_fault(item[1], item[4])})
                        continue
                    state["current"] = item
                outcome = self.core.run(item[1], item[2], item[3])
                with lock:
                    if state["current"] is not item:   # answered as a timeout already
                        continue
                    state["current"] = None
                try:
                    self.reply({"id": item[0], "outcome": outcome})
                except (TypeError, ValueError):
                    self.reply({"id": item[0], "outcome": fault("bad_return", traceback.format_exc())})

        thread = threading.Thread(target=runner, daemon=True)
        thread.start()
        while True:
            with lock:
                now = time.monotonic()
                expired = [i for i in waiting if i is not None and i[5] <= now]
                for item in expired:
                    waiting.remove(item)
                current = state["current"]
                deadlines = [i[5] for i in waiting if i is not None] + ([current[5]] if current else [])
            for item in expired:
                # A call that waited in line past its own limit is answered without running.
                self.reply({"id": item[0], "outcome": timeout_fault(item[1], item[4])})
            if current is not None and current[5] <= time.monotonic():
                # A call inside this process cannot be stopped: answer it and everything waiting, then exit so
                # the backend starts a fresh worker. Only if it is still the call running: one that finished at its
                # deadline has already been answered by the runner.
                with lock:
                    if state["current"] is not current:
                        continue
                    state["current"] = None
                    pending = [i for i in waiting if i is not None]
                    waiting.clear()
                self.reply({"id": current[0], "outcome": timeout_fault(current[1], current[4]), "exiting": True})
                for item in pending:
                    self.reply({"id": item[0], "outcome": fault(
                        "worker_lost", "the sandbox worker restarted because another call ran past its time limit"),
                        "exiting": True})
                os._exit(3)
            if lines.eof:
                with lock:
                    waiting.append(None)
                    lock.notify_all()
                return 0
            wait = min(deadlines, default=None)
            wait = None if wait is None else max(0.0, wait - time.monotonic())
            ready, _, _ = select.select([stdin_fd], [], [], wait if wait is None else min(wait, 1.0))
            if not ready:
                continue
            for line in lines.read():
                msg = self.parse(line)
                if msg is None:
                    continue
                op, mid = msg.get("op"), msg.get("id")
                if op == "hello":
                    self.hello(mid)
                elif op == "call":
                    limit = float(msg.get("limit") or 60)
                    with lock:
                        waiting.append([mid, msg.get("function", ""), msg.get("args") or {},
                                        msg.get("context") or {}, limit, time.monotonic() + limit])
                        lock.notify_all()
                elif op == "shutdown":
                    self.reply({"id": mid, "ok": True})
                    os._exit(0)
                else:
                    self.reply({"id": mid, "error": f"unknown op {op!r}"})


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="broadbox-worker")
    parser.add_argument("--sandbox", required=True)
    parser.add_argument("--task", default="default")
    parser.add_argument("--variant", default="default")
    parser.add_argument("--role", choices=("sandbox", "public", "all"), default="sandbox")
    parser.add_argument("--access", choices=("full", "experiment", "none"), default="experiment")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--no-fork", action="store_true", help="start a fresh process for every call")
    group.add_argument("--in-process", action="store_true",
                       help="run every call in this process, one at a time (a model on a GPU)")
    args = parser.parse_args(argv)

    protocol = os.fdopen(os.dup(sys.stdout.fileno()), "w", encoding="utf-8", buffering=1)
    os.dup2(sys.stderr.fileno(), sys.stdout.fileno())  # creator prints go to standard error
    core = WorkerCore(args.sandbox, args.task, args.variant, role=args.role, access=args.access)
    if args.in_process:
        mode = "in_process"
    elif CAN_FORK and not args.no_fork:
        mode = "fork"
    else:
        mode = "spawn"
    return Worker(core, protocol, mode).serve(sys.stdin.fileno())


if __name__ == "__main__":
    sys.exit(main())
