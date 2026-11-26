"""A schema in words (contract 7.10), and refusal problems built from `jsonschema` errors (7.2).

One renderer serves the `rule` of every problem in a refusal, the rules in `describe`, and the answer format.
It supports what section 5.4 allows in a request schema: `type`, `properties`, `items`, `required`,
`additionalProperties: false`, `enum`, `const`, `minimum`, `maximum`, `exclusiveMinimum`, `exclusiveMaximum`,
`multipleOf`, `minLength`, `maxLength`, `minItems`, `maxItems`, `uniqueItems`, `oneOf`, `anyOf`, `description`,
`pattern` (with a description) and BroadBox's own `unordered`.

Allowed values are written as JSON writes them: numbers bare (`0.01`), text in double quotes (`"A"`), so the
agent can tell the number 1 from the text "1".
"""

from __future__ import annotations

import contextvars
import json
from dataclasses import dataclass
from decimal import Decimal

import jsonschema

from ..config import canonical_json
from ..spec.words import format_number, join_and
from .platform import GOT_CHARS, RATIONALE_SCHEMA

ROOT_WORDS = {
    "request": ("a request", "a request holds"),
    "notes": ("the notes", "the notes hold"),
    "report": ("a report", "a report holds"),
    "answer": ("the answer", "the answer holds"),
}
_TYPE_WORDS = {"integer": "a whole number", "number": "a number", "string": "text", "boolean": "true or false",
               "null": "null", "array": "a list", "object": "an object"}


def literal(value) -> str:
    if isinstance(value, bool) or value is None:
        return json.dumps(value)
    if isinstance(value, (int, float, Decimal)):
        return format_number(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    try:
        return canonical_json(value)
    except (TypeError, ValueError):
        return str(value)


def _infer_type(schema: dict):
    t = schema.get("type")
    if t is not None:
        return t
    if "properties" in schema or "additionalProperties" in schema or "required" in schema:
        return "object"
    if any(k in schema for k in ("items", "minItems", "maxItems", "uniqueItems", "unordered")):
        return "array"
    if any(k in schema for k in ("minLength", "maxLength", "pattern")):
        return "string"
    if any(k in schema for k in ("minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "multipleOf")):
        return "number"
    return None


def _range(schema, base: str, unit: str = "") -> str:
    lo, hi = schema.get("minimum"), schema.get("maximum")
    xlo, xhi = schema.get("exclusiveMinimum"), schema.get("exclusiveMaximum")
    u = f" {unit}" if unit else ""
    if lo is not None and hi is not None:
        text = f"{base} from {format_number(lo)} to {format_number(hi)}{u}"
    else:
        bits = []
        if lo is not None:
            bits.append(f"of at least {format_number(lo)}{u}")
        if xlo is not None:
            bits.append(f"greater than {format_number(xlo)}{u}")
        if hi is not None:
            bits.append(f"of at most {format_number(hi)}{u}")
        if xhi is not None:
            bits.append(f"less than {format_number(xhi)}{u}")
        text = base + (" " + " and ".join(bits) if bits else "")
        if lo is not None and xhi is not None:
            text = f"{base} of at least {format_number(lo)} and less than {format_number(xhi)}{u}"
    if lo is not None and hi is not None and (xlo is not None or xhi is not None):
        extra = []
        if xlo is not None:
            extra.append(f"greater than {format_number(xlo)}")
        if xhi is not None:
            extra.append(f"less than {format_number(xhi)}")
        text += ", " + " and ".join(extra)
    if schema.get("multipleOf") is not None:
        text += f", a multiple of {format_number(schema['multipleOf'])}"
    return text


def _count(lo, hi, one: str, many: str) -> str:
    if lo is not None and hi is not None:
        if lo == hi:
            return f"exactly {format_number(lo)} {one if lo == 1 else many}"
        return f"{format_number(lo)} to {format_number(hi)} {many}"
    if lo is not None:
        return f"at least {format_number(lo)} {one if lo == 1 else many}"
    if hi is not None:
        return f"at most {format_number(hi)} {one if hi == 1 else many}"
    return ""


def rule_in_words(schema) -> str:
    """The rule a schema states, in words: "one of 0.01, 0.03, 0.1", "a whole number from 1 to 10",
    "a list of at most 4 items", "text of 1 to 4000 characters"."""
    if schema is True or schema == {} or not isinstance(schema, dict):
        return "any value"
    if "const" in schema:
        return f"exactly {literal(schema['const'])}"
    if "enum" in schema:
        values = schema["enum"]
        if len(values) == 1:
            return f"exactly {literal(values[0])}"
        return "one of " + ", ".join(literal(v) for v in values)
    for key in ("anyOf", "oneOf"):
        if key in schema:
            options = [rule_in_words(s) for s in schema[key]]
            if len(options) == 2:
                text = f"either {options[0]}, or {options[1]}"
            else:
                text = "one of these forms: " + "; ".join(options)
            if key == "oneOf":
                text += " (exactly one of these)"
            return text
    t = _infer_type(schema)
    if isinstance(t, list):
        return ", or ".join(rule_in_words({**schema, "type": one}) for one in t)
    if t in ("integer", "number"):
        return _range(schema, _TYPE_WORDS[t])
    if t == "string":
        n = _count(schema.get("minLength"), schema.get("maxLength"), "character", "characters")
        text = f"text of {n}" if n else "text"
        if "pattern" in schema:
            text += ", in the form the description gives"
        return text
    if t == "array":
        n = _count(schema.get("minItems"), schema.get("maxItems"), "item", "items")
        different = "different " if schema.get("uniqueItems") else ""
        if n:
            num, _, noun = n.rpartition(" ")
            text = f"a list of {num} {different}{noun}"
        else:
            text = f"a list of {different}items" if different else "a list"
        items = schema.get("items")
        if isinstance(items, dict) and items:
            if _infer_type(items) == "object" and items.get("properties"):
                text += ", each an object with the fields " + join_and(items["properties"])
            else:
                text += ", each " + rule_in_words(items)
        if schema.get("unordered"):
            text += "; the order of the items carries no meaning"
        return text
    if t == "object":
        props = list((schema.get("properties") or {}).keys())
        if props:
            text = "an object with the fields " + join_and(props)
            if schema.get("additionalProperties") is False:
                text += " and no others"
            return text
        return "an object"
    if t in _TYPE_WORDS:
        return _TYPE_WORDS[t]
    return "any value"


@dataclass(frozen=True)
class FieldRule:
    field: str          # as the agent writes it: `dose`, `conditions[].level`
    path: str           # with the root: `request.dose`
    required: bool
    rule: str
    description: str

    def line(self) -> str:
        req = "required" if self.required else "optional"
        text = f"- `{self.field}` ({req}): {self.rule}."
        if self.description:
            text += " " + self.description.strip()
        return text


def schema_rules(schema: dict, root: str = "request") -> list[FieldRule]:
    """One rule per field of an object schema, nested fields included (`conditions[].level`)."""
    out: list[FieldRule] = []

    def walk(node, prefix, path_prefix):
        props = node.get("properties") or {}
        required = set(node.get("required") or ())
        for name, sub in props.items():
            sub = sub if isinstance(sub, dict) else {}
            field = f"{prefix}{name}"
            out.append(FieldRule(field, f"{path_prefix}.{name}", name in required, rule_in_words(sub),
                                 sub.get("description", "")))
            if _infer_type(sub) == "object" and sub.get("properties"):
                walk(sub, f"{field}.", f"{path_prefix}.{name}")
            items = sub.get("items")
            if isinstance(items, dict) and _infer_type(items) == "object" and items.get("properties"):
                walk(items, f"{field}[].", f"{path_prefix}.{name}[]")

    if isinstance(schema, dict):
        walk(schema, "", root)
    return out


def render_rules(schema: dict, root: str = "request") -> str:
    """The rules of a schema as lines the agent reads, ending with what a closed object holds."""
    rules = schema_rules(schema, root)
    lines = [r.line() for r in rules]
    if isinstance(schema, dict) and schema.get("additionalProperties") is False:
        names = list((schema.get("properties") or {}).keys())
        noun, holds = ROOT_WORDS.get(root, (root, f"{root} holds"))
        holds = holds[0].upper() + holds[1:]
        lines.append(f"{holds} only {join_and(names)}." if names else f"{holds} no fields.")
    if isinstance(schema, dict) and schema.get("description") and not rules:
        lines.append(schema["description"])
    return "\n".join(lines)


# --- refusals ---------------------------------------------------------------------------------------------

def _decimalize(value):
    if isinstance(value, float):
        return Decimal(repr(value))
    if isinstance(value, dict):
        return {k: _decimalize(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_decimalize(v) for v in value]
    return value


def got_text(value) -> str:
    """The agent's own value, as text, cut at 80 characters."""
    if isinstance(value, str):
        text = value
    else:
        try:
            text = canonical_json(_decimalize(value))
        except (TypeError, ValueError):
            text = str(value)
    return text[:GOT_CHARS]


def _path_text(root: str, parts) -> str:
    text = root
    for p in parts:
        text += f"[{p}]" if isinstance(p, int) else f".{p}"
    return text


def _about(schema: dict, parts) -> str:
    about, node = schema.get("description", "") if isinstance(schema, dict) else "", schema
    for p in parts:
        if not isinstance(node, dict):
            break
        if isinstance(p, int):
            node = node.get("items") if isinstance(node.get("items"), dict) else {}
        else:
            node = (node.get("properties") or {}).get(p, {})
        if isinstance(node, dict) and node.get("description"):
            about = node["description"]
    return about


def _unknown_rule(root: str, parts, schema_node: dict) -> str:
    names = list((schema_node.get("properties") or {}).keys())
    if not parts:
        noun, holds = ROOT_WORDS.get(root, (root, f"{root} holds"))
    else:
        where = _path_text(root, parts).split(".", 1)[-1]
        noun, holds = f"`{where}`", f"`{where}` holds"
    return f"not a field of {noun}; {holds} {join_and(names) if names else 'no fields'}"


def _form(value) -> str | None:
    """A value's canonical JSON: equal values have one form (1 and 1.0; never true and 1)."""
    try:
        return canonical_json(value)
    except (TypeError, ValueError):
        return None


def _unique_items(validator, wanted, instance, schema):
    # jsonschema's own check falls back to comparing every pair when the items cannot be sorted (objects, or
    # mixed types): 20,000 objects are 200 million comparisons. Whoever sends the request chooses its length,
    # so the check must be linear: one canonical form per item.
    if not wanted or not validator.is_type(instance, "array"):
        return
    forms = [_form(item) for item in instance]
    if None in forms:
        yield from jsonschema.Draft202012Validator.VALIDATORS["uniqueItems"](validator, wanted, instance, schema)
    elif len(set(forms)) != len(forms):
        yield jsonschema.ValidationError("the list has non-unique elements")


def _enum(validator, allowed, instance, schema):
    # One lookup instead of one comparison per allowed value, for the same reason: a list of 4,000 allowed
    # values times a request of 50,000 items is too much work for a request that will be refused anyway.
    cache = _ENUM_FORMS.get(None)
    if cache is None:
        cache = {}
    forms = cache.get(id(allowed))
    if forms is None:
        forms = cache[id(allowed)] = {_form(each) for each in allowed}
    form = _form(instance)
    if form is None or None in forms:
        yield from jsonschema.Draft202012Validator.VALIDATORS["enum"](validator, allowed, instance, schema)
    elif form not in forms:
        yield jsonschema.ValidationError("the value is not one of the allowed values")


_Validator = jsonschema.validators.extend(jsonschema.Draft202012Validator,
                                          {"uniqueItems": _unique_items, "enum": _enum})
# The allowed values of each `enum` of the schema being checked, as a set of forms; one dict per check.
_ENUM_FORMS: contextvars.ContextVar = contextvars.ContextVar("broadbox_enum_forms")


def schema_problems(instance, schema: dict, root: str = "request", skip_paths=()) -> list[dict]:
    """Every problem of one value against a schema, as the contract's problem objects
    (`field`, `rule`, `got`, `about`), at most one per field, in the order of the schema's fields. A problem at or
    under one of `skip_paths` (tuples of keys and indexes) is left out.

    Numbers sent as floats are compared exactly (through their shortest repr). Pass values read with
    `broadbox.config.parse_json` where possible.
    """
    instance = _decimalize(instance)
    schema = _decimalize(schema)
    validator = _Validator(schema)
    _ENUM_FORMS.set({})
    found: dict[str, dict] = {}
    order: dict[str, tuple] = {}
    # Places by name, looked up once per problem: a request may hold tens of thousands of unknown fields.
    props = {name: i for i, name in enumerate((schema.get("properties") or {}).keys())} \
        if isinstance(schema, dict) else {}
    sent = {name: i for i, name in enumerate(instance.keys())} if isinstance(instance, dict) else {}

    def add(parts, problem, rank):
        key = problem["field"]
        if key not in found:
            found[key] = problem
            order[key] = rank

    for err in validator.iter_errors(instance):
        parts = list(err.absolute_path)
        if skip_paths and any(tuple(parts[:len(p)]) == tuple(p) for p in skip_paths):
            continue
        top = parts[0] if parts else None
        top = top if isinstance(top, str) else None
        rank_base = props[top] if top in props else len(props) + sent.get(top, 0)
        if err.validator == "additionalProperties" and isinstance(err.instance, dict):
            known = set((err.schema.get("properties") or {}).keys())
            for extra in err.instance:
                if extra in known:
                    continue
                p = parts + [extra]
                r = props[extra] if not parts and extra in props else \
                    len(props) + (sent.get(extra, 0) if not parts else 0)
                add(p, {"field": _path_text(root, p), "rule": _unknown_rule(root, parts, err.schema),
                        "got": got_text(err.instance[extra]), "about": ""}, (r, 1))
            continue
        if err.validator == "required" and isinstance(err.instance, dict):
            sub_props = err.schema.get("properties") or {}
            for name in err.validator_value:
                if name in err.instance:
                    continue
                p = parts + [name]
                sub = sub_props.get(name, {})
                r = props[name] if not parts and name in props else rank_base
                add(p, {"field": _path_text(root, p), "rule": "required, and missing: " + rule_in_words(sub),
                        "got": "", "about": _about(schema, p)}, (r, 0))
            continue
        add(parts, {"field": _path_text(root, parts), "rule": rule_in_words(err.schema),
                    "got": got_text(err.instance), "about": _about(schema, parts)}, (rank_base, 0))
    keys = sorted(found, key=lambda k: order[k])
    return [found[k] for k in keys]


def run_experiment_problems(arguments: dict, request_schema: dict) -> list[dict]:
    """Every problem with the arguments of one `run_experiment` call: the request against its schema, and the
    rationale every experiment carries (change of 2026-11-18). A missing or empty rationale is a problem with
    the field `rationale`."""
    out = []
    if "request" not in arguments:
        out.append({"field": "request", "rule": "required, and missing: " + rule_in_words(request_schema),
                    "got": "", "about": request_schema.get("description", "")})
    else:
        out.extend(schema_problems(arguments["request"], request_schema, "request"))
    out.extend(rationale_problems(arguments.get("rationale")))
    return out


def rationale_problems(rationale) -> list[dict]:
    rule = rule_in_words(RATIONALE_SCHEMA)
    about = RATIONALE_SCHEMA["description"]
    if rationale is None:
        return [{"field": "rationale", "rule": "required, and missing: " + rule, "got": "", "about": about}]
    if not isinstance(rationale, str) or not rationale.strip():
        return [{"field": "rationale", "rule": rule, "got": got_text(rationale), "about": about}]
    if len(rationale) > RATIONALE_SCHEMA["maxLength"]:
        return [{"field": "rationale", "rule": rule, "got": got_text(rationale), "about": about}]
    return []


def refusal_message(count: int, what: str = "request") -> str:
    """The `message` of a refusal with problems (7.2, 8.2)."""
    them = "it" if count == 1 else "them"
    problems = "1 problem" if count == 1 else f"{count} problems"
    if what == "answer":
        return f"Refused, not charged. Nothing was locked. This answer has {problems}. Fix {them} and send it again."
    return f"Refused, not charged. This {what} has {problems}. Fix {them} and send it again."
