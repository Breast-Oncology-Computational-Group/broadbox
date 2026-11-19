"""Reading a recorded table, and the one text form of a key value (5.8, "Keys")."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path

from broadbox.config.canonical import _number as _canonical_number


@dataclass(frozen=True)
class Table:
    columns: tuple[str, ...]
    rows: tuple[dict, ...]


def read_table(path) -> Table:
    """A CSV file with a header row, one row per measurement. Cells are kept as text, stripped."""
    with Path(path).open(newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        columns = tuple(c.strip() for c in (reader.fieldnames or ()))
        rows = []
        for raw in reader:
            rows.append({c.strip(): (v or "").strip() for c, v in raw.items() if c is not None})
    return Table(columns, tuple(rows))


def as_decimal(value) -> Decimal | None:
    """The exact number a value holds, or None. Text is read as a decimal; a float by its shortest form."""
    if isinstance(value, bool):
        return None
    if isinstance(value, Decimal):
        return value if value.is_finite() else None
    if isinstance(value, int):
        return Decimal(value)
    if isinstance(value, float):
        return Decimal(repr(value)) if value == value and abs(value) != float("inf") else None
    if isinstance(value, str):
        try:
            d = Decimal(value.strip())
        except (InvalidOperation, ValueError):
            return None
        return d if d.is_finite() else None
    return None


def number_text(d: Decimal) -> str:
    """The shortest decimal form of a number: `1`, `0.01`, `30` (the canonical JSON form)."""
    return _canonical_number(d)


def json_number(d: Decimal):
    """A number as it appears in a request schema and a public list: `int` when whole, `Decimal` otherwise."""
    text = number_text(d)
    if "." not in text and "e" not in text:
        return int(text)
    return Decimal(text)


def key_text(value, numeric: bool) -> str | None:
    """The text form of one key value: the shortest decimal form for a numeric column, the text otherwise.

    This is the form of answer keys (`{"Compound 17": {"0.01": ...}}`) and of the cells of the table.
    """
    if numeric:
        d = as_decimal(value)
        return number_text(d) if d is not None else None
    return value if isinstance(value, str) else None


def sort_key(text: str, numeric: bool):
    return (Decimal(text), text) if numeric else (0, text)
