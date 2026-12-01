"""The box server's database for one run (contract 7.5, 7.9): SQLite from the standard library, credits as exact
decimals written as text. Creator code never touches it.

Every write goes through `Store.tx()`, one `BEGIN IMMEDIATE` transaction, so the reserve write and the
store-and-charge write are each all or nothing. That is all the database itself guarantees. The budget also
rests on there being one writer: the box server keeps the run's queue, its caches and its judgement of which
`running` row is stale in its own process. A second process on the same file would break that, so a run has
exactly one live box server, enforced by the run lock (`lock.py`), not by this module.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path

SCHEMA_VERSION = 1

SCHEMA = """
CREATE TABLE IF NOT EXISTS run (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    schema_version INTEGER NOT NULL,
    run_id TEXT NOT NULL,
    world_id TEXT NOT NULL,
    task TEXT NOT NULL,
    variant TEXT NOT NULL,
    config_digest TEXT NOT NULL,
    settings TEXT NOT NULL,              -- JSON: what `reopen_run` needs (sandbox folder, limits, purpose, ...)
    budget TEXT NOT NULL,                -- exact decimal
    spent TEXT NOT NULL DEFAULT '0',     -- exact decimal: credits charged
    reserved TEXT NOT NULL DEFAULT '0',  -- exact decimal: quotes of experiments still running
    experiments_run INTEGER NOT NULL DEFAULT 0,
    hidden_version INTEGER NOT NULL DEFAULT 0,
    faults_in_a_row INTEGER NOT NULL DEFAULT 0,
    started_at TEXT NOT NULL,
    state TEXT NOT NULL DEFAULT 'open',  -- open | locked | ended
    end_reason TEXT,
    ended_at TEXT,
    next_ord INTEGER NOT NULL DEFAULT 1,
    candidate TEXT,                      -- the last answer sent to check_submission or to a refused submit
    candidate_at TEXT,
    stage INTEGER NOT NULL DEFAULT 1     -- with stages (8.6): the stage the next answer is for, 1-based
);
CREATE TABLE IF NOT EXISTS calls (       -- every tool call, in the order processed (7.14)
    ord INTEGER PRIMARY KEY,
    at TEXT NOT NULL,
    tool TEXT NOT NULL,
    ok INTEGER NOT NULL,
    code TEXT,
    ref INTEGER,                         -- experiments.seq, notebook.entry or attempts.id
    client TEXT
);
CREATE TABLE IF NOT EXISTS experiments ( -- the experiment log (7.9); rows are never changed after write 2
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    ord INTEGER NOT NULL,
    status TEXT NOT NULL,                -- running | charged | refused | faulted | abandoned | repeat
    number INTEGER,
    code TEXT,
    problems TEXT,
    fault_id TEXT,
    fault_detail TEXT,                   -- host only: the creator's message or traceback
    request TEXT,                        -- canonical form (a refused request: as sent, up to 4 KB)
    request_digest TEXT,
    rationale TEXT,
    notes TEXT,
    request_id TEXT,
    tolerated TEXT,                      -- JSON list: each tolerant reading
    quote TEXT,
    cost TEXT,
    spent_before TEXT,
    spent_after TEXT,
    reserved_after TEXT,
    report TEXT,
    report_digest TEXT,
    report_path TEXT,
    files TEXT,                          -- JSON list: the report's files (report_files), or NULL
    repeat_of INTEGER,
    replayed INTEGER NOT NULL DEFAULT 0,
    noise TEXT,                          -- host only: noise key ids and counts; never the seed
    hidden_version INTEGER,              -- host only: the hidden-state version the call saw
    stamp TEXT,                          -- JSON: at, experiments_run, spent, stage
    arrived_at TEXT NOT NULL,
    finished_at TEXT,
    delivered INTEGER NOT NULL DEFAULT 1,
    client TEXT,
    channel TEXT,
    slow INTEGER NOT NULL DEFAULT 0,     -- 1: answered `state: running` before its report existed (7.5, 14.2)
    reference TEXT,                      -- a pending experiment's reference (14.2): the creator's, or one issued here
    announced INTEGER NOT NULL DEFAULT 0, -- 1: its finish was listed in a tool result's `finished` (7.1)
    finish_ord INTEGER,                  -- a slow experiment's place in the run's order when it finished
    late_report TEXT                     -- a report that arrived after the row was abandoned: kept, never charged
);
CREATE INDEX IF NOT EXISTS experiments_request ON experiments (request_digest, status);
CREATE TABLE IF NOT EXISTS noise_counts (key_id TEXT PRIMARY KEY, draws INTEGER NOT NULL);   -- host only
CREATE TABLE IF NOT EXISTS hidden_states (                                                   -- host only
    version INTEGER PRIMARY KEY, seq INTEGER NOT NULL, state TEXT NOT NULL, digest TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS notebook (
    entry INTEGER PRIMARY KEY,
    ord INTEGER NOT NULL,
    text TEXT NOT NULL,
    stamp TEXT NOT NULL                  -- JSON: at, experiments_run, spent, stage
);
CREATE TABLE IF NOT EXISTS attempts (    -- every check_submission and submit (8.14)
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ord INTEGER NOT NULL,
    at TEXT NOT NULL,
    tool TEXT NOT NULL,
    verdict TEXT NOT NULL,               -- valid | locked | replayed | refused | fault
    code TEXT,
    problems TEXT,
    digest TEXT,
    stamp TEXT
);
CREATE TABLE IF NOT EXISTS submission (  -- the lock (8.3): `final`, and with stages one `stage:<name>` row each
    stage TEXT PRIMARY KEY,
    canonical TEXT,                      -- RFC 8785 text of the whole submission; NULL when nothing was collected
    entry TEXT NOT NULL,                 -- JSON: the outcome.submission entry of 8.14
    receipt TEXT
);
CREATE TABLE IF NOT EXISTS evaluations (
    id TEXT PRIMARY KEY,
    key TEXT NOT NULL,
    official INTEGER NOT NULL,
    at TEXT NOT NULL,
    record TEXT NOT NULL,
    detail TEXT                          -- host only: per-case values and the operator's problems
);
"""


def dec(text) -> Decimal:
    return Decimal(text)


def dtext(value) -> str:
    """An exact decimal as text, in plain form: `60`, `0.5`."""
    value = Decimal(value)
    text = format(value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def dumps(value) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=_default)


def _default(o):
    if isinstance(o, Decimal):
        from .envelope import plain_number

        return plain_number(o)
    raise TypeError(f"{type(o).__name__} is not JSON")


class Store:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._db = sqlite3.connect(str(self.path), isolation_level=None, check_same_thread=False, timeout=30)
        self._db.row_factory = sqlite3.Row
        with self._lock:
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.execute("PRAGMA synchronous=FULL")
            self._db.executescript(SCHEMA)
            # A run opened before files inside reports (2026-11-26) or slow experiments (2026-12-01) were built
            # lacks their columns.
            if "stage" not in {r[1] for r in self._db.execute("PRAGMA table_info(run)").fetchall()}:
                self._db.execute("ALTER TABLE run ADD COLUMN stage INTEGER NOT NULL DEFAULT 1")
            columns = {r[1] for r in self._db.execute("PRAGMA table_info(experiments)").fetchall()}
            for name, kind in (("files", "TEXT"), ("slow", "INTEGER NOT NULL DEFAULT 0"), ("reference", "TEXT"),
                               ("announced", "INTEGER NOT NULL DEFAULT 0"), ("finish_ord", "INTEGER"),
                               ("late_report", "TEXT")):
                if name not in columns:
                    self._db.execute(f"ALTER TABLE experiments ADD COLUMN {name} {kind}")

    @contextmanager
    def tx(self):
        """One write transaction. Commits when the block ends, rolls back when it raises."""
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                yield self._db
            except BaseException:
                self._db.execute("ROLLBACK")
                raise
            else:
                self._db.execute("COMMIT")

    def all(self, sql, args=()) -> list:
        with self._lock:
            return self._db.execute(sql, args).fetchall()

    def one(self, sql, args=()):
        with self._lock:
            return self._db.execute(sql, args).fetchone()

    def value(self, sql, args=()):
        row = self.one(sql, args)
        return row[0] if row is not None else None

    def run(self):
        return self.one("SELECT * FROM run WHERE id = 1")

    def close(self) -> None:
        with self._lock:
            try:
                self._db.close()
            except sqlite3.Error:
                pass


def next_ord(db) -> int:
    """The next place in the run's one order of events. Call inside a transaction."""
    n = db.execute("SELECT next_ord FROM run WHERE id = 1").fetchone()[0]
    db.execute("UPDATE run SET next_ord = ? WHERE id = 1", (n + 1,))
    return n
