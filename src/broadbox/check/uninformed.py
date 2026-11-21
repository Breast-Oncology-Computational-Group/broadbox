"""Uninformed answers (contract 13.5): answers built from the field types of `final_submission` and the public
description, with no knowledge of the hidden state.

Three kinds, per scored field:

- fixed answers, which are also the placeholder shapes of contract 8.10 (all zeros, the middle of the range,
  the candidates as listed, the repository's example);
- random answers, drawn from the type's own sampler;
- answers built from the reference answer in `check` only: the reference's own values permuted across keys,
  and every case predicted with the mean or the median of the reference's values.

A submission with several scored fields combines one answer per field. Fields with the role `reviewed` or
`recorded` are filled with the smallest valid content and take no part. Every answer is produced in the form
the box server would lock (a selection in the list's order, a set sorted), so it can be scored directly.
"""

from __future__ import annotations

import itertools
import json
import statistics
from dataclasses import dataclass
from decimal import Decimal

from broadbox.config import canonical_json
from broadbox.server import submission as answers

from .generate import CannotGenerate, generate, generate_valid

MAX_FIXED = 24
ROUND = 4   # decimals kept in a random number, so a large answer still fits the typed limit


@dataclass(frozen=True)
class Shape:
    """One fixed answer of one field."""

    name: str        # all_zeros, middle_of_range, as_listed, ...
    words: str       # "all zeros", "the middle of the range (0.75)"
    value: object


@dataclass(frozen=True)
class Answer:
    name: str        # the shape or family name, as the JSON report writes it
    words: str       # the same in plain words, as the baseline table prints it
    kind: str        # "fixed", "example", "prior" or "random"
    answer: dict     # every field of the final submission


def _num(value):
    """A number as an answer holds it: a whole number as `int`, anything else as `float`."""
    if isinstance(value, Decimal):
        value = float(value)
    if isinstance(value, float) and value == int(value) and abs(value) < 1e15:
        return int(value)
    return value


def _words(x) -> str:
    return f"{_num(x):g}" if not isinstance(_num(x), int) else str(_num(x))


def _leaves(node, out):
    if isinstance(node, dict):
        for k in sorted(node):
            _leaves(node[k], out)
    else:
        out.append(node)
    return out


class Sampler:
    """Builds the uninformed answers of one variant on one world."""

    def __init__(self, variant, public: dict, *, example_submission=None, example_request=None,
                 request_schema=None, accept_request=None, canonical_request=None, reference=None):
        self.variant = variant
        self.public = public
        self.example = example_submission if isinstance(example_submission, dict) else None
        self.example_request = example_request
        self.request_schema = request_schema
        self.accept_request = accept_request
        self.canonical_request = canonical_request or (lambda r: r)
        self.reference = reference if isinstance(reference, dict) else None
        self.fields = variant.final_submission.fields
        self.scored = {n: f for n, f in self.fields.items() if f.scored}
        self.unsupported: dict[str, str] = {}   # scored field -> why it has no random answers
        self.no_range: list[str] = []           # scored `number` and `values` fields with no finite range
        self.stops: list[str] = []              # reasons no valid answer can be built at all (13.5)
        self._fixed = {n: self._fixed_shapes(f) for n, f in self.fields.items()}
        for n, f in self.scored.items():
            self._random_reason(n, f)

    # --- one field ------------------------------------------------------------------------------------------

    def _keys(self, f) -> list[list[str]]:
        return [[answers.item_key(i) for i in answers.public_list(self.public, k)]
                for k in f.declaration.get("keys", ())]

    def _nested(self, f, leaf):
        """A `values` answer: nested by the field's key lists, each leaf from `leaf(index)`."""
        keys = self._keys(f)
        counter = itertools.count()

        def build(depth):
            if depth == len(keys):
                return leaf(next(counter))
            return {k: build(depth + 1) for k in keys[depth]}

        return build(0)

    def _bounds(self, f):
        d = f.declaration
        lo, hi = d.get("min"), d.get("max")
        return (None if lo is None else float(lo), None if hi is None else float(hi), bool(d.get("integer")))

    def _number_shapes(self, f) -> list[tuple[str, str, object]]:
        lo, hi, integer = self._bounds(f)
        out = []
        if (lo is None or lo <= 0) and (hi is None or hi >= 0):
            out.append(("all_zeros", "all zeros", 0))
        if lo is not None and hi is not None:
            mid = (lo + hi) / 2
            mid = round(mid) if integer else mid
            out.append(("middle_of_range", f"the middle of the range ({_words(mid)})", _num(mid)))
        if lo is not None:
            out.append(("all_minimum", f"all at the minimum ({_words(lo)})", _num(lo)))
        if hi is not None:
            out.append(("all_maximum", f"all at the maximum ({_words(hi)})", _num(hi)))
        if not out:
            out.append(("all_zeros", "all zeros", 0))
        seen, unique = set(), []
        for shape in out:           # a range that starts at 0 gives "all zeros" and "all at the minimum" once
            if shape[2] not in seen:
                seen.add(shape[2])
                unique.append(shape)
        return unique

    def _items(self, f, key) -> list:
        return list(answers.public_list(self.public, f.declaration.get(key)))

    def _fixed_shapes(self, f) -> list[Shape]:
        t, d = f.type, f.declaration
        try:
            if t == "values":
                return [Shape(n, w, self._nested(f, lambda i, v=v: v)) for n, w, v in self._number_shapes(f)]
            if t == "number":
                return [Shape(n, w.replace("all zeros", "zero").replace("all at ", "at "), v)
                        for n, w, v in self._number_shapes(f)]
            if t == "ranking":
                items = [answers.item_value(i) for i in self._items(f, "of")]
                return [Shape("listed_order", "the candidates in the order listed", items),
                        Shape("listed_order_reversed", "the candidates in reverse order", items[::-1])]
            if t == "selection":
                items = [answers.item_value(i) for i in self._items(f, "from")]
                k = int(d.get("k"))
                if k > len(items):
                    self.stops.append(f"The field `{f.name}` asks for {k} items from a list of {len(items)}.")
                    return []
                return [Shape("first_k", f"the first {k} as listed", items[:k]),
                        Shape("last_k", f"the last {k} as listed", items[-k:])]
            if t == "choice":
                items = [answers.item_value(i) for i in self._items(f, "from")]
                if not items:
                    self.stops.append(f"The list the field `{f.name}` chooses from is empty.")
                    return []
                return [Shape("first_item", "the first item listed", items[0])]
            if t == "request":
                if self.example_request is not None:
                    return [Shape("example_request", "the repository's example request",
                                  self.canonical_request(self.example_request))]
                return []
            if t == "text":
                lo = d.get("min_chars") or 0
                body = "\n".join(d.get("headings", ()))
                body = body + "." * max(0, lo - len(body))
                return [Shape("empty_text", "empty text" if not body else "the shortest text allowed", body)]
            if t == "set":
                if d.get("unique"):
                    return self._example_shape(f)
                import numpy as np

                member = generate(d.get("item") or {}, np.random.default_rng(0))
                return [Shape("identical_members", "every member identical", [member] * int(d.get("count") or 2))]
            return self._example_shape(f)
        except (answers.ConfigurationError, CannotGenerate, TypeError, ValueError) as e:
            self.stops.append(f"No fixed answer can be built for the field `{f.name}`: {e}.")
            return []

    def _example_shape(self, f) -> list[Shape]:
        if self.example is not None and f.name in self.example:
            return [Shape("example", "the repository's example", self.example[f.name])]
        return []

    def _random_reason(self, name, f) -> None:
        t = f.type
        lo, hi, _ = self._bounds(f) if t in ("values", "number") else (0, 0, False)
        if t in ("values", "number") and (lo is None or hi is None):
            self.unsupported[name] = (f"the field `{name}` declares no finite range (`min` and `max`), so no "
                                      "random answer can be drawn for it")
            if name not in self.no_range:
                self.no_range.append(name)
        elif t in ("json", "table", "file", "program"):
            self.unsupported[name] = (f"the field `{name}` has the open type `{t}`, whose random answers need "
                                      "`uninformed` in `public.py`; this entry is not available in this version")
        elif t == "text":
            self.unsupported[name] = f"the field `{name}` is free text, which code does not score"
        elif t == "request" and not self.request_schema:
            self.unsupported[name] = f"the field `{name}` is a request and the sandbox has no request format"

    def _random_value(self, f, rng):
        t, d = f.type, f.declaration
        if t in ("values", "number"):
            lo, hi, integer = self._bounds(f)

            def draw(_=None):
                if integer:
                    return int(rng.integers(int(lo), int(hi) + 1))
                return round(float(rng.uniform(lo, hi)), ROUND)

            return self._nested(f, draw) if t == "values" else draw()
        if t == "ranking":
            items = [answers.item_value(i) for i in self._items(f, "of")]
            return [items[int(i)] for i in rng.permutation(len(items))]
        if t == "selection":
            items = [answers.item_value(i) for i in self._items(f, "from")]
            picked = [int(i) for i in rng.choice(len(items), size=int(d.get("k")), replace=False)]
            if not d.get("ordered"):
                picked.sort()
            return [items[i] for i in picked]
        if t == "choice":
            items = [answers.item_value(i) for i in self._items(f, "from")]
            return items[int(rng.integers(len(items)))]
        if t == "set":
            count = int(d.get("count") or 3)
            schema = {"type": "array", "items": d.get("item") or {}, "minItems": count, "maxItems": count,
                      "uniqueItems": bool(d.get("unique"))}
            members = generate(schema, rng)
            return [json.loads(x) for x in sorted(canonical_json(m) for m in members)]
        if t == "request":
            found = generate_valid(self.request_schema, rng, 1, accept=self.accept_request)
            if not found:
                raise CannotGenerate("no valid request could be generated")
            return self.canonical_request(found[0])
        raise CannotGenerate(f"no random sampler for the type `{t}`")

    # --- whole answers ---------------------------------------------------------------------------------------

    def _filler(self) -> dict:
        """The smallest valid content of every field that is not scored."""
        out = {}
        for name, f in self.fields.items():
            if f.scored or not f.required:
                continue
            shapes = self._fixed.get(name) or []
            if shapes:
                out[name] = shapes[0].value
        return out

    def fixed(self) -> list[Answer]:
        """Every fixed uninformed answer: the combinations of each scored field's shapes, then the repository's
        example final submission."""
        out = []
        names = list(self.scored)
        per_field = [self._fixed.get(n) or [] for n in names]
        if names and all(per_field):
            combos = list(itertools.product(*per_field))
            if len(combos) > MAX_FIXED:
                longest = max(len(p) for p in per_field)
                combos = [tuple(p[i % len(p)] for p in per_field) for i in range(longest)]
            for combo in combos:
                answer = {**self._filler(), **{n: s.value for n, s in zip(names, combo)}}
                if len(names) == 1:
                    name, words = combo[0].name, combo[0].words
                else:
                    name = "+".join(s.name for s in combo)
                    words = "; ".join(f"{n} {s.words}" for n, s in zip(names, combo))
                out.append(Answer(name, words, "fixed", answer))
        if self.example is not None:
            out.append(Answer("format_example", "the example final submission", "example", dict(self.example)))
        return out

    def draft(self) -> tuple[dict | None, str | None]:
        """An example final submission made of valid placeholder values, for `check` to draft when a sandbox has
        none: the middle of each declared range, the first items of a list, the smallest text, the example
        request. Returns (answer, None), or (None, why no valid answer can be written)."""
        import numpy as np

        if self.stops:
            return None, self.stops[0]
        answer = {}
        for name, f in self.fields.items():
            if not f.required and not f.scored:
                continue
            shapes = {s.name: s for s in self._fixed.get(name) or []}
            if f.type in ("values", "number") and shapes:
                chosen = shapes.get("middle_of_range") or next(iter(shapes.values()))
                answer[name] = chosen.value
            elif f.type == "request":
                if "example_request" in shapes:
                    answer[name] = shapes["example_request"].value
                    continue
                try:
                    answer[name] = self._random_value(f, np.random.default_rng(0))
                except (CannotGenerate, TypeError, ValueError):
                    return None, (f"the field `{name}` is a request, and no valid request could be written for "
                                  "it; add an example request first")
            elif f.type == "set" and "identical_members" not in shapes:
                try:
                    answer[name] = self._random_value(f, np.random.default_rng(0))
                except (CannotGenerate, TypeError, ValueError):
                    return None, f"no valid members could be written for the field `{name}`"
            elif f.type in ("json", "table", "file", "program"):
                return None, (f"the field `{name}` has the open type `{f.type}`, which `check` cannot fill in "
                              "from its declaration")
            elif shapes:
                answer[name] = next(iter(shapes.values())).value
            else:
                return None, f"no valid value could be written for the field `{name}`"
        return answer, None

    def prior(self) -> list[Answer]:
        """Built from the reference answer, in `check` only: every case predicted with the mean, and with the
        median, of the reference's values. Only for `values` fields with at least three cases: the mean of one
        number is the number itself."""
        if self.reference is None:
            return []
        out = []
        for stat, label in (("mean", "prior_mean"), ("median", "prior_median")):
            answer, used = dict(self._filler()), False
            for name, f in self.scored.items():
                ref = self.reference.get(name)
                leaves = [x for x in _leaves(ref, []) if isinstance(x, (int, float)) and not isinstance(x, bool)] \
                    if f.type == "values" else []
                if len(leaves) >= 3:
                    value = statistics.fmean(leaves) if stat == "mean" else statistics.median(leaves)
                    lo, hi, _ = self._bounds(f)
                    value = min(max(value, lo if lo is not None else value), hi if hi is not None else value)
                    answer[name] = self._nested(f, lambda i, v=value: round(v, 6))
                    used = True
                elif self._fixed.get(name):
                    answer[name] = self._fixed[name][0].value
                else:
                    used = False
                    break
            if used:
                # Named in words a scientist knows, since the review sheet quotes it as the best answer made with
                # no knowledge: "an answer that gives every case the average".
                kind = getattr(self.variant.final_evaluation, "reference_kind", None)
                values = {"best_known": "the best known answer's values",
                          "sample": "the sample answer's values"}.get(kind, "the true values")
                stat_words = "average" if stat == "mean" else "median"
                out.append(Answer(label, f"every case given the {stat_words} of {values}", "prior", answer))
        return out

    def random_families(self) -> dict:
        """`{family name: (words, draw)}`, where `draw(rng)` returns one whole answer."""
        if not self.scored or any(n in self.unsupported for n in self.scored):
            return {}
        types = {f.type for f in self.scored.values()}
        single = {"values": ("random_within_bounds", "random within bounds"),
                  "number": ("random_within_bounds", "random within bounds"),
                  "ranking": ("random_orders", "random orders"), "selection": ("random_picks", "random picks"),
                  "choice": ("random_choice", "a random item"), "set": ("random_members", "random valid members"),
                  "request": ("random_valid_designs", "random valid designs")}
        name, words = single[next(iter(types))] if len(types) == 1 else ("random", "random valid answers")

        def draw(rng):
            return {**self._filler(), **{n: self._random_value(f, rng) for n, f in self.scored.items()}}

        families = {name: (words, draw)}
        permutable = [n for n, f in self.scored.items() if f.type == "values" and self._permutable(n, f)]
        if permutable:
            def permuted(rng):
                answer = draw(rng)
                for n in permutable:
                    leaves = _leaves(self.reference[n], [])
                    order = rng.permutation(len(leaves))
                    lo, hi, _ = self._bounds(self.scored[n])
                    answer[n] = self._nested(self.scored[n], lambda i: min(max(leaves[int(order[i])], lo), hi))
                return answer

            families["reference_permuted"] = ("the reference answer's values permuted", permuted)
        return families

    def _permutable(self, name, f) -> bool:
        ref = (self.reference or {}).get(name)
        if not isinstance(ref, dict):
            return False
        try:
            cells = 1
            for keys in self._keys(f):
                cells *= len(keys)
        except answers.ConfigurationError:
            return False
        leaves = _leaves(ref, [])
        return len(leaves) == cells and cells >= 3 and all(
            isinstance(x, (int, float)) and not isinstance(x, bool) for x in leaves)


# What each kind of random answer is, in words a scientist reads beside the score tables and on the review sheet.
FAMILY_MEANING = {
    "random_within_bounds": "each value drawn at random between the lowest and the highest value the answer format "
                            "allows",
    "reference_permuted": "the true values themselves, shuffled among the cases",
    "random_choice": "an item picked at random from the list",
    "random": "each part of the answer drawn at random within what the answer format allows",
    "random_orders": "the items put in a random order",
    "random_picks": "items picked at random",
    "random_members": "members picked at random",
    "random_valid_designs": "a design drawn at random within what the request format allows",
}


def family_label(family: str, words: str, reference_kind: str | None = None) -> str:
    """The row label of a kind of random answer: its words, or "true values permuted" for the shuffled truth."""
    if family == "reference_permuted":
        return ("true" if reference_kind in (None, "true_answer") else "reference") + " values permuted"
    return words


def family_meaning(family: str, reference_kind: str | None = None) -> str | None:
    if family == "reference_permuted" and reference_kind not in (None, "true_answer"):
        return "the reference answer's own values, shuffled among the cases"
    return FAMILY_MEANING.get(family)
