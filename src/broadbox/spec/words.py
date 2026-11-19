"""Small helpers for plain text: exact numbers and lists in words. `broadbox.text` uses them too."""

from __future__ import annotations

from decimal import Decimal


def format_number(value) -> str:
    """A number written exactly, in plain decimal form: 60, 0.01, 1.5, 0.0000001. Never a float artefact.

    A float is read through its shortest repr, so 0.1 stays 0.1. Booleans are not numbers here.
    """
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        value = Decimal(repr(value))
    if not isinstance(value, Decimal):
        value = Decimal(str(value))
    if value.is_zero():
        return "0"
    text = format(value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text


def join_and(items, word: str = "and") -> str:
    """"a", "a and b", "a, b and c"."""
    items = [str(i) for i in items]
    if not items:
        return ""
    if len(items) == 1:
        return items[0]
    return ", ".join(items[:-1]) + f" {word} " + items[-1]


def plural(n, one: str, many: str | None = None) -> str:
    return f"{format_number(n)} {one if n == 1 else (many or one + 's')}"
