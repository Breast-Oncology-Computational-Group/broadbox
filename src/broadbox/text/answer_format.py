"""Parts 3 and 4 of the opening message (contract 8.1, 8.9, 10.9, 12.4): the answer format, generated from
`final_submission`, and the evaluation text, the final-evaluation statement as told to the agent.
"""

from __future__ import annotations

import json
from decimal import Decimal

from ..spec.statement import final_evaluation_statement, questions_for, rubric_view
from ..spec.words import format_number, join_and
from .creator import fill_creator_text, filled_variant
from .platform import TYPED_LIMIT
from .schema_words import render_rules, rule_in_words

_ROLE = {"reviewed": "read by reviewers, not scored", "recorded": "kept in the record only, not scored"}

# File answers (contract 8.5) are not built in version 0.1: the box server reads every field, a `set` and a
# field declared `"as": "file"` included, from the inline `answer`. Set this to True when file answers are built;
# the answer format and `describe` then tell the agent to write those fields under `submission/`.
FILE_ANSWERS_BUILT = False
ALWAYS_FILE_TYPES = ("set", "table", "file", "program")


def delivered_as_file(field) -> bool:
    """Whether the agent hands this field in as a file under `submission/` (never, in version 0.1)."""
    if not FILE_ANSWERS_BUILT:
        return False
    return field.type in ALWAYS_FILE_TYPES or field.declaration.get("as") == "file"


def _list_name(key: str) -> str:
    return key[len("public:"):] if isinstance(key, str) and key.startswith("public:") else str(key)


def _key_text(item) -> str:
    if isinstance(item, (int, float, Decimal)) and not isinstance(item, bool):
        return format_number(item)
    if isinstance(item, dict) and "id" in item:
        return str(item["id"])
    return str(item)


def _bounds(decl, base="a number") -> str:
    lo, hi = decl.get("min"), decl.get("max")
    if decl.get("integer"):
        base = "a whole number"
    if lo is not None and hi is not None:
        return f"{base} from {format_number(lo)} to {format_number(hi)}"
    if lo is not None:
        return f"{base} of at least {format_number(lo)}"
    if hi is not None:
        return f"{base} of at most {format_number(hi)}"
    return base


def field_form(field, public_lists: dict | None = None) -> str:
    """The form of one final-submission field, in words."""
    d = field.declaration
    t = field.type
    if t == "values":
        lists = [_list_name(k) for k in d.get("keys", ())]
        nested = "".join("{" + f"\"<{name} item>\": " for name in lists) + "<number>" + "}" * len(lists)
        text = (f"one value for every combination of an item of {join_and(f'the list `{n}`' for n in lists)}, "
                f"as an object nested in that order: {nested}. Each value is {_bounds(d)}. Keys are written as "
                "text, numbers in their shortest form (\"1\", \"0.01\").")
        if d.get("incomplete", "refuse") == "refuse":
            text += " Every combination must be present."
        return text
    if t == "number":
        return _bounds(d) + "."
    if t == "text":
        lo, hi = d.get("min_chars"), d.get("max_chars")
        if lo is not None and hi is not None:
            text = f"text of {format_number(lo)} to {format_number(hi)} characters."
        elif hi is not None:
            text = f"text of at most {format_number(hi)} characters."
        elif lo is not None:
            text = f"text of at least {format_number(lo)} characters."
        else:
            text = "text."
        if d.get("headings"):
            text += " It must contain the headings " + join_and(f"\"{h}\"" for h in d["headings"]) + "."
        return text
    if t == "choice":
        return f"one item of the list `{_list_name(d.get('from'))}`, written exactly as listed."
    if t == "ranking":
        return f"a list holding every item of the list `{_list_name(d.get('of'))}` exactly once, in your order."
    if t == "selection":
        order = "in order" if d.get("ordered") else "in any order"
        return (f"a list of {format_number(d.get('k'))} different items of the list "
                f"`{_list_name(d.get('from'))}`, {order}.")
    if t == "json":
        rules = render_rules(d.get("schema") or {}, root="answer")
        return "a JSON value with these rules:\n" + rules if rules else "a JSON value."
    if t == "request":
        return "one request in the request format of the experiments (see `describe`, section experiments)."
    if t == "set":
        count = d.get("count")
        size = f"{format_number(count)} " if isinstance(count, (int, Decimal)) and not isinstance(count, bool) else ""
        different = "different " if d.get("unique", True) else ""
        text = f"a list of {size}{different}specimens whose order carries no meaning"
        item = d.get("item")
        if isinstance(item, dict) and item:
            text += "; each one is " + rule_in_words(item)
        return text + "."
    return f"a {t} answer."


def _example_value(field, public_lists):
    d = field.declaration
    if field.type == "values":
        lists = [_list_name(k) for k in d.get("keys", ())]
        if not public_lists or not all(n in public_lists for n in lists):
            return None

        def nest(i):
            if i == len(lists):
                return None
            return {_key_text(item): nest(i + 1) for item in public_lists[lists[i]]}
        return nest(0)
    if field.type == "text":
        return ""
    if field.type in ("ranking", "selection", "set"):
        return []
    return None


def answer_format_text(variant, public_lists: dict | None = None) -> str:
    """The generated "Answer format" part for the variant's final submission (one stage)."""
    variant = filled_variant(variant)
    fields = variant.final_submission.fields
    lines = ["Hand in your final submission with the tool submit. Its argument `answer` is one object with the "
             "fields below. check_submission tests an answer the same way without handing it in. Once submit "
             "accepts an answer, it is locked: stored so that it can never change.", ""]
    files = []
    for f in fields.values():
        used = (f.declaration.get("used_for") or "compared with the hidden truth").strip().rstrip(".")
        role = "scored: " + used if f.role == "scored" else _ROLE.get(f.role, f.role)
        need = "" if f.required else "optional; "
        desc = (f.description or "").strip()
        lines.append(f"- `{f.name}` ({need}{role}). {desc}".rstrip())
        lines.append(f"  Form: {field_form(f, public_lists)}")
        if delivered_as_file(f):
            name = f.declaration.get("file", f.name)
            files.append(f"`submission/{name}`")
            lines.append(f"  Write this field as the file `submission/{name}`, not inside `answer`.")
            if f.type == "values":
                lists = [_list_name(k) for k in f.declaration.get("keys", ())]
                lines.append(f"  As a CSV file: one column per key list ({join_and(lists)}), then one column named "
                             f"{f.name}.")
    lines.append("")
    lines.append(f"The inline part of one check_submission or submit call holds at most {TYPED_LIMIT} of JSON.")
    if files:
        lines.append("Files are read from your folder `submission/`; the call carries no file content.")
    example = {}
    for f in fields.values():
        if delivered_as_file(f):
            continue
        value = _example_value(f, public_lists)
        if value is None and f.type == "values":
            example = None
            break
        example[f.name] = value
    if example:
        lines.append("")
        lines.append("The form of an answer, with empty values:")
        lines.append(json.dumps(example, ensure_ascii=False))
    return "\n".join(lines).strip()


def evaluation_text(variant, *, rubrics: dict | None = None) -> str:
    """The generated "How your final submission is evaluated" part: the ten-line final-evaluation statement,
    plus, for each judged result whose rubric is shown to the agent, the questions that count toward that result
    (10.9). `rubrics` maps a result's name to a `broadbox.config.Rubric` or the parsed rubric dict."""
    agent = fill_creator_text(variant, rubrics=rubrics)
    variant, rubrics = agent.variant, (agent.rubrics or rubrics)
    lines = final_evaluation_statement(variant, rubrics=rubrics)
    for result in variant.results:
        if result.method != "judged":
            continue
        view = rubric_view((rubrics or {}).get(result.name))
        if not view or not view.get("shown_to_agent"):
            continue
        questions = questions_for(view, result.name)
        if questions:
            lines.append(f"The questions the judges answer for {result.name}:")
            lines.extend(f"- {q.get('text', '')}" for q in questions)
    return "\n".join(lines)
