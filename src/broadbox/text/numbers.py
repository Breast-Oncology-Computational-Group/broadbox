"""Literal numbers in creator text, and the configured values they may equal (test F2)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from .problems import FLAG, TextProblem
from .variables import VARIABLE

# A number standing on its own: not part of a word ("A1", "H5"), a version ("1.2.3") or a variable.
_NUMBER = re.compile(r"(?<![\w.,])-?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?![\w]|[.,]\d)")
_SCHEMA_KEYS = ("request_schema", "report_schema", "notes_schema", "schema")
_SKIP_IN_SCHEMA = {"enum", "const", "description", "examples", "default"}


@dataclass(frozen=True)
class FoundNumber:
    text: str
    value: Decimal
    start: int
    end: int


def find_numbers(text: str) -> list[FoundNumber]:
    """Every literal number in `text`, outside `{{variables}}`."""
    masked = VARIABLE.sub(lambda m: " " * len(m.group(0)), text)
    out = []
    for m in _NUMBER.finditer(masked):
        raw = m.group(0)
        try:
            value = Decimal(raw.replace(",", ""))
        except InvalidOperation:
            continue
        out.append(FoundNumber(raw, value, m.start(), m.end()))
    return out


def configured_values(effective: dict) -> dict[Decimal, list[str]]:
    """Every number of an effective configuration by its value, with the paths that hold it.

    Values inside a schema's `enum` or `const` are allowed values, not configured quantities, and are left out,
    as are `check_notes` and a result's `range` (its bounds, such as -1, 0 and 1, would match any "0" or "1" in
    prose). Booleans are not numbers.
    """
    found: dict[Decimal, list[str]] = {}

    def walk(value, path, in_schema=False):
        if isinstance(value, bool) or value is None:
            return
        if isinstance(value, (int, Decimal, float)):
            d = Decimal(repr(value)) if isinstance(value, float) else Decimal(value)
            found.setdefault(d.normalize() if d else Decimal(0), []).append(path)
        elif isinstance(value, dict):
            for k, v in value.items():
                if k == "check_notes" or (in_schema and k in _SKIP_IN_SCHEMA) \
                        or (k == "range" and path.startswith("results[")):
                    continue
                walk(v, f"{path}.{k}" if path else k, in_schema or k in _SCHEMA_KEYS)
        elif isinstance(value, list):
            for i, v in enumerate(value):
                walk(v, f"{path}[{i}]", in_schema)

    walk(effective, "")
    return found


def _key(d: Decimal) -> Decimal:
    return d.normalize() if d else Decimal(0)


# Limits BroadBox itself states to the agent, compared even when the file leaves them at their default.
STATED_LIMITS = ("budget", "experiment.limit", "limits.run_minutes", "limits.report_bytes")


def _written(path: str, written) -> bool:
    for entry in written:
        if path == entry or path.startswith(entry + ".") or path.startswith(entry + "["):
            return True
    return False


def compared_values(variant, run_minutes=None) -> dict[Decimal, list[str]]:
    """The values test F2 compares with: every number under an entry the file wrote (`variant.written`), and
    the limits BroadBox states to the agent. A default the file did not write is never compared, so a "0" or
    "1" in prose does not match `experiment.minimum` or `experiment.price`."""
    out: dict[Decimal, list[str]] = {}
    for d, paths in configured_values(variant.effective).items():
        kept = [p for p in paths if _written(p, variant.written) or p in STATED_LIMITS]
        if kept:
            out[d] = kept
    if run_minutes is not None:
        out.setdefault(_key(Decimal(str(run_minutes))), []).append("limits.run_minutes")
    return out


def configured_number_flags(text: str, variants, *, where: str = "instructions.md",
                            run_minutes=None) -> list[TextProblem]:
    """Test F2, second part: a literal number in creator-written text that equals a value the creator wrote in
    `sandbox.json`, or a limit BroadBox states to the agent (budget, experiment limit, run minutes, report
    size), of any variant of the task, is a flag the creator may answer with a note. Other numbers are ignored.
    `run_minutes` is the runner's value, when known."""
    values: dict[Decimal, list[str]] = {}
    for v in variants:
        for d, paths in compared_values(v, run_minutes).items():
            for p in paths:
                label = f"{p} ({v.name})" if len(variants) > 1 else p
                if label not in values.setdefault(d, []):
                    values[d].append(label)
    out = []
    for n in find_numbers(text):
        paths = values.get(_key(n.value))
        if paths:
            shown = ", ".join(f"`{p}`" for p in paths[:4]) + (" and others" if len(paths) > 4 else "")
            out.append(TextProblem(
                "F2", FLAG, where,
                f"The number {n.text} in {where} equals the configured value of {shown}. Write it as a variable "
                f"such as `{{{{{_variable_for(paths[0])}}}}}`, so the text follows the configuration, or answer "
                "this flag with a note if the number is meant.",
                value=n.text, paths=tuple(paths), start=n.start))
    return out


def _variable_for(path: str) -> str:
    path = path.split(" (")[0]
    return {"budget": "budget", "experiment.limit": "experiment_limit"}.get(path, path)
