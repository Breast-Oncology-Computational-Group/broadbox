"""Exact-decimal JSON reading, canonical JSON writing and digests.

Reading keeps every number exact: whole numbers become `int`, every other number becomes `decimal.Decimal`,
parsed from the JSON text and never through `float`.

Writing follows RFC 8785 (JSON Canonicalization Scheme): keys sorted by UTF-16 code units, no whitespace, the
RFC's string escapes, and numbers in the ECMAScript form (`0.5`, `1000`, `1e-7`, `1e+21`). One deliberate
difference: RFC 8785 rounds every number to an IEEE double first; here a `Decimal` is written exactly. The two
agree for every number that survives a round trip through a double, which covers every number a sandbox writes
in practice, and an exact form can never make two different credit amounts share a digest.
"""

from __future__ import annotations

import hashlib
import json
from decimal import Decimal


class JsonObject(dict):
    """A parsed JSON object that remembers keys written more than once."""

    duplicates: tuple[str, ...] = ()


def _pairs(pairs):
    obj = JsonObject()
    dups = []
    for key, value in pairs:
        if key in obj:
            dups.append(key)
        obj[key] = value
    if dups:
        obj.duplicates = tuple(dups)
    return obj


def _reject_constant(name):
    raise ValueError(f"{name} is not a JSON number; write a finite number")


def parse_json(text: str):
    """Parse JSON text with exact numbers. Raises `ValueError` (or `json.JSONDecodeError`) on bad input."""
    return json.loads(text, parse_float=Decimal, parse_constant=_reject_constant, object_pairs_hook=_pairs)


def _number(d: Decimal) -> str:
    if not d.is_finite():
        raise ValueError("a non-finite number has no JSON form")
    if d.is_zero():
        return "0"
    sign, digits, exp = d.as_tuple()
    digits = list(digits)
    while len(digits) > 1 and digits[-1] == 0:
        digits.pop()
        exp += 1
    k = len(digits)
    n = exp + k
    s = "".join(map(str, digits))
    if k <= n <= 21:
        out = s + "0" * (n - k)
    elif 0 < n <= 21:
        out = s[:n] + "." + s[n:]
    elif -6 < n <= 0:
        out = "0." + "0" * (-n) + s
    else:
        e = n - 1
        mant = s if k == 1 else s[0] + "." + s[1:]
        out = f"{mant}e{'+' if e >= 0 else '-'}{abs(e)}"
    return ("-" if sign else "") + out


def _write(value, out: list[str]) -> None:
    if value is None:
        out.append("null")
    elif value is True:
        out.append("true")
    elif value is False:
        out.append("false")
    elif isinstance(value, int):
        out.append(str(value))
    elif isinstance(value, Decimal):
        out.append(_number(value))
    elif isinstance(value, float):
        out.append(_number(Decimal(repr(value))))
    elif isinstance(value, str):
        out.append(json.dumps(value, ensure_ascii=False))
    elif isinstance(value, dict):
        out.append("{")
        for i, key in enumerate(sorted(value, key=lambda k: k.encode("utf-16-be"))):
            if not isinstance(key, str):
                raise TypeError("JSON object keys must be text")
            if i:
                out.append(",")
            out.append(json.dumps(key, ensure_ascii=False))
            out.append(":")
            _write(value[key], out)
        out.append("}")
    elif isinstance(value, (list, tuple)):
        out.append("[")
        for i, item in enumerate(value):
            if i:
                out.append(",")
            _write(item, out)
        out.append("]")
    else:
        raise TypeError(f"{type(value).__name__} has no JSON form")


def canonical_json(value) -> str:
    """The canonical JSON text of a value made of dicts, lists, text, bools, None, ints and Decimals."""
    out: list[str] = []
    _write(value, out)
    return "".join(out)


def digest(value) -> str:
    """`sha256:<hex>` over the UTF-8 bytes of the canonical JSON form (contract section 11)."""
    return "sha256:" + hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()
