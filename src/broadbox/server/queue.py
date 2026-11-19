"""The per-run queue (contract 7.5 step 2, 7.8): calls of one run are processed one at a time, in arrival
order; at most 32 may wait, and a call beyond that is turned away (`busy`)."""

from __future__ import annotations

import threading
from collections import deque


class RunQueue:
    def __init__(self, limit: int):
        self.limit = limit
        self._cond = threading.Condition()
        self._waiting: deque = deque()
        self._held = False

    def enter(self, wait: bool = False) -> bool:
        """Wait for this call's turn. False when the waiting line is full; `wait=True` is for the host's own
        calls (ending a run), which always get a place."""
        with self._cond:
            if not self._held and not self._waiting:
                self._held = True
                return True
            if len(self._waiting) >= self.limit and not wait:
                return False
            ticket = object()
            self._waiting.append(ticket)
            while self._held or self._waiting[0] is not ticket:
                self._cond.wait()
            self._waiting.popleft()
            self._held = True
            return True

    def leave(self) -> None:
        with self._cond:
            self._held = False
            self._cond.notify_all()

    @property
    def waiting(self) -> int:
        with self._cond:
            return len(self._waiting)
