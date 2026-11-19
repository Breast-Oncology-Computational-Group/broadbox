"""Time for a run. The box server reads it from an injectable clock so tests never sleep."""

from __future__ import annotations

import threading
from datetime import datetime, timedelta, timezone


def stamp(moment: datetime) -> str:
    """A server time as records write it: `2026-12-01T15:02:11Z`."""
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_stamp(text: str) -> datetime:
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


class SystemClock:
    def now(self) -> datetime:
        return datetime.now(timezone.utc)


class ManualClock:
    """A clock that moves only when told to."""

    def __init__(self, start: datetime | None = None):
        self._now = start or datetime(2026, 12, 1, 15, 0, 0, tzinfo=timezone.utc)
        self._lock = threading.Lock()

    def now(self) -> datetime:
        with self._lock:
            return self._now

    def advance(self, *, minutes: float = 0, seconds: float = 0) -> None:
        with self._lock:
            self._now += timedelta(minutes=minutes, seconds=seconds)
