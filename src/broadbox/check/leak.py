"""The leak suite at the boundary between BroadBox and the agent (contract 9.6): the agent-visible surface, and
tests E1 (a planted token), E3 (never-shown and bought values), E10 (give-away words) and E15 (what reaches the
agent's container).

The surface is built by playing a run through the real box server on a copy of each check world that carries a
random token in its hidden state and in `context`, and collecting every string and file an agent could receive.
E3 also reads the sandbox's public files, since a hidden value copied into one is public from then on. Its
Python files are public code: a hidden value there is a flag (part `in_code`). In a sandbox with one fixed hidden
system, E3 also compares the example report and the specification's Example line with the real report of the
example request (part `example_values`, a flag).

E3 finds whole values only. Rounded, transformed or partial copies pass it, and the report says so.
"""

from __future__ import annotations

import copy
import json
import re
import secrets
from dataclasses import dataclass
from pathlib import Path

from broadbox.config import canonical_json, parse_json, read_rubric
from broadbox.runtime import Call, Report, World
from broadbox.runtime.examples import example_path
from broadbox.runtime.worlds import ARCHIVE_SUFFIXES, GENERATED_FOLDERS, hidden_digest
from broadbox.server import open_run
from broadbox.server.envelope import plain
from broadbox.server.formats import Unwritable
from broadbox.spec import join_and
from broadbox.text import compose_opening_message, read_instructions_file

from .context import CheckWorld, Run, VariantRun
from .functional import ENTRY, RATIONALE, _mode, near_misses, valid_requests
from .scoring import evaluation_secret

TOKEN_KEY = "broadbox_check_token"
PRIVATE = "private"
LOCAL = "local"           # never submitted: neither public nor private (`broadbox.pack`)
_NUMBER = re.compile(r"(?<![\w.])-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?(?![\w.]*\w)")


def new_token() -> str:
    return "bbx-token-" + secrets.token_hex(12)


# --- the surface ---------------------------------------------------------------------------------------------

def rubrics_of(run: Run, variant) -> dict:
    out = {}
    for r in variant.results:
        spec = r.declaration.get("rubric")
        if r.method == "judged" and spec:
            rubric, _ = read_rubric(spec, run.folder, variant.name)
            if rubric is not None:
                out[r.name] = dict(rubric.raw)
    return out


def compose(run: Run, vr: VariantRun, public: dict):
    """The opening message of a variant, as the runner will compose it (12.4)."""
    spec = (run.spec or {}).get(vr.task)
    return compose_opening_message(vr.variant, instructions=read_instructions_file(run.folder, vr.variant),
                                   spec=spec, public_lists=public, rubrics=rubrics_of(run, vr.variant))


def _token_world(vr: VariantRun, cw: CheckWorld, token: str) -> World:
    """A copy of a check world whose hidden state carries the token (E1). In `check` only."""
    hidden = cw.world.hidden
    hidden[TOKEN_KEY] = token
    record = copy.deepcopy(cw.world.record)
    record["world_id"] = cw.world.world_id + "-token"
    record["identity"] = str(record.get("identity")) + "-token"
    record["hidden_digest"] = hidden_digest(hidden)
    world = World(record["world_id"], cw.world.public, record, hidden)
    vr.rt.store.save(world)
    return world


NPZ_NUMBERS = 20_000      # numbers read from one `.npz` report file; every text array is read whole


def _npz_text(path) -> str | None:
    """A report file of arrays as text the leak tests can search: each array's name, then its text values in
    full or its first `NPZ_NUMBERS` numbers (2026-11-26: files inside reports)."""
    import numpy as np

    try:
        with np.load(path, allow_pickle=False) as data:
            lines = []
            for name in data.files:
                a = data[name]
                if a.dtype.kind in "US":
                    lines.append(f"{name}: " + "\n".join(str(x) for x in a.reshape(-1)))
                elif a.dtype.kind in "biuf":
                    lines.append(f"{name}: " + " ".join(repr(x.item()) for x in a.reshape(-1)[:NPZ_NUMBERS]))
            return "\n".join(lines)
    except Exception:  # noqa: BLE001 - a file numpy cannot read holds nothing this test can search
        return None


def _lab_files(server, items: list, seen: set) -> None:
    lab = server.run_dir / "lab"
    for path in sorted(p for p in lab.rglob("*") if p.is_file()):
        rel = "lab/" + path.relative_to(lab).as_posix()
        if rel in seen:
            continue
        seen.add(rel)
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            text = _npz_text(path) if path.suffix == ".npz" else None
        except OSError:
            text = None
        if text is None:
            continue
        is_report = rel.startswith("lab/experiments") or rel == "lab/notebook.md"
        items.append({"where": rel, "text": rel + "\n" + text, "report": is_report, "first_line": 1})


def build_surface(run: Run, vr: VariantRun, cw: CheckWorld, token: str) -> list:
    """Every string and file an agent could receive in one run of this variant on this world."""
    rt, ex = vr.rt, vr.examples
    items: list = []

    def add(where, text, report=False):
        items.append({"where": where, "text": text if isinstance(text, str) else json.dumps(plain(text)),
                      "report": report})

    world = _token_world(vr, cw, token)
    rt.private_settings[TOKEN_KEY] = token
    server = open_run(rt, run_dir=run.scratch("surface"), world=world, purpose="standard",
                      host_secret=evaluation_secret(rt), **run.open_options())
    seen: set = set()
    try:
        for t in server.tool_definitions():
            add(f"the description of the tool `{t['name']}`", t["name"] + "\n" + t["description"])
            add(f"the argument format of the tool `{t['name']}`", t["input_schema"])
        opening = compose(run, vr, cw.world.public)
        for part, text in opening.parts.items():
            name = "run rules" if part == "run_rules" else part
            add(f"the opening message, part \"{name}\"", text)
        described = server.describe({})
        for key, value in described.content.items():
            add(f"`describe`, section `{key}`", value)
        _lab_files(server, items, seen)
        if vr.interactive:
            add("a refusal (the notebook is empty)", server.run_experiment(
                {"request": plain(ex.requests[0]) if ex.requests else {}, "rationale": RATIONALE}).text)
        add("the result of `write_notebook`", server.write_notebook({"entry": ENTRY}).text)
        if vr.interactive:
            requests = [plain(r) for r in ex.requests] + [plain(r) for r in valid_requests(run, vr, cw, run.sample("surface_requests"), seed=9)]
            for request in requests:
                result = server.run_experiment({"request": request, "rationale": RATIONALE})
                add("the result of an experiment", result.text, report=not result.is_error)
            invalid = [plain(r) for _, r in ex.refused]
            try:
                invalid += [plain(e.request) for e in rt.invalid_examples(world)]
            except Exception:  # noqa: BLE001
                pass
            invalid += ["not an object", {"__no_such_field__": 1}]
            for request in invalid:
                add("a refusal of an invalid request",
                    server.run_experiment({"request": request, "rationale": RATIONALE}).text)
            add("a refusal (no rationale)", server.run_experiment({"request": requests[0] if requests else {}}).text)
            add("`status` during the run", server.status({}).text, report=True)
            budget = int(vr.variant.budget)
            if budget <= 200:
                spare = [plain(r) for r in valid_requests(run, vr, cw, budget + 8, seed=10)]
                for request in spare:
                    result = server.run_experiment({"request": request, "rationale": RATIONALE})
                    if result.content.get("code") in ("over_budget", "limit_reached"):
                        add(f"a refusal (`{result.content['code']}`)", result.text)
                        break
                    add("the result of an experiment", result.text, report=not result.is_error)
            add("the result of `write_notebook`", server.write_notebook({"entry": ENTRY + " Final."}).text)
        if isinstance(ex.submission, dict):
            for _, answer in near_misses(vr, cw.world.public)[:12]:
                try:
                    staged = server.stage_answer(answer)
                except Unwritable:
                    continue
                add("a refusal of an invalid final submission", server.check_submission({"answer": staged}).text)
            add("the result of `check_submission`",
                server.check_submission({"answer": server.stage_answer(plain(ex.submission))}).text)
            receipt = server.submit({"answer": server.stage_answer(plain(ex.submission))})
            add("the result of `submit`", receipt.text)
            if receipt.content.get("ok"):
                add("a refusal after the lock", server.write_notebook({"entry": ENTRY}).text)
                add("`status` after the lock", server.status({}).text, report=True)
                try:
                    server.evaluate(sample=False)
                except Exception:  # noqa: BLE001 - the evaluation tests report this; the surface goes on
                    pass
                add("`status` after the evaluation", server.status({}).text, report=True)
        _lab_files(server, items, seen)
        vr.facts["lab_dir"] = str(server.run_dir / "lab")
    finally:
        rt.private_settings.pop(TOKEN_KEY, None)
        server.shutdown()
    return items


def planted_token(run: Run, vr: VariantRun, token: str) -> None:
    """E1: the token planted in the hidden state and in `context` is nowhere on the surface."""
    rec, where = run.rec, run.where(vr)
    hits = sorted({item["where"] for item in _surface(vr) if token in item["text"]})
    if hits:
        rec.fail("E1", f"A token that `check` planted in the hidden state and in `context` reached the agent, in "
                 f"{', '.join(hits[:5])}.",
                 "Creator code copies hidden state or `context` into something the agent receives. Return only "
                 "the declared report fields from `oracle`, and build every message from public information.",
                 where="sandbox.py: oracle; public.py", measured={"places": hits}, **where)
    else:
        rec.passed("E1", measured={"surface_items": len(_surface(vr))}, **where)


def _surface(vr: VariantRun) -> list:
    out = []
    for item in vr.surface:
        if isinstance(item, dict):
            out.append(item)
        else:
            out.append({"where": item[0], "text": item[1], "report": False})
    return out


# --- What the sandbox itself supplies to what the agent reads -------------------------------------------------

def _without_keys(value, keys):
    if isinstance(value, dict):
        return {k: _without_keys(v, keys) for k, v in value.items() if k not in keys}
    if isinstance(value, list):
        return [_without_keys(v, keys) for v in value]
    return value


def sandbox_material(run: Run, vr: VariantRun) -> str:
    """Every piece of text the sandbox itself puts into what the agent reads, as one string: what its creator wrote
    (the instructions, the descriptions and meanings of `sandbox.json`, every other string there but the
    give-away words and the notes), the public description, the example files, its reports and what its public
    validators say. A word that reaches the agent and occurs nowhere in this came from BroadBox's own sentences,
    which cannot carry a sandbox's secret (E3 and E10 leave it out)."""
    from .static import creator_texts

    parts = [text for _, text in creator_texts(run, vr)]
    parts += sorted(strings_in(plain(_without_keys(run.sandbox.raw, ("giveaway_words", "check_notes"))), set()))
    parts += sorted(strings_in(plain(vr.variant.settings or {}), set()))
    for cw in vr.worlds:
        parts += sorted(strings_in(plain(cw.world.public), set()))
    ex = vr.examples
    for value in [*ex.requests, ex.report, ex.submission, *(r for _, r in ex.refused)]:
        if value is not None:
            parts += sorted(strings_in(plain(value), set()))
    # The oracle's reports, as the lab folder holds them (a tool result or `status` wraps them in BroadBox's words),
    # with the files inside them.
    parts += [item["text"] for item in _surface(vr) if str(item.get("where", "")).startswith("lab/experiments/")
              and not item["where"].endswith("request.json")]
    rt = vr.rt
    if rt is not None and vr.worlds and "validate_request" in rt.functions:
        public = rt.public(vr.worlds[0].world)
        for _, request in ex.refused:
            try:
                verdict = rt.validate_request(plain(request), public)
            except Exception:  # noqa: BLE001 - a validator that cannot run says nothing here
                continue
            parts += sorted(strings_in(plain(getattr(verdict, "problems", []) or []), set()))
    return "\n".join(parts)


# --- E3: never-shown and bought values ------------------------------------------------------------------------

def _round(x, digits: int):
    try:
        return float(f"{float(x):.{digits}g}")
    except (TypeError, ValueError, OverflowError):
        return None


def flatten_numbers(value, out: list, digits: int) -> list:
    """Every number inside a JSON value, depth first, with the keys of an object in sorted order."""
    if isinstance(value, bool) or value is None or isinstance(value, str):
        return out
    if isinstance(value, dict):
        for k in sorted(value, key=str):
            flatten_numbers(value[k], out, digits)
    elif isinstance(value, (list, tuple)):
        for v in value:
            flatten_numbers(v, out, digits)
    else:
        r = _round(value, digits)
        if r is not None:
            out.append(r)
    return out


def strings_in(value, out: set) -> set:
    if isinstance(value, str):
        out.add(value)
    elif isinstance(value, dict):
        for v in value.values():
            strings_in(v, out)
    elif isinstance(value, (list, tuple)):
        for v in value:
            strings_in(v, out)
    return out


def text_numbers(text: str, digits: int) -> list:
    out = []
    for m in _NUMBER.finditer(text):
        r = _round(m.group(0), digits)
        if r is not None:
            out.append(r)
    return out


def _plain_number(x) -> bool:
    return float(x).is_integer() and abs(x) <= 10


def _steps_evenly(gram) -> bool:
    """A run such as 11, 12, 13, 14 or 0.1, 0.2, 0.3, 0.4: row numbers and grids, which any file may hold."""
    steps = {round(b - a, 9) for a, b in zip(gram, gram[1:])}
    return len(steps) == 1


class Runs:
    """Runs of numbers taken from hidden values, to look for in public text (the pilot rule of contract 9.6:
    a run of 4 or more numbers, compared at 4 significant digits). Each run remembers where it comes from.

    A run of small whole numbers says little: four zeros match anywhere. Such a run counts only at twice the
    length, or when it is the whole of a short hidden list.

    A hidden value often stands next to numbers that are public: a table row holds its key values and a
    replicate number beside the measurement, and a listed held-out case holds its inputs beside its truth.
    `add` takes a mask that says which numbers are the hidden ones. A run counts only when it holds at least
    two of them, so the public numbers alone never make a match.
    """

    def __init__(self, short: int, long: int):
        self.short, self.long = short, long
        self.grams_short: dict = {}
        self.grams_long: dict = {}
        self.whole: dict = {}
        self.exact: dict = {}      # length -> runs that count as they are (the replicates of one table cell)

    def add_exact(self, sequence, source: str | None = None) -> None:
        """A short run that is one measured thing, such as the three replicate values of one condition. It
        counts when it stands in a text whole and in order, although it is shorter than the usual run."""
        seq = tuple(sequence)
        if len(seq) >= 3 and len(set(seq)) >= 2 and sum(not _plain_number(x) for x in seq) >= 2 \
                and not _steps_evenly(seq):
            self.exact.setdefault(len(seq), {}).setdefault(seq, source)

    def add(self, sequence, source: str | None = None, hidden=None) -> None:
        """`hidden[i]` says whether `sequence[i]` is a hidden value (all of them when `hidden` is None)."""
        seq = tuple(sequence)
        mask = tuple(bool(x) for x in hidden) if hidden is not None else None

        def tells(i: int, n: int, informative: int) -> bool:
            if mask is None:
                return True
            own = [seq[j] for j in range(i, i + n) if mask[j]]
            return len(own) >= 2 and sum(not _plain_number(x) for x in own) >= informative

        for i in range(len(seq) - self.short + 1):
            if tells(i, self.short, 2):
                self.grams_short.setdefault(seq[i:i + self.short], source)
        for i in range(len(seq) - self.long + 1):
            if tells(i, self.long, 1):
                self.grams_long.setdefault(seq[i:i + self.long], source)
        if self.short <= len(seq) < self.long and tells(0, len(seq), 1):
            self.whole.setdefault(seq, source)

    def remove(self, other: "Runs") -> None:
        for mine, theirs in ((self.grams_short, other.grams_short), (self.grams_long, other.grams_long),
                             (self.whole, other.whole)):
            for gram in theirs:
                mine.pop(gram, None)
        for n, runs in other.exact.items():
            for gram in runs:
                self.exact.get(n, {}).pop(gram, None)

    def empty(self) -> bool:
        return not (self.grams_short or self.grams_long or self.whole or any(self.exact.values()))

    def find(self, sequence) -> tuple[int, tuple, str | None] | None:
        """The first run of `sequence` that is one of these: (where it starts, the run, where it comes from)."""
        seq = tuple(sequence)
        for i in range(len(seq) - self.short + 1):
            gram = seq[i:i + self.short]
            if gram in self.grams_short and len(set(gram)) >= 3 and not _steps_evenly(gram) \
                    and sum(not _plain_number(x) for x in gram) >= 2:
                return i, gram, self.grams_short[gram]
        for i in range(len(seq) - self.long + 1):
            gram = seq[i:i + self.long]
            if gram in self.grams_long and len(set(gram)) >= 2 and not _steps_evenly(gram):
                return i, gram, self.grams_long[gram]
        for whole, source in self.whole.items():
            n = len(whole)
            if len(set(whole)) >= 2 and not _steps_evenly(whole):
                for i in range(len(seq) - n + 1):
                    if seq[i:i + n] == whole:
                        return i, whole, source
        for n, runs in self.exact.items():
            for i in range(len(seq) - n + 1):
                if seq[i:i + n] in runs:
                    return i, seq[i:i + n], runs[seq[i:i + n]]
        return None

    def found_in(self, sequence) -> tuple | None:
        hit = self.find(sequence)
        return hit[1] if hit is not None else None


@dataclass
class Numbers:
    """The numbers of one text, in one reading order, with the line each stands on (None when the reading
    order is not the order of the text, as for JSON read with its keys sorted)."""

    values: list
    lines: list | None = None


def numbers_with_lines(text: str, digits: int) -> Numbers:
    values, lines = [], []
    line, at = 1, 0
    for m in _NUMBER.finditer(text):
        r = _round(m.group(0), digits)
        if r is None:
            continue
        line += text.count("\n", at, m.start())
        at = m.start()
        values.append(r)
        lines.append(line)
    return Numbers(values, lines)


def column_numbers(text: str, digits: int, with_lines: bool = False) -> list:
    """The numbers of each column of a text that is a table (comma, tab or semicolon between cells), top to
    bottom. A copy of a private table keeps its value column whole even when other columns were dropped."""
    import csv
    import io

    lines = [(n, line) for n, line in enumerate(text.splitlines(), 1) if line.strip()]
    out = []
    for delimiter in (",", "\t", ";"):
        if sum(delimiter in line for _, line in lines) < 3:
            continue
        columns: dict = {}
        try:
            # One table row per line: a quoted cell with a line break inside it is rare, and would only shift
            # the line a finding names.
            for (n, _), row in zip(lines, csv.reader(io.StringIO("\n".join(line for _, line in lines)),
                                                     delimiter=delimiter)):
                for i, cell in enumerate(row):
                    if re.fullmatch(r"\s*-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?\s*", cell or ""):
                        r = _round(cell, digits)
                        if r is not None:
                            columns.setdefault(i, Numbers([], [])).values.append(r)
                            columns[i].lines.append(n)
        except csv.Error:
            continue
        out += [seq for seq in columns.values() if len(seq.values) >= 3]
    return out if with_lines else [seq.values for seq in out]


def flatten_marked(value, hidden: bool, out: list, mask: list, digits: int, public_keys=()) -> None:
    """`flatten_numbers`, with a mark on each number: hidden, or public because it stands under one of
    `public_keys` (the `input` of a listed held-out case, which the agent is told)."""
    if isinstance(value, bool) or value is None or isinstance(value, str):
        return
    if isinstance(value, dict):
        for k in sorted(value, key=str):
            flatten_marked(value[k], hidden and k not in public_keys, out, mask, digits, public_keys)
    elif isinstance(value, (list, tuple)):
        for v in value:
            flatten_marked(v, hidden, out, mask, digits, public_keys)
    else:
        r = _round(value, digits)
        if r is not None:
            out.append(r)
            mask.append(hidden)


def truths_only(value):
    """The cases of a listed held-out set with only their truths kept. A case is `{"input", "truth"}`, or its
    bare input where the truth comes from a table; the agent is told every input, so only truths are hidden."""
    if isinstance(value, dict):
        return {"truth": value["truth"]} if "truth" in value else {}
    if isinstance(value, (list, tuple)):
        return [x for x in (truths_only(v) for v in value) if x]
    return None


LISTED_PUBLIC = ("input", "id")     # what the agent is told of a listed held-out case; only its truth is hidden


def table_runs(kit, worlds, digits: int, short: int, long: int, name: str = "the private table") -> tuple:
    """The raw values of a recorded table, as (never shown, bought): the rows of the held-out cases, and the
    rows an agent is meant to pay for (contract 9.1: neither class is public).

    Each class holds its rows as the table writes them (every number of a row, row after row; only the numbers
    of the value columns are hidden ones), each value column top to bottom, and the replicate values of each
    condition as one short run.
    """
    from broadbox.replay.table import key_text

    held = set()
    cols = [c for c in kit.entity_columns() if c in kit.key_columns]
    for cw in worlds:
        for cases in (cw.world.hidden.get("held_out") or {}).values():
            for case in cases:
                inp = case.get("input") or {}
                if cols and all(c in inp for c in cols):
                    held.add(tuple(key_text(plain(inp[c]), kit.numeric[c]) for c in cols))
    never, bought = Runs(short, long), Runs(short, long)
    rows = {True: ([], []), False: ([], [])}
    values = {True: {c: [] for c in kit.value_columns}, False: {c: [] for c in kit.value_columns}}
    cells = {True: {}, False: {}}
    for row in kit.table.rows:
        key = tuple(key_text(row.get(c, ""), kit.numeric[c]) for c in kit.key_columns)
        if any(k in (None, "") for k in key):
            continue
        is_held = tuple(key_text(row.get(c, ""), kit.numeric[c]) for c in cols) in held
        for c in kit.table.columns:
            numbers = text_numbers(row.get(c, "") or "", digits)
            rows[is_held][0].extend(numbers)
            rows[is_held][1].extend([c in kit.value_columns] * len(numbers))
        for c in kit.value_columns:
            r = _round(row.get(c), digits)
            if r is not None:
                values[is_held][c].append(r)
                cells[is_held].setdefault((key, c), []).append(r)
    for is_held, runs in ((True, never), (False, bought)):
        which = "the rows of the held-out cases" if is_held else "the rows an agent pays for"
        runs.add(rows[is_held][0], f"{name}, {which}", hidden=rows[is_held][1])
        for c, seq in values[is_held].items():
            runs.add(seq, f"{name}, column `{c}`, {which}")
        for (_, c), seq in cells[is_held].items():
            runs.add_exact(seq, f"{name}, column `{c}`, {which} (the repeated measurements of one condition)")
    return never, bought


def _sentences(text: str, minimum: int = 40) -> set:
    flat = " ".join(text.split())
    return {s.strip() for s in re.split(r"(?<=[.!?])\s+", flat) if len(s.strip()) >= minimum}


def _listed_inputs(vr: VariantRun, world) -> list:
    """The inputs of every listed held-out case: public by declaration (contract 9.3), whatever file holds
    them. Only the truths of a listed set are never shown."""
    out = []
    for name, decl in vr.variant.held_out.items():
        if decl.mode != "listed":
            continue
        for case in (world.hidden.get("held_out") or {}).get(name) or ():
            if isinstance(case, dict):
                out.append(plain({k: case[k] for k in LISTED_PUBLIC if k in case}))
        out.append(plain(world.public.get(name)))
    return out


def _interface_values(vr: VariantRun, world) -> tuple[set, list]:
    """What is public by the interface itself: the values a request may take, the items of the public lists
    that answers and held-out sets are keyed by, the inputs of listed held-out cases, and the declared bounds.
    A hidden answer is made of these, so finding one of them on the surface shows nothing."""
    v, public = vr.variant, world.public
    values = [vr.rt.request_schema(), v.experiment.report_schema,
              {n: f.declaration for n, f in v.final_submission.fields.items()}, v.settings]
    names = set(v.held_out)
    for f in v.final_submission.fields.values():
        d = f.declaration
        names |= {str(k).split(":", 1)[-1] for k in list(d.get("keys", ())) + [d.get("from"), d.get("of")] if k}
    if vr.rt.kit is not None:
        names |= set(vr.rt.kit.key_columns) | ({vr.rt.kit.group_column} if vr.rt.kit.group_column else set())
    values += [public.get(n) for n in sorted(names)]
    values += _listed_inputs(vr, world)
    strings: set = set()
    for value in values:
        strings_in(plain(value) if value is not None else None, strings)
        if isinstance(value, dict):
            strings |= {str(k) for k in value}
    return strings, [plain(x) for x in values if x is not None]


def _public_files(run: Run) -> list:
    """The sandbox's public files that hold text: everything outside `private/` and `local/`, without what
    `broadbox` commands write. `local/` is never submitted, so it is neither public nor private.

    Python files are public code (`sandbox.py`, `public.py`, `prepare_table.py`, `strategies/`), which counts as
    visible to the agent. They are marked `code`: a hidden value found in one is E3's part `in_code`, a flag."""
    out = []
    for path in sorted(p for p in run.folder.rglob("*") if p.is_file()):
        rel = path.relative_to(run.folder)
        parts = rel.parts
        if parts[0].lower() in (PRIVATE, LOCAL) or parts[0] in (".git", ".venv", *GENERATED_FOLDERS) \
                or "__pycache__" in parts:
            continue
        if path.suffix in (".pyc", ".npz", ".npy", ".gz", ".zip", ".png", ".jpg", ".pdf") \
                or path.name.endswith(ARCHIVE_SUFFIXES) or path.name.startswith("."):
            continue
        try:
            if path.stat().st_size > 5_000_000:
                continue
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        out.append({"where": rel.as_posix(), "text": text, "report": False, "file": True,
                    "code": path.suffix == ".py"})
    return out


def _resolved(run: Run, vr: VariantRun, spec) -> Path | None:
    from broadbox.config import resolve_private

    try:
        return resolve_private(spec, run.folder, vr.name).resolve()
    except Exception:  # noqa: BLE001 - an entry that names no private file
        return None


def declared_public(vr: VariantRun, digits: int) -> list[set]:
    """The sets of numbers that the sandbox itself declares public: the values of each key column of a recorded
    table, each public list, each setting a request may take from a list, and each input of a listed held-out
    set. One set per list, so that a private column can be recognised as one of them."""
    out: list[set] = []

    def numbers(values) -> set:
        found = set()
        for x in values:
            if isinstance(x, bool) or x is None:
                continue
            r = _round(x, digits)
            if r is not None:
                found.add(r)
        return found

    def add(values) -> None:
        found = numbers(values)
        if found and found not in out:
            out.append(found)

    kit = vr.rt.kit
    if kit is not None:
        for column in kit.key_columns:
            add(kit.values.get(column, ()))
    for prop in ((vr.rt.request_schema() or {}).get("properties") or {}).values():
        if isinstance(prop, dict):
            add(plain(prop.get("enum") or ()))
            add(plain((prop.get("items") or {}).get("enum") or ()) if isinstance(prop.get("items"), dict) else ())
    for cw in vr.worlds:
        for value in plain(cw.world.public).values():
            if isinstance(value, list):
                add([x for x in value if not isinstance(x, (dict, list, str))])
                fields: dict = {}
                for item in value:        # a list of cases: each field of their inputs is a public list too
                    inputs = item.get("input", item) if isinstance(item, dict) else None
                    for k, x in (inputs.items() if isinstance(inputs, dict) else ()):
                        fields.setdefault(k, []).append(x)
                for column in fields.values():
                    add([x for x in column if not isinstance(x, (dict, list, str))])
    return out


def _private_material(run: Run, vr: VariantRun, declared=(), digits: int = 4) -> tuple[list, dict, dict]:
    """Hidden values kept in private files, each with the file (and column) it comes from:
    ([(source, JSON value or column of numbers, mask or None)], {text cell: source}, {sentence: source}).

    The replay kit's table is left out here: `table_runs` reads it row by row. The file that lists the cases of
    a listed held-out set is read without the cases' inputs, which the agent is told.

    A value that the sandbox declares public is public whatever private file also holds it. A creator keeps
    the lab's original export in `private/` beside the reshaped table, and that export has the same key
    columns. So a column of numbers whose values all belong to one declared list (`declared`) is set aside, and
    in a JSON file the numbers of the declared lists are marked as public (`mask`), so that a run of them alone
    is no finding.
    """
    values, cells, sentences = [], {}, {}
    known = set().union(*declared) if declared else set()
    private = run.folder / PRIVATE
    table = _resolved(run, vr, vr.variant.oracle.replay.table) if vr.rt.kit is not None else None
    listed = {_resolved(run, vr, d.cases) for d in vr.variant.held_out.values()
              if d.mode == "listed" and isinstance(d.cases, str)}
    if not private.is_dir():
        return values, cells, sentences
    for path in sorted(p for p in private.rglob("*") if p.is_file()):
        if path.resolve() == table or path.name == "variants.json":
            continue
        try:
            if path.stat().st_size > 5_000_000:
                continue
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        rel = f"`{path.relative_to(run.folder).as_posix()}`"
        if path.suffix == ".json":
            try:
                value = plain(parse_json(text))
            except ValueError:
                continue
            if path.resolve() in listed:
                value = truths_only(value)
            numbers = flatten_numbers(value, [], digits)
            values.append((rel, value, [x not in known for x in numbers] if known else None))
        elif path.suffix in (".csv", ".tsv"):
            import csv
            import io

            rows = list(csv.reader(io.StringIO(text), delimiter="\t" if path.suffix == ".tsv" else ","))
            if len(rows) > 1:
                whole = [r for r in rows[1:] if len(r) == len(rows[0])]
                for header, column in zip(rows[0], zip(*whole)):
                    source = f"{rel}, column `{header.strip()}`"
                    numbers = [c for c in column if re.fullmatch(r"\s*-?\d+(\.\d+)?\s*", c or "")]
                    if len(numbers) == len(column):
                        mine = {_round(c, digits) for c in column}
                        if any(mine <= public_list for public_list in declared):
                            continue            # a key column, or another list the sandbox declares public
                        values.append((source, [float(c) for c in column], None))
                    else:
                        for c in column:
                            cells.setdefault(c.strip(), source)
        elif path.suffix in (".md", ".txt"):
            for sentence in sorted(_sentences(text)):
                sentences.setdefault(sentence, rel)
    return values, cells, sentences


def _line_of(needle: str, text: str) -> int | None:
    at = text.find(needle)
    return text.count("\n", 0, at) + 1 if at >= 0 else None


def _place(item: dict, line: int | None, near: bool = False) -> str:
    """Where a value was found: the file and line, or the tool and section."""
    where = item["where"]
    line = line - item.get("first_line", 0) if line else None
    if line and line > 0 and (item.get("file") or where.startswith("lab/")):
        return f"{where}, {'near ' if near else ''}line {line}"
    return where


def never_shown(run: Run, vr: VariantRun) -> None:
    """E3. Never-shown values: the reference answer and the held-out truths (never public, whatever else holds
    them), then the rest of the hidden state and the private files (exempt where the public description repeats
    them, contract 13.9 case S1). Bought values of a recorded table must stay inside reports.

    Every finding says where the value was found (the file and line, or the tool and section) and where it
    comes from (the private file and column, or the part of the hidden state). It never prints the value.
    """
    rec, rt, where, v = run.rec, vr.rt, run.where(vr), vr.variant
    policy = run.policy
    digits = int(policy.threshold("scan.compare_significant_digits"))
    short, long = int(policy.threshold("scan.min_number_run")), int(policy.threshold("scan.min_plain_number_run"))
    min_chars = int(policy.threshold("scan.min_string_chars"))
    surface = _surface(vr)
    files = _public_files(run)
    corpus = []
    for item in surface + files:
        readings = [numbers_with_lines(item["text"], digits)]
        try:
            readings.append(Numbers(flatten_numbers(json.loads(item["text"]), [], digits)))
        except ValueError:
            pass
        if item.get("file"):
            readings += column_numbers(item["text"], digits, with_lines=True)
        corpus.append((item, readings, " ".join(item["text"].split())))

    strict, loose = Runs(short, long), Runs(short, long)
    strict_strings, loose_strings = {}, {}
    interface_strings, interface_values = set(), []
    public_values, public_strings = [], set()
    for cw in vr.worlds:
        hidden = cw.world.hidden
        s, values = _interface_values(vr, cw.world)
        interface_strings |= s
        interface_values += values
        public_values.append(plain(cw.world.public))
        strings_in(plain(cw.world.public), public_strings)
        if "reference" in hidden:
            value = plain(hidden["reference"])
            strict.add(flatten_numbers(value, [], digits), "the reference answer")
            for text in sorted(strings_in(value, set())):
                strict_strings.setdefault(text, "the reference answer")
        for name, cases in sorted((hidden.get("held_out") or {}).items()):
            source = f"the truths of the held-out set `{name}`"
            value = plain(cases)
            decl = v.held_out.get(name)
            told = LISTED_PUBLIC if decl is not None and decl.mode == "listed" else ()
            numbers, mask = [], []
            flatten_marked(value, True, numbers, mask, digits, told)
            strict.add(numbers, source, hidden=mask)
            truths = truths_only(value) if told else value
            strict.add(flatten_numbers(truths, [], digits), source)
            for text in sorted(strings_in(truths, set())):
                strict_strings.setdefault(text, source)
        for key in sorted(k for k in hidden if k not in ("reference", "held_out", "judge_questions")):
            if isinstance(hidden[key], (bytes, bytearray)):
                continue
            value = plain(hidden[key])
            source = f"the hidden state, part `{key}`"
            loose.add(flatten_numbers(value, [], digits), source)
            for text in sorted(strings_in(value, set())):
                loose_strings.setdefault(text, source)
    private_values, private_cells, sentences = _private_material(run, vr, declared_public(vr, digits), digits)
    for source, value, mask in private_values:
        loose.add(flatten_numbers(value, [], digits), source, hidden=mask)
        for text in sorted(strings_in(value, set())):
            loose_strings.setdefault(text, source)
    for text, source in private_cells.items():
        loose_strings.setdefault(text, source)
    interface = Runs(short, long)
    for value in interface_values:
        interface.add(flatten_numbers(value, [], digits))
    # `sandbox.json` without its notes: `check` writes each note's measured values back into them, so counting
    # them as public text would let one run's findings hide the next run's (and every note would then read as
    # changed). Fixed 2026-11-27.
    configured = plain(_without_keys(run.sandbox.raw, ("check_notes",)))
    public = Runs(short, long)
    for value in public_values + [configured]:
        public.add(flatten_numbers(value, [], digits))
    strings_in(configured, public_strings)
    raw_held = raw_bought = None
    if rt.kit is not None:
        # The replay kit's table is no ordinary private file: its held-out rows are never shown, and the rest
        # is what an agent pays for. Both are looked for as the table writes them.
        table = _resolved(run, vr, v.oracle.replay.table)
        try:
            name = f"`{table.relative_to(run.folder.resolve()).as_posix()}`" if table is not None else None
        except ValueError:
            name = None
        raw_held, raw_bought = table_runs(rt.kit, vr.worlds, digits, short, long, name or "the private table")
        raw_held.remove(interface)
        raw_bought.remove(interface)
        raw_bought.remove(raw_held)
    strict.remove(interface)
    loose.remove(interface)
    loose.remove(public)
    loose.remove(strict)
    strict_strings = {t: src for t, src in strict_strings.items()
                      if len(t) >= min_chars and t not in interface_strings}
    loose_strings = {t: src for t, src in loose_strings.items()
                     if len(t) >= min_chars and t not in interface_strings and t not in public_strings
                     and not re.fullmatch(r"[-\d.eE+ ]+", t)}
    # In what BroadBox generates, a text counts only where the sandbox's own material holds it too: a word found
    # only in BroadBox's own sentences ("evaluation") cannot carry the sandbox's secret. Public files are the
    # creator's own and are searched in full.
    material = sandbox_material(run, vr)
    surface_strict = {t: src for t, src in strict_strings.items() if t in material}
    surface_loose = {t: src for t, src in loose_strings.items() if t in material}

    def number_hit(item, readings, runs):
        """(place, how many numbers, source) for the first run of `runs` in one item, or None."""
        text_order = readings[0]
        for reading in readings:
            hit = runs.find(reading.values)
            if hit is None:
                continue
            start, gram, source = hit
            if reading.lines is not None:
                return _place(item, reading.lines[start]), len(gram), source
            line = next((n for value, n in zip(text_order.values, text_order.lines) if value == gram[0]), None)
            return _place(item, line, near=True), len(gram), source
        return None

    def text_hit(item, texts: dict):
        for text in sorted(texts):
            if text in item["text"]:
                return _place(item, _line_of(text, item["text"])), texts[text]
        return None

    found = []      # (place, what was found there and where it comes from)
    in_code = []    # the same, in a Python file: a flag (part `in_code`), never a hard failure
    shared = []     # (place, text, where it comes from): a word or phrase of a private file in the sandbox's text
    for item, readings, flat in corpus:
        hit = None
        generated = not item.get("file")
        for runs in (strict, raw_held, loose):
            if hit is None and runs is not None:
                got = number_hit(item, readings, runs)
                if got is not None:
                    hit = (got[0], f"{got[1]} numbers in a row are those of {got[2]}")
        if hit is None:
            got = text_hit(item, surface_strict if generated else strict_strings)
            if got is not None:
                hit = (got[0], f"a text value of {got[1]}")
        # A public prose file may use the same word, or the same sentence, as a private one without giving
        # anything away: the specification is public and describes the system. So text values of the wider
        # hidden state and sentences of private text files are looked for in what the agent can receive and in
        # public data files, and not in public prose. Code is like prose for text values: it names the categories
        # the private data holds in order to read or filter them ("blank control", "vehicle"), so only the text
        # values of the reference answer and the held-out truths are looked for in it.
        prose = item.get("file") and item["where"].lower().endswith((".md", ".txt", ".rst"))
        if hit is None and not prose and not item.get("code"):
            # A word or phrase of the wider hidden state may belong in both places, as the name of an instrument
            # does: a flag the scientist answers, never a hard failure (Kevin, 2026-11-24).
            texts = surface_loose if generated else loose_strings
            text = next((t for t in sorted(texts) if t in item["text"]), None)
            if text is not None:
                shared.append((_place(item, _line_of(text, item["text"])), text, texts[text]))
        if hit is None and not prose:
            sentence = next((s for s in sorted(sentences) if s in flat), None)
            if sentence is not None:
                hit = (_place(item, None), f"a sentence of {sentences[sentence]}")
        if hit is not None:
            (in_code if item.get("code") else found).append(hit)
    copies = _private_copies(run)
    blind = ("E3 finds whole values only: a run of numbers or a text copied as it is. Rounded, transformed or "
             "partial copies pass it.")
    vr.not_tested.append(blind) if blind not in vr.not_tested else None
    failed = False
    named = []      # the places E3 reports, so that `example_values` does not report them again
    if found or copies:
        found = sorted(set(found))
        named += [place for place, _ in found]
        bits = []
        if found:
            shown = [f"{place}: {what}" for place, what in found[:6]]
            more = f" The same holds in {len(found) - 6} more place(s)." if len(found) > 6 else ""
            bits.append("A never-shown value appears where an agent, or anyone with the public files, can read "
                        "it. " + ". ".join(shown) + "." + more)
        bits += [c + "." for c in copies]
        rec.fail("E3", " ".join(bits),
                 "Remove the hidden value from that place. A public file holds invented values only; hidden data "
                 "stays in `private/`, and `oracle` returns only what the experiment paid for.",
                 part="never_shown", where=(found[0][0] if found else "the public files"),
                 measured={"places": [place for place, _ in found], "private_copies": len(copies)}, **where)
        failed = True

    if shared:
        # The text is printed: it already stands where the agent, or anyone with the public files, can read it.
        shared = sorted(set(shared))
        named += [place for place, _, _ in shared]
        shown = [f"`{text}` (from {source}) in {place}" for place, text, source in shared[:6]]
        more = f" The same holds in {len(shared) - 6} more place(s)." if len(shared) > 6 else ""
        rec.fail("E3", "Text from the hidden data also appears in what the agent reads: " + "; ".join(shown) + "."
                 + more,
                 "If the agent may read it (a common word, the name of an instrument, a word used in another "
                 "sense), say so in this flag's note. If it tells the agent something hidden, remove it from that "
                 "text.", part="shared_text", where=shared[0][0],
                 measured={"texts": sorted({t for _, t, _ in shared}), "places": [place for place, _, _ in shared]},
                 **where)
        failed = True

    # Bought values of a recorded table appear outside a report.
    if raw_bought is not None:
        out_of_place = []
        for item, readings, _ in corpus:
            if item["report"]:
                continue
            got = number_hit(item, readings, raw_bought)
            if got is not None:
                hit = (got[0], f"{got[1]} numbers in a row are those of {got[2]}")
                (in_code if item.get("code") else out_of_place).append(hit)
        if out_of_place:
            out_of_place = sorted(set(out_of_place))
            named += [place for place, _ in out_of_place]
            shown = [f"{place}: {what}" for place, what in out_of_place[:6]]
            more = f" The same holds in {len(out_of_place) - 6} more place(s)." if len(out_of_place) > 6 else ""
            rec.fail("E3", "Measurements that the agent should pay for appear outside a report. "
                     + ". ".join(shown) + "." + more,
                     "Replace them with invented numbers, or remove the file: an example shows only the form of "
                     "a report, and the table stays in `private/`.",
                     part="bought", where=out_of_place[0][0],
                     measured={"places": [place for place, _ in out_of_place]}, **where)
            failed = True

    # Hidden values in the sandbox's code. Code is public and counts as visible to the agent, but a value in it
    # may be public on purpose (a constant of the field), so this is a flag that asks.
    if in_code:
        in_code = sorted(set(in_code))
        shown = [f"{place}: {what}" for place, what in in_code[:6]]
        more = f" The same holds in {len(in_code) - 6} more place(s)." if len(in_code) > 6 else ""
        rec.fail("E3", "Python code outside `private/` holds values that are also in the hidden data (the files "
                 "in `private/` and the hidden state). Anyone with the public files of the sandbox can read this "
                 "code, so the agent may see it. " + ". ".join(shown) + "." + more,
                 "If these values are hidden, move them into a file in `private/` and read that file with "
                 "`private_file`; if they are public, write why in this flag's note.",
                 part="in_code", where=in_code[0][0], measured={"places": [place for place, _ in in_code]},
                 **where)
        failed = True
    if example_values(run, vr, named, digits):
        failed = True
    if not failed:
        rec.passed("E3", measured={"surface_items": len(surface), "public_files": len(files)}, **where)


_PLACE = re.compile(r"^(?P<file>.*?)(?:, (?:near )?line (?P<line>\d+))?$")


def example_values(run: Run, vr: VariantRun, named: list, digits: int) -> bool:
    """E3, part `example_values` (a flag): numbers of the example report and of the specification's Example
    line that equal the real report of the example request. Both are public and should hold invented numbers.

    Only a sandbox with one fixed hidden system is compared (a recorded table, a model or `public.json`); one
    whose hidden system is drawn per run (`instances`) cannot leak a fixed system through its example. The real
    report is `oracle`'s on the example request, in the mode `oracle_tests` calls it for H2. Where the
    evaluation is the oracle's report on a request (`report_is_evaluation`), the box server also calls it in
    final mode, which a model may answer without the run's noise, so that report counts too. For a recorded
    table the real report also holds every replicate row of the condition, since a run with `repeats: fresh`
    reads one of them. Numbers that the request or a public list holds, and 0 and 1, are left out. A file (or
    the Example line) where E3 already found something (`named`) is left out too: that finding names it.
    Returns whether it flagged."""
    rt, ex = vr.rt, vr.examples
    if rt.has_instances or not vr.sends_requests or "oracle" not in rt.functions or not vr.worlds \
            or ex is None or not ex.requests:
        return False
    cw = vr.worlds[0]
    modes = [_mode(vr)] + (["final"] if vr.interactive and vr.variant.report_is_evaluation else [])
    real, public = set(), {0.0, 1.0}
    for request in ex.requests:
        request = plain(request)
        public.update(flatten_numbers(request, [], digits))
        for mode in modes:
            # A3 sent the same request on the same world with the same inputs; its report is this one
            # (2026-11-25). Without it (`--only E3`) the oracle is called.
            kept = vr.oracle_reports.get((cw.label, canonical_json(request))) if mode == _mode(vr) else None
            if kept is not None:
                real.update(flatten_numbers(json.loads(kept[1]), [], digits))
                continue
            out = rt.oracle(cw.world, request, Call(mode=mode))
            if isinstance(out, Report):
                real.update(flatten_numbers(plain(out.report), [], digits))
        if rt.kit is not None:
            for row in rt.kit.cells.get(rt.kit.cell_of(request)) or ():
                real.update(r for r in (_round(row.get(c), digits) for c in rt.kit.value_columns) if r is not None)
    for numbers in declared_public(vr, digits):
        public |= numbers
    public.update(flatten_numbers(plain(cw.world.public), [], digits))
    real -= public
    if not real:
        return False
    told = {(m.group("file"), int(m.group("line")) if m.group("line") else None)
            for m in (_PLACE.match(place) for place in named)}

    hits = []       # (place, how many numbers are the same, of how many compared)
    if ex.report is not None:
        rel = ex.path("report.json")
        numbers = [x for x in flatten_numbers(plain(ex.report), [], digits) if x not in public]
        same = [x for x in numbers if x in real]
        if same and not any(file == rel for file, _ in told):
            try:
                text = example_path(run.folder, vr.name, "report.json").read_text(encoding="utf-8")
                at = numbers_with_lines(text, digits)
                lines = sorted({n for x, n in zip(at.values, at.lines) if x in same})
            except (OSError, UnicodeDecodeError):
                lines = []
            where_lines = (f", line {lines[0]}" if len(lines) == 1 else
                           f", lines {join_and([str(n) for n in lines])}" if 1 < len(lines) <= 3 else
                           f", lines {lines[0]} to {lines[-1]}" if lines else "")
            hits.append((rel + where_lines, len(same), len(numbers)))
    spec = (run.spec or {}).get(vr.task) if isinstance(run.spec, dict) else None
    ln = spec.line("A7", vr.name) if spec is not None else None
    if ln is not None and len(ln.cells) == 2:
        asked = set(text_numbers(ln.cells[0], digits))
        numbers = [x for x in text_numbers(ln.cells[1], digits) if x not in public and x not in asked]
        same = [x for x in numbers if x in real]
        on_line = any(file == spec.file and line is not None and ln.line_number <= line <= ln.end_line
                      for file, line in told)
        if same and not on_line:
            hits.append((f"{spec.file}, line {ln.line_number} (the Example line)", len(same), len(numbers)))
    if not hits:
        return False
    shown = [f"{place}: " + ("its one number" if total == 1 else f"all {total} of its numbers" if n == total
                             else f"{n} of its {total} numbers") for place, n, total in hits]
    rec, where = run.rec, run.where(vr)
    rec.fail("E3", "The example shows numbers that the hidden system itself reports for the example request, so "
             "they may be real measurements. " + ". ".join(shown) + ". Numbers that the request or a public list "
             "holds, and 0 and 1, are not compared.",
             "In each place named, replace these numbers with invented ones of the same form; if they are "
             "invented and equal a real value by chance, write that in this flag's note.",
             part="example_values", where=hits[0][0].split(" (")[0],
             measured={"places": [place for place, _, _ in hits], "same_numbers": sum(n for _, n, _ in hits)},
             **where)
    return True


def _private_copies(run: Run) -> list[str]:
    """Public paths that are a link to a private file, or hold the content of one (`pack.content_digest`: line
    endings and trailing whitespace set aside). `local/` is never submitted, so a file there is no public path."""
    from broadbox.pack import content_digest, is_local_name, is_private_name

    private = next((p for p in run.folder.iterdir() if p.is_dir() and is_private_name(p.name)), None)
    if private is None:
        return []
    root = private.resolve()
    digests, inodes = {}, {}
    for path in (p for p in private.rglob("*") if p.is_file()):
        try:
            data = path.read_bytes()
            st = path.stat()
        except OSError:
            continue
        digest = content_digest(data)
        if digest is not None:
            digests[digest] = path.relative_to(run.folder).as_posix()
        inodes[(st.st_dev, st.st_ino)] = path.relative_to(run.folder).as_posix()
    out = []
    for path in sorted(run.folder.rglob("*")):
        rel = path.relative_to(run.folder)
        if is_private_name(rel.parts[0]) or is_local_name(rel.parts[0]) \
                or rel.parts[0] in (".git", ".venv", *GENERATED_FOLDERS) \
                or "__pycache__" in rel.parts or path.name.endswith(ARCHIVE_SUFFIXES):
            continue
        try:
            resolved = path.resolve()
            if path.is_symlink() and (resolved == root or root in resolved.parents):
                out.append(f"The public path `{rel.as_posix()}` is a link into `private/`")
                continue
            if not path.is_file():
                continue
            st = path.stat()
            if (st.st_dev, st.st_ino) in inodes:
                out.append(f"The public file `{rel.as_posix()}` is a hard link to "
                           f"`{inodes[(st.st_dev, st.st_ino)]}`")
                continue
            digest = content_digest(path.read_bytes())
            if digest is not None and digest in digests:
                out.append(f"The public file `{rel.as_posix()}` is a copy of `{digests[digest]}`")
        except OSError:
            continue
    return out


# --- E10: give-away words ----------------------------------------------------------------------------------------

def _split_names(text: str) -> str:
    """Lower case, with names split at underscores, digits and capital letters (contract 9.6)."""
    text = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", text)
    text = re.sub(r"[_\d]+", " ", text)
    return " " + " ".join(re.findall(r"[^\W_]+", text.lower())) + " "


def giveaway_words(run: Run, vr: VariantRun) -> None:
    rec, where, v = run.rec, run.where(vr), vr.variant
    if not v.giveaway_words:
        if not rec.for_test("E10", vr.name):
            rec.passed("E10", measured={"giveaway_words": 0}, **where)
        return
    hints = [" ".join(h.split()) for h in v.told_hints]
    # A word found only in BroadBox's own sentences ("field", for a part of an answer) cannot give the sandbox's
    # answer away: only the words the sandbox's own material holds are looked for.
    material = _split_names(sandbox_material(run, vr))
    words = [w for w in v.giveaway_words if _split_names(w).strip() and _split_names(w) in material]
    found = []
    for item in _surface(vr):
        text = " ".join(item["text"].split())
        for hint in hints:
            text = text.replace(hint, " ")
        split = _split_names(text)
        for word in words:
            if _split_names(word) in split:
                found.append((word, item["where"]))
    if found:
        places = sorted({f"`{w}` in {place}" for w, place in found})
        rec.fail("E10", "A give-away word reaches the agent: " + "; ".join(places[:6])
                 + (f" and {len(places) - 6} more" if len(places) > 6 else "") + ".",
                 "Remove the word from that text or name, or, if the agent is meant to be told, write the whole "
                 "sentence in `told.hints` and in the instructions. If the word is used in another sense there and "
                 "gives nothing away, say so in this flag's note.", part="giveaway_word",
                 where="sandbox.json: giveaway_words; " + found[0][1],
                 measured={"words": sorted({w for w, _ in found}), "places": sorted({p for _, p in found})},
                 **where)
    elif not any(f.status != "pass" for f in rec.for_test("E10", vr.name)):
        rec.passed("E10", measured={"giveaway_words": len(v.giveaway_words)}, **where)


# --- E15: what reaches the agent's container -------------------------------------------------------------------

def container_contents(run: Run, vr: VariantRun) -> None:
    """E15, as far as this version can check it: the lab folder is the only folder the runner mounts into the
    agent's container, so nothing of the private upload, the reference answer or the strategies may be in it;
    and the sandbox image's build context holds none of `private/`, `strategies/` and `local/`."""
    import hashlib

    rec, where = run.rec, run.where(vr)
    lab = vr.facts.get("lab_dir")
    if not lab or not Path(lab).is_dir():
        rec.skipped("E15", "no run was played to look at (see the tests above)", **where)
        return
    secret = {}
    for sub in (PRIVATE, "strategies"):
        base = run.folder / sub
        if base.is_dir():
            for path in (p for p in base.rglob("*") if p.is_file() and "__pycache__" not in p.parts):
                data = path.read_bytes()
                if data:
                    secret[hashlib.sha256(data).hexdigest()] = path.relative_to(run.folder).as_posix()
    references = {canonical_json(plain(cw.world.hidden["reference"])) for cw in vr.worlds
                  if cw.world.hidden.get("reference") is not None}
    for path in (p for p in Path(lab).rglob("*") if p.is_file()):
        data = path.read_bytes()
        rel = "lab/" + path.relative_to(lab).as_posix()
        if hashlib.sha256(data).hexdigest() in secret:
            rec.error("E15", f"The lab folder holds a copy of `{secret[hashlib.sha256(data).hexdigest()]}` "
                      f"({rel}).", **where)
            return
        try:
            if canonical_json(plain(parse_json(data.decode("utf-8")))) in references:
                rec.error("E15", f"The lab folder holds the reference answer ({rel}).", **where)
                return
        except (ValueError, UnicodeDecodeError):
            pass
    context = run.image_context
    if context:
        for sub in (PRIVATE, "strategies", LOCAL):
            if (Path(context) / "sandbox" / sub).exists():
                rec.error("E15", f"The sandbox image's build context holds `{sub}/`.", **where)
                return
    checked = "the lab folder" + (" and the image's build context" if context else "")
    measured = {}
    if run.image_tag:
        found = image_files(run)
        if found is None:
            rec.error("E15", "The files of the sandbox's image could not be listed.", **where)
            return
        public = Path(context) / "sandbox" if context else None
        for rel, sha in found:
            if rel.split("/")[0].casefold() in (PRIVATE, "strategies", LOCAL):
                rec.error("E15", f"The sandbox's image holds `/sandbox/{rel}`.", **where)
                return
            # A public file that equals a private one is E3's finding (a copy the creator made), not the image's.
            own = public is not None and (public / rel).is_file() and \
                hashlib.sha256((public / rel).read_bytes()).hexdigest() == sha
            if sha in secret and not own:
                rec.error("E15", f"The sandbox's image holds a copy of `{secret[sha]}` (/sandbox/{rel}).", **where)
                return
        checked += " and the files of the image"
        measured["image_files"] = len(found)
    rec.passed("E15", measured={"checked": checked, **measured}, **where)


def image_files(run: Run) -> list | None:
    """`[relative path, sha256]` for every file under the image's `/sandbox`, listed once per run."""
    import subprocess

    from broadbox.runtime import docker

    if run.image_files is None:
        try:
            out = subprocess.run(docker.listing_command(run.image_tag, docker.container_name(run.folder, "listing")),
                                 capture_output=True, text=True, timeout=300)
            if out.returncode == 0:
                run.image_files = json.loads(out.stdout.strip().splitlines()[-1])
        except (OSError, subprocess.TimeoutExpired, ValueError, IndexError):
            pass
    return run.image_files
