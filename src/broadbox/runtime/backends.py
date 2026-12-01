"""Three ways to reach creator code, behind one interface (contract 6.1, 7.5, 13.1).

- `inline`: the same process. What `check` quick mode uses. A call that runs past its limit is reported as a
  timeout, but its thread cannot be stopped and runs on in the background.
- `worker`: the sandbox worker as a local subprocess: the same protocol as in the container, real kills at the
  time limit, no container.
- `docker`: the same worker inside the sandbox's image (`docker.py`). Run on Linux arm64 only; the build
  machine has no Docker.

The `worker` and `docker` backends take `gpus` (`all`, `1`, `device=0`): the `sandbox` and `evaluation` channels
then run each call inside the worker's own process (`--in-process`), and `docker` passes `--gpus` to
`docker run`. A worker in the default `fork` mode runs several calls side by side; requests carry ids and replies
may come back in any order.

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
    """One worker process and its two pipes. Several threads may wait on it at once: each request has its own id
    and its own reply slot, so replies may come back in any order (slow experiments run side by side)."""

    def __init__(self, argv, env=None, cwd=None):
        self.proc = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                     text=True, encoding="utf-8", bufsize=1, env=env, cwd=cwd)
        self.stderr_tail: collections.deque = collections.deque(maxlen=200)
        self._next = 0
        self._lock = threading.Lock()
        self._waiters: dict[int, queue.Queue] = {}
        self._closed = False
        # Set once the worker has answered `hello` (it imported the sandbox): a call waits for it, so a model that
        # loads at import never eats into the call's own time limit.
        self.ready = threading.Event()
        threading.Thread(target=self._read_out, daemon=True).start()
        threading.Thread(target=self._read_err, daemon=True).start()

    def _read_out(self):
        for line in self.proc.stdout:
            try:
                reply = wire.loads(line)
            except ValueError:
                self.stderr_tail.append("unreadable protocol line: " + line[:200])
                continue
            mid = reply.get("id") if isinstance(reply, dict) else None
            with self._lock:
                slot = self._waiters.get(mid)
            if slot is not None:
                slot.put(reply)
        with self._lock:
            self._closed = True
            slots = list(self._waiters.values())
        for slot in slots:
            slot.put(None)

    def _read_err(self):
        for line in self.proc.stderr:
            self.stderr_tail.append(line.rstrip("\n"))
            log.debug("worker %s: %s", self.proc.pid, line.rstrip("\n"))

    def request(self, msg: dict, timeout: float) -> dict | None:
        """Send one request and wait for its reply. None when the worker is gone or `timeout` passes."""
        slot: queue.Queue = queue.Queue(maxsize=1)
        with self._lock:
            if self._closed:
                return None
            self._next += 1
            mid = self._next
            self._waiters[mid] = slot
            try:
                self.proc.stdin.write(wire.dumps({**msg, "id": mid}) + "\n")
                self.proc.stdin.flush()
            except (BrokenPipeError, OSError, ValueError):
                self._waiters.pop(mid, None)
                return None
        try:
            return slot.get(timeout=timeout)
        except queue.Empty:
            return None
        finally:
            with self._lock:
                self._waiters.pop(mid, None)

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

    def __init__(self, sandbox_dir, task="default", variant="default", *, python=None, no_fork=False, gpus=None,
                 startup_seconds=None):
        self.sandbox_dir = Path(sandbox_dir).resolve()
        self.task, self.variant = task, variant
        self.python = python or sys.executable
        self.no_fork = no_fork
        self.gpus = gpus or None
        # How long a worker may take to import the sandbox (a model loaded at import can take minutes): the
        # argument, else BROADBOX_STARTUP_SECONDS, else 60 seconds.
        self.startup_seconds = float(startup_seconds or os.environ.get("BROADBOX_STARTUP_SECONDS")
                                     or type(self).startup_seconds)
        self._procs: dict[str, _Process] = {}
        self._start_lock = threading.Lock()
        # One call at a time per channel that runs calls in the worker's own process (a GPU): the worker could
        # only queue them, and a call's time limit would run out while it waited (code review, 2026-12-01).
        self._serial = {c: threading.Lock() for c in CHANNELS}
        self.restarts = 0

    def worker_flags(self, channel: str) -> list[str]:
        """How the worker runs its calls. With a GPU, the channels that hold the model (`sandbox`, `evaluation`)
        run each call in the worker's own process: a CUDA context does not survive a fork."""
        if self.gpus and channel != "public":
            return ["--in-process"]
        return ["--no-fork"] if self.no_fork else []

    def argv(self, channel: str) -> list[str]:
        role, access = _ROLE[channel]
        argv = [self.python, "-m", "broadbox.runtime.worker", "--sandbox", str(self.sandbox_dir), "--task",
                self.task, "--variant", self.variant, "--role", role, "--access", access]
        return argv + self.worker_flags(channel)

    def _env(self):
        env = dict(os.environ)
        src = str(Path(__file__).resolve().parents[2])
        env["PYTHONPATH"] = src + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
        return env

    def _start(self, channel) -> _Process:
        return _Process(self.argv(channel), env=self._env(), cwd=str(self.sandbox_dir))

    def _proc(self, channel, warm=True) -> _Process:
        """The channel's worker, started when there is none. A worker this call starts (a replacement after a
        restart included) first answers `hello` within `startup_seconds`, so importing the sandbox never counts
        against a call's own limit; a call that finds a worker still starting waits for it as long."""
        started = False
        with self._start_lock:
            proc = self._procs.get(channel)
            if proc is None or not proc.alive():
                if proc is not None:
                    self.restarts += 1
                proc = self._procs[channel] = self._start(channel)
                started = True
        if warm:
            if started:
                proc.request({"op": "hello"}, self.startup_seconds)
                proc.ready.set()
            else:
                proc.ready.wait(self.startup_seconds)
        return proc

    def hello(self, channel="sandbox") -> dict:
        proc = self._start(channel) if channel == "evaluation" else self._proc(channel, warm=False)
        try:
            reply = proc.request({"op": "hello"}, self.startup_seconds)
        finally:
            proc.ready.set()
            if channel == "evaluation":
                proc.stop()
        if reply is None:
            return {"functions": [], "supplied": {}, "load_faults": {"worker": "\n".join(proc.stderr_tail)}}
        return {k: v for k, v in reply.items() if k not in ("id",)}

    def _in_process(self, channel) -> bool:
        return "--in-process" in self.worker_flags(channel)

    def call(self, channel, function, args, ctx, limit) -> dict:
        if channel != "evaluation":
            if self._in_process(channel):
                with self._serial[channel]:
                    return self._ask(self._proc(channel), channel, function, args, ctx, limit)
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
                self._retire(channel, proc)
            return fault("worker_lost", f"the sandbox worker did not answer `{function}`" + (f":\n{tail}" if tail
                                                                                                else ""))
        if reply.get("exiting") and not fresh:
            # An in-process worker exits after a call runs past its limit: the next call starts a fresh one.
            self._retire(channel, proc)
        return reply["outcome"]

    def _retire(self, channel, proc) -> None:
        with self._start_lock:
            if self._procs.get(channel) is proc:
                self._procs.pop(channel, None)
                self.restarts += 1
        proc.stop()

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
