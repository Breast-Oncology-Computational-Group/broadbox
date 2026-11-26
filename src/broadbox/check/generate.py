"""Values generated from a JSON Schema: valid requests for tests A3 and A10 and for the random `request`
answers of contract 13.5, and the number of different requests a format allows.

Only the keywords the request format may use (contract 5.4) are read. Everything drawn comes from the generator
passed in, so the same policy seed gives the same requests.
"""

from __future__ import annotations

import math
import string
from decimal import Decimal

from broadbox.config import canonical_json
from broadbox.server.reading import exact
from broadbox.text import schema_problems

MAX_TRIES = 40


class CannotGenerate(Exception):
    """The schema has a part no value can be generated for (a `pattern`, or an empty list of options)."""


def _plain_number(value):
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    return value


def _number(schema, rng, integer: bool):
    lo, hi = schema.get("minimum"), schema.get("maximum")
    xlo, xhi = schema.get("exclusiveMinimum"), schema.get("exclusiveMaximum")
    step = schema.get("multipleOf")
    lo = float(lo if lo is not None else (xlo if xlo is not None else 0))
    hi = float(hi if hi is not None else (xhi if xhi is not None else lo + 10))
    if step:
        step = float(step)
        first, last = math.ceil(lo / step - 1e-9), math.floor(hi / step + 1e-9)
        if xlo is not None and abs(first * step - float(xlo)) < 1e-12:
            first += 1
        if xhi is not None and abs(last * step - float(xhi)) < 1e-12:
            last -= 1
        if last < first:
            raise CannotGenerate("no multiple of the step lies in the range")
        value = float(Decimal(str(int(rng.integers(first, last + 1)))) * Decimal(str(schema["multipleOf"])))
        return int(value) if integer or value == int(value) else value
    if integer:
        first, last = math.ceil(lo), math.floor(hi)
        if xlo is not None and first == xlo:
            first += 1
        if xhi is not None and last == xhi:
            last -= 1
        if last < first:
            raise CannotGenerate("no whole number lies in the range")
        return int(rng.integers(first, last + 1))
    value = float(rng.uniform(lo, hi))
    if (xlo is not None and value <= float(xlo)) or (xhi is not None and value >= float(xhi)):
        value = (lo + hi) / 2
    return round(value, 6)


def generate(schema, rng, depth: int = 0):
    """One value that satisfies `schema`. Raises `CannotGenerate` where no value can be built."""
    if not isinstance(schema, dict) or depth > 12:
        return None
    if "const" in schema:
        return _plain_number(schema["const"])
    if "enum" in schema:
        options = schema["enum"]
        if not options:
            raise CannotGenerate("an `enum` with no value")
        return _plain_number(options[int(rng.integers(len(options)))])
    for key in ("oneOf", "anyOf"):
        if schema.get(key):
            options = schema[key]
            return generate(options[int(rng.integers(len(options)))], rng, depth + 1)
    kind = schema.get("type")
    if isinstance(kind, list):
        kind = kind[0] if kind else None
    if kind is None:
        kind = "object" if "properties" in schema else "array" if "items" in schema else None
    if kind == "object":
        out = {}
        required = set(schema.get("required", ()))
        for name, sub in (schema.get("properties") or {}).items():
            if name in required or rng.random() < 0.5:
                out[name] = generate(sub, rng, depth + 1)
        return out
    if kind == "array":
        lo = int(schema.get("minItems", 0))
        items = schema.get("items", {})
        room = count_values(items, depth + 1) if schema.get("uniqueItems") else None
        hi = int(schema.get("maxItems", min(room, 12) if room is not None else lo + 3))
        n = int(rng.integers(lo, max(lo, hi) + 1))
        out, seen = [], set()
        tries = 0
        while len(out) < n and tries < MAX_TRIES * max(1, n):
            tries += 1
            value = generate(items, rng, depth + 1)
            form = canonical_json(value)
            if schema.get("uniqueItems") and form in seen:
                continue
            seen.add(form)
            out.append(value)
        if len(out) < lo:
            raise CannotGenerate("too few different items exist for this list")
        return out
    if kind == "string":
        if "pattern" in schema:
            raise CannotGenerate("a `pattern` cannot be generated from")
        lo = int(schema.get("minLength", 1))
        hi = int(schema.get("maxLength", max(lo, 8)))
        n = int(rng.integers(lo, max(lo, min(hi, lo + 12)) + 1))
        return "".join(string.ascii_lowercase[int(i)] for i in rng.integers(0, 26, size=n))
    if kind in ("number", "integer"):
        return _number(schema, rng, kind == "integer")
    if kind == "boolean":
        return bool(rng.integers(2))
    return None


# After this many values with none accepted, a format whose rules refuse what `check` draws is given up on
# (2026-11-25: physim refused all 1,560 values drawn per variant, which took most of `check`'s own time).
GIVE_UP_AFTER = 200


def generate_valid(schema, rng, count: int, *, accept=None, stats: dict | None = None) -> list:
    """Up to `count` different values that pass `schema` (and `accept`, when given), in the order drawn. Stops
    early when `GIVE_UP_AFTER` values were drawn and none was accepted. `stats`, when given, counts the values
    `drawn`, those that failed the schema (`schema_failed`) and those `accept` refused (`refused`)."""
    out, seen = [], set()
    stats = stats if stats is not None else {}
    for key in ("drawn", "schema_failed", "refused"):
        stats.setdefault(key, 0)
    for _ in range(count * MAX_TRIES):
        if len(out) >= count:
            break
        if not out and stats["drawn"] >= GIVE_UP_AFTER:
            break
        try:
            value = generate(schema, rng)
        except CannotGenerate:
            break
        form = canonical_json(value)
        if form in seen:
            continue
        seen.add(form)
        stats["drawn"] += 1
        if schema_problems(exact(value), schema, root="request"):
            stats["schema_failed"] += 1
            continue
        if accept is not None and not accept(value):
            stats["refused"] += 1
            continue
        out.append(value)
    return out


def count_values(schema, depth: int = 0) -> int | None:
    """How many different values `schema` allows, or None when the number is unbounded or cannot be counted.

    A list marked `unordered` counts sets of items; any other list counts orders.
    """
    if not isinstance(schema, dict) or depth > 12:
        return None
    if "const" in schema:
        return 1
    if "enum" in schema:
        return len({canonical_json(v) for v in schema["enum"]})
    kind = schema.get("type")
    if isinstance(kind, list):
        kind = kind[0] if len(kind) == 1 else None
    if kind is None:
        kind = "object" if "properties" in schema else "array" if "items" in schema else None
    if kind == "boolean":
        return 2
    if kind == "integer":
        lo, hi = schema.get("minimum"), schema.get("maximum")
        if lo is None or hi is None:
            return None
        step = int(schema.get("multipleOf", 1)) or 1
        return max(0, math.floor(int(hi) / step) - math.ceil(int(lo) / step) + 1)
    if kind == "number":
        lo, hi, step = schema.get("minimum"), schema.get("maximum"), schema.get("multipleOf")
        if lo is None or hi is None or not step:
            return None
        return max(0, math.floor(float(hi) / float(step) + 1e-9) - math.ceil(float(lo) / float(step) - 1e-9) + 1)
    if kind == "object":
        if schema.get("additionalProperties") is not False:
            return None
        total = 1
        required = set(schema.get("required", ()))
        for name, sub in (schema.get("properties") or {}).items():
            n = count_values(sub, depth + 1)
            if n is None:
                return None
            total *= n if name in required else n + 1
        return total
    if kind == "array":
        n = count_values(schema.get("items", {}), depth + 1)
        hi = schema.get("maxItems")
        if hi is None and n is not None and schema.get("uniqueItems"):
            hi = n
        if n is None or hi is None:
            return None
        lo = int(schema.get("minItems", 0))
        unique, unordered = bool(schema.get("uniqueItems")), bool(schema.get("unordered"))
        total = 0
        for k in range(lo, int(hi) + 1):
            if unique and unordered:
                total += math.comb(n, k)
            elif unique:
                total += math.perm(n, k)
            elif unordered:
                total += math.comb(n + k - 1, k)
            else:
                total += n ** k
        return total
    return None
