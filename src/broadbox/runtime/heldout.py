"""Held-out sets (contract 5.6, 9.2, 9.3): resolving each declared set to cases, the public list of a listed
set, the files closed in experiment mode, and the same-case matcher, which uses public information only.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

from broadbox.config.canonical import canonical_json, parse_json
from broadbox.config.pointers import PrivatePointer, parse_pointer, resolve_private
from broadbox.replay.table import as_decimal


class HeldOutError(ValueError):
    """A held-out set that cannot be resolved; the message is for the creator."""


@dataclass
class HeldOutSet:
    """One declared set with its cases. Host only: the cases hold the truths."""

    name: str
    mode: str
    kind: str | None
    same_case: tuple[str, ...]
    unit: str | None
    source: str  # "pick", "private" or "instances"
    cases: list = field(default_factory=list, repr=False)
    pick: dict | None = field(default=None, repr=False)

    @property
    def listed(self) -> bool:
        return self.mode == "listed"

    def public_list(self) -> list:
        """The list named after a listed set (9.3): the inputs, never the truths, in sorted order."""
        return public_list(self.cases)


def public_list(cases) -> list:
    inputs = [c["input"] for c in cases]
    if inputs and all(isinstance(i, dict) and len(i) == 1 for i in inputs) \
            and len({next(iter(i)) for i in inputs}) == 1:
        values = [next(iter(i.values())) for i in inputs]
        return sorted(values, key=_value_sort)
    out = [{"id": c["id"], "input": c["input"]} for c in cases]
    return sorted(out, key=lambda item: canonical_json(item["input"]))


def _value_sort(v):
    d = as_decimal(v) if not isinstance(v, str) else None
    return (0, d, "") if d is not None else (1, 0, canonical_json(v))


def number_cases(name: str, cases: list, order: str = "sorted") -> list:
    """Order a set by its canonical input and give each case an id: `<set>-1`, `<set>-2`, ... (9.2). A case
    that already carries an `id` keeps it."""
    out = []
    for c in cases:
        if not isinstance(c, dict) or "input" not in c:
            raise HeldOutError(f"Case {len(out) + 1} of the held-out set `{name}` is not a case: write each case "
                               "as an object with `input` (the request fields that name it) and `truth` (what "
                               "`evaluate` compares with).")
        out.append(dict(c))
    if order != "as_given":
        out.sort(key=lambda c: canonical_json(c["input"]))
    for i, c in enumerate(out, 1):
        c.setdefault("id", f"{name}-{i}")
    return out


def duplicate_key_problems(name: str, same_case, cases) -> list[str]:
    """Two cases of one set with the same case key (test E5)."""
    if not same_case:
        return []
    seen: dict[str, str] = {}
    problems = []
    for c in cases:
        inp = c["input"] if isinstance(c["input"], dict) else {}
        key = canonical_json({f: spelling_key(inp.get(f)) for f in same_case})
        if key in seen:
            problems.append(f"The held-out set `{name}` has two cases with the same case key {key} "
                            f"(`{seen[key]}` and `{c['id']}`).")
        else:
            seen[key] = str(c["id"])
    return problems


def load_case_file(path: Path) -> list:
    """A JSON file holding a list of cases, or JSON Lines with one case per line (5.6). Raises `HeldOutError`
    with plain words for a file that is missing or not JSON."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise HeldOutError(f"`private/{path.name}` does not exist.") from None
    except (OSError, UnicodeDecodeError) as e:
        raise HeldOutError(f"`private/{path.name}` cannot be read ({e}).") from None
    stripped = text.strip()
    where = "the file" if stripped.startswith("[") else "line 1"
    try:
        if stripped.startswith("["):
            data = parse_json(stripped)
        else:
            data = []
            for n, line in enumerate(text.splitlines(), 1):
                if line.strip():
                    where = f"line {n}"
                    data.append(parse_json(line))
    except ValueError:
        looks_csv = path.suffix.lower() in (".csv", ".tsv") or (
            bool(stripped) and not stripped.startswith(("{", "[")) and "," in stripped.splitlines()[0])
        kind = " It looks like a table (CSV); a held-out file is JSON." if looks_csv else ""
        raise HeldOutError(f"`private/{path.name}` is not JSON ({where} cannot be read).{kind} Write a JSON "
                           "list of cases, `[case, case, ...]`, or JSON Lines with one case per line.") from None
    if not isinstance(data, list):
        raise HeldOutError(f"`private/{path.name}` must hold a list of cases, `[case, case, ...]`.")
    return data


def plain_inputs(cases, fields) -> list:
    """Cases given as their input alone, as a plain object of request fields, wrapped as `{"input": ...}`."""
    out = []
    for c in cases:
        if isinstance(c, dict) and c and "input" not in c and fields and set(c) <= set(fields):
            out.append({"input": c})
        else:
            out.append(c)
    return out


def truth_pointers(cases) -> list[str]:
    """The `private:` truth files that cases name (9.2)."""
    found = []
    for c in cases:
        t = c.get("truth") if isinstance(c, dict) else None
        if isinstance(parse_pointer(t), PrivatePointer):
            found.append(t)
    return found


def protected_files(variant, sandbox_dir) -> frozenset:
    """The private files closed in experiment mode (6.5): every file a held-out set's `cases` names, the truth
    files its cases name, and the reference answer files."""
    folder = Path(sandbox_dir)
    out = set()
    for decl in variant.held_out.values():
        if isinstance(parse_pointer(decl.cases), PrivatePointer):
            try:
                path = resolve_private(decl.cases, folder, variant.name)
            except Exception:
                continue
            out.add(path)
            if path.is_file():
                try:
                    for t in truth_pointers(load_case_file(path)):
                        out.add(resolve_private(t, folder, variant.name))
                except Exception:
                    pass
    for rel in ("reference.json", f"{variant.name}/reference.json"):
        try:
            out.add(resolve_private(rel, folder, variant.name))
        except Exception:
            pass
    return frozenset(out)


# --- the same-case matcher ------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Match:
    """A request unit that matches a listed case. `fields` holds one entry per `same_case` field."""

    set: str
    list_name: str
    label: object  # the list's value for a one-field case, or the case id
    case_id: str | None
    unit: str  # "request" or "request.conditions[2]"
    fields: tuple

    def to_dict(self) -> dict:
        return {"set": self.set, "list": self.list_name, "label": self.label, "case_id": self.case_id,
                "unit": self.unit, "fields": [dict(f) for f in self.fields]}


@dataclass(frozen=True)
class _ListedSet:
    name: str
    same_case: tuple
    unit: str | None
    resolution: dict
    inputs: tuple  # (label, case_id or None, input)


class HeldOutMatcher:
    """Which listed cases a request matches, and through which fields (9.2, 9.3).

    Built from the configuration, the request schema and the public description only, so its answer reveals
    nothing hidden. Secret sets never cause a refusal and are not here.
    """

    def __init__(self, variant, public_description: dict, request_schema: dict | None):
        self.schema = request_schema or {}
        sets = []
        for name, decl in variant.held_out.items():
            if decl.mode != "listed" or decl.kind in ("new_world", "new_rule"):
                continue
            items = public_description.get(name)
            if not isinstance(items, list):
                continue
            inputs = []
            for item in items:
                if isinstance(item, dict) and "input" in item:
                    inputs.append((item.get("id"), item.get("id"), item["input"]))
                elif decl.same_case and len(decl.same_case) == 1:
                    inputs.append((item, None, {decl.same_case[0]: item}))
            same = tuple(decl.same_case or ())
            sets.append(_ListedSet(name, same, decl.unit, dict(decl.declaration.get("resolution") or {}),
                                   tuple(inputs)))
        self._sets = tuple(sets)

    @property
    def set_names(self) -> tuple[str, ...]:
        return tuple(s.name for s in self._sets)

    def match(self, request) -> list[Match]:
        found = []
        for s in self._sets:
            for unit_path, unit, unit_schema in _units(request, s.unit, self.schema):
                if not isinstance(unit, dict):
                    continue
                for label, case_id, inp in s.inputs:
                    fields = s.same_case or tuple(inp)
                    hit = []
                    for f in fields:
                        if f not in unit or f not in inp:
                            break
                        fs = (unit_schema.get("properties") or {}).get(f, {}) if isinstance(unit_schema, dict) else {}
                        if not _same(unit[f], inp[f], fs, s.resolution.get(f)):
                            break
                        hit.append({"field": f"{unit_path}.{f}", "got": unit[f],
                                    "about": fs.get("description", "") if isinstance(fs, dict) else ""})
                    else:
                        if hit:
                            found.append(Match(s.name, s.name, label, case_id, unit_path, tuple(hit)))
        return found


def _units(request, unit_spec, schema):
    """The experimental units of a request: the request itself, or each item of a list such as
    `conditions[]` (5.6)."""
    if not unit_spec or unit_spec in ("request", "$"):
        yield "request", request, schema
        return
    parts = unit_spec.split(".")
    node, sch, path = request, schema, "request"
    for i, part in enumerate(parts):
        is_list = part.endswith("[]")
        key = part[:-2] if is_list else part
        if not isinstance(node, dict) or key not in node:
            return
        node = node[key]
        sch = ((sch or {}).get("properties") or {}).get(key, {}) if isinstance(sch, dict) else {}
        path = f"{path}.{key}"
        if is_list:
            if not isinstance(node, list):
                return
            item_schema = sch.get("items", {}) if isinstance(sch, dict) else {}
            rest = ".".join(parts[i + 1:])
            for j, item in enumerate(node):
                if rest:
                    for sub in _units(item, rest, item_schema):
                        yield sub[0].replace("request", f"{path}[{j}]", 1), sub[1], sub[2]
                else:
                    yield f"{path}[{j}]", item, item_schema
            return
    yield path, node, sch


def fold_text(text: str) -> str:
    """Text as the same-case rule compares it: Unicode compatibility form (NFKC), case folded, whitespace trimmed
    and runs of whitespace collapsed to one space. `" Brca1\n"`, `"BRCA1"` and `"ＢＲＣＡ１"` are one name."""
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def spelling_key(value):
    """A value with every text inside it folded (`fold_text`); numbers and everything else unchanged."""
    if isinstance(value, str):
        return fold_text(value)
    if isinstance(value, list):
        return [spelling_key(v) for v in value]
    if isinstance(value, dict):
        return {k: spelling_key(v) for k, v in value.items()}
    return value


def _same(a, b, field_schema, resolution) -> bool:
    # Refusing a listed case is free and public, so text matches across spelling variants a creator's code
    # would normalise (case, surrounding or repeated whitespace, compatibility forms).
    a, b = spelling_key(a), spelling_key(b)
    if isinstance(a, list) and isinstance(b, list):
        if isinstance(field_schema, dict) and field_schema.get("unordered"):
            a, b = sorted(a, key=canonical_json), sorted(b, key=canonical_json)
        return canonical_json(a) == canonical_json(b)
    na = None if isinstance(a, (bool, str)) else as_decimal(a)
    nb = None if isinstance(b, (bool, str)) else as_decimal(b)
    if na is not None and nb is not None:
        # A declared resolution applies on a grid too: a grid finer than the resolution would otherwise let the
        # next grid value through (code review, 2026-12-01).
        if not resolution:
            return na == nb
        if "ratio" in resolution:
            # Within a factor of each other, on the same side of 0: two negatives compare by size. 0 is within no
            # factor of anything but itself (check test E5 fails a held-out case at 0 under a `ratio` rule).
            if na == 0 or nb == 0 or (na < 0) != (nb < 0):
                return na == nb
            na, nb = abs(na), abs(nb)
            r = as_decimal(resolution["ratio"])
            return max(na, nb) / min(na, nb) <= r
        if "abs" in resolution:
            return abs(na - nb) <= as_decimal(resolution["abs"])
        return na == nb
    if isinstance(a, str) and isinstance(b, str) and resolution:
        if "hamming" in resolution:
            return len(a) == len(b) and sum(x != y for x, y in zip(a, b)) <= int(resolution["hamming"])
        if "edit" in resolution:
            return _within_edit(a, b, int(resolution["edit"]))
    try:
        return canonical_json(a) == canonical_json(b)
    except (TypeError, ValueError):
        return a == b


def _within_edit(a: str, b: str, k: int) -> bool:
    """Whether the edit distance between `a` and `b` is at most `k`. Only the band of width `k` around the
    diagonal is computed, and lengths more than `k` apart stop at once: this runs on every request against every
    listed case, inside the run's queue (code review, 2026-12-01)."""
    if abs(len(a) - len(b)) > k:
        return False
    if k <= 0:
        return a == b
    far = k + 1
    prev = [j if j <= k else far for j in range(len(b) + 1)]
    for i in range(1, len(a) + 1):
        lo, hi = max(1, i - k), min(len(b), i + k)
        cur = [far] * (len(b) + 1)
        cur[0] = i if i <= k else far
        for j in range(lo, hi + 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (a[i - 1] != b[j - 1]), far)
        if min(cur[max(0, lo - 1):hi + 1]) > k:
            return False
        prev = cur
    return prev[len(b)] <= k


def _edit_distance(a: str, b: str) -> int:
    prev = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cur = [i]
        for j, y in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (x != y)))
        prev = cur
    return prev[-1]

