"""Structured problems found while reading `sandbox.json`."""

from __future__ import annotations

import difflib
from dataclasses import dataclass
from typing import Iterable

HARD_FAILURE = "hard_failure"

NOT_AVAILABLE = "this entry is not available in this version"

# Problem kinds. `check` groups and shows problems by kind.
UNREADABLE = "unreadable"
MALFORMED_JSON = "malformed_json"
WRONG_TYPE = "wrong_type"
UNKNOWN_ENTRY = "unknown_entry"
UNKNOWN_VALUE = "unknown_value"
DUPLICATE_ENTRY = "duplicate_entry"
MISSING_ENTRY = "missing_entry"
INVALID_VALUE = "invalid_value"
CONTRADICTION = "contradiction"
NOT_AVAILABLE_KIND = "not_available"
OVERRIDE_NOT_ALLOWED = "override_not_allowed"
MISPLACED_ENTRY = "misplaced_entry"
SCHEMA_KEYWORD = "schema_keyword"

KINDS = (
    UNREADABLE, MALFORMED_JSON, WRONG_TYPE, UNKNOWN_ENTRY, UNKNOWN_VALUE, DUPLICATE_ENTRY, MISSING_ENTRY,
    INVALID_VALUE, CONTRADICTION, NOT_AVAILABLE_KIND, OVERRIDE_NOT_ALLOWED, MISPLACED_ENTRY, SCHEMA_KEYWORD,
)


@dataclass(frozen=True)
class Problem:
    """One defect of the configuration.

    `path` is the JSON path of the entry as written in the file (`results[1].measure`,
    `variants[0].experiment.limit`), or `$` for the file as a whole. `test` is the contract's test id
    (H5, H4, B6) where one applies. `suggestion` is the likely intended spelling for an unknown entry or
    value.
    """

    kind: str
    path: str
    message: str
    test: str | None = "H5"
    suggestion: str | None = None
    severity: str = HARD_FAILURE

    def to_dict(self) -> dict:
        return {
            "kind": self.kind, "severity": self.severity, "test": self.test, "path": self.path,
            "message": self.message, "suggestion": self.suggestion,
        }


def suggest(word: str, candidates: Iterable[str]) -> str | None:
    matches = difflib.get_close_matches(word, sorted(set(candidates)), n=1, cutoff=0.6)
    return matches[0] if matches else None


def dedupe(problems: Iterable[Problem]) -> list[Problem]:
    seen = set()
    out = []
    for p in problems:
        key = (p.kind, p.path, p.message)
        if key not in seen:
            seen.add(key)
            out.append(p)
    return out
