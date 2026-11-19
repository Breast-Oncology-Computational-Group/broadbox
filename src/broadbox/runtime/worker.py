"""The sandbox worker (contract 6.1, 7.5): JSON lines over standard input and output, one child process per call.

    python -m broadbox.runtime.worker --sandbox DIR --task T --variant V --role sandbox|public --access full|experiment|none

Protocol (one JSON object per line, UTF-8):

    -> {"id": 1, "op": "hello"}
    <- {"id": 1, "functions": [...], "supplied": {...}, "load_faults": {...}, "pid": 123, "fork": true}
    -> {"id": 2, "op": "call", "function": "oracle", "args": {...}, "context": {...}, "limit": 60}
    <- {"id": 2, "outcome": {...}}
    -> {"id": 3, "op": "shutdown"}

The worker imports the sandbox's code once, at start (so a model loaded at import is loaded once), then forks a
child for each call. The child runs the call and writes its outcome to a pipe; the worker kills it when the
time limit passes and answers with a `timeout` fault. Nothing a call changes in memory survives it. Where
`fork` does not exist the child is a fresh `spawn`ed process that imports the code again.

Anything creator code prints goes to standard error, never into the protocol stream.
"""

from __future__ import annotations

import argparse
import json
import os
import select
import signal
import sys
import time
import traceback

from . import wire
from .core import WorkerCore, fault

CAN_FORK = hasattr(os, "fork")


def run_in_child(core: WorkerCore, function: str, args, ctx, limit: float, *, use_fork: bool = CAN_FORK) -> dict:
    if use_fork:
        return _forked(core, function, args, ctx, limit)
    return _spawned(core, function, args, ctx, limit)


def _forked(core, function, args, ctx, limit) -> dict:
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
        return fault("timeout", f"`{function}` ran past its time limit of {limit:g} seconds and was stopped")
    _, status = os.waitpid(pid, 0)
    if not chunks:
        return fault("crashed", f"the process running `{function}` ended without an answer (status {status})")
    try:
        return json.loads(b"".join(chunks).decode("utf-8"))
    except ValueError:
        return fault("crashed", f"the process running `{function}` sent an unreadable answer")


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
        return fault("timeout", f"`{function}` ran past its time limit of {limit:g} seconds and was stopped")
    try:
        text = parent.recv()
    except EOFError:
        proc.join()
        return fault("crashed", f"the process running `{function}` ended without an answer")
    proc.join()
    return json.loads(text)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="broadbox-worker")
    parser.add_argument("--sandbox", required=True)
    parser.add_argument("--task", default="default")
    parser.add_argument("--variant", default="default")
    parser.add_argument("--role", choices=("sandbox", "public", "all"), default="sandbox")
    parser.add_argument("--access", choices=("full", "experiment", "none"), default="experiment")
    parser.add_argument("--no-fork", action="store_true", help="start a fresh process for every call")
    args = parser.parse_args(argv)

    protocol = os.fdopen(os.dup(sys.stdout.fileno()), "w", encoding="utf-8", buffering=1)
    os.dup2(sys.stderr.fileno(), sys.stdout.fileno())  # creator prints go to standard error
    core = WorkerCore(args.sandbox, args.task, args.variant, role=args.role, access=args.access)
    use_fork = CAN_FORK and not args.no_fork

    def reply(obj):
        protocol.write(wire.dumps(obj) + "\n")
        protocol.flush()

    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            reply({"id": None, "error": "unreadable message"})
            continue
        op, mid = msg.get("op"), msg.get("id")
        if op == "hello":
            reply({"id": mid, **core.hello(), "pid": os.getpid(), "fork": use_fork})
        elif op == "call":
            limit = float(msg.get("limit") or 60)
            outcome = run_in_child(core, msg.get("function", ""), msg.get("args") or {}, msg.get("context") or {},
                                   limit, use_fork=use_fork)
            reply({"id": mid, "outcome": outcome})
        elif op == "shutdown":
            reply({"id": mid, "ok": True})
            break
        else:
            reply({"id": mid, "error": f"unknown op {op!r}"})
    return 0


if __name__ == "__main__":
    sys.exit(main())
