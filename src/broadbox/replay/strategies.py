"""The replay kit's two scripted strategies (5.8, 13.6), written against the six tools only.

Both read the public lists from `describe` and make the same reads, spread evenly: the open conditions (measured,
and not matching a listed held-out case) are grouped by the entity column, and each entity is read at
budget / entities of its conditions (at least one), its conditions rotating by a stride so each is read about
equally often. The entity column is the key column the group column groups (or, without one, the held-out set's
one `same_case` column, else the first key column).

Each held-out item the answer asks for is a condition (its key values). Its "setting" is its values of the other
key columns. `global_mean` (shortcut) predicts the mean of the reads at the same setting, else the mean of every
read. `group_mean` (reference) predicts the mean of the reads of the same group at the same setting; where there
is none, the group's mean over its reads; where the group has no read, `global_mean`'s value. This serves
held-out entities (`new_entity`, one key column) and held-out conditions named by several key columns
(`new_condition`) alike.
"""

from __future__ import annotations

import itertools
from math import gcd

from broadbox.strategy import Strategy, public_description

from .table import key_text

KNOWS = "the public lists only: the key values, the held-out cases and each entity's group"


def strategy_availability(kit) -> dict:
    """{strategy name: None when it applies to this variant, else why not, in plain words}."""
    out = {"global_mean": None, "group_mean": None}
    tables = [f.name for f in kit.variant.final_submission.fields.values() if f.scored and f.type == "values"]
    if len(tables) != 1:
        # The sandbox's own `evaluate` may score such an answer well; only the built-in strategies cannot fill it.
        have = ("none" if not tables else
                f"{len(tables)} (" + ", ".join(f"`{n}`" for n in tables[:-1]) + f" and `{tables[-1]}`)")
        why = f"they fill exactly one scored table of numbers (a `values` field), and this answer has {have}"
        return {"global_mean": why, "group_mean": why}
    try:
        slots = kit.slots()
    except Exception as e:  # noqa: BLE001 - KitError, and anything a strange configuration raises
        why = f"the answer format is not one the kit's strategies can fill: {str(e).rstrip('.')}"
        return {"global_mean": why, "group_mean": why}
    if not kit.group_column:
        out["group_mean"] = ("the sandbox names no `oracle.replay.group_column`, so there are no groups to "
                             "average (gate 1 is then unchecked)")
    elif kit.grouped_column is None:
        out["group_mean"] = (f"`{kit.group_column}` does not give one group per value of any key column, so the "
                             "held-out items cannot be put in groups")
    elif kit.grouped_column not in {c for s in slots for c in s.columns}:
        out["group_mean"] = (f"the answer's keys do not name `{kit.grouped_column}`, the column "
                             f"`{kit.group_column}` groups, so a held-out item's group is unknown")
    return out


def kit_strategies(kit) -> list[Strategy]:
    """The kit's strategies that apply to this variant (see `strategy_availability` for the others)."""
    available = strategy_availability(kit)
    out = []
    if available["global_mean"] is None:
        out.append(Strategy("global_mean", "shortcut", KNOWS, None, _make(kit, by_group=False), "replay kit"))
    if available["group_mean"] is None:
        out.append(Strategy("group_mean", "reference", KNOWS, None, _make(kit, by_group=True), "replay kit"))
    return out


def _mean(values):
    return sum(values) / len(values)


def _stride(n: int) -> int:
    for s in (3, 5, 7, 11, 13, 1):
        if gcd(s, n) == 1 and (s < n or s == 1):
            return s
    return 1


def _entity_column(kit) -> str:
    if kit.grouped_column:
        return kit.grouped_column
    for s in kit.variant.held_out.values():
        if s.same_case and len(s.same_case) == 1 and s.same_case[0] in kit.key_columns:
            return s.same_case[0]
    return kit.key_columns[0]


def _make(kit, *, by_group: bool):
    name = "group_mean" if by_group else "global_mean"

    def text(col, value):
        return key_text(value, kit.numeric[col])

    def play(box, rng):
        described = box.describe()
        public = public_description(described)
        slots = kit.slots()
        ent_col = _entity_column(kit)

        held_inputs = []  # each listed held-out case as {column: text}
        for slot in slots:
            if slot.kind == "set":
                for item in public.get(slot.list_name, []):
                    inp = item["input"] if isinstance(item, dict) and "input" in item else {slot.columns[0]: item}
                    held_inputs.append({c: text(c, v) for c, v in inp.items() if c in kit.numeric})

        def is_held(cell):
            return any(all(cell.get(c) == t for c, t in inp.items()) for inp in held_inputs)

        if isinstance(public.get("measured_conditions"), list):
            candidates = [{c: v for c, v in item.items()} for item in public["measured_conditions"]]
        else:
            candidates = [dict(zip(kit.key_columns, combo))
                          for combo in itertools.product(*(public.get(c, []) for c in kit.key_columns))]
        by_entity: dict = {}
        for cell in candidates:
            texts = {c: text(c, v) for c, v in cell.items()}
            if not is_held(texts):
                by_entity.setdefault(texts[ent_col], []).append(cell)
        entities = sorted(by_entity, key=lambda t: kit.values[ent_col].index(t) if t in kit.values[ent_col] else 0)
        left = (described.get("budget") or {}).get("experiments_left")
        budget = int(left) if isinstance(left, (int, float)) else sum(len(v) for v in by_entity.values())
        per_entity = max(1, budget // max(1, len(entities)))
        plan, k = [], 0
        for e in entities:
            settings = by_entity[e]
            stride = _stride(len(settings))
            chosen = []
            for _ in range(min(per_entity, len(settings))):
                chosen.append(settings[k % len(settings)])
                k += stride
            plan += chosen
        plan = plan[:budget]

        column = kit.value_columns[0]
        reads: list[tuple[dict, float]] = []
        for request in plan:
            result = box.run_experiment(request)
            if not result.get("ok"):
                if result.get("code") in ("over_budget", "limit_reached", "run_closed", "experiments_closed"):
                    break
                continue
            value = (result.get("report") or {}).get(column)
            if isinstance(value, list):
                value = _mean(value) if value else None
            if value is None:
                continue
            reads.append(({c: text(c, v) for c, v in request.items()}, float(value)))

        groups = public.get(kit.group_column, {}) if kit.group_column else {}
        groups = groups if isinstance(groups, dict) else {}
        overall = _mean([v for _, v in reads]) if reads else 0.0
        field = kit.values_field()
        lo = float(field.min) if field.min is not None else None
        hi = float(field.max) if field.max is not None else None

        def setting_of(cell):
            return {c: t for c, t in cell.items() if c != ent_col}

        def at_setting(rs, setting):
            return [v for r, v in rs if all(r.get(c) == t for c, t in setting.items())]

        answer: dict = {}
        for cell, path in _answer_cells(kit, slots, public, text):
            setting = setting_of(cell)
            same = at_setting(reads, setting)
            value = _mean(same) if same else overall
            if by_group and ent_col in cell:
                group = groups.get(cell[ent_col])
                group_reads = [(r, v) for r, v in reads if group is not None and groups.get(r[ent_col]) == group]
                if group_reads:
                    at = at_setting(group_reads, setting)
                    value = _mean(at) if at else _mean([v for _, v in group_reads])
            if lo is not None:
                value = max(lo, value)
            if hi is not None:
                value = min(hi, value)
            node = answer
            for p in path[:-1]:
                node = node.setdefault(p, {})
            node[path[-1]] = round(value, 6)
        box.write_notebook(f"Strategy {name}: {len(reads)} reads spread evenly; predictions from the "
                           + ("group mean." if by_group else "mean at each setting."))
        submission = {field.name: answer}
        for fname, f in kit.variant.final_submission.fields.items():
            if fname != field.name and f.required and f.type == "text":
                submission[fname] = f"Scripted strategy {name}: no claims."
        return submission

    play.__name__ = name
    return play


def _answer_cells(kit, slots, public, text):
    """Every item the answer asks for: ({key column: text}, the answer's key path)."""
    levels = []
    for slot in slots:
        items = []
        for item in public.get(slot.list_name, []):
            if isinstance(item, dict) and "input" in item:
                items.append(({c: text(c, v) for c, v in item["input"].items() if c in kit.numeric}, item["id"]))
            else:
                t = text(slot.columns[0], item)
                items.append(({slot.columns[0]: t}, t))
        levels.append(items)
    for combo in itertools.product(*levels):
        cell, path = {}, []
        for part, key in combo:
            cell.update(part)
            path.append(key)
        yield cell, path
