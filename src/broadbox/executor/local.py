"""The `local` executor: the driver as a plain subprocess on this computer (contract 8.7 describes only the
container; this backend is the starter's addition).

It has no isolation: the program runs as the server's user, can read any file that user can and can reach the
network. It is for `check` and for a creator's own runs (`purpose: creator_local`); the box server refuses it
for any other run (`server/programs.py`). Limits: the driver's own wall clock and CPU-time limit, and memory
measured after the fact from the peak resident size (macOS cannot hold a process to a memory limit). Every
request runs in a fresh folder with a fresh copy of the program.
"""

from __future__ import annotations

import collections
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from . import core
from .core import Executor, Job, Policy, Raw

STREAM_CHUNK = 1 << 20


def thread_env(cpus) -> dict:
    n = str(max(1, int(cpus)))
    return {k: n for k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS")}


def read_capped(stream, cap: int, out: dict) -> None:
    """Read a stream to its end, keeping at most `cap` bytes; `out["over"]` is set when there was more."""
    chunks, size = [], 0
    for chunk in iter(lambda: stream.read(STREAM_CHUNK), b""):
        size += len(chunk)
        if size <= cap:
            chunks.append(chunk)
        else:
            out["over"] = True
    out["data"] = b"".join(chunks)


def read_tail(stream, out: dict, keep: int = 64 * 1024) -> None:
    tail: collections.deque = collections.deque()
    size = 0
    for chunk in iter(lambda: stream.read(STREAM_CHUNK), b""):
        tail.append(chunk)
        size += len(chunk)
        while size - len(tail[0]) > keep:
            size -= len(tail.popleft())
    out["text"] = b"".join(tail)[-keep:].decode("utf-8", "replace")


class LocalExecutor(Executor):
    name = "local"
    isolation = "none"

    def __init__(self, policy: Policy, python: str | None = None):
        super().__init__(policy)
        self.python = python or sys.executable

    def describe(self) -> dict:
        return {"backend": self.name, "isolation": self.isolation, "python": self.python,
                "python_version": sys.version.split()[0]}

    def _attempt(self, job: Job) -> Raw:
        work = Path(tempfile.mkdtemp(prefix="broadbox-exec-"))
        try:
            program = work / "work" / "submission" / job.folder
            shutil.copytree(job.program, program)
            if job.lab is not None:
                (work / "work" / "lab").symlink_to(Path(job.lab).resolve(), target_is_directory=True)
            tmp = work / "tmp"
            tmp.mkdir()
            call = work / "call.json"
            call.write_text(json.dumps(job.call(str(program), self.policy)), encoding="utf-8")
            env = {"PATH": "/usr/bin:/bin", "HOME": str(tmp), "TMPDIR": str(tmp), "LANG": "C.UTF-8",
                   "PYTHONDONTWRITEBYTECODE": "1", "PYTHONHASHSEED": "0", "PYTHONNOUSERSITE": "1",
                   "MPLBACKEND": "Agg", "MPLCONFIGDIR": str(tmp), **thread_env(self.policy.cpus)}
            return self._run([self.python, "-s", str(core.DRIVER), str(call)], env, str(work))
        finally:
            shutil.rmtree(work, ignore_errors=True)

    def _run(self, argv, env, cwd) -> Raw:
        start = time.monotonic()
        proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                env=env, cwd=cwd, start_new_session=True)
        out: dict = {}
        err: dict = {}
        readers = [threading.Thread(target=read_capped, args=(proc.stdout, self.policy.output_bytes
                                                              + core.HEAD_BYTES * 2, out), daemon=True),
                   threading.Thread(target=read_tail, args=(proc.stderr, err), daemon=True)]
        for t in readers:
            t.start()
        deadline = start + float(self.policy.wall_seconds) + core.GRACE_SECONDS
        killed = False
        while True:
            pid, wstatus, usage = os.wait4(proc.pid, os.WNOHANG)
            if pid:
                break
            if time.monotonic() >= deadline:
                killed = True
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except OSError:
                    pass
                _, wstatus, usage = os.wait4(proc.pid, 0)
                break
            time.sleep(0.02)
        proc.returncode = os.waitstatus_to_exitcode(wstatus)
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            pass
        for t in readers:
            t.join(10)
        peak = usage.ru_maxrss * (1 if sys.platform == "darwin" else 1024)
        return Raw(stdout=out.get("data", b""), over_cap=bool(out.get("over")), stderr_tail=err.get("text", ""),
                   exit_code=proc.returncode, killed_at_wall=killed, seconds=time.monotonic() - start,
                   peak_rss_bytes=peak or None)
