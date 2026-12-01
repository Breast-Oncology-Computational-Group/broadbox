"""The built-in checks of a final submission (contract 8.1, 8.2 step 2), the canonical form that is locked
(8.3) and the placeholder tag (8.10).

Everything here is computed from the answer, the declaration and the public description, never from anything
hidden, so a refusal says nothing about the truth and repeating a check reveals nothing (8.2, rule 3).
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass, field
from decimal import Decimal

from broadbox.config import canonical_json, flatten_by_stage, parse_json
from broadbox.config.pointers import PublicPointer, parse_pointer
from broadbox.replay.table import as_decimal, number_text
from broadbox.text import results as words
from broadbox.text import schema_problems
from broadbox.text.schema_words import got_text

from broadbox.text.platform import TABLE_MAX_ROWS

from .reading import bounded_decimal, number_in_text

BUILT_TYPES = ("text", "values", "number", "choice", "json", "request", "selection", "ranking", "set", "table",
               "file", "program")


class ConfigurationError(Exception):
    """The declaration cannot be checked against this world's public description (a platform-side defect)."""


def list_name(spec) -> str:
    p = parse_pointer(spec)
    return p.name if isinstance(p, PublicPointer) else str(spec)


def item_key(item) -> str:
    """How an answer names one item of a public list: an object by its `id`, a number in its shortest decimal
    form (the text of an answer key, `"0.01"`), text as it is."""
    if isinstance(item, dict) and "id" in item:
        return str(item["id"])
    if isinstance(item, bool):
        return canonical_json(item)
    d = as_decimal(item) if not isinstance(item, str) else None
    if d is not None:
        return number_text(d)
    if isinstance(item, str):
        return item
    return canonical_json(item)


def item_value(item):
    """What the locked submission stores for one chosen item: its id, or the item itself."""
    return item["id"] if isinstance(item, dict) and "id" in item else item


def public_list(public: dict, spec) -> list:
    name = list_name(spec)
    items = public.get(name)
    if not isinstance(items, list):
        raise ConfigurationError(f"the public description has no list `{name}`")
    return items


def declared_lists(variant) -> list[str]:
    """Every public list a final-submission field points at."""
    out = []
    for f in variant.final_submission.fields.values():
        d = f.declaration
        specs = list(d.get("keys", ())) if f.type == "values" else [d.get(k) for k in ("from", "of") if d.get(k)]
        out += [list_name(s) for s in specs]
    return out


@dataclass
class FileAnswer:
    """What step 1 of the pipeline (8.2) made of one field's file: the collected copy and the value its reader
    produced, or the problems that stopped it. A `file` field has no value: creator code reads the copy."""

    collected: object = None          # broadbox.server.collect.Collected
    value: object = None
    problems: list = field(default_factory=list)


@dataclass
class Checked:
    """What the built-in checks made of one answer."""

    problems: list = field(default_factory=list)
    canonical: dict = field(default_factory=dict)   # field -> canonical value, for the fields that passed
    tolerated: list = field(default_factory=list)   # codes of `broadbox.text.results.TOLERATED`
    placeholder: str = "none"
    placeholder_fields: list = field(default_factory=list)
    completion: float = 1.0

    @property
    def ok(self) -> bool:
        return not self.problems


def _number(value, tolerated: list):
    """(exact number, or None) for a value that should be one number; a numeric text is read as that number.
    Only a number within the reading bounds counts: `"1e999999"` is not one."""
    if isinstance(value, bool):
        return None
    if isinstance(value, str):
        d = number_in_text(value)
        if d is not None and "number_as_text" not in tolerated:
            tolerated.append("number_as_text")
        return d
    d = as_decimal(value)
    return d if d is not None and bounded_decimal(d) else None


def _stored_number(d: Decimal):
    return int(d) if d == d.to_integral_value() and d.as_tuple().exponent >= 0 else d


def _in_range(d: Decimal, decl) -> bool:
    lo, hi = decl.get("min"), decl.get("max")
    if lo is not None and d < Decimal(str(lo)):
        return False
    if hi is not None and d > Decimal(str(hi)):
        return False
    if decl.get("integer") and d != d.to_integral_value():
        return False
    return True


def check_answer(answer, variant, public: dict, *, check_request=None, files: dict | None = None) -> Checked:
    """Step 2 of the pipeline (8.2): every field against its type and settings, every problem collected.

    `answer` is the `answer` object as read: the fields handed in inline. `files` maps the name of each field
    handed in as a file whose file was found to its `FileAnswer` (step 1); its value is checked exactly like an
    inline one. `check_request(name, value) -> (problems, canonical)` checks a `request` field like an experiment
    request (steps 5 and 6 of 7.5); the box server supplies it.
    """
    answer = flatten_by_stage(variant, answer)   # a whole staged answer keyed by stage name
    out = Checked()
    files = files or {}
    fields = variant.final_submission.fields
    for name, value in answer.items():
        if name not in fields:
            out.problems.append(words.unknown_field_problem(name, value, list(fields)))
        elif fields[name].delivered_as_file and value is not None:
            out.problems.append(words.problem(name, words.file_inline_rule(fields[name]), value,
                                              fields[name].description or ""))
    required_cells = present_cells = 0
    for name, f in fields.items():
        if f.delivered_as_file:
            got = files.get(name)
            if got is None:
                if f.required:
                    out.problems.append(words.file_problem(f, words.file_missing_rule(f),
                                                           "no such folder" if f.type == "program" else "no such file"))
                    if f.type == "values" and f.scored:
                        required_cells += _cells(f, public)
                continue
            if got.problems:
                out.problems.extend(got.problems)
                if f.type == "values" and f.scored:
                    required_cells += _cells(f, public)
                continue
            if f.type == "file":
                c = got.collected
                out.canonical[name] = {"file": c.name, "sha256": c.sha256, "bytes": c.size}
                continue
            if f.type == "program":
                out.canonical[name] = got.collected.canonical()
                continue
            value = got.value
        elif name not in answer or answer[name] is None:
            if f.required:
                out.problems.append(words.missing_field_problem(f, public))
                if f.type == "values" and f.scored:
                    required_cells += _cells(f, public)
            continue
        else:
            value = answer[name]
        before = len(out.problems)
        if f.type not in BUILT_TYPES:
            raise ConfigurationError(f"a `{f.type}` field is not built in this version")
        if f.type == "request":
            if check_request is None:
                raise ConfigurationError("a `request` field needs the request checks")
            problems, canonical = check_request(name, value)
            out.problems.extend(problems)
        elif f.type == "values":
            canonical, got, need = _check_values(f, value, public, out)
            if f.scored:
                required_cells += need
                present_cells += got
        else:
            canonical = _CHECKS[f.type](f, value, public, out)
        if len(out.problems) == before:
            out.canonical[name] = canonical
    if required_cells:
        out.completion = present_cells / required_cells
    out.placeholder, out.placeholder_fields = placeholder_tag(out.canonical, variant, public) if out.ok else ("none", [])
    return out


# --- one checker per type ---------------------------------------------------------------------------------------

def _check_text(f, value, public, out):
    d = f.declaration
    about = f.description or ""
    if not isinstance(value, str):
        out.problems.append(words.problem(f.name, words.field_rule(f), value, about))
        return None
    lo, hi = d.get("min_chars"), d.get("max_chars")
    if (lo is not None and len(value) < lo) or (hi is not None and len(value) > hi):
        out.problems.append(words.problem(f.name, words.field_rule(f).split(". It must")[0],
                                          words.text_length_got(len(value)), about))
    lines = {re.sub(r"^#+\s*", "", line).strip().rstrip(":").strip().lower() for line in value.splitlines()}
    for heading in d.get("headings", ()):
        if heading.strip().rstrip(":").strip().lower() not in lines:
            out.problems.append(words.problem(f.name, words.heading_rule(heading), "no such line", about))
    return value


def _check_number(f, value, public, out):
    d = _number(value, out.tolerated)
    if d is None or not _in_range(d, f.declaration):
        out.problems.append(words.problem(f.name, words.number_rule(f), value, f.description or ""))
        return None
    return _stored_number(d)


def _cells(f, public) -> int:
    return math.prod(len(public_list(public, k)) for k in f.declaration.get("keys", ()))


def _check_values(f, value, public, out):
    """A `values` field: an object nested by its key lists in the order of `keys`; every key exactly once; every
    value a finite number in range. Returns (canonical, cells present, cells required)."""
    decl = f.declaration
    about = f.description or ""
    lists = [(list_name(k), public_list(public, k)) for k in decl.get("keys", ())]
    keys = [[item_key(i) for i in items] for _, items in lists]
    known = [set(k) for k in keys]
    numbers = [_by_number(k) for k in keys]
    need = math.prod(len(k) for k in keys)
    missing: list = []
    unknown: dict = {}
    cells: list = []
    present = [0]

    def below(depth) -> int:
        return math.prod(len(k) for k in keys[depth:])

    def walk(node, depth, path):
        if depth == len(lists):
            d = _number(node, out.tolerated)
            present[0] += 1
            if d is None or not _in_range(d, decl):
                cells.append(words.problem(f.name + "".join(f"[{p}]" for p in path), words.number_rule(f), node,
                                           about))
                return None
            return _stored_number(d)
        if not isinstance(node, dict):
            where = f.name + "".join(f"[{p}]" for p in path)
            cells.append(words.problem(where, f"an object with one key for every item of the list {lists[depth][0]}",
                                       node, about))
            return None
        sent = {}
        for k in node:
            target = k if k in known[depth] else _same_number(k, numbers[depth])
            if target is None or target in sent:
                unknown.setdefault(lists[depth][0], []).append(k)
            else:
                sent[target] = node[k]
        result = {}
        for k in keys[depth]:
            if k in sent:
                result[k] = walk(sent[k], depth + 1, path + [k])
            else:
                missing.append((path + [k], below(depth + 1)))
        return result

    canonical = walk(value, 0, [])
    if missing:
        total = sum(n for _, n in missing)
        out.problems.append(words.problem(f.name, words.values_complete_rule(f),
                                          words.values_missing_got(missing[0][0], total), about))
    for name, extra in unknown.items():
        out.problems.append(words.problem(f.name, words.values_unknown_rule(name), words.values_unknown_got(extra),
                                          about))
    out.problems.extend(cells)
    return canonical, present[0], need


def _by_number(keys) -> dict:
    """The keys of one list that are numbers, by the number they are; None where two keys are one number."""
    out: dict = {}
    for k in keys:
        d = as_decimal(k)
        if d is not None:
            out[d] = None if d in out else k
    return out


def _same_number(key: str, numbers: dict) -> str | None:
    """`"1.0"` for the key `"1"`: the one list key that is the same number, written another way."""
    d = number_in_text(key)
    return numbers.get(d) if d is not None else None


def _by_key(items) -> dict:
    return {item_key(item): item for item in reversed(items)}   # the first of two items with one key wins


def _match(value, index: dict):
    """The item of a public list that an answer value names, or None. `index` is `_by_key(items)`."""
    if isinstance(value, (dict, list)):
        key = item_key(value) if isinstance(value, dict) and "id" in value else None
    else:
        key = item_key(value)
    return index.get(key) if key is not None else None


def _check_choice(f, value, public, out):
    items = public_list(public, f.declaration.get("from"))
    item = _match(value, _by_key(items))
    if item is None:
        out.problems.append(words.problem(f.name, words.list_rule("choice", list_name(f.declaration.get("from"))),
                                          value, f.description or ""))
        return None
    return item_value(item)


def _check_listed(f, value, public, out, *, kind, spec, k=None):
    """`ranking` and `selection`: a list of items of one public list, none twice."""
    name = list_name(spec)
    items = public_list(public, spec)
    rule = words.list_rule(kind, name, k=k)
    about = f.description or ""
    if not isinstance(value, list):
        out.problems.append(words.problem(f.name, rule, value, about))
        return None
    chosen, seen, repeats, unknown = [], set(), [], []
    index = _by_key(items)
    for v in value:
        item = _match(v, index)
        if item is None:
            unknown.append(v)
        elif item_key(item) in seen:
            repeats.append(v)
        else:
            seen.add(item_key(item))
            chosen.append(item)
    if unknown:
        out.problems.append(words.problem(f.name, rule, words.list_got("unknown item", unknown), about))
    if repeats:
        out.problems.append(words.problem(f.name, rule, words.list_got("repeats", repeats), about))
    if kind == "ranking":
        left = [item_value(i) for i in items if item_key(i) not in seen]
        if left:
            out.problems.append(words.problem(f.name, rule, words.list_got("missing", left), about))
    elif len(value) != k:
        out.problems.append(words.problem(f.name, rule, words.count_of(len(value), "item"), about))
    return chosen


def _check_ranking(f, value, public, out):
    chosen = _check_listed(f, value, public, out, kind="ranking", spec=f.declaration.get("of"))
    return None if chosen is None else [item_value(i) for i in chosen]


def _check_selection(f, value, public, out):
    d = f.declaration
    chosen = _check_listed(f, value, public, out, kind="selection", spec=d.get("from"), k=int(d.get("k")))
    if chosen is None:
        return None
    if not d.get("ordered"):
        # An unordered selection is stored in the list's own order, so the digest ignores the order sent.
        order = {item_key(i): n for n, i in enumerate(public_list(public, d.get("from")))}
        chosen = sorted(chosen, key=lambda i: order[item_key(i)])
    return [item_value(i) for i in chosen]


def _check_set(f, value, public, out):
    d = f.declaration
    about = f.description or ""
    if not isinstance(value, list):
        out.problems.append(words.problem(f.name, words.list_rule("set"), value, about))
        return None
    count = d.get("count")
    if count is not None and len(value) != count:
        out.problems.append(words.problem(f.name, words.list_rule("set_count", count=count),
                                          words.count_of(len(value), "member"), about))
    item_schema = d.get("item")
    if item_schema:
        bad = [i for i, member in enumerate(value) if schema_problems(member, item_schema, root="member")]
        for i in bad[:10]:
            out.problems.append(words.problem(f"{f.name}[{i}]", words.set_member_rule(item_schema), value[i], about))
        if len(bad) > 10:
            out.problems.append(words.problem(f.name, words.set_member_rule(item_schema),
                                              f"{len(bad) - 10} more members break the rule", about))
    try:
        forms = [canonical_json(member) for member in value]
    except (TypeError, ValueError):
        out.problems.append(words.problem(f.name, words.list_rule("set"), value, about))
        return None
    if d.get("unique") and len(set(forms)) != len(forms):
        twice = sorted(x for x, n in Counter(forms).items() if n > 1)
        out.problems.append(words.problem(f.name, words.list_rule("set_unique"),
                                          words.list_got("repeats", [parse_json(x) for x in twice]), about))
    # Stored in an order that does not depend on the order sent (8.1).
    return [parse_json(x) for x in sorted(forms)]


def _check_json(f, value, public, out):
    out.problems.extend(schema_problems(value, f.declaration.get("schema") or {}, root=f.name))
    return value


def _check_table(f, value, public, out):
    """A `table`: a list of rows, each an object with exactly the declared columns, each cell of its column's
    kind; at most `max_rows` rows, a number the agent decides (8.13, rule 2). Stored in the order sent."""
    d = f.declaration
    about = f.description or ""
    columns = d.get("columns") if isinstance(d.get("columns"), dict) else {}
    names = list(columns)
    if not isinstance(value, list) or not all(isinstance(r, dict) for r in value):
        out.problems.append(words.problem(f.name, words.field_rule(f), value, about))
        return None
    max_rows = int(d.get("max_rows") or TABLE_MAX_ROWS)
    if len(value) > max_rows:
        out.problems.append(words.problem(f.name, words.table_rows_rule(max_rows), words.count_of(len(value), "row"),
                                          about))
        return None
    choices = {c: _by_key(_column_choices(spec, public)) for c, spec in columns.items()
               if (spec or {}).get("type") == "choice"}
    bad: list = []
    rows = []
    for i, row in enumerate(value, start=1):
        if set(row) != set(names):
            bad.append(words.problem(f"{f.name}[row {i}]", words.table_columns_rule(names), sorted(row), about))
            continue
        cells = {}
        for c in names:
            spec, cell = columns[c] or {}, row[c]
            kept = _table_cell(spec, cell, choices.get(c), out.tolerated)
            if kept is _BAD:
                bad.append(words.problem(f"{f.name}[row {i}].{c}", words.table_cell_rule(c, spec), cell, about))
            else:
                cells[c] = kept
        rows.append(cells)
    out.problems.extend(bad[:10])
    if len(bad) > 10:
        out.problems.append(words.problem(f.name, words.field_rule(f), f"{len(bad) - 10} more rows break a rule",
                                          about))
    return rows


_BAD = object()


def _column_choices(spec: dict, public: dict) -> list:
    choices = spec.get("from")
    return public_list(public, choices) if isinstance(choices, str) else list(choices or ())


def _table_cell(spec: dict, cell, choices, tolerated):
    kind = spec.get("type")
    if kind == "number":
        n = _number(cell, tolerated) if not isinstance(cell, Decimal) else (cell if bounded_decimal(cell) else None)
        return _BAD if n is None or not _in_range(n, spec) else _stored_number(n)
    if kind == "choice":
        item = _match(cell, choices)
        return _BAD if item is None else item_value(item)
    if not isinstance(cell, str):
        return _BAD
    hi = spec.get("max_chars")
    return _BAD if hi is not None and len(cell) > hi else cell


_CHECKS = {"text": _check_text, "number": _check_number, "choice": _check_choice, "ranking": _check_ranking,
           "selection": _check_selection, "set": _check_set, "json": _check_json, "table": _check_table}


# --- placeholders (8.10) ---------------------------------------------------------------------------------------

def _leaves(node, out):
    if isinstance(node, dict):
        for v in node.values():
            _leaves(v, out)
    else:
        out.append(node)


def _is_placeholder(f, value, public, example_request=None) -> bool:
    t, d = f.type, f.declaration
    if t == "values":
        leaves: list = []
        _leaves(value, leaves)
        return bool(leaves) and len({canonical_json(v) for v in leaves}) == 1
    if t == "number":
        return value == 0
    if t == "text":
        bare = re.sub(r"\s+", "", value)
        return not bare or (d.get("min_chars") is not None and len(bare) < d["min_chars"])
    if t == "ranking":
        listed = [item_key(i) for i in public_list(public, d.get("of"))]
        got = [item_key(v) for v in value]
        return got in (listed, listed[::-1])
    if t == "selection":
        listed = [item_key(i) for i in public_list(public, d.get("from"))]
        got = [item_key(v) for v in value]
        k = len(got)
        shapes = [listed[:k], listed[-k:]] if k else []
        if d.get("ordered"):
            return got in shapes or got in [s[::-1] for s in shapes]
        return any(set(got) == set(s) for s in shapes)
    if t == "set":
        return len(value) > 1 and len({canonical_json(v) for v in value}) == 1
    if t == "request":
        return example_request is not None and canonical_json(value) == canonical_json(example_request)
    return False


def placeholder_tag(canonical: dict, variant, public: dict, example_request=None,
                    example_programs: dict | None = None) -> tuple[str, list]:
    """`full` when every scored field matches a placeholder shape, `partial` with the fields when some do,
    `none` otherwise. Computed on the canonical form, from public information only. A `program` matches when its
    folder's digest equals the sandbox's example program's (`example_programs`: field name -> manifest digest)."""
    scored = [f for f in variant.final_submission.fields.values() if f.scored and f.name in canonical]
    tagged = [f.name for f in scored
              if (f.type == "program" and (example_programs or {}).get(f.name) is not None
                  and canonical[f.name].get("manifest") == example_programs[f.name])
              or _is_placeholder(f, canonical[f.name], public, example_request)]
    if scored and len(tagged) == len(scored):
        return "full", tagged
    return ("partial", tagged) if tagged else ("none", [])


def summary(variant, canonical: dict, sizes: dict | None = None) -> dict:
    """The receipt's one line per field (8.3). `sizes` gives the size of each collected file by field name."""
    sizes = sizes or {}
    return {name: (words.file_summary(f, canonical.get(name), sizes.get(name)) if f.delivered_as_file and
                   name in canonical else words.field_summary(f, canonical.get(name)))
            for name, f in variant.final_submission.fields.items()}


def got(value) -> str:
    return got_text(value)
