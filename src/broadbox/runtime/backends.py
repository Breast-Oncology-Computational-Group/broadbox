"""Three ways to reach creator code, behind one interface (contract 6.1, 7.5, 13.1).

- `inline`: the same process. What `check` quick mode uses. A call that runs past its limit is reported as a
  timeout, but its thread cannot be stopped and runs on in the background.
- `worker`: the sandbox worker as a local subprocess: the same protocol as in the container, real kills at the
  time limit, no container.
- `docker`: the same worker inside the sandbox's image (`docker.py`). Run on Linux arm64 only; the build
  machine has no Docker.

Every backend has three channels. `sandbox` answers experiments (`oracle` in experiment mode, `instances`); its
process holds the private upload without the held-out, truth and reference files. `public` runs the public-only
functions, with no private upload and no hidden state. `evaluation` runs `evaluate` and final-mode `oracle`
calls, each in a fresh process with the whole private upload (6.2, rule 1).
"""

from __future__ import annotations

import collections
import contextvars
import logging
import os
import queue
import subprocess
import sys
import threading
from pathlib import Path

from . import wire
from .core import WorkerCore, fault

log = logging.getLogger("broadbox.runtime.worker")

CHANNELS = ("sandbox", "public", "evaluation")
_ROLE = {"sandbox": ("sandbox", "experiment"), "public": ("public", "none"), "evaluation": ("sandbox", "full")}


class InlineBackend:
    name = "inline"

    def __init__(self, sandbox_dir, task="default", variant="default"):
        self.core = WorkerCore(sandbox_dir, task, variant, role="all", access="full")

    def hello(self, channel="sandbox") -> dict:
        return wire.through_wire(self.core.hello())

    def call(self, channel, function, args, ctx, limit) -> dict:
        args, ctx = wire.through_wire(args), wire.through_wire(ctx)
        box: list = []
        run = contextvars.copy_context().run
        thread = threading.Thread(target=lambda: box.append(run(self.core.run, function, args, ctx)), daemon=True)
        thread.start()
        thread.join(limit)
        if thread.is_alive():
            return fault("timeout", f"`{function}` ran past its time limit of {limit:g} seconds (inline: the call "
                                    "could not be stopped and runs on in the background)")
        try:
            return wire.through_wire(box[0])
        except (TypeError, ValueError) as e:
            return fault("bad_return", str(e))

    def close(self) -> None:
        pass


class _Process:
    """One worker process and its two pipes."""

    def __init__(self, argv, env=None, cwd=None):
        self.proc = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                     text=True, encoding="utf-8", bufsize=1, env=env, cwd=cwd)
        self.replies: queue.Queue = queue.Queue()
        self.stderr_tail: collections.deque = collections.deque(maxlen=200)
        self._next = 0
        threading.Thread(target=self._read_out, daemon=True).start()
        threading.Thread(target=self._read_err, daemon=True).start()

    def _read_out(self):
        for line in self.proc.stdout:
            try:
                self.replies.put(wire.loads(line))
            except ValueError:
                self.stderr_tail.append("unreadable protocol line: " + line[:200])
        self.replies.put(None)

    def _read_err(self):
        for line in self.proc.stderr:
            self.stderr_tail.append(line.rstrip("\n"))
            log.debug("worker %s: %s", self.proc.pid, line.rstrip("\n"))

    def request(self, msg: dict, timeout: float) -> dict | None:
        self._next += 1
        msg = {**msg, "id": self._next}
        try:
            self.proc.stdin.write(wire.dumps(msg) + "\n")
            self.proc.stdin.flush()
        except (BrokenPipeError, OSError, ValueError):
            return None
        while True:
            try:
                reply = self.replies.get(timeout=timeout)
            except queue.Empty:
                return None
            if reply is None or reply.get("id") == self._next:
                return reply

    def alive(self) -> bool:
        return self.proc.poll() is None

    def stop(self) -> None:
        if self.alive():
            try:
                self.request({"op": "shutdown"}, 2)
            except Exception:  # noqa: BLE001
                pass
        if self.alive():
            self.proc.kill()
        try:
            self.proc.wait(5)
        except subprocess.TimeoutExpired:  # pragma: no cover
            pass
        for stream in (self.proc.stdin, self.proc.stdout, self.proc.stderr):
            try:
                stream.close()
            except Exception:  # noqa: BLE001
                pass


class WorkerBackend:
    """The sandbox worker as local subprocesses (no container)."""

    name = "worker"
    startup_seconds = 60.0
    grace_seconds = 5.0

    def __init__(self, sandbox_dir, task="default", variant="default", *, python=None, no_fork=False):
        self.sandbox_dir = Path(sandbox_dir).resolve()
        self.task, self.variant = task, variant
        self.python = python or sys.executable
        self.no_fork = no_fork
        self._procs: dict[str, _Process] = {}
        self.restarts = 0

    def argv(self, channel: str) -> list[str]:
        role, access = _ROLE[channel]
        argv = [self.python, "-m", "broadbox.runtime.worker", "--sandbox", str(self.sandbox_dir), "--task",
                self.task, "--variant", self.variant, "--role", role, "--access", access]
        return argv + (["--no-fork"] if self.no_fork else [])

    def _env(self):
        env = dict(os.environ)
        src = str(Path(__file__).resolve().parents[2])
        env["PYTHONPATH"] = src + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
        return env

    def _start(self, channel) -> _Process:
        return _Process(self.argv(channel), env=self._env(), cwd=str(self.sandbox_dir))

    def _proc(self, channel) -> _Process:
        proc = self._procs.get(channel)
        if proc is None or not proc.alive():
            if proc is not None:
                self.restarts += 1
            proc = self._procs[channel] = self._start(channel)
        return proc

    def hello(self, channel="sandbox") -> dict:
        proc = self._start(channel) if channel == "evaluation" else self._proc(channel)
        try:
            reply = proc.request({"op": "hello"}, self.startup_seconds)
        finally:
            if channel == "evaluation":
                proc.stop()
        if reply is None:
            return {"functions": [], "supplied": {}, "load_faults": {"worker": "\n".join(proc.stderr_tail)}}
        return {k: v for k, v in reply.items() if k not in ("id",)}

    def call(self, channel, function, args, ctx, limit) -> dict:
        if channel != "evaluation":
            return self._ask(self._proc(channel), channel, function, args, ctx, limit)
        proc = self._start(channel)
        try:
            return self._ask(proc, channel, function, args, ctx, limit, fresh=True)
        finally:
            proc.stop()

    def _ask(self, proc, channel, function, args, ctx, limit, fresh=False) -> dict:
        wait = limit + self.grace_seconds + (self.startup_seconds if fresh else 0)
        try:
            reply = proc.request({"op": "call", "function": function, "args": args, "context": ctx,
                                  "limit": limit}, wait)
        except (TypeError, ValueError) as e:
            return fault("bad_return", f"arguments are not JSON: {e}")
        if reply is None or "outcome" not in reply:
            tail = "\n".join(list(proc.stderr_tail)[-20:])
            if not fresh:
                proc.stop()
                self._procs.pop(channel, None)
            return fault("worker_lost", f"the sandbox worker did not answer `{function}`" + (f":\n{tail}" if tail
                                                                                                else ""))
        return reply["outcome"]

    def close(self) -> None:
        for proc in self._procs.values():
            proc.stop()
        self._procs.clear()


def make_backend(kind: str, sandbox_dir, task="default", variant="default", **options):
    if kind == "inline":
        return InlineBackend(sandbox_dir, task, variant)
    if kind == "worker":
        return WorkerBackend(sandbox_dir, task, variant, **options)
    if kind == "docker":
        from .docker import DockerBackend

        return DockerBackend(sandbox_dir, task, variant, **options)
    raise ValueError(f"unknown backend {kind!r}: use inline, worker or docker")
