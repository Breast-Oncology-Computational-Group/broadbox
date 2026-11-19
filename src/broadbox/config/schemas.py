"""Checks on the JSON Schemas a `sandbox.json` holds (contract sections 5.4 and 5.5)."""

from __future__ import annotations

from decimal import Decimal

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError

from .pointers import PublicPointer, parse_pointer
from .problems import SCHEMA_KEYWORD, suggest

# Section 5.4: what the renderer can put into words, plus BroadBox's own `unordered` and `pattern` (which then
# needs a `description`).
REQUEST_KEYWORDS = frozenset({
    "type", "properties", "items", "required", "additionalProperties", "enum", "const", "minimum", "maximum",
    "exclusiveMinimum", "exclusiveMaximum", "multipleOf", "minLength", "maxLength", "minItems", "maxItems",
    "uniqueItems", "oneOf", "anyOf", "description", "unordered", "pattern",
})

_NUMERIC = {"minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "multipleOf", "minLength", "maxLength",
            "minItems", "maxItems"}

# The keywords of JSON Schema 2020-12, for a `json` field (section 5.5).
_SCHEMA_IN_MAP = {"properties", "patternProperties", "$defs", "dependentSchemas"}
_SCHEMA_IN_VALUE = {"items", "additionalProperties", "contains", "not", "if", "then", "else", "propertyNames",
                    "unevaluatedItems", "unevaluatedProperties", "contentSchema"}
_SCHEMA_IN_LIST = {"allOf", "anyOf", "oneOf", "prefixItems"}
STANDARD_KEYWORDS = frozenset(Draft202012Validator.VALIDATORS) | _SCHEMA_IN_MAP | _SCHEMA_IN_VALUE | \
    _SCHEMA_IN_LIST | {
        "$schema", "$id", "$ref", "$dynamicRef", "$anchor", "$dynamicAnchor", "$vocabulary", "$comment",
        "title", "description", "default", "examples", "deprecated", "readOnly", "writeOnly", "format",
        "contentEncoding", "contentMediaType",
    }


def _to_plain(value):
    """A copy that `jsonschema` can check: Decimals become ints or floats (only for the meta-schema check)."""
    if isinstance(value, dict):
        return {k: _to_plain(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_to_plain(v) for v in value]
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    return value


def _with_dummies(schema):
    """Replace keyword values written `public:<name>` with a value of the right shape, for the validity check."""
    if isinstance(schema, dict):
        out = {}
        for k, v in schema.items():
            if isinstance(parse_pointer(v), PublicPointer) and k != "description":
                out[k] = 1 if k in _NUMERIC else ["x"] if k == "enum" else v
            else:
                out[k] = _with_dummies(v)
        return out
    if isinstance(schema, list):
        return [_with_dummies(v) for v in schema]
    return schema


def schema_validity_problem(schema) -> str | None:
    """Why a value is not a valid JSON Schema (draft 2020-12), or None."""
    if not isinstance(schema, (dict, bool)):
        return "a JSON Schema must be an object"
    try:
        Draft202012Validator.check_schema(_to_plain(_with_dummies(schema)))
    except SchemaError as exc:
        where = "/".join(str(p) for p in exc.path)
        return f"it is not a valid JSON Schema{f' at `{where}`' if where else ''}: {exc.message}"
    return None


def request_schema_problems(schema, path: str) -> list[tuple[str, str, str, str | None]]:
    """Problems of a request schema under section 5.4's keyword rules (test B6).

    Returns (kind, path, message, suggestion) tuples.
    """
    found: list[tuple[str, str, str, str | None]] = []

    def walk(node, where):
        if not isinstance(node, dict):
            found.append((SCHEMA_KEYWORD, where, "Each part of the request schema must be an object.", None))
            return
        for key, value in node.items():
            at = f"{where}.{key}"
            if key not in REQUEST_KEYWORDS:
                hint = suggest(key, REQUEST_KEYWORDS)
                found.append((SCHEMA_KEYWORD, at,
                              f"`{key}` is not a keyword BroadBox can put into words for the agent. Use only: "
                              + ", ".join(sorted(REQUEST_KEYWORDS)) + "."
                              + (f" Did you mean `{hint}`?" if hint else ""), hint))
                continue
            if key == "properties" and isinstance(value, dict):
                for name, sub in value.items():
                    walk(sub, f"{at}.{name}")
            elif key == "items":
                walk(value, at)
            elif key in ("oneOf", "anyOf") and isinstance(value, list):
                for i, sub in enumerate(value):
                    walk(sub, f"{at}[{i}]")
            elif key == "additionalProperties" and value is not False:
                found.append((SCHEMA_KEYWORD, at,
                              "`additionalProperties` may only be `false` in a request schema.", None))
            elif key == "unordered" and not isinstance(value, bool):
                found.append((SCHEMA_KEYWORD, at, "`unordered` must be `true` or `false`.", None))
        if "pattern" in node and not isinstance(node.get("description"), str):
            found.append((SCHEMA_KEYWORD, f"{where}.pattern",
                          "A `pattern` needs a `description` beside it that says the rule in words.", None))

    walk(schema, path)
    return found


def standard_keyword_problems(schema, path: str) -> list[tuple[str, str, str | None]]:
    """Keywords outside JSON Schema 2020-12 in a `json` field's schema. Returns (path, message, suggestion)."""
    found: list[tuple[str, str, str | None]] = []

    def walk(node, where):
        if not isinstance(node, dict):
            return
        for key, value in node.items():
            at = f"{where}.{key}"
            if key not in STANDARD_KEYWORDS:
                hint = suggest(key, STANDARD_KEYWORDS)
                found.append((at, f"`{key}` is not a keyword of JSON Schema 2020-12."
                              + (f" Did you mean `{hint}`?" if hint else " Remove it."), hint))
            elif key in _SCHEMA_IN_MAP and isinstance(value, dict):
                for name, sub in value.items():
                    walk(sub, f"{at}.{name}")
            elif key in _SCHEMA_IN_VALUE:
                walk(value, at)
            elif key in _SCHEMA_IN_LIST and isinstance(value, list):
                for i, sub in enumerate(value):
                    walk(sub, f"{at}[{i}]")

    walk(schema, path)
    return found
