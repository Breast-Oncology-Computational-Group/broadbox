"""Structured problems that the specification tests report."""

from __future__ import annotations

from dataclasses import dataclass

HARD_FAILURE = "hard_failure"
FLAG = "flag"

SPEC_FILE = "SPECIFICATION.md"
HIDDEN_FILE = "private/HIDDEN.md"


@dataclass(frozen=True)
class SpecProblem:
    """One problem with a specification, or one disagreement between it and `sandbox.json`.

    `line` is the template's id (A2, B1, A4.known). `line_number` counts from 1 in `file`. `entry` is the
    `sandbox.json` path as the file wrote it (`budget`, `variants[1].budget`), or the entry path when the file
    does not write it. For a disagreement, `spec_value` and `config_value` hold both values in words.
    """

    test: str
    severity: str
    line: str | None
    label: str | None
    line_number: int | None
    message: str
    variant: str | None = None
    entry: str | None = None
    spec_value: str | None = None
    config_value: str | None = None
    expected: str | None = None
    file: str = SPEC_FILE

    def to_dict(self) -> dict:
        return {
            "test": self.test, "severity": self.severity, "file": self.file, "line": self.line,
            "label": self.label, "line_number": self.line_number, "variant": self.variant, "entry": self.entry,
            "spec_value": self.spec_value, "config_value": self.config_value, "expected": self.expected,
            "message": self.message,
        }
