"""The replay kit (contract 5.8): `oracle`, `validate_request` and `evaluate` for a recorded table, and
everything it derives from `oracle.replay` and `held_out`.

The same object serves the host (derivation, the pick, the reference answer, the noise ceiling) and the sandbox
worker (`oracle`, `evaluate`), and follows the function contract of section 6: `oracle` returns a report or
`Refused`, `evaluate` returns one value per computed result, and both raise only on a defect.
"""

from __future__ import annotations

import copy
import hashlib
import statistics
from dataclasses import dataclass
from decimal import Decimal
from math import prod

from broadbox.config.canonical import canonical_json
from broadbox.config.pointers import PublicPointer, parse_pointer
from broadbox.runtime.api import Refused, ResultValue, missing, not_comparable, scored

from . import measures
from .table import Table, as_decimal, json_number, key_text, sort_key


class KitError(Exception):
    """A defect of the kit's configuration or of a hidden state handed to it. `fix` is what to do where the kit
    would compute the results itself; a caller that knows the sandbox has its own `evaluate` says something
    else (the reference answer then comes from `private/reference.json`)."""

    def __init__(self, message, fix=None):
        super().__init__(message)
        self.fix = fix


# Where the kit's own scoring cannot serve the answer format: the sandbox scores with its own code instead.
OWN_EVALUATE_FIX = "Write `evaluate` in `sandbox.py` instead."


@dataclass(frozen=True)
class Slot:
    """One level of an answer's keys: a key column, a listed held-out set, or the measured cells of a set."""

    kind: str  # "column", "set" or "cells"
    list_name: str
    columns: tuple[str, ...]
    set_name: str | None = None


@dataclass(frozen=True)
class InvalidExample:
    """A request the kit derives that must be refused (5.8). `reads_before` earlier charged reads come first."""

    kind: str  # "unknown_value", "never_measured", "after_last_replicate", "held_out"
    request: dict
    code: str  # "invalid_request" or "held_out"
    reads_before: int = 0

    def to_dict(self) -> dict:
        return {"kind": self.kind, "request": self.request, "code": self.code, "reads_before": self.reads_before}


def _mean(values):
    return sum(values) / len(values)


class ReplayKit:
    def __init__(self, variant, table: Table, *, sandbox_name: str | None = None, task: str = "default"):
        replay = variant.oracle.replay
        if replay is None:
            raise KitError("the variant has no `oracle.replay` block")
        self.variant = variant
        self.sandbox_name = sandbox_name
        self.task = task
        self.key_columns = tuple(replay.key_columns)
        self.value_columns = tuple(replay.value_columns)
        self.replicate_column = replay.replicate_column
        self.group_column = replay.group_column
        self.descriptions = dict(replay.descriptions)
        self.repeats = variant.repeats
        self.problems: list[str] = []
        self.table = table
        self._read(table)

    # --- reading -----------------------------------------------------------------------------------------

    def _read(self, table: Table) -> None:
        named = [*self.key_columns, *self.value_columns]
        named += [c for c in (self.replicate_column, self.group_column) if c]
        absent = [c for c in named if c not in table.columns]
        if absent:
            self.problems.append("The table has no column " + ", ".join(f"`{c}`" for c in absent) + ". Its "
                                 "columns are " + ", ".join(f"`{c}`" for c in table.columns) + ".")
        if not table.rows:
            self.problems.append("The table has no rows.")
        self.numeric = {}
        for c in self.key_columns:
            vals = [r.get(c, "") for r in table.rows]
            self.numeric[c] = bool(vals) and all(as_decimal(v) is not None for v in vals)
        for c in self.value_columns:
            bad = [r.get(c, "") for r in table.rows if as_decimal(r.get(c, "")) is None]
            if bad:
                self.problems.append(f"The value column `{c}` holds {len(bad)} entries that are not numbers, such "
                                     f"as {bad[0]!r}. Every measurement must be a number.")
        rep_numeric = bool(self.replicate_column) and all(
            as_decimal(r.get(self.replicate_column, "")) is not None for r in table.rows)
        self.cells: dict[tuple, list[dict]] = {}
        for r in table.rows:
            key = tuple(key_text(r.get(c, ""), self.numeric[c]) for c in self.key_columns)
            if any(k in (None, "") for k in key):
                self.problems.append(f"A row has an empty key: {r!r}.")
                continue
            self.cells.setdefault(key, []).append(r)
        if self.replicate_column:
            for key, rows in self.cells.items():
                labels = [r.get(self.replicate_column, "") for r in rows]
                if len(set(labels)) != len(labels):
                    self.problems.append(f"The condition {self._describe_key(key)} has two rows with the same "
                                         f"`{self.replicate_column}`.")
                rows.sort(key=lambda r: sort_key(key_text(r.get(self.replicate_column, ""), rep_numeric) or "",
                                                 rep_numeric))
        self.values = {c: sorted({k[i] for k in self.cells}, key=lambda t, c=c: sort_key(t, self.numeric[c]))
                       for i, c in enumerate(self.key_columns)}
        self.full_grid = len(self.cells) == prod(len(v) for v in self.values.values())
        self.replicates = {key: len(rows) for key, rows in self.cells.items()}
        self.groups: dict[tuple, str] = {}
        self.grouped_column: str | None = None
        if self.group_column and self.group_column in table.columns:
            self._read_groups(table)

    def _read_groups(self, table: Table) -> None:
        """Find the key column the group column groups (5.8: it "groups the held-out entities"): the first
        column, among a held-out set's one `same_case` column and then the key columns in order, that has one
        group for each of its values. `self.groups` maps each of its values to the group."""
        candidates = [s.same_case[0] for s in self.variant.held_out.values()
                      if s.same_case and len(s.same_case) == 1 and s.same_case[0] in self.key_columns]
        candidates += [c for c in self.key_columns if c not in candidates]
        first_clash = None
        for col in candidates:
            seen: dict[str, set] = {}
            for r in table.rows:
                seen.setdefault(key_text(r.get(col, ""), self.numeric[col]), set()).add(r.get(self.group_column, ""))
            clash = next(((v, gs) for v, gs in sorted(seen.items()) if len(gs) > 1), None)
            if clash is None:
                self.grouped_column = col
                self.groups = {(v,): next(iter(gs)) for v, gs in seen.items()}
                return
            first_clash = first_clash or (col, clash)
        col, (value, gs) = first_clash
        self.problems.append(
            f"`{self.group_column}` is the group column: it groups the held-out entities (such as the target class "
            "of each compound), so it must name one group for each value of one key column. No key column has "
            f"one group per value: for example {col} {value} has " + ", ".join(sorted(gs)) + ". Set "
            "`oracle.replay.group_column` to a column that is the same in every row of one value of a key column, "
            "or remove it (the `group_mean` strategy then does not run).")

    def group_key_column(self) -> str | None:
        """The key column whose values the group mapping is keyed by, or None."""
        return self.grouped_column

    def entity_columns(self) -> tuple[str, ...]:
        """The columns that name one entity: the `same_case` of a held-out set, else the first key column."""
        for s in self.variant.held_out.values():
            if s.same_case and all(c in self.key_columns for c in s.same_case):
                return tuple(s.same_case)
        return self.key_columns[:1]

    def _describe_key(self, key) -> str:
        return ", ".join(f"{c} {v}" for c, v in zip(self.key_columns, key))

    def _describe_entity(self, cols, ent) -> str:
        return ", ".join(f"{c} {v}" for c, v in zip(cols, ent))

    def typed(self, column: str, text: str):
        """A key value as it appears in a request: a number for a numeric column, text otherwise."""
        return json_number(Decimal(text)) if self.numeric.get(column) else text

    def cell_of(self, request) -> tuple | None:
        if not isinstance(request, dict):
            return None
        key = tuple(key_text(request.get(c), self.numeric[c]) for c in self.key_columns)
        return None if any(k is None for k in key) else key

    # --- derived formats and lists ------------------------------------------------------------------------

    def request_schema(self) -> dict:
        props = {}
        for c in self.key_columns:
            if self.numeric[c]:
                props[c] = {"type": "number", "enum": [self.typed(c, t) for t in self.values[c]]}
            else:
                props[c] = {"type": "string", "enum": list(self.values[c])}
            props[c]["description"] = self.descriptions.get(c, c)
        return {"type": "object", "properties": props, "required": list(self.key_columns),
                "additionalProperties": False}

    def report_schema(self) -> dict:
        props = {}
        for c in self.value_columns:
            if self.repeats == "fresh":
                props[c] = {"type": "number"}
            else:
                props[c] = {"type": "array", "items": {"type": "number"}}
            props[c]["description"] = self.descriptions.get(c, c)
        return {"type": "object", "properties": props, "required": list(self.value_columns),
                "additionalProperties": False}

    def public_lists(self) -> dict:
        """The lists that do not depend on a held-out set (5.8): one per key column, the measured conditions
        when the table is not a full grid, the replicate counts with `repeats: fresh`, and each entity's group.
        """
        lists: dict = {c: [self.typed(c, t) for t in self.values[c]] for c in self.key_columns}
        if not self.full_grid:
            lists["measured_conditions"] = [self._typed_cell(k) for k in sorted(self.cells, key=self._cell_sort)]
        if self.repeats == "fresh":
            counts = set(self.replicates.values())
            if len(counts) == 1:
                lists["replicates"] = counts.pop()
            else:
                lists["replicates"] = [{**self._typed_cell(k), "replicates": n}
                                       for k, n in sorted(self.replicates.items(), key=lambda kv: self._cell_sort(kv[0]))]
        if self.grouped_column:
            col = self.grouped_column
            lists[self.group_column] = {ent[0]: g for ent, g in
                                        sorted(self.groups.items(), key=lambda kv: sort_key(kv[0][0],
                                                                                            self.numeric[col]))}
        return lists

    def cells_lists(self, sets: dict) -> dict:
        """`<set>_cells` for each listed set, when the table is not a full grid (5.8)."""
        if self.full_grid:
            return {}
        out = {}
        for name, cases in sets.items():
            out[f"{name}_cells"] = [{"id": i, "input": c} for i, c in self._cell_ids(name, cases)]
        return out

    def _cell_ids(self, set_name, cases):
        cells = []
        for case in cases:
            for cell in self._case_cells(case):
                cells.append({c: self.typed(c, cell[c]) for c in self.key_columns})
        cells.sort(key=canonical_json)
        return [(f"{set_name}_cells-{i}", c) for i, c in enumerate(cells, 1)]

    def _typed_cell(self, key) -> dict:
        return {c: self.typed(c, t) for c, t in zip(self.key_columns, key)}

    def _cell_sort(self, key):
        return tuple(sort_key(t, self.numeric[c]) for c, t in zip(self.key_columns, key))

    def information_classes(self) -> dict:
        others = [c for c in self.table.columns if c not in self.key_columns and c not in self.value_columns
                  and c != self.group_column]
        public = list(self.key_columns) + ([self.group_column] if self.group_column else [])
        return {"public": public, "bought": list(self.value_columns),
                "never_shown": ["the rows of held-out cases"] + [f"the column `{c}`" for c in others]}

    # --- the pick (5.6, 9.3) ------------------------------------------------------------------------------

    def pick_seed(self) -> bytes:
        """Listed mode: the SHA-256 of the canonical JSON of [sandbox name, task] (11.2)."""
        return hashlib.sha256(canonical_json([self.sandbox_name, self.task]).encode("utf-8")).digest()

    def pick(self, set_name: str, same_case, n: int, example_requests=()) -> tuple[list, dict]:
        """Draw `n` entities for a listed set. Returns (cases, pick record). See `runtime/AGENTS.md`."""
        cols = tuple(same_case or ())
        if not cols or any(c not in self.key_columns for c in cols):
            raise KitError(f"The held-out set `{set_name}` draws with `pick`, so its `same_case` must name key "
                           "columns of the table.")
        seed = self.pick_seed()
        entities = sorted({tuple(k[self.key_columns.index(c)] for c in cols) for k in self.cells},
                          key=lambda e: canonical_json(self._entity_input(cols, e)))

        def named_in_example(ent):
            for req in example_requests:
                if isinstance(req, dict) and all(key_text(req.get(c), self.numeric[c]) == t
                                                 for c, t in zip(cols, ent)):
                    return True
            return False

        eligible = [e for e in entities if not named_in_example(e)]
        if n > len(eligible):
            raise KitError(f"The held-out set `{set_name}` asks for {n} entities, but the table has only "
                           f"{len(eligible)} that no example request names.")

        def rank(material) -> str:
            return hashlib.sha256(seed + canonical_json(material).encode("utf-8")).hexdigest()

        group_of = {}
        for e in eligible:
            if self.grouped_column in cols:
                group_of[e] = self.groups.get((e[cols.index(self.grouped_column)],))
            else:
                group_of[e] = self._group_of_rows(cols, e)
        strata: dict = {}
        for e in eligible:
            strata.setdefault(group_of[e], []).append(e)
        total = len(eligible)
        quota = {g: Decimal(n * len(m)) / Decimal(total) for g, m in strata.items()}
        take = {g: int(q) for g, q in quota.items()}
        left = n - sum(take.values())
        order = sorted(strata, key=lambda g: (-(quota[g] - take[g]), rank({"group": g})))
        for g in order[:left]:
            take[g] += 1
        picked = []
        for g, members in strata.items():
            members = sorted(members, key=lambda e: rank(self._entity_input(cols, e)))
            picked += members[:take[g]]
        picked.sort(key=lambda e: canonical_json(self._entity_input(cols, e)))
        cases = [{"input": self._entity_input(cols, e), "truth": self._truth(cols, e)} for e in picked]
        record = {"seed": "sha256:" + seed.hex(), "drawn": [c["input"] for c in cases],
                  "strata": {str(g): take[g] for g in sorted(strata, key=str)}}
        return cases, record

    def _entity_input(self, cols, ent) -> dict:
        return {c: self.typed(c, t) for c, t in zip(cols, ent)}

    def _group_of_rows(self, cols, ent):
        if not self.group_column:
            return None
        for key, rows in self.cells.items():
            if all(key[self.key_columns.index(c)] == t for c, t in zip(cols, ent)):
                return rows[0].get(self.group_column)
        return None

    def _truth(self, cols, ent) -> dict:
        """A case's truth: nested over the remaining key columns, each leaf `{value column: [replicates]}`."""
        rest = [c for c in self.key_columns if c not in cols]
        truth: dict = {}
        for key in sorted(self.cells, key=self._cell_sort):
            if not all(key[self.key_columns.index(c)] == t for c, t in zip(cols, ent)):
                continue
            leaf = {v: [float(Decimal(r[v])) for r in self.cells[key]] for v in self.value_columns}
            node = truth
            for c in rest[:-1]:
                node = node.setdefault(key[self.key_columns.index(c)], {})
            if rest:
                node[key[self.key_columns.index(rest[-1])]] = leaf
            else:
                truth = leaf
        return truth

    # --- held-out cases from a file (5.6) ------------------------------------------------------------------

    def example_case(self, same_case=None) -> dict:
        """One correct case for this table: the first measured condition, as `{"input", "truth"}`."""
        cols = [c for c in (same_case or self.key_columns) if c in self.key_columns] or list(self.key_columns)
        key = min(self.cells, key=self._cell_sort)
        ent = tuple(key[self.key_columns.index(c)] for c in cols)
        truth = self._truth(tuple(cols), ent)
        if len(self.value_columns) == 1 and set(truth) == set(self.value_columns):
            truth = truth[self.value_columns[0]]
        return {"input": self._entity_input(tuple(cols), ent), "truth": truth}

    def normalise_cases(self, set_name: str, same_case, raw) -> tuple[list, list[str]]:
        """Read the cases of a held-out set given in a file, in the natural forms a creator writes.

        A case is `{"input": {...}, "truth": ...}`, or its input alone (`{"input": {...}}`, or the key values
        as a plain object). Without a truth the kit takes it from the table. A truth is one number, a list of
        replicates, `{value column: number or list}`, or that nested over the key columns the input leaves out.
        Returns (cases in the kit's form, problems in plain words).
        """
        if not isinstance(raw, list):
            return [], ["The file must hold a list of cases, `[case, case, ...]`."]
        cols_needed = [c for c in (same_case or ()) if c in self.key_columns]
        out, problems = [], []
        for i, item in enumerate(raw, 1):
            where = f"Case {i}"
            if isinstance(item, dict) and "input" in item:
                inp, extra = item["input"], {k: v for k, v in item.items() if k != "input"}
            elif isinstance(item, dict) and item and set(item) <= set(self.key_columns):
                inp, extra = item, {}
            else:
                problems.append(f"{where} is not a case: write it as an object with `input` (the key values that "
                                "name the case) and, if you like, `truth`.")
                continue
            if not isinstance(inp, dict) or not inp:
                problems.append(f"{where}: `input` must be an object of key columns and values.")
                continue
            unknown = [c for c in inp if c not in self.key_columns]
            if unknown:
                problems.append(f"{where}: {', '.join(f'`{c}`' for c in unknown)} is not a key column; the key "
                                f"columns are {', '.join(f'`{c}`' for c in self.key_columns)}.")
                continue
            lacking = [c for c in cols_needed if c not in inp]
            if lacking:
                problems.append(f"{where}: `input` must give every `same_case` column; it lacks "
                                f"{', '.join(f'`{c}`' for c in lacking)}.")
                continue
            cols = tuple(c for c in self.key_columns if c in inp)
            ent, bad = [], False
            for c in cols:
                t = key_text(inp[c], self.numeric[c])
                if t is None or t not in self.values[c]:
                    problems.append(f"{where}: {c} {inp[c]!r} is not a value of `{c}` in the table.")
                    bad = True
                ent.append(t)
            if bad:
                continue
            ent = tuple(ent)
            rest = [c for c in self.key_columns if c not in cols]
            if "truth" not in extra or extra["truth"] is None:
                if not any(all(k[self.key_columns.index(c)] == t for c, t in zip(cols, ent)) for k in self.cells):
                    problems.append(f"{where}: the table has no row for it, so give its `truth`.")
                    continue
                truth = self._truth(cols, ent)
            else:
                truth, why = self._read_truth(extra["truth"], rest)
                if why:
                    problems.append(f"{where}: {why}")
                    continue
            case = {**{k: v for k, v in extra.items() if k != "truth"}, "input": self._entity_input(cols, ent),
                    "truth": truth}
            out.append(case)
        return out, problems

    def _read_truth(self, truth, rest):
        """A truth in the kit's form, or (None, why)."""
        if not rest:
            return self._leaf(truth)
        if not isinstance(truth, dict):
            return None, ("this case leaves out " + ", ".join(f"`{c}`" for c in rest) + ", so its truth names "
                          "each of their values: `{\"<value>\": number or [replicates], ...}`; or leave the truth "
                          "out and the kit takes it from the table.")
        out = {}
        for k, sub in truth.items():
            t = key_text(k, self.numeric[rest[0]])
            if t is None or t not in self.values[rest[0]]:
                return None, f"{rest[0]} {k!r} in the truth is not a value of `{rest[0]}` in the table."
            value, why = self._read_truth(sub, rest[1:])
            if why:
                return None, why
            out[t] = value
        return out, None

    def _leaf(self, truth):
        def numbers(v):
            if isinstance(v, bool):
                return None
            if isinstance(v, (int, float, Decimal)):
                return [float(v)]
            if isinstance(v, list) and v and all(not isinstance(x, bool) and isinstance(x, (int, float, Decimal))
                                                 for x in v):
                return [float(x) for x in v]
            return None

        single = numbers(truth)
        if single is not None:
            if len(self.value_columns) != 1:
                return None, ("the table has several value columns, so the truth names each: "
                              + "{" + ", ".join(f'"{c}": [...]' for c in self.value_columns) + "}.")
            return {self.value_columns[0]: single}, None
        if isinstance(truth, dict) and truth and set(truth) <= set(self.value_columns):
            leaf = {}
            for c, v in truth.items():
                got = numbers(v)
                if got is None:
                    return None, f"the truth of `{c}` must be a number or a list of numbers (one per replicate)."
                leaf[c] = got
            return leaf, None
        return None, ("the truth must be a number, a list of numbers (one per replicate), or "
                      + "{" + ", ".join(f'"{c}": ...' for c in self.value_columns) + "}.")

    # --- oracle and the public rules ----------------------------------------------------------------------

    def validate_request(self, request, history=()) -> list:
        """The kit's public rules (5.8, 9.5): a known value per key, a measured condition and, with
        `repeats: fresh`, a replicate left to read. Uses public lists only."""
        problems = []
        if not isinstance(request, dict):
            return ["A request is an object with one field per key column."]
        for c in self.key_columns:
            t = key_text(request.get(c), self.numeric[c])
            if t is None or t not in self.values[c]:
                problems.append({"field": f"request.{c}", "message": f"Not a known value of `{c}`."})
        if problems:
            return problems
        key = self.cell_of(request)
        if key not in self.cells:
            names = " and ".join(self.key_columns)
            return [{"field": "request", "message": f"This combination of {names} was never measured."}]
        if self.repeats == "fresh":
            earlier = sum(1 for h in history if isinstance(h, dict) and self.cell_of(h.get("request")) == key)
            if earlier >= self.replicates[key]:
                return [{"field": "request", "message": f"All {self.replicates[key]} replicates of this condition "
                                                         "have been read."}]
        return problems

    def oracle(self, request, hidden, context):
        key = self.cell_of(request)
        if key is None or key not in self.cells:
            return Refused([{"field": "request", "message": "This condition was never measured."}])
        rows = self.cells[key]
        if self.repeats != "fresh":
            return {v: [float(Decimal(r[v])) for r in rows] for v in self.value_columns}
        context.rng()  # one charged read is one draw under this request (6.6), so repeat_index counts reads
        k = context.repeat_index
        if k >= len(rows):
            return Refused([{"field": "request", "message": f"All {len(rows)} replicates of this condition have "
                                                            "been read."}])
        order = sorted(range(len(rows)),
                       key=lambda i: context._world_digest(canonical_json([list(key), i])))
        row = rows[order[k]]
        return {v: float(Decimal(row[v])) for v in self.value_columns}

    # --- evaluate -----------------------------------------------------------------------------------------

    def values_field(self):
        fields = [f for f in self.variant.final_submission.fields.values() if f.scored]
        values = [f for f in fields if f.type == "values"]
        if len(values) != 1:
            raise KitError("The replay kit compares one scored `values` field with the held-out truths; this "
                           f"configuration has {len(values)}.", fix=OWN_EVALUATE_FIX)
        return values[0]

    def slots(self) -> list[Slot]:
        field = self.values_field()
        listed = {n: s for n, s in self.variant.held_out.items()}
        out = []
        for spec in field.keys:
            p = parse_pointer(spec)
            name = p.name if isinstance(p, PublicPointer) else str(spec)
            if name in self.key_columns:
                out.append(Slot("column", name, (name,)))
            elif name in listed and listed[name].same_case:
                out.append(Slot("set", name, tuple(listed[name].same_case), name))
            elif name.endswith("_cells") and name[:-6] in listed:
                out.append(Slot("cells", name, self.key_columns, name[:-6]))
            else:
                raise KitError(f"The answer key list `public:{name}` maps to no key column: name a key column's "
                               "list, or a listed held-out set's list.")
        return out

    def _case_cells(self, case):
        """Each measured cell of a case, as {key column: text}."""
        cols = [c for c in self.key_columns if c in case["input"]]
        base = {c: key_text(case["input"][c], self.numeric[c]) for c in cols}
        rest = [c for c in self.key_columns if c not in cols]
        for rem, _leaf in _leaves(case["truth"], rest):
            yield {**base, **rem}

    def _units(self, cases, column, *, leaf_value=None):
        """The answer's compared items: answer key path -> (one cell, the mean of its cells' truths)."""
        agg = statistics.median if self.variant.final_evaluation.reference_replicates == "median" else _mean
        leaf_value = leaf_value or (lambda reps: agg(reps))
        slots = self.slots()
        cell_ids = {}
        for slot in slots:
            if slot.kind == "cells":
                cell_ids = {canonical_json(c): i for i, c in self._cell_ids(slot.set_name, cases)}
        units: dict[tuple, list] = {}
        for case in cases:
            cols = [c for c in self.key_columns if c in case["input"]]
            base = {c: key_text(case["input"][c], self.numeric[c]) for c in cols}
            rest = [c for c in self.key_columns if c not in cols]
            for rem, leaf in _leaves(case["truth"], rest):
                reps = leaf.get(column)
                if not reps:
                    continue
                value = leaf_value(reps)
                if value is None:
                    continue
                cell = {**base, **rem}
                path = []
                for slot in slots:
                    if slot.kind == "column" or slot.kind == "set" and len(slot.columns) == 1:
                        path.append(cell[slot.columns[0]])
                    elif slot.kind == "set":
                        path.append(str(case.get("id")))
                    else:
                        typed = {c: self.typed(c, cell[c]) for c in self.key_columns}
                        path.append(cell_ids.get(canonical_json(typed), ""))
                entry = units.setdefault(tuple(path), [cell, []])
                entry[1].append(value)
        return {p: (cell, _mean(vals)) for p, (cell, vals) in units.items()}

    def _score(self, result, cases, answer):
        column = result.column or self.value_columns[0]
        units = self._units(cases, column)
        items, gaps = [], 0
        for path, (cell, truth) in units.items():
            pred = _lookup(answer, path)
            if pred is None:
                gaps += 1
                continue
            items.append((tuple(cell[c] for c in (result.within or result.per)), pred, truth))
        if gaps:
            return not_comparable(f"the answer has no number for {gaps} of {len(units)} cases")
        if not items:
            return not_comparable("no measured case to compare")
        if result.within:
            return self._score_within(result, items)
        if result.per:
            grouped: dict = {}
            for key, p, t in items:
                grouped.setdefault(key, ([], []))
                grouped[key][0].append(p)
                grouped[key][1].append(t)
            pairs = [(_mean(ps), _mean(ts)) for ps, ts in grouped.values()]
        else:
            pairs = [(p, t) for _, p, t in items]
        predicted, truth = [p for p, _ in pairs], [t for _, t in pairs]
        value = measures.compute(result.measure, predicted, truth, result.k)
        return scored(value, n=len(pairs), of=len(pairs))

    def _score_within(self, result, items):
        """`within` (added after the creator trials): the measure inside each group of the named key columns,
        then the mean over the groups, each counted once. A group where the measure says nothing is left out:
        fewer than two cases or every true value tied (rank measures), no more cases than `k` (`top_k_overlap`).
        A group whose predictions are all tied is kept and scores 0 on a rank measure. `n` counts the groups
        used, `of` every group."""
        groups: dict = {}
        for key, p, t in items:
            groups.setdefault(key, ([], []))
            groups[key][0].append(p)
            groups[key][1].append(t)
        values = []
        for predicted, truth in groups.values():
            if result.measure in ("rank_correlation", "kendall_tau_b") and (
                    len(truth) < 2 or all(t == truth[0] for t in truth)):
                continue
            if result.measure == "top_k_overlap" and len(truth) <= (result.k or 0):
                continue
            values.append(measures.compute(result.measure, predicted, truth, result.k))
        if not values:
            return not_comparable(f"no group of `{'`, `'.join(result.within)}` has enough cases for "
                                  f"`{result.measure}`")
        return scored(_mean(values), n=len(values), of=len(groups))

    def _over(self, result) -> str:
        over = result.over
        if isinstance(over, tuple):
            over = over[0] if over else None
        if over in self.variant.held_out:
            return over
        if len(self.variant.held_out) == 1:
            return next(iter(self.variant.held_out))
        raise KitError(f"The result `{result.name}` is compared over no held-out set; the replay kit compares "
                       "predictions with a held-out set's truths.")

    def evaluate(self, hidden, submission, context=None) -> dict:
        field = self.values_field()
        answer = submission.get(field.name) if isinstance(submission, dict) else None
        out: dict[str, ResultValue] = {}
        for result in self.variant.results:
            if result.method != "computed" or not result.measure:
                continue
            if answer is None:
                out[result.name] = missing(f"no answer in `{field.name}`")
                continue
            set_name = self._over(result)
            cases = (hidden.get("held_out") or {}).get(set_name)
            if cases is None:
                raise KitError(f"the hidden state holds no held-out set `{set_name}`")
            out[result.name] = self._score(result, cases, answer)
        return out

    # --- reference answer and noise ceiling ---------------------------------------------------------------

    def _answer_set(self) -> str:
        for result in self.variant.results:
            if result.method == "computed" and result.measure:
                return self._over(result)
        return self._over(self.variant.results[0])

    def reference(self, held_out: dict) -> dict:
        """The held-out truths in the answer's shape: each cell's replicates formed as
        `final_evaluation.reference.replicates` says (5.8)."""
        field = self.values_field()
        cases = held_out[self._answer_set()]
        return {field.name: _nest({p: t for p, (_, t) in self._units(cases, self.value_columns[0]).items()})}

    def ceiling(self, held_out: dict) -> dict:
        """The score one replicate earns against the others, per computed result (5.8, 10.13).

        For replicate i (in replicate order), the answer is replicate i of every cell and the truth is the mean
        of the cell's other replicates. Returns {result: {"per_replicate": [...], "range": [low, high]}}.
        """
        cases = held_out[self._answer_set()]
        width = max((len(leaf.get(v) or []) for case in cases for _, leaf in _leaves(case["truth"], self._rest(case))
                     for v in self.value_columns), default=0)
        out: dict = {}
        if width < 2:
            return out
        field = self.values_field()
        for result in self.variant.results:
            if result.method != "computed" or not result.measure:
                continue
            column = result.column or self.value_columns[0]
            values = []
            for i in range(width):
                pick_i = lambda reps, i=i: reps[i] if len(reps) >= 2 and i < len(reps) else None
                others = lambda reps, i=i: (_mean(reps[:i] + reps[i + 1:])
                                            if len(reps) >= 2 and i < len(reps) else None)
                answer = _nest({p: t for p, (_, t) in self._units(cases, column, leaf_value=pick_i).items()})
                truth_cases = _map_leaves(cases, self, column, others)
                v = self._score(result, truth_cases, answer)
                if v.status == "scored":
                    values.append(v.value)
            if values:
                out[result.name] = {"per_replicate": values, "range": [min(values), max(values)],
                                    "mean": _mean(values), "field": field.name}
        return out

    def _rest(self, case):
        return [c for c in self.key_columns if c not in case["input"]]

    # --- examples that must be refused --------------------------------------------------------------------

    def invalid_examples(self, example_request=None, listed_cases: dict | None = None) -> list[InvalidExample]:
        """One request of each kind the kit refuses (5.8)."""
        def is_held(key):
            for cases in (listed_cases or {}).values():
                for case in cases:
                    if all(key_text(case["input"][c], self.numeric[c]) == key[self.key_columns.index(c)]
                           for c in case["input"] if c in self.key_columns):
                        return True
            return False

        base_key = self.cell_of(example_request) if example_request else None
        if base_key not in self.cells or is_held(base_key):
            base_key = next((k for k in sorted(self.cells, key=self._cell_sort) if not is_held(k)), None)
        if base_key is None:
            return []
        base = self._typed_cell(base_key)
        out = []
        first = self.key_columns[0]
        if self.numeric[first]:
            biggest = max(Decimal(t) for t in self.values[first])
            unknown = json_number(biggest * 10 + 1 if biggest > 0 else Decimal(-1) + biggest)
        else:
            unknown = f"unknown {first}"
            while unknown in self.values[first]:
                unknown += "?"
        out.append(InvalidExample("unknown_value", {**base, first: unknown}, "invalid_request"))
        if not self.full_grid:
            for combo in _grid(self.values, self.key_columns):
                if combo not in self.cells and not is_held(combo):
                    out.append(InvalidExample("never_measured", self._typed_cell(combo), "invalid_request"))
                    break
        if self.repeats == "fresh":
            out.append(InvalidExample("after_last_replicate", base, "invalid_request",
                                      reads_before=self.replicates[base_key]))
        for cases in (listed_cases or {}).values():
            if cases:
                case = cases[0]
                out.append(InvalidExample("held_out", {**base, **case["input"]}, "held_out"))
        return out


def _grid(values, columns):
    import itertools

    for combo in itertools.product(*(values[c] for c in columns)):
        yield tuple(combo)


def _leaves(truth, rest, prefix=None):
    """Walk a case's truth: yields ({remaining key column: text}, leaf) for each measured cell."""
    prefix = prefix or {}
    if not rest:
        yield prefix, truth
        return
    if not isinstance(truth, dict):
        return
    for k, sub in truth.items():
        yield from _leaves(sub, rest[1:], {**prefix, rest[0]: k})


def _map_leaves(cases, kit, column, fn):
    out = []
    for case in cases:
        rest = kit._rest(case)
        new_truth: dict = {}
        for rem, leaf in _leaves(case["truth"], rest):
            reps = leaf.get(column) or []
            value = fn(reps)
            if value is None:
                continue
            new_leaf = {column: [value]}
            if not rest:
                new_truth = new_leaf
                continue
            node = new_truth
            for c in rest[:-1]:
                node = node.setdefault(rem[c], {})
            node[rem[rest[-1]]] = new_leaf
        out.append({**copy.deepcopy(case), "truth": new_truth})
    return out


def _nest(flat: dict) -> dict:
    out: dict = {}
    for path, value in flat.items():
        node = out
        for k in path[:-1]:
            node = node.setdefault(k, {})
        node[path[-1]] = value
    return out


def _lookup(answer, path):
    node = answer
    for k in path:
        if not isinstance(node, dict):
            return None
        if k in node:
            node = node[k]
            continue
        d = as_decimal(k)
        match = None
        if d is not None:
            for key in node:
                if as_decimal(key) == d:
                    match = key
                    break
        if match is None:
            return None
        node = node[match]
    if isinstance(node, bool) or not isinstance(node, (int, float, Decimal)):
        return None
    value = float(node)
    return value if value == value and abs(value) != float("inf") else None
