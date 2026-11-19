"""One live box server per run (contract 7.5: the box server "is its only writer").

The run's queue, its caches and its judgement of which `running` row is stale all live in one process. Two box
servers on one run folder would each believe the other's experiment abandoned, release its reservation and
charge past the budget. So a box server holds an exclusive lock on `host/run.lock` for its whole lifetime. The
operating system releases it when the process ends, however it ends, so a crash never leaves a run locked.
"""

from __future__ import annotations

import json
import os
import socket
from pathlib import Path

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None
    import msvcrt

LOCK_FILE = "run.lock"


class RunLock:
    def __init__(self, run_dir):
        self.path = Path(run_dir) / "host" / LOCK_FILE
        self._file = None

    def acquire(self, at: str = "") -> bool:
        """Take the lock, or return False when another box server holds it. Never waits."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        f = open(self.path, "a+", encoding="utf-8")   # noqa: SIM115 - held open for the server's lifetime
        try:
            if fcntl is not None:
                # `flock` belongs to the open file, not to the process, so a second box server in this same
                # process is refused too.
                fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            else:
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            f.close()
            return False
        try:
            f.seek(0)
            f.truncate()
            f.write(json.dumps({"pid": os.getpid(), "host": socket.gethostname(), "since": at}) + "\n")
            f.flush()
        except OSError:
            pass   # who holds it is a courtesy; the lock itself is what matters
        self._file = f
        return True

    def holder(self) -> dict:
        """What the lock file says about who holds it: `pid`, `host`, `since`. Empty when unreadable."""
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    @property
    def held(self) -> bool:
        return self._file is not None

    def release(self) -> None:
        f, self._file = self._file, None
        if f is None:
            return
        try:
            if fcntl is not None:
                fcntl.flock(f.fileno(), fcntl.LOCK_UN)
            else:
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
        f.close()
