"""Reading what an agent sent (contract 7.1, 7.2, 8.2): the bounds every value must meet before anything else
looks at it, exact numbers, the tolerated near-misses, and the small errors the box server passes around inside
itself.

Whatever arrives, of any size or shape, a tool method answers in bounded time. So nothing downstream of
`check_bounds` ever converts, formats, hashes or echoes a value that did not pass it: numbers have at most
`MAX_DIGITS` digits and a size below 1e`MAX_EXPONENT`, nesting is at most `MAX_DEPTH` deep, text is valid
Unicode, and one call holds at most `MAX_VALUES` values and `MAX_CHARACTERS` characters. A value that fails is
an agent's mistake: a free refusal that names the place, built from `preview`, which never does more work than
the few characters it returns.
"""

from __future__ import annotations

import json
import math
from decimal import Decimal, InvalidOperation

from broadbox.replay.table import as_decimal, json_number, number_text
from broadbox.runtime import Fault
from broadbox.text import results as words

from .platform import MAX_CHARACTERS, MAX_DEPTH, MAX_DIGITS, MAX_EXPONENT, MAX_VALUES, PROBLEMS_SHOWN

RESERVED_ARGUMENTS = ("request", "rationale", "request_id", "notes", "request_file")
_INT_LIMIT = 10 ** MAX_DIGITS
_PATH_PART = 40
_PATH = 200


class RunStateError(RuntimeError):
    """A host-side call that does not fit the run's state, such as evaluating a run that is still open."""


class SandboxFault(Exception):
    def __init__(self, fault: Fault):
        super().__init__(fault.reason)
        self.fault = fault


class Unreadable:
    """Arguments that failed `check_bounds`. A tool hands them to nothing: it refuses with `problems`, and
    logs `shown`, a short safe text of what was sent."""

    def __init__(self, problems: list, shown: str):
        self.problems = problems
        self.shown = shown


def make_fault(reason: str, detail: str, function: str = "box server") -> Fault:
    return Fault(reason, detail, function)


def load(text):
    return json.loads(text) if text is not None else None


# --- bounds -----------------------------------------------------------------------------------------------------

def valid_text(text: str) -> bool:
    """Whether text can be written as UTF-8: no lone surrogate (JSON allows the escape; nothing can store it)."""
    if text.isascii():
        return True
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def safe_text(text: str) -> str:
    return text if valid_text(text) else text.encode("utf-8", "replace").decode("utf-8")


def bounded_decimal(d: Decimal) -> bool:
    """A finite number of at most `MAX_DIGITS` digits and a size below 1e`MAX_EXPONENT`: one that can be turned
    into an integer, formatted and compared at no cost that depends on what the agent wrote."""
    if not d.is_finite():
        return False
    if d.is_zero():
        return abs(d.as_tuple().exponent) <= MAX_EXPONENT
    return abs(d.adjusted()) <= MAX_EXPONENT and len(d.as_tuple().digits) <= MAX_DIGITS


def _number_shown(value) -> str:
    """A number too large to print, described: its leading digits and its size."""
    if isinstance(value, int):
        digits = int(value.bit_length() * 0.30103) + 1
        return f"a whole number of about {digits} digits"
    if value.is_nan():
        return "NaN"
    if value.is_infinite():
        return "-Infinity" if value < 0 else "Infinity"
    sign, digits, _ = value.as_tuple()
    lead = "".join(str(x) for x in digits[:6])
    more = f" ({len(digits)} digits)" if len(digits) > 6 else ""
    return f"{'-' if sign else ''}{lead[0]}{'.' + lead[1:] if len(lead) > 1 else ''}e{value.adjusted():+d}{more}"


def preview(value, limit: int = 80) -> str:
    """A short text of any value at all, safe to echo and to store. It stops as soon as `limit` characters are
    written, so its cost never depends on how large the value is."""
    out: list = []
    left = [limit]

    def emit(text: str) -> None:
        text = text[:left[0]]
        out.append(text)
        left[0] -= len(text)

    def walk(v, depth: int) -> None:
        if left[0] <= 0:
            return
        if v is None:
            emit("null")
        elif isinstance(v, bool):
            emit("true" if v else "false")
        elif isinstance(v, int):
            emit(str(v) if -_INT_LIMIT < v < _INT_LIMIT else _number_shown(v))
        elif isinstance(v, float):
            emit(repr(v) if math.isfinite(v) else ("NaN" if v != v else "-Infinity" if v < 0 else "Infinity"))
        elif isinstance(v, Decimal):
            emit(number_text(v) if bounded_decimal(v) else _number_shown(v))
        elif isinstance(v, str):
            emit(json.dumps(safe_text(v[:left[0]]), ensure_ascii=False))
        elif depth >= 4 and isinstance(v, (dict, list, tuple)):
            emit("...")
        elif isinstance(v, dict):
            emit("{")
            for i, (k, item) in enumerate(v.items()):
                if left[0] <= 0:
                    break
                emit("," if i else "")
                walk(k if isinstance(k, str) else f"<{type(k).__name__}>", depth + 1)
                emit(":")
                walk(item, depth + 1)
            emit("}")
        elif isinstance(v, (list, tuple)):
            emit("[")
            for i, item in enumerate(v):
                if left[0] <= 0:
                    break
                emit("," if i else "")
                walk(item, depth + 1)
            emit("]")
        else:
            emit(f"<{type(v).__name__}>")

    walk(value, 0)
    return "".join(out)[:limit]


def _field(root, parts) -> str:
    text = root or ""
    for p in parts:
        if isinstance(p, int):
            text += f"[{p}]"
        else:
            p = safe_text(p[:_PATH_PART]) + ("..." if len(p) > _PATH_PART else "")
            text += f".{p}" if text else p
        if len(text) > _PATH:
            return text[:_PATH] + "..."
    return text or "arguments"


def check_bounds(value, root: str | None = None, *, whole: str = "arguments") -> list:
    """Every reason not to process a value: a number that is not finite or too long, text that is not valid
    Unicode, a key that is not text, something that is not JSON, nesting deeper than `MAX_DEPTH`, or more than
    `MAX_VALUES` values or `MAX_CHARACTERS` characters in all. Problem objects of 7.2, at most ten; an empty
    list means the value is safe to read. `root` starts each field path (`request.dose`); a problem with the
    whole value is named `whole`. Never raises, and never does more work than the limits allow."""
    problems: list = []
    values = characters = 0
    number_rule = words.number_size_rule(MAX_DIGITS, MAX_EXPONENT)
    too_large = [words.bounds_problem(root or whole, words.call_size_rule(MAX_VALUES, MAX_CHARACTERS),
                                      "more than that")]
    stack = [(value, (), 0)]
    while stack:
        if len(problems) >= PROBLEMS_SHOWN:
            break
        node, parts, depth = stack.pop()
        values += 1
        if values > MAX_VALUES:
            return too_large
        if node is None or isinstance(node, bool):
            continue
        if isinstance(node, int):
            if not -_INT_LIMIT < node < _INT_LIMIT:
                problems.append(words.bounds_problem(_field(root, parts), number_rule, _number_shown(node)))
        elif isinstance(node, float):
            if not math.isfinite(node):
                problems.append(words.bounds_problem(_field(root, parts), words.NOT_FINITE_RULE, preview(node)))
        elif isinstance(node, Decimal):
            if not node.is_finite():
                problems.append(words.bounds_problem(_field(root, parts), words.NOT_FINITE_RULE, preview(node)))
            elif not bounded_decimal(node):
                problems.append(words.bounds_problem(_field(root, parts), number_rule, _number_shown(node)))
        elif isinstance(node, str):
            characters += len(node)
            if characters > MAX_CHARACTERS:
                return too_large
            if not valid_text(node):
                problems.append(words.bounds_problem(_field(root, parts), words.VALID_TEXT_RULE, preview(node)))
        elif isinstance(node, (dict, list, tuple)):
            if depth >= MAX_DEPTH:
                # Named by the argument or field the nesting is in; the whole path would be 32 names long.
                problems.append(words.bounds_problem(_field(root, parts[:1]) if (root is None and parts)
                                                     else (root or whole),
                                                     words.nesting_rule(MAX_DEPTH), "nested deeper"))
                continue
            if values + len(node) > MAX_VALUES:
                return too_large
            if isinstance(node, dict):
                children = []
                for key, item in node.items():
                    if not isinstance(key, str):
                        problems.append(words.bounds_problem(_field(root, parts), words.TEXT_KEYS_RULE,
                                                             f"a key of the type {type(key).__name__}"))
                        children = []
                        break
                    characters += len(key)
                    if characters > MAX_CHARACTERS:
                        return too_large
                    if not valid_text(key):
                        problems.append(words.bounds_problem(_field(root, parts), words.VALID_TEXT_RULE,
                                                             "a key: " + preview(key, 60)))
                        children = []
                        break
                    children.append((item, parts + (key,), depth + 1))
            else:
                children = [(item, parts + (i,), depth + 1) for i, item in enumerate(node)]
            stack.extend(reversed(children))
        else:
            problems.append(words.bounds_problem(_field(root, parts), words.JSON_VALUE_RULE,
                                                 f"a value of the type {type(node).__name__}"))
    return problems


def _long_int(text: str):
    # A digit string too long to be an allowed number stays a decimal, which `check_bounds` then refuses by its
    # digits. `int()` of a long digit string is slow, and is never needed.
    return int(text) if len(text) <= MAX_DIGITS + 1 else Decimal(text)


def _no_constant(name):
    raise ValueError(f"{name} is not a JSON number")


def parse_text(text: str):
    """JSON text an agent sent in place of a value (7.1, 8.2), read with exact numbers. Raises `ValueError` when
    it is not JSON and `RecursionError` when it is nested too deeply to read; the caller refuses either. The
    result still goes through `check_bounds`."""
    try:
        return json.loads(text, parse_float=Decimal, parse_int=_long_int, parse_constant=_no_constant)
    except InvalidOperation as e:   # an exponent beyond what a decimal holds
        raise ValueError("a number out of range") from e


# --- exact numbers and the tolerated near-misses ----------------------------------------------------------------

def only_numbers(schema: dict) -> bool:
    """The schema accepts only a number here, so a numeric text can mean nothing else (7.1)."""
    t = schema.get("type")
    if t in ("number", "integer") or (isinstance(t, list) and t and all(x in ("number", "integer") for x in t)):
        return True
    values = schema.get("enum", [schema["const"]] if "const" in schema else None)
    return bool(values) and all(not isinstance(v, (bool, str)) and as_decimal(v) is not None for v in values)


def number_in_text(value: str) -> Decimal | None:
    """The number a text holds, when it holds exactly one within the bounds; None otherwise. `"1e999999"` is
    text, not a number: it stays what the agent sent and is refused by the field's own rule."""
    if not value or value.strip() != value or len(value) > 2 * MAX_DIGITS + 16:
        return None
    d = as_decimal(value)
    return d if d is not None and bounded_decimal(d) else None


def coerce_numbers(value, schema, tolerated: list):
    if not isinstance(schema, dict):
        return value
    if isinstance(value, str) and only_numbers(schema):
        d = number_in_text(value)
        if d is not None:
            if "number_as_text" not in tolerated:
                tolerated.append("number_as_text")
            return json_number(d)
    if isinstance(value, dict):
        props = schema.get("properties") or {}
        return {k: coerce_numbers(v, props.get(k, {}), tolerated) for k, v in value.items()}
    if isinstance(value, list):
        return [coerce_numbers(v, schema.get("items", {}), tolerated) for v in value]
    return value


def without_nulls(arguments, names=None):
    """Arguments with the optional ones a client sent as `null` left out: an agent program that fills every
    declared argument means "not given" by it."""
    if not isinstance(arguments, dict):
        return arguments
    return {k: v for k, v in arguments.items() if v is not None or (names is not None and k not in names)}


def exact(value):
    """A value as the configuration reads JSON: whole numbers `int`, every other number an exact decimal (a
    float by its shortest form). The order of keys is kept, so problems are listed in the order sent. Only for
    a value that passed `check_bounds`. Raises `TypeError` or `ValueError` for anything that is not JSON."""
    if value is None or isinstance(value, (bool, str, int)):
        return value
    if isinstance(value, (float, Decimal)):
        d = Decimal(repr(value)) if isinstance(value, float) else value
        if not bounded_decimal(d):
            raise ValueError("a number out of range")
        return json_number(d)
    if isinstance(value, dict):
        if not all(isinstance(k, str) for k in value):
            raise TypeError("a key that is not text")
        return {k: exact(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [exact(v) for v in value]
    raise TypeError(f"{type(value).__name__} is not JSON")
