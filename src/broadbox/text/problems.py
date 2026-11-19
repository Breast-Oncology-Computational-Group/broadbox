"""Structured problems found in text an agent reads (tests B6, F1, F2)."""

from __future__ import annotations

from dataclasses import dataclass, field

HARD_FAILURE = "hard_failure"
FLAG = "flag"


@dataclass(frozen=True)
class TextProblem:
    """One problem in agent-visible text.

    `where` names the text: `instructions.md`, `instructions.md#Answer format`, `opening message`. `value` is
    what was found (a variable, a number, a tool name). `paths` lists the configuration entries a number equals.
    `start` is the character offset in that text, where one applies.
    """

    test: str
    severity: str
    where: str
    message: str
    value: str | None = None
    suggestion: str | None = None
    paths: tuple[str, ...] = field(default=())
    start: int | None = None

    def to_dict(self) -> dict:
        return {"test": self.test, "severity": self.severity, "where": self.where, "message": self.message,
                "value": self.value, "suggestion": self.suggestion, "paths": list(self.paths), "start": self.start}
