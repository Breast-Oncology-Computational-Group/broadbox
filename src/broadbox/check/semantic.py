"""The two gates (contract 13.5 and 13.6): uninformed answers, the floor, "above uninformed", the baseline
table, and tests C1 to C5, C8 to C12 and D2 to D7.

Four kinds of row stay apart everywhere (change of 2026-11-18): the reference answer (the answer the evaluation
should rate best), uninformed baselines (answers made with no knowledge of the hidden state), human-designed
baselines (final submissions made by people, read from `baselines/`), and scripted reference strategies
(programs with no AI model that play the sandbox through the agent's tools).
"""

from __future__ import annotations

import json
import math
import statistics
import time
from dataclasses import dataclass, field

import numpy as np

from broadbox.config import parse_json
from broadbox.runtime import Call, Fault, Report
from broadbox.server.envelope import plain
from broadbox.server.reading import exact
from broadbox.spec import result_range

from .context import Run, VariantRun
from .functional import _problem_text, probe, tool
from .outcome import REFERENCE_WORDS, worst
from .scoring import (
    Family,
    above_uninformed,
    at_least,
    bar_of,
    best,
    better,
    floor_of,
    percentile_toward_better,
    scaled,
    sign,
    value_of,
)
from .uninformed import Sampler

BASELINES = "baselines"
# A model's answer without experiments (2026-11-21): a subagent that saw only the opening message and `describe`
# handed in an answer, saved as `baselines/no-experiments.json` (or `no-experiments-<variant>.json`).
MODEL_KIND = "model_without_experiments"
MODEL_WORDS = "a model's answer without experiments"
NO_EXPERIMENTS =("this variant has no experiments (a budget of 0), so there is nothing a strategy could reach by "
                  "experiment; the strategies' scores are in the baseline table")
DRAW_SEED = 20261201


@dataclass
class WorldTable:
    """Everything scored on one check world, for every computed result."""

    label: str
    fixed: list = field(default_factory=list)       # {"name","words","kind","scores","tagged"}
    families: dict = field(default_factory=dict)    # name -> {"words", "scores": [per-draw score dicts]}
    reference: dict | None = None                   # per-result score dicts of the reference answer
    reference_kind: str | None = None
    ceilings: dict = field(default_factory=dict)
    strategies: list = field(default_factory=list)  # {"name","role","knows","expect","builtin","scores","experiments","answer"}
    human: list = field(default_factory=list)       # {"name","made_by","description","scores","problem"}
    model: list = field(default_factory=list)       # the same, plus "model": a model's answer without experiments
    other_reference: list = field(default_factory=list)   # {"from": label, "scores"}
    crossed: list = field(default_factory=list)     # {"strategy","from": label,"scores"}: an answer for another world
    draws: int = 0
    not_applicable: list = field(default_factory=list)


def _fmt(x, digits: int = 2) -> str:
    if x is None:
        return "no value"
    return f"{x:.{digits}f}"


def _reference_kind(vr: VariantRun, has_reference: bool) -> str | None:
    return vr.variant.final_evaluation.reference_kind if has_reference else None


# --- human-designed baselines ----------------------------------------------------------------------------------

def read_baselines(run: Run) -> list[dict]:
    """`baselines/*.json`: named final submissions (an addition to contract v3). Each file holds `{"name",
    "made_by", "description", "answer"}` and may hold `"variant"` to name the one variant it answers. Without
    `kind` it is a human-designed baseline, made by people. With `"kind": "model_without_experiments"` and
    `"model"` it is a model's answer without experiments, kept apart from the human-designed ones everywhere; a
    file named `no-experiments-<variant>.json` with no `variant` answers that variant."""
    out = []
    folder = run.folder / BASELINES
    if not folder.is_dir():
        return out
    variants = {v.name for v in run.sandbox.variants} if run.sandbox is not None else set()
    for path in sorted(folder.glob("*.json")):
        rel = f"{BASELINES}/{path.name}"
        entry = {"file": rel, "name": path.stem, "made_by": None, "description": None, "answer": None,
                 "variant": None, "problem": None, "kind": "human", "model": None}
        if path.stem.startswith("no-experiments"):
            entry["kind"] = "model"         # until the file says otherwise, so a broken one is shown as the model's
        try:
            data = parse_json(path.read_text(encoding="utf-8"))
        except (ValueError, OSError, UnicodeDecodeError):
            entry["problem"] = "the file is not valid JSON"
            out.append(entry)
            continue
        if not isinstance(data, dict) or not isinstance(data.get("answer"), dict):
            entry["problem"] = "the file must hold one object with `name`, `made_by`, `description` and `answer`"
            out.append(entry)
            continue
        kind = data.get("kind")
        named = entry["kind"] == "model"
        entry["kind"] = "model" if kind == MODEL_KIND or (named and kind is None) else "human"
        wanted = ("name", "made_by", "description") + (("model",) if entry["kind"] == "model" else ())
        missing = [k for k in wanted if not isinstance(data.get(k), str) or not data[k].strip()]
        if kind is not None and kind != MODEL_KIND:
            entry["problem"] = (f"`kind` can only be `{MODEL_KIND}`, for a model's answer without experiments; "
                                "leave it out for an answer people made")
        elif named and kind is None:
            entry["problem"] = (f"the file lacks `\"kind\": \"{MODEL_KIND}\"`, which a model's answer without "
                                "experiments carries")
        elif missing:
            entry["problem"] = "the file lacks " + ", ".join(f"`{k}`" for k in missing)
        for k in ("name", "made_by", "description", "variant", "model"):
            if isinstance(data.get(k), str):
                entry[k] = data[k]
        stem = path.stem[len("no-experiments-"):] if path.stem.startswith("no-experiments-") else None
        if entry["kind"] == "model" and entry["variant"] is None and stem in variants:
            entry["variant"] = stem
        entry["answer"] = plain(data["answer"])
        out.append(entry)
    return out


# --- building the tables ---------------------------------------------------------------------------------------

def make_sampler(vr: VariantRun, cw) -> Sampler:
    rt, ex = vr.rt, vr.examples
    public = rt.public(cw.world)
    matcher = rt.matcher(cw.world)

    def accept(request):
        verdict = rt.validate_request(exact(request), public, [])
        return not isinstance(verdict, Fault) and verdict.ok and not matcher.match(exact(request))

    def canonical_request(request):
        return json.loads(rt.canonical_request(exact(request)))

    ref = rt.reference(cw.world)
    return Sampler(vr.variant, cw.world.public,
                   example_submission=plain(ex.submission) if isinstance(ex.submission, dict) else None,
                   example_request=plain(ex.requests[0]) if ex.requests else None,
                   request_schema=rt.request_schema(), accept_request=accept,
                   canonical_request=canonical_request, reference=ref.answer if ref is not None else None)


def first_answer(run: Run, vr: VariantRun) -> None:
    """One fixed uninformed answer, for the part of D1 that hands one in with no experiment."""
    fixed = make_sampler(vr, vr.worlds[0]).fixed()
    if fixed and fixed[0].kind == "fixed":
        vr.facts["first_fixed_answer"] = fixed[0].answer


def _draws(run: Run, seconds_per_answer: float, families: int) -> int:
    wanted = int(run.sample("uninformed_draws"))
    allowance = run.sample("draw_seconds")
    allowance = float(allowance.get(run.mode, 20) if isinstance(allowance, dict) else allowance)
    if seconds_per_answer <= 0 or families <= 0:
        return wanted
    fit = int(allowance / (seconds_per_answer * families))
    return max(int(run.policy.sampling["minimum_draws"]), min(wanted, fit))


def build_tables(run: Run, vr: VariantRun, human: list) -> dict:
    """Score every uninformed answer, the reference answer, the strategies' answers and the human-designed
    baselines on every check world. Returns `{world label: WorldTable}` and records C1 and C2."""
    rec, rt, where = run.rec, vr.rt, run.where(vr)
    tables: dict = {}
    errors, refused = [], []
    has_validator = "validate_submission" in rt.functions or "validate_request" in rt.functions

    for cw in vr.worlds:
        table = tables[cw.label] = WorldTable(cw.label)
        ref = rt.reference(cw.world)
        table.reference_kind = _reference_kind(vr, ref is not None)
        table.ceilings = dict(ref.ceiling) if ref is not None else {}
        sampler = make_sampler(vr, cw)
        vr.facts.setdefault("unsupported_fields", {}).update(sampler.unsupported)
        for name in sampler.no_range:
            if name not in vr.facts.setdefault("no_range_fields", []):
                vr.facts["no_range_fields"].append(name)
        for stop in sampler.stops:
            if stop not in vr.facts.setdefault("sampler_stops", []):
                vr.facts["sampler_stops"].append(stop)
        fixed = sampler.fixed() + sampler.prior()
        server = probe(run, vr, cw)
        started = time.perf_counter()
        scored_answers = 0

        def checked(answer):
            """The box server's own verdict on one answer: (accepted, tagged as a placeholder, refusal)."""
            out = tool(server, "check_submission", {"answer": answer})
            if out.get("ok"):
                notes = out.get("notes") or []
                return True, any("placeholder" in str(n) for n in notes), None
            return False, False, out

        def score(answer, what):
            nonlocal scored_answers
            scores = cw.scorer.score(answer)
            scored_answers += 1
            if cw.scorer.last_fault is not None or any(s.get("status") == "evaluation_error"
                                                       for s in scores.values()):
                reason = next((s.get("reason") for s in scores.values() if s.get("status") == "evaluation_error"),
                              "the evaluation failed")
                errors.append((cw.label, what, reason))
            return scores

        try:
            for a in fixed:
                ok, tagged, out = checked(a.answer)
                if not ok:
                    if a.kind == "example":
                        continue        # B1 reports an example that is refused
                    if has_validator and out.get("code") in ("invalid_submission", "server_fault"):
                        table.not_applicable.append(a.words)
                    else:
                        refused.append((cw.label, a.words, _problem_text(out)))
                    continue
                table.fixed.append({"name": a.name, "words": a.words, "kind": a.kind,
                                    "scores": score(a.answer, f"the uninformed answer \"{a.words}\""),
                                    "tagged": tagged})
            per_answer = (time.perf_counter() - started) / max(1, scored_answers)
            families = sampler.random_families()
            table.draws = _draws(run, per_answer, len(families))
            for f_index, (name, (label, draw)) in enumerate(families.items()):
                rng = np.random.default_rng([DRAW_SEED, cw.seed or 0, f_index])
                scores = []
                for _ in range(table.draws):
                    try:
                        answer = draw(rng)
                    except Exception as e:  # noqa: BLE001 - the sampler could not build an answer
                        refused.append((cw.label, label, f"no answer could be drawn ({type(e).__name__})"))
                        break
                    ok, _, out = checked(answer)
                    if not ok:
                        if has_validator and out.get("code") in ("invalid_submission", "server_fault"):
                            continue
                        refused.append((cw.label, label, _problem_text(out)))
                        break
                    scores.append(score(answer, f"a random uninformed answer ({label})"))
                table.families[name] = {"words": label, "scores": scores}
            if ref is not None:
                table.reference = score(ref.answer, "the reference answer")
            for h in human:
                if h["variant"] not in (None, vr.name):
                    continue
                row = {k: h[k] for k in ("file", "name", "made_by", "description")}
                row["scores"], row["problem"] = None, h["problem"]
                if h["problem"] is None:
                    ok, _, out = checked(h["answer"])
                    if ok:
                        row["scores"] = cw.scorer.score(h["answer"])
                    else:
                        row["problem"] = f"refused with `{out.get('code')}`: {_problem_text(out)}"
                if h.get("kind") == "model":
                    row["model"] = h.get("model")
                    table.model.append(row)
                else:
                    table.human.append(row)
        finally:
            server.shutdown()
        for s in vr.strategies:
            outcome = vr.strategy_runs.get((s.name, cw.label))
            if outcome is None or not outcome.ok:
                continue
            table.strategies.append({"name": s.name, "role": s.role, "knows": s.knows, "expect": s.expect,
                                     "builtin": s.source == "replay kit", "scores": outcome.results,
                                     "experiments": outcome.experiments_charged,
                                     "answer": outcome.submission})

    # Controls that need several worlds: another world's reference answer (C5) and a strategy's answer for
    # another world (D3), each scored here.
    if len(vr.worlds) > 1:
        for i, cw in enumerate(vr.worlds):
            other = vr.worlds[(i + 1) % len(vr.worlds)]
            ref_other = rt.reference(other.world)
            ref_here = rt.reference(cw.world)
            if ref_other is not None and ref_here is not None and _same_shape(ref_other.answer, ref_here.answer):
                tables[cw.label].other_reference.append(
                    {"from": other.label, "scores": cw.scorer.score(ref_other.answer)})
            for row in tables[other.label].strategies:
                if row["role"] != "reference" or row["answer"] is None:
                    continue
                here = next((r for r in tables[cw.label].strategies if r["name"] == row["name"]), None)
                if here is None or not _same_shape(row["answer"], here["answer"]):
                    continue
                tables[cw.label].crossed.append({"strategy": row["name"], "from": other.label,
                                                 "scores": cw.scorer.score(row["answer"])})

    # C2: every uninformed answer passes the submission checks.
    for name in vr.facts.get("no_range_fields") or ():
        f = vr.variant.final_submission.fields[name]
        missing = [k for k in ("min", "max") if f.declaration.get(k) is None]
        rec.fail("C2", f"The scored field `{name}` has no {' and no '.join(f'`{k}`' for k in missing)}. Without a "
                 "lowest and a highest allowed value `check` can draw no random answer for it, so nothing shows "
                 "what an answer made with no knowledge scores, and the two gates stay unmeasured.",
                 f"Set `min` and `max` of `{name}` to the lowest and highest value an answer could sensibly have, "
                 "asking the scientist the question below where you cannot tell. A wide range is fine: it only has "
                 "to hold every answer that makes sense.", part="no_range",
                 where=f"sandbox.json: final_submission.fields.{name}", question_words={"field": name},
                 measured={"field": name, "missing": missing}, **where)
    if refused:
        w, what, text = refused[0]
        rec.error("C2", f"A built-in uninformed answer ({what}) was refused by the submission checks: {text} "
                  f"({w}).", part="built_in_sampler", **where)
    elif vr.facts.get("no_range_fields"):
        pass
    else:
        rec.passed("C2", measured={"fixed_answers": sum(len(t.fixed) for t in tables.values()),
                                   "random_draws_per_family": min((t.draws for t in tables.values()), default=0)},
                   **where)
    # C1: the evaluation runs without error on all of them, with an empty experiment log.
    if errors:
        w, what, reason = errors[0]
        place = "sandbox.py: oracle" if vr.variant.report_is_evaluation else (
            "sandbox.py: evaluate" if rt.supplied.get("evaluate") == "sandbox.py" else "sandbox.json: results")
        rec.fail("C1", f"The evaluation failed on {len(errors)} answer(s) that pass the submission checks. First: "
                 f"{reason}, on {what} ({w}).",
                 "Make the evaluation return a value or a status for every valid answer, also for all zeros, the "
                 "lowest and highest allowed values, and a run with no experiments. The full traceback is in "
                 "`.broadbox/check-faults.log`.", where=place,
                 measured={"failed_answers": len(errors), "first_answer": what}, **where)
    return tables


def _same_shape(a, b) -> bool:
    """Two answers have the same keys, so one can stand in for the other on another world."""
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_same_shape(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b)
    return isinstance(a, dict) == isinstance(b, dict) and isinstance(a, list) == isinstance(b, list)


# --- one result on one world ----------------------------------------------------------------------------------

@dataclass
class Row:
    """The numbers of one result on one world, ready for the tests and the table."""

    result: str
    direction: str
    world: str
    fixed: list
    families: list
    floor: float | None
    reference: float | None
    reference_sd: float | None
    tie_width: float
    pct: float
    example: dict | None = None

    def above(self, score):
        return above_uninformed(score, [f["score"] for f in self.fixed], self.families, self.direction, self.pct)

    def bar(self):
        """What `above` compares with: the review sheet's one number for "better than guessing"."""
        return bar_of([f["score"] for f in self.fixed], self.families, self.direction, self.pct)

    def scaled(self, score):
        return scaled(score, self.floor, self.reference, self.tie_width)

    def p95(self) -> dict:
        return {f.name: percentile_toward_better(f.scores, self.pct, self.direction) for f in self.families}


def tie_width(result, table: WorldTable, seeds: int) -> float:
    """The tie width of contract 10.7: the stated `ties_within`, or two standard errors of a paired difference
    between the reference answer and each strategy scored with the same seeds; 0 for an exact evaluation."""
    if result.ties_within is not None:
        return float(result.ties_within)
    if seeds <= 1 or table.reference is None:
        return 0.0
    ref = (table.reference.get(result.name) or {}).get("per_seed")
    deviations = []
    for s in table.strategies:
        other = (s["scores"].get(result.name) or {}).get("per_seed")
        if ref and other and len(ref) == len(other) and len(ref) > 1:
            deviations.append(statistics.stdev([a - b for a, b in zip(ref, other)]))
    if not deviations:
        return 0.0
    pooled = math.sqrt(sum(d * d for d in deviations) / len(deviations))
    return 2 * pooled / math.sqrt(seeds)


def row_for(run: Run, vr: VariantRun, result, table: WorldTable) -> Row:
    pct = float(run.policy.threshold("floor.band_percentile"))
    rows = [{"name": f["name"], "words": f["words"], "kind": f["kind"], "tagged": f["tagged"],
             "score": value_of(f["scores"], result.name),
             "status": (f["scores"].get(result.name) or {}).get("status")} for f in table.fixed]
    # The repository's example final submission is a creator's own answer. It is scored and shown, and it is
    # one of the answers C3 tries, but it is no uninformed baseline: the floor does not rest on it.
    fixed = [f for f in rows if f["kind"] != "example"]
    example = next((f for f in rows if f["kind"] == "example"), None)
    families = [Family(name, fam["words"], [value_of(s, result.name) for s in fam["scores"]])
                for name, fam in table.families.items()]
    floor = floor_of([f["score"] for f in fixed], families, result.direction)
    reference = value_of(table.reference, result.name) if table.reference else None
    sd = (table.reference.get(result.name) or {}).get("sd") if table.reference else None
    return Row(result.name, result.direction, table.label, fixed, families, floor, reference, sd,
               tie_width(result, table, int(vr.variant.final_evaluation.seeds)), pct, example)


def scoring_code(vr: VariantRun) -> str:
    """Which code scored every row of the baseline tables, in one sentence. A recorded table can be scored by
    the replay kit's measures or by the sandbox's own `evaluate`; the built-in strategies' rows are scored by
    the same code as every other row, and a reader of their scores needs to know which."""
    rt, v = vr.rt, vr.variant
    builtin = [s.name for s in vr.strategies if s.source == "replay kit"]
    also = (f", the rows of the built-in strateg{'ies' if len(builtin) > 1 else 'y'} "
            + " and ".join(f"`{n}`" for n in builtin) + " too," if builtin else "")
    if v.report_is_evaluation:
        return (f"Scoring: every row of the tables above{also} was scored by the report that `oracle` returns "
                "for the handed-in request in final mode.")
    if rt.supplied.get("evaluate") == "sandbox.py":
        kit = (" The replay kit's own measures were not used, because `sandbox.py` defines `evaluate`."
               if rt.kit is not None else "")
        return (f"Scoring: every row of the tables above{also} was scored by the sandbox's own `evaluate` in "
                f"`sandbox.py`.{kit}")
    if rt.kit is not None:
        return (f"Scoring: every row of the tables above{also} was scored by the replay kit's measures, as "
                "`results` in `sandbox.json` declares them. The sandbox has no `evaluate` of its own.")
    return f"Scoring: every row of the tables above{also} was scored by BroadBox's built-in measures."


# --- a coarse result: the check worlds compared together -------------------------------------------------------

def _mean_distribution(per_world: list) -> dict:
    """The distribution of the mean of one random answer's scores over the check worlds, from the scores drawn
    on each world: {mean: probability}. Exact, because a coarse result takes few values."""
    dist = {0.0: 1.0}
    for scores in per_world:
        counts: dict = {}
        for x in scores:
            counts[round(x, 9)] = counts.get(round(x, 9), 0) + 1
        step: dict = {}
        for total, p in dist.items():
            for value, k in counts.items():
                key = round(total + value, 9)
                step[key] = step.get(key, 0.0) + p * k / len(scores)
        dist = step
    return {total / len(per_world): p for total, p in dist.items()}


def _percentile_of(dist: dict, pct: float, direction) -> float:
    """The value that `pct` percent of the distribution does not beat, in the declared direction."""
    acc = 0.0
    for value in sorted(dist, reverse=direction == "lower"):
        acc += dist[value]
        if acc >= pct / 100 - 1e-12:
            return value
    return max(dist) if direction != "lower" else min(dist)


@dataclass
class Pooled:
    """One coarse result (a result that takes few different values), compared over the check worlds together.

    On one world a random answer ties the best possible score too often for the 95th percentile to mean
    anything: with a choice among four, one random answer in four is right. So an answer's mean over the
    worlds is compared with the distribution of that mean for each random family (contract 13.5 is silent
    here; see AGENTS.md of this folder).
    """

    result: str
    direction: str
    worlds: int
    distinct: int                 # how many different values the result took
    answers: int                  # over how many scored answers
    reference: float | None       # the reference answer's mean over the worlds
    fixed: dict                   # words of a fixed uninformed answer -> its mean over the worlds
    marks: dict                   # random family -> the 95th percentile of its mean over the worlds
    medians: dict
    floor: float | None
    dists: dict = field(default_factory=dict)     # random family -> {mean over the worlds: probability}
    values: tuple = ()                            # every different value the result took

    def chance(self, family: str, value) -> float | None:
        """How often a random answer of `family` has a mean over the worlds at least as good as `value`. On a
        coarse result the 95th percentile is reached far more often than one time in twenty: with a choice
        among four on 3 worlds, 2 of 3 right happens about one time in 6."""
        dist = self.dists.get(family)
        if not dist or value is None:
            return None
        return sum(p for v, p in dist.items() if at_least(v, value, self.direction) or abs(v - value) < 1e-9)

    @property
    def yes_no(self) -> bool:
        """The result scores 1 for right and 0 for wrong (higher is better), such as a mechanism named right."""
        return self.direction == "higher" and bool(self.values) and set(self.values) <= {0.0, 1.0}

    def needed(self) -> int | None:
        """For a yes-or-no result: on how many of the check worlds an answer must be right to count as above
        every random answer and every fixed answer."""
        if not self.yes_no:
            return None
        for k in range(self.worlds + 1):
            if self.above(k / self.worlds):
                return k
        return None

    def above(self, mean) -> bool | None:
        if mean is None:
            return None
        marks = list(self.fixed.values()) + list(self.marks.values())
        return all(better(mean, m, self.direction) for m in marks) if marks else None

    @property
    def bar(self) -> float | None:
        """What `above` compares with: the best fixed average and random 95th percentile of an average."""
        return best(list(self.fixed.values()) + list(self.marks.values()), self.direction)

    @property
    def top(self) -> float | None:
        return self.reference

    @property
    def separable(self) -> bool:
        """The reference answer's own mean is above uninformed answers: the comparison can tell answers apart."""
        return bool(self.above(self.top))

    def words(self) -> str:
        return (f"`{self.result}` is a coarse result: it took {self.distinct} different value"
                f"{'s' if self.distinct != 1 else ''} over {self.answers} scored answers. On one check world a "
                "random answer ties the best score too often to compare with, so `check` compared each answer's "
                f"average over the {self.worlds} check world{'s' if self.worlds != 1 else ''} with the average of "
                "random answers")

    def to_dict(self, strategies: dict, models: dict | None = None) -> dict:
        means = {name: sum(v * p for v, p in dist.items()) for name, dist in self.dists.items()}
        return {"coarse": True, "distinct_values": self.distinct, "scored_answers": self.answers,
                "worlds": self.worlds, "reference": self.reference, "floor": self.floor, "bar": self.bar,
                "separable": self.separable, "fixed": dict(self.fixed), "p95": dict(self.marks),
                "chance_at_p95": {name: self.chance(name, mark) for name, mark in self.marks.items()},
                "chance_all_right": (max((self.chance(name, 1.0) or 0.0) for name in self.dists)
                                     if self.yes_no and self.dists else None),
                "random_mean": means, "yes_no": self.yes_no, "needed": self.needed(),
                "strategies": [{"name": name, "mean": mean, "above_uninformed": self.above(mean)}
                               for name, mean in strategies.items()],
                "model_without_experiments": [{"name": name, "mean": mean, "above_uninformed": self.above(mean)}
                                              for name, mean in (models or {}).items()]}


def how_often(chance) -> str | None:
    """A chance in words: "about one time in 6"."""
    if chance is None or chance <= 0:
        return None
    if chance > 0.5:
        return f"more often than not (about {round(chance * 100)}% of the time)"
    return f"about one time in {round(1 / chance)}"


def reaches(pooled: dict) -> str | None:
    """What a random answer's average over the check worlds reaches, and how often: "0.67 about one time in 6".
    On a coarse result the 95th percentile is reached far more often than one time in twenty."""
    marks = pooled.get("p95") or {}
    chances = pooled.get("chance_at_p95") or {}
    bits = []
    for family, mark in marks.items():
        if mark is None:
            continue
        often = how_often(chances.get(family))
        bits.append(f"{mark:.2f}" + (f" {often}" if often else ""))
    return " and ".join(bits) or None


def few_worlds_sentence(pooled: dict | None, *, define: bool = False, full_worlds: int | None = None) -> str | None:
    """For a yes-or-no main result compared over few check worlds: how often a random answer is right on most of
    them, and on how many an answer must be right to count as better than guessing (creator trials of
    2026-11-20: a strategy right on 2 of 3 drew a flag, and nobody had said that 3 of 3 was needed)."""
    if not pooled or not pooled.get("yes_no"):
        return None
    n = pooled["worlds"]
    worlds = f"{n} check world{'s' if n != 1 else ''}" + (
        " (hidden systems that `check` draws from public seeds to test the sandbox)" if define else "")
    marks = {f: m for f, m in (pooled.get("p95") or {}).items() if m is not None}
    chances = pooled.get("chance_at_p95") or {}
    clauses = []
    if marks:
        family = max(marks, key=marks.get)
        k = round(marks[family] * n)
        often = how_often(chances.get(family))
        if 0 < k < n and often:
            clauses.append(f"a random answer is right on {k} or more of the {n} {often}")
    often_all = how_often(pooled.get("chance_all_right"))
    if often_all:
        clauses.append(f"{'and ' if clauses else 'a random answer is right '}on all {n} {often_all}")
    if not clauses:
        return None
    sentence = f"With only {worlds}, this yes-or-no result is coarse: " + ", ".join(clauses) + "."
    needed = pooled.get("needed")
    if needed == n:
        sentence += f" So an answer counts as better than guessing only when it is right on all {n}."
    elif needed:
        sentence += f" So an answer counts as better than guessing when it is right on {needed} or more of the {n}."
    else:
        sentence += f" Even an answer right on all {n} cannot count as better than guessing with so few."
    if full_worlds and full_worlds > n:
        sentence += f" Full mode, which BroadBox runs after you submit, uses {full_worlds}."
    return sentence


# A flag about the science is worked through with the scientist (Kevin, 2026-11-24, after Arya Rao's PR #1): when
# it shows a real problem, the assistant suggests changes and makes the one the scientist chooses; when it is
# intended, their reason is the note. The assistant never changes the science on its own, or only to clear a flag.
WITH_THE_SCIENTIST = ("Change the question, the hidden system, what is held out, the results or the budget only "
                      "with the scientist's agreement, never just to clear this flag.")
COARSE_FIX = ("Nothing is wrong with the sandbox, and nothing in it should change for this: the result takes too few "
              "different values for `check` to compare answers over this few check worlds. `broadbox check --full` "
              "uses 5 where the sandbox draws its hidden system from a seed.")


def pooled_for(run: Run, result, tables: dict, rows: dict) -> Pooled | None:
    """The pooled comparison of one result, or None when the result is not coarse."""
    limit = int(run.policy.threshold("coarse.max_values"))
    pct = float(run.policy.threshold("floor.band_percentile"))
    mine = [rows[(result.name, t.label)] for t in tables.values()]
    seen = []
    for t, row in zip(tables.values(), mine):
        seen += [f["score"] for f in row.fixed] + [x for fam in row.families for x in fam.scores]
        seen += [row.reference] + [value_of(st["scores"], result.name) for st in t.strategies]
    seen = [x for x in seen if x is not None]
    drawn = max((len([x for x in fam.scores if x is not None]) for row in mine for fam in row.families), default=0)
    distinct = len({round(x, 9) for x in seen})
    if drawn < 20 or distinct > limit:
        return None
    marks, medians, dists = {}, {}, {}
    for name in [fam.name for fam in mine[0].families]:
        per_world = []
        for row in mine:
            fam = next((f for f in row.families if f.name == name), None)
            per_world.append([x for x in (fam.scores if fam is not None else ()) if x is not None])
        if all(per_world):
            dist = _mean_distribution(per_world)
            dists[name] = dist
            marks[name] = _percentile_of(dist, pct, result.direction)
            medians[name] = _percentile_of(dist, 50, result.direction)
    fixed = {}
    for f in mine[0].fixed:
        scores = [next((g["score"] for g in row.fixed if g["name"] == f["name"] and g["words"] == f["words"]), None)
                  for row in mine]
        if all(x is not None for x in scores):
            fixed[f["words"]] = statistics.fmean(scores)
    references = [row.reference for row in mine]
    reference = statistics.fmean(references) if all(x is not None for x in references) else None
    floor = best(list(fixed.values()) + list(medians.values()), result.direction)
    return Pooled(result.name, result.direction, len(mine), distinct, len(seen), reference, fixed, marks, medians,
                  floor, dists, tuple(sorted({round(x, 9) for x in seen})))


def _model_means(result, tables: dict) -> dict:
    """{name of a model's answer without experiments: its mean over the check worlds}, where it has a score on
    every world."""
    out = {}
    for m in next(iter(tables.values())).model:
        scores = [next((value_of(x["scores"], result.name) for x in t.model if x["file"] == m["file"] and x["scores"]),
                       None) for t in tables.values()]
        if scores and all(x is not None for x in scores):
            out[m["name"]] = statistics.fmean(scores)
    return out


def _strategy_means(result, tables: dict) -> dict:
    """{strategy: its mean over the check worlds}, for the strategies that handed in an answer on every world."""
    out = {}
    names = [st["name"] for st in next(iter(tables.values())).strategies]
    for name in names:
        scores = [next((value_of(st["scores"], result.name) for st in t.strategies if st["name"] == name), None)
                  for t in tables.values()]
        if all(x is not None for x in scores):
            out[name] = statistics.fmean(scores)
    return out


# --- the tests --------------------------------------------------------------------------------------------------

def run_semantic(run: Run, vr: VariantRun, human: list) -> None:
    rec, where, v = run.rec, run.where(vr), vr.variant
    computed = [r for r in v.results if r.method == "computed"]
    ids = ("C1", "C2", "C3", "C4", "C5", "C8", "C9", "C10", "C11", "C12", "D2", "D3", "D5", "D6", "D7")
    if not computed:
        for test in ids:
            rec.skipped(test, "no result is computed: every result is judged", **where)
        words = "not checked: every result is judged, so there is no objective result to measure"
        vr.gates = {"gate_1": {"status": "unchecked", "tests": [], "words": words},
                    "gate_2": {"status": "unchecked", "tests": [], "words": words}}
        return
    tables = build_tables(run, vr, human)
    vr.facts["tables"] = tables
    if not rec.for_test("C1", vr.name):
        rec.passed("C1", **where)
    rec.info("C1", scoring_code(vr), part="scoring_code", **where)
    primary = [r for r in computed if r.role == "primary"]
    sample_only = vr.wet
    kind = next((t.reference_kind for t in tables.values()), None)
    rows = {(r.name, t.label): row_for(run, vr, r, t) for r in computed for t in tables.values()}
    scores_compare = not rec.failed("A4", vr.name)
    pooled = {}
    if not sample_only:
        for r in primary:
            p = pooled_for(run, r, tables, rows)
            if p is not None:
                pooled[r.name] = p
    vr.facts["pooled"] = pooled

    def skip_all(tests, reason):
        for test in tests:
            if not rec.for_test(test, vr.name):
                rec.skipped(test, reason, **where)

    _baseline_json(run, vr, computed, tables, rows, sample_only, pooled)
    rec.info("D7", "The baseline table is printed in part 3.", **where)
    _order_test(run, vr, tables)
    _answer_space(run, vr, computed, tables)
    if sample_only:
        rec.unchecked("C11", "the truth is not measured yet, so the scale has no top", **where)
    else:
        _ceilings(run, vr, computed, tables, rows)
    _seeds(run, vr, computed, tables, rows)

    if not scores_compare:
        skip_all(("C3", "C4", "C5", "C12", "D2", "D3", "D5"),
                 "scores are not repeatable (A4 failed), so comparing them would mean nothing")
        _no_strategy(run, vr, kind)
        _gates(run, vr, kind, sample_only)
        return
    if sample_only:
        reason = "the truth is not measured yet; scores on the sample results show only that the evaluation runs"
        skip = ("C3", "C4", "C5", "C12", "D2", "D3", "D5")
        for test in skip:
            rec.unchecked(test, reason, **where)
        _no_strategy(run, vr, kind)
        _gates(run, vr, kind, sample_only)
        return
    if not primary:
        skip_all(("C3", "C4", "C5", "C12", "D2", "D3", "D5"), "no computed result is primary")
        _no_strategy(run, vr, kind)
        _gates(run, vr, kind, sample_only)
        return

    _reference_tests(run, vr, primary, tables, rows, kind, pooled)
    if vr.interactive:
        _strategy_tests(run, vr, primary, tables, rows, kind, pooled)
    else:
        skip_all(("D2", "D3", "D5", "D6"), NO_EXPERIMENTS)
    _fixed_points(run, vr, primary, tables, rows)
    _no_strategy(run, vr, kind)
    _gates(run, vr, kind, sample_only)


def _cannot_separate(p: Pooled) -> str:
    """Why a coarse result cannot be compared with the check worlds at hand."""
    marks = [m for m in p.marks.values()] + list(p.fixed.values())
    mark = best(marks, p.direction)
    return (f"{p.words()}. Even the reference answer's average ({_fmt(p.reference)}) is not above what an "
            f"uninformed answer's average reaches ({_fmt(mark)}), so {p.worlds} check world"
            f"{'s are' if p.worlds != 1 else ' is'} too few to tell a good answer from a lucky one")


def _reference_tests(run, vr, primary, tables, rows, kind, pooled=None) -> None:
    """C3, C4 and C5 on each primary result."""
    pooled = pooled or {}
    rec, where = run.rec, run.where(vr)
    unsupported = vr.facts.get("unsupported_fields") or {}
    if kind is None:
        reason = "the sandbox gives no reference answer (`private/reference.json`, or the part `reference` of " \
                 "what `instances` returns)"
        for test in ("C3", "C4", "C5"):
            rec.unchecked(test, reason, **where)
        return
    c3, c4, c5 = [], [], []
    c5_ran = False
    for r in primary:
        for t in tables.values():
            row = rows[(r.name, t.label)]
            if row.reference is None:
                status = (t.reference.get(r.name) or {}).get("status") if t.reference else "no value"
                rec.fail("C1", f"The reference answer has no score on the primary result `{r.name}`: its status "
                         f"is `{status}` ({t.label}).", "Correct the reference answer or the evaluation, so that "
                         "the answer the evaluation should rate best gets a number.",
                         where="private/reference.json, or `reference` in `instances`; sandbox.py: evaluate",
                         result=r.name, world=t.label, **where)
                continue
            tried = [(f"the uninformed answer \"{f['words']}\"", f["score"]) for f in row.fixed]
            if row.example is not None and not vr.facts.get("example_is_draft"):
                tried.append(("the example final submission", row.example["score"]))
            for fam in row.families:
                tried += [(f"a random uninformed answer ({fam.words})", s) for s in fam.scores]
            tried += [(f"the strategy `{s['name']}`", value_of(s["scores"], r.name)) for s in t.strategies]
            tried += [(f"the reference answer of {o['from']}", value_of(o["scores"], r.name))
                      for o in t.other_reference]
            beat = [(w, s) for w, s in tried if s is not None and better(s, row.reference, r.direction,
                                                                         row.tie_width)]
            if beat:
                top = best([s for _, s in beat], r.direction)
                c3.append((r, t.label, row, next(w for w, s in beat if s == top), top, len(beat)))
            random_scores = [s for fam in row.families for s in fam.scores if s is not None]
            at = sum(1 for s in random_scores if at_least(s, row.reference, r.direction))
            fixed_at = [f for f in row.fixed if f["score"] is not None
                        and at_least(f["score"], row.reference, r.direction)]
            # C4 uses 13.5's "above uninformed" (above every family's 95th percentile and every fixed answer), the
            # one closeness test, as the pooled branch already did. A single lucky draw no longer flags it: with
            # five items to rank, one random order in 120 is right, and 300 draws found one 92% of the time
            # (Kevin, 2026-11-25).
            if r.name not in pooled and row.above(row.reference) is False:
                marks = row.p95()
                families_at = [(fam, sum(1 for s in fam.scores if s is not None
                                         and at_least(s, row.reference, r.direction)))
                               for fam in row.families if marks.get(fam.name) is not None
                               and not better(row.reference, marks[fam.name], r.direction)]
                c4.append((r, t.label, row, at, len(random_scores), fixed_at, families_at))
            for o in t.other_reference:
                c5_ran = True
                s = value_of(o["scores"], r.name)
                if row.above(s):
                    c5.append((r, t.label, row, o["from"], s))
    first_world = next(iter(tables.values()))
    row0 = rows[(primary[0].name, first_world.label)]
    total = sum(len(f.scores) for f in row0.families)
    if c3:
        r, w, row, what, top, n = c3[0]
        ref_words = {"true_answer": "the true answer", "best_known": "the best known answer"}.get(kind, "it")
        rec.fail("C3", f"On `{r.name}`, {what} scores {_fmt(top, 3)}, better than the reference answer's "
                 f"{_fmt(row.reference, 3)} ({w}; {n} answer(s) tried score better).",
                 f"Nothing may outscore {ref_words}: correct the reference answer, or the evaluation, or the "
                 "direction of the result." if kind == "true_answer" else
                 "Replace the best known answer with this better one, or record in this flag's note why the "
                 "reference stays.", reference_kind=kind, result=r.name, world=w,
                 where="private/reference.json, or `reference` in `instances`; sandbox.json: results",
                 measured={"reference": row.reference, "best_other": top, "answers_better": n,
                           "tie_width": row.tie_width}, **where)
    else:
        rec.passed("C3", reference_kind=kind, result=primary[0].name,
                   measured={"reference": row0.reference, "answers_tried": total + len(row0.fixed)}, **where)
    stuck = [p for p in pooled.values() if p.reference is not None and not p.separable]
    if stuck and not c4:
        rec.unchecked("C4", _cannot_separate(stuck[0]), fix=COARSE_FIX, result=stuck[0].result,
                      measured={"coarse": True, "distinct_values": stuck[0].distinct}, **where)
    elif pooled and not c4 and all(p.reference is not None for p in pooled.values()) \
            and len(pooled) == len(primary):
        p = pooled[primary[0].name]
        rec.passed("C4", result=p.result, measured={
            "coarse": True, "distinct_values": p.distinct, "scored_answers": p.answers, "worlds": p.worlds,
            "reference": p.reference, "floor": p.floor, "p95": dict(p.marks)}, **where)
    elif c4:
        r, w, row, at, n, fixed_at, families_at = c4[0]
        bits = [f"{k} of {sum(1 for s in fam.scores if s is not None)} random uninformed answers ({fam.words})"
                for fam, k in families_at]
        if fixed_at:
            bits.append("the fixed answer \"" + fixed_at[0]["words"] + f"\" ({_fmt(fixed_at[0]['score'], 3)})")
        luck = (", more than the one in twenty that counts as luck" if families_at else "")
        rec.fail("C4", f"On `{r.name}`, {' and '.join(bits)} score as well as the reference answer "
                 f"({_fmt(row.reference, 3)}) or better{luck} ({w}).",
                 "Check `evaluate` for a bug first, such as a score computed on the wrong values. Otherwise tell "
                 "the scientist that a guess scores this well. If the measure should tell knowledge from guessing, "
                 "suggest one that does and make the change they choose; if this is intended, record as this "
                 "flag's note what an answer made with no knowledge scores, and why. " + WITH_THE_SCIENTIST, result=r.name, world=w, where="sandbox.json: results; SPECIFICATION.md "
                 "(`Evaluation`)", reference_kind=kind,
                 measured={"reference": row.reference, "floor": row.floor, "uninformed_at_or_above": at,
                           "uninformed_total": n, "fixed_answers_at_or_above": len(fixed_at), "p95": row.p95()},
                 **where)
    elif unsupported and not row0.families:
        rec.unchecked("C4", "no random uninformed answer can be drawn: " + "; ".join(unsupported.values()),
                      **where)
    else:
        lucky0 = sum(1 for fam in row0.families for s in fam.scores
                     if s is not None and row0.reference is not None
                     and at_least(s, row0.reference, primary[0].direction))
        rec.passed("C4", result=primary[0].name,
                   measured={"reference": row0.reference, "floor": row0.floor, "uninformed_at_or_above": lucky0,
                             "uninformed_total": total, "fixed_answers_at_or_above": 0, "p95": row0.p95()},
                   **where)
    pairs = sum(len(t.other_reference) for t in tables.values())
    if len(c5) > (1 if pairs > 2 else 0):
        r, w, row, source, s = c5[0]
        rec.fail("C5", f"On `{r.name}`, the reference answer of another hidden instance scores above uninformed "
                 f"answers on {len(c5)} of {pairs} pairs of check worlds. The answer of {source} scores "
                 f"{_fmt(s, 3)} on {w} (floor {_fmt(row.floor, 3)}).",
                 "Check that `instances` uses its seed for every part of the hidden system that the specification "
                 "says differs between runs: a part it leaves the same is a bug. If nothing is missing, tell the "
                 "scientist what the hidden systems share. If an agent should not score well by knowing it, suggest "
                 "making `instances` vary it; if learning it is part of the skill, record their reason as this "
                 "flag's note. " + WITH_THE_SCIENTIST,
                 result=r.name, world=w,
                 where="sandbox.py: instances", measured={"score": s, "floor": row.floor, "p95": row.p95()},
                 **where)
    elif c5_ran:
        rec.passed("C5", measured={"pairs_above": len(c5), "pairs": pairs}, **where)
    elif len(tables) < 2:
        rec.skipped("C5", "the sandbox has one fixed world", **where)
    else:
        rec.skipped("C5", "the answer's shape differs between worlds", **where)


def _on(world: str, many: bool) -> str:
    """"On the check world of seed 2", or "It" where the sandbox has one fixed hidden instance."""
    return f"On the check world of {world} it" if many else "It"


def _strategy_tests(run, vr, primary, tables, rows, kind, pooled=None) -> None:
    """D2 to D5 on each primary result. A coarse result is compared over the check worlds together."""
    rec, where = run.rec, run.where(vr)
    pooled = pooled or {}
    reference = [s for s in vr.strategies if s.role == "reference" and not s.load_error]
    shortcuts = [s for s in vr.strategies if s.role == "shortcut" and not s.load_error]
    n_worlds = len(tables)
    many = n_worlds > 1
    if rec.failed("D1", vr.name):
        for test in ("D2", "D3", "D5"):
            rec.skipped(test, "a strategy did not run (see D1)", **where)
        return
    means = {r.name: _strategy_means(r, tables) for r in primary}

    def runs(s, r):
        out = []
        for t in tables.values():
            entry = next((x for x in t.strategies if x["name"] == s.name), None)
            if entry is not None:
                row = rows[(r.name, t.label)]
                score = value_of(entry["scores"], r.name)
                out.append((t.label, row, score, row.above(score), entry["experiments"]))
        return out

    r = primary[0]
    stuck = next((p for p in pooled.values() if not p.separable), None)
    # D2: each reference strategy is above uninformed on all check worlds but at most one. Gate 1 asks whether
    # a sensible approach gets somewhere, so a strategy the creator wrote is what counts. A built-in strategy
    # is generic: where the creator's own is above uninformed answers and the built-in one is not, that says
    # nothing against the sandbox, and it is reported as information.
    own = [s for s in reference if s.source != "replay kit"]
    judged = own or reference
    if not reference:
        gap = (vr.facts.get("builtin_not_played") or {}).get("group_mean")
        why = "no reference strategy is declared (see D6)"
        todo = None
        if gap:
            why = (f"BroadBox's built-in reference strategy `group_mean` does not apply to this sandbox ({gap}), "
                   "and the sandbox declares no reference strategy of its own (see D6)")
            todo = ("Write your own reference strategy in `strategies/`, or do nothing: a reference strategy is "
                    "encouraged, never required, and D6 asks the scientist for other evidence.")
        rec.unchecked("D2", why, fix=todo, **where)
        rec.skipped("D3", why, **where)
    else:
        d2, aside = [], []
        for s in reference:
            for r in primary:
                p = pooled.get(r.name)
                if p is not None:
                    mean = means[r.name].get(s.name)
                    if mean is not None and not p.above(mean) and p.separable:
                        (d2 if s in judged else aside).append((s, r, None, None, p, mean))
                    continue
                played = runs(s, r)
                misses = [x for x in played if not x[3]]
                if len(misses) > (1 if many else 0):
                    (d2 if s in judged else aside).append((s, r, played, misses, None, None))
        evidence = ("Check the strategy for a bug, or improve it: it is your code, not the science. If a sensible "
                    "strategy still does no better than a guess, tell the scientist: the experiments or the budget "
                    "may not teach enough, and you can suggest changes. Otherwise record as this flag's note other "
                    "evidence that the experiments are informative: a human-designed baseline, a known rule that "
                    "the evaluation recovers, positive and negative controls, or an expert's assessment. "
                    + WITH_THE_SCIENTIST)
        if stuck is not None:
            rec.unchecked("D2", _cannot_separate(stuck), fix=COARSE_FIX, result=stuck.result,
                          measured={"coarse": True, "distinct_values": stuck.distinct}, **where)
        elif d2:
            s, r, played, misses, p, mean = d2[0]
            if p is not None:
                mark = best(list(p.marks.values()) + list(p.fixed.values()), r.direction)
                rec.fail("D2", f"The reference strategy `{s.name}` is not above uninformed answers on `{r.name}`. "
                         f"{p.words()}. The strategy's average is {_fmt(mean, 3)}; an uninformed answer's "
                         f"average reaches {_fmt(mark, 3)}.", evidence, result=r.name,
                         where=f"{s.source}; sandbox.json: budget",
                         measured={"strategy": s.name, "above_uninformed": False, "coarse": True,
                                   "distinct_values": p.distinct}, **where)
            else:
                w, row, score, _, _ = misses[0]
                marks = ", ".join(f"{k.replace('_', ' ')} {_fmt(v, 3)}" for k, v in row.p95().items()
                                  if v is not None)
                count = f" on {len(misses)} of {len(played)} check worlds" if many else ""
                rec.fail("D2", f"The reference strategy `{s.name}` is not above uninformed answers on "
                         f"`{r.name}`{count}. {_on(w, many)} scores {_fmt(score, 3)}; the 95th percentile of "
                         f"the random answers is {marks or 'not available'} and the floor is "
                         f"{_fmt(row.floor, 3)}.", evidence, result=r.name, world=w,
                         where=f"{s.source}; sandbox.json: budget",
                         measured={"strategy": s.name, "score": score, "above_uninformed": False,
                                   "p95": row.p95(),
                                   "best_fixed": best([f["score"] for f in row.fixed], r.direction)}, **where)
        else:
            s, r = judged[0], primary[0]
            p = pooled.get(r.name)
            if p is not None:
                rec.passed("D2", result=r.name, measured={
                    "strategy": s.name, "above_uninformed": True, "coarse": True, "distinct_values": p.distinct,
                    "scored_answers": p.answers, "worlds": p.worlds, "mean": means[r.name].get(s.name),
                    "p95": dict(p.marks)}, **where)
            else:
                played = runs(s, r)
                first = played[0] if played else None
                rec.passed("D2", result=r.name, measured={
                    "strategy": s.name, "score": first[2] if first else None, "above_uninformed": True,
                    "p95": first[1].p95() if first else None,
                    "best_fixed": best([f["score"] for f in first[1].fixed], r.direction) if first else None},
                    **where)
        for s, r, *_ in aside:      # after the verdict, which is the finding the report shows for D2
            mine = ", ".join(f"`{x.name}`" for x in own)
            rec.info("D2", f"BroadBox's built-in reference strategy `{s.name}` is not above uninformed answers on "
                     f"`{r.name}`. It is a generic strategy that knows nothing of this sandbox. Gate 1 rests on "
                     f"the sandbox's own reference strateg{'ies' if len(own) > 1 else 'y'} {mine}, so this is no "
                     "finding.", part="built_in", result=r.name,
                     measured={"strategy": s.name, "above_uninformed": False}, **where)
        # D3: the answer for one world, scored on another, falls back among the uninformed answers.
        crossed = [(t, c) for t in tables.values() for c in t.crossed]
        # A program answer's predictions exist only in the run that locked it, so it cannot be scored on another
        # world here: without this, D3 would pass with nothing compared.
        unscored = vr.variant.final_submission.program_fields and crossed and all(
            (c["scores"].get(r.name) or {}).get("status") == "not_comparable" for _, c in crossed for r in primary)
        if n_worlds < 2:
            rec.skipped("D3", "the sandbox has one fixed world", **where)
        elif not crossed:
            rec.skipped("D3", "the answer's shape differs between worlds", **where)
        elif unscored:
            rec.unchecked("D3", "the strategies' answers are programs, and a program a strategy handed in on one "
                          "check world cannot be run again on another here", **where)
        else:
            d3 = []
            for t, c in crossed:
                for r in primary:
                    row = rows[(r.name, t.label)]
                    s = value_of(c["scores"], r.name)
                    if row.above(s):
                        d3.append((c["strategy"], r, t.label, c["from"], s, row))
            if len(d3) > (1 if len(crossed) > 2 else 0):
                name, r, w, source, s, row = d3[0]
                rec.fail("D3", f"The answer the reference strategy `{name}` produced on {source} scores "
                         f"{_fmt(s, 3)} on `{r.name}` on another hidden instance ({w}), above uninformed answers "
                         f"(floor {_fmt(row.floor, 3)}). Its score does not come only from that instance's "
                         "experiments.", "Check what the strategy knows before it runs an experiment, and what "
                         "all hidden instances share; record the reason as this flag's note if it is intended.",
                         result=r.name, world=w, where="strategies/; sandbox.py: instances",
                         measured={"strategy": name, "score_on_other_world": s, "floor": row.floor,
                                   "p95": row.p95()}, **where)
            else:
                rec.passed("D3", measured={"answers_crossed": len(crossed), "above_uninformed": len(d3)}, **where)
        # The best reference strategy on the main result, in raw numbers. D4's comparison of its scaled score
        # with a target was removed on 2026-11-21: raw results are the record.
        names = {s.name for s in reference}
        ref_means = {n: m for n, m in means[primary[0].name].items() if n in names}
        top = best(list(ref_means.values()), primary[0].direction)
        if top is not None:
            vr.facts["best_reference_strategy"] = {"name": next(n for n, m in ref_means.items() if m == top),
                                                   "score": top}
    _d5(run, vr, primary, tables, rows, kind, pooled, reference, shortcuts, means, stuck)


def _gain(score, guess, direction) -> float:
    """How much better than the best guess (the floor) a score is, in the result's own units."""
    return sign(direction) * (score - guess)


def _program(table, result, direction):
    """The best reference strategy on one check world: (name, raw score), or (None, None)."""
    scored = [(value_of(e["scores"], result), e["name"]) for e in table.strategies if e["role"] == "reference"]
    scored = [(s, n) for s, n in scored if s is not None]
    if not scored:
        return None, None
    top = best([s for s, _ in scored], direction)
    return next(n for s, n in scored if s == top), top


def _too_much(gain, against, share) -> bool:
    """D5's rule in raw numbers: the gain over the best guess is more than `share` of what experimenting adds.
    With nothing to compare with, any gain above guessing is too much (the rule as it was with no reference)."""
    if against is None:
        return True
    return gain > share * against + 1e-9 * max(1.0, abs(gain), abs(against))


def _comparison(what, score, guess, program, program_score, reference, ref_word, direction) -> str:
    """One sentence of a D5 finding in raw numbers: "the shortcut scores 0.70 and the sensible program `x` 0.83,
    against 0.30 for the best guess: the shortcut gets 0.40 of the 0.53 that experimenting adds"."""
    gain = _gain(score, guess, direction)
    if program_score is not None:
        added = _gain(program_score, guess, direction)
        return (f"{what} scores {_fmt(score)} and the sensible program `{program}` {_fmt(program_score)}, against "
                f"{_fmt(guess)} for the best guess: {what} gets {_fmt(gain)} of the {_fmt(added)} that "
                "experimenting adds")
    if reference is not None:
        added = _gain(reference, guess, direction)
        return (f"{what} scores {_fmt(score)} and {ref_word} {_fmt(reference)}, against {_fmt(guess)} for the best "
                f"guess: {what} gets {_fmt(gain)} of the {_fmt(added)} by which {ref_word} beats the best guess. No "
                f"reference strategy runs, so {ref_word} stands in for the sensible program")
    return (f"{what} scores {_fmt(score)}, against {_fmt(guess)} for the best guess, and there is neither a sensible "
            "program nor a reference answer to compare it with")


MODEL_FIX = ("A model may already know the science, which alone is not a defect. Show the scientist what it "
             "scored. If they want the agent to have to find this out by experiment, suggest ways to make it so "
             "(code the names, invent the system, or ask about cases nobody has published) and make the one they "
             "choose; if an answer from what is already known is fair here, record their reason as this flag's "
             "note. " + WITH_THE_SCIENTIST)
NO_MODEL = ("A model's answer without experiments: there is no `baselines/no-experiments.json`, so D5 did not compare "
            "what a model knows before it experiments with what the experiments add (part `model_prior`).")


def _d5(run, vr, primary, tables, rows, kind, pooled, reference, shortcuts, means, stuck) -> None:
    """D5: each shortcut, and a model's answer without experiments (part `model_prior`), is not above uninformed
    answers, or gains over the best guess at most `shortcut.max_scaled_share` of what the best reference strategy
    gains (of what the reference answer gains, where no reference strategy runs). The rule is computed in raw
    numbers: with a reference answer above the floor it is the same as comparing scaled scores."""
    rec, where = run.rec, run.where(vr)
    share = float(run.policy.threshold("shortcut.max_scaled_share"))
    many = len(tables) > 1
    ref_word = REFERENCE_WORDS.get(kind or "true_answer", "the reference answer")
    models = {m["file"]: m for t in tables.values() for m in t.model if m["scores"]}
    if not shortcuts and not models:
        rec.skipped("D5", "no shortcut strategy is declared", **where)
        if not any(t.model for t in tables.values()):
            vr.not_tested.append(NO_MODEL)
        return
    if stuck is not None:
        rec.unchecked("D5", _cannot_separate(stuck), fix=COARSE_FIX, result=stuck.result,
                      measured={"coarse": True, "distinct_values": stuck.distinct}, **where)
        return
    if shortcuts:
        _d5_shortcuts(run, vr, primary, tables, rows, pooled, reference, shortcuts, means, share, many, ref_word)
    if not models:
        if not any(t.model for t in tables.values()):
            vr.not_tested.append(NO_MODEL)
        return
    reason = _d5_model(run, vr, primary, tables, rows, pooled, reference, means, share, many, ref_word, models)
    if reason and not shortcuts:
        rec.skipped("D5", f"no shortcut strategy is declared, and {reason}", **where)
    elif reason:
        vr.not_tested.append(f"D5, part `model_prior`: {reason}.")


def _d5_shortcuts(run, vr, primary, tables, rows, pooled, reference, shortcuts, means, share, many, ref_word):
    rec, where = run.rec, run.where(vr)
    names = {s.name for s in reference}
    d5, shown = [], None
    for s in shortcuts:
        for r in primary:
            p = pooled.get(r.name)
            if p is not None:
                mean = means[r.name].get(s.name)
                if mean is None or p.floor is None:
                    continue
                above = p.above(mean)
                ref_means = {n: m for n, m in means[r.name].items() if n in names and m is not None}
                top = best(list(ref_means.values()), r.direction)
                program = next((n for n, m in ref_means.items() if m == top), None)
                against = _gain(top, p.floor, r.direction) if top is not None else (
                    _gain(p.reference, p.floor, r.direction) if p.reference is not None else None)
                shown = shown or {"shortcut": s.name, "above_uninformed": bool(above), "coarse": True}
                if above and _too_much(_gain(mean, p.floor, r.direction), against, share):
                    d5.append((s, r, [(None, p.floor, mean, program, top, p.reference)], 1, p))
                continue
            bad, played = [], []
            for t in tables.values():
                entry = next((x for x in t.strategies if x["name"] == s.name), None)
                if entry is None:
                    continue
                row = rows[(r.name, t.label)]
                score = value_of(entry["scores"], r.name)
                above = row.above(score)
                program, top = _program(t, r.name, r.direction)
                against = _gain(top, row.floor, r.direction) if top is not None else (
                    _gain(row.reference, row.floor, r.direction) if row.reference is not None else None)
                played.append(t.label)
                shown = shown or {"shortcut": s.name, "score": score, "above_uninformed": bool(above),
                                  "best_guess": row.floor, "sensible_program_score": top}
                if above and (row.floor is None or _too_much(_gain(score, row.floor, r.direction), against, share)):
                    bad.append((t.label, row.floor, score, program, top, row.reference, row, t))
            if len(bad) > (1 if many else 0):
                d5.append((s, r, bad, len(played), None))
    if not d5:
        rec.passed("D5", result=primary[0].name, measured=shown, **where)
        return
    s, r, bad, n, p = d5[0]
    fix = ("Tell the scientist what the shortcut scores. If it should score low, suggest a change to the measure "
           "or the task that makes it so, and make the one they choose; if it is a fair way to get part of the "
           "answer, record their reason as this flag's note. " + WITH_THE_SCIENTIST)
    if p is not None:
        _, guess, mean, program, top, reference = bad[0]
        rec.fail("D5", f"The shortcut `{s.name}` beats random guessing on `{r.name}` and gets more than half of what "
                 f"experimenting adds. {p.words()}. On average over the check worlds, "
                 + _comparison("the shortcut", mean, guess, program, top, reference, ref_word, r.direction) + ".",
                 fix, result=r.name, where=f"{s.source}; sandbox.json: results",
                 measured={"shortcut": s.name, "above_uninformed": True, "coarse": True,
                           "distinct_values": p.distinct}, **where)
        return
    w, guess, score, program, top, reference, row, t = bad[0]
    count = f", on {len(bad)} of {n} check worlds" if many else ""
    at = f"On the check world of {w}, " if many else ""
    # `measured` keeps the scaled values that notes written before 2026-11-21 recorded, so those notes still
    # answer the flag. They stay in the JSON report and are never printed.
    best_ref = [x for x in (row.scaled(value_of(e["scores"], r.name)) for e in t.strategies
                            if e["role"] == "reference") if x is not None]
    text = _comparison("the shortcut", score, guess, program, top, reference, ref_word, r.direction)
    rec.fail("D5", f"The shortcut `{s.name}` beats random guessing on `{r.name}` and gets more than half of what "
             f"experimenting adds{count}. {at}{text[0].upper() if not at else text[0]}{text[1:]}.", fix,
             result=r.name, world=w, where=f"{s.source}; sandbox.json: results",
             measured={"shortcut": s.name, "score": score, "above_uninformed": True, "scaled": row.scaled(score),
                       "best_reference_strategy_scaled": max(best_ref) if best_ref else None}, **where)


def _d5_model(run, vr, primary, tables, rows, pooled, reference, means, share, many, ref_word, models):
    """D5, part `model_prior`: a model's answer without experiments. Returns why the part could not compare, or
    None once it recorded its finding."""
    rec, where = run.rec, run.where(vr)
    names = {s.name for s in reference}
    found, shown = [], None
    for file, m in models.items():
        for r in primary:
            p = pooled.get(r.name)
            if p is not None:
                scores = [value_of(next((x["scores"] for x in t.model if x["file"] == file and x["scores"]), {}),
                                   r.name) for t in tables.values()]
                if any(x is None for x in scores) or p.floor is None:
                    continue
                mean = statistics.fmean(scores)
                ref_means = {n: v for n, v in means[r.name].items() if n in names and v is not None}
                top = best(list(ref_means.values()), r.direction)
                program = next((n for n, v in ref_means.items() if v == top), None)
                if top is None and p.reference is None:
                    return "there is neither a sensible program nor a reference answer to compare it with"
                against = _gain(top if top is not None else p.reference, p.floor, r.direction)
                above = p.above(mean)
                shown = shown or {"model": m["model"], "file": file, "above_uninformed": bool(above),
                                  "coarse": True}
                if above and _too_much(_gain(mean, p.floor, r.direction), against, share):
                    found.append((m, r, [(None, p.floor, mean, program, top, p.reference)], 1, p))
                continue
            bad, played = [], 0
            for t in tables.values():
                entry = next((x for x in t.model if x["file"] == file and x["scores"]), None)
                if entry is None:
                    continue
                row = rows[(r.name, t.label)]
                score = value_of(entry["scores"], r.name)
                program, top = _program(t, r.name, r.direction)
                if top is None and row.reference is None:
                    return "there is neither a sensible program nor a reference answer to compare it with"
                if score is None or row.floor is None:
                    continue
                played += 1
                above = row.above(score)
                against = _gain(top if top is not None else row.reference, row.floor, r.direction)
                shown = shown or {"model": m["model"], "file": file, "score": score, "above_uninformed": bool(above),
                                  "best_guess": row.floor}
                if above and _too_much(_gain(score, row.floor, r.direction), against, share):
                    bad.append((t.label, row.floor, score, program, top, row.reference))
            if len(bad) > (1 if many else 0):
                found.append((m, r, bad, played, None))
    if shown is None:
        return "the model's answer has no score on the main result"
    if not found:
        rec.passed("D5", part="model_prior", result=primary[0].name, measured=shown, **where)
        return None
    m, r, bad, n, p = found[0]
    w, guess, score, program, top, reference = bad[0]
    what = "the model's answer"
    against_words = ("a short program that runs the experiments" if top is not None else ref_word)
    words = {"model_score": _fmt(score), "compare_score": _fmt(top if top is not None else reference),
             "compare": against_words}
    lead = (f"A model's answer without experiments (`{m['file']}`, from {m['model']}) beats random guessing on "
            f"`{r.name}` and gets more than half of what experimenting adds")
    if p is not None:
        rec.fail("D5", f"{lead}. {p.words()}. On average over the check worlds, "
                 + _comparison(what, score, guess, program, top, reference, ref_word, r.direction) + ".",
                 MODEL_FIX, part="model_prior", result=r.name, where=f"{m['file']}; SPECIFICATION.md (`Question`)",
                 question_words=words,
                 measured={"model": m["model"], "file": m["file"], "above_uninformed": True, "coarse": True,
                           "distinct_values": p.distinct}, **where)
        return None
    count = f", on {len(bad)} of {n} check worlds" if many else ""
    at = f"On the check world of {w}, " if many else ""
    text = _comparison(what, score, guess, program, top, reference, ref_word, r.direction)
    rec.fail("D5", f"{lead}{count}. {at}{text[0].upper() if not at else text[0]}{text[1:]}.", MODEL_FIX,
             part="model_prior", result=r.name, world=w, where=f"{m['file']}; SPECIFICATION.md (`Question`)",
             question_words=words,
             measured={"model": m["model"], "file": m["file"], "score": score, "above_uninformed": True,
                       "best_guess": guess, "compare": "sensible_program" if top is not None else "reference_answer",
                       "compare_score": top if top is not None else reference}, **where)
    return None


def _fixed_points(run, vr, primary, tables, rows) -> None:
    """C12: a primary result that cannot separate answers, an evaluation that is too slow, a final value that
    repeats an in-run report."""
    rec, rt, where, v = run.rec, vr.rt, run.where(vr), vr.variant
    found = False
    ref_word = REFERENCE_WORDS.get(v.final_evaluation.reference_kind or "true_answer", "the reference answer")
    for r in primary:
        for t in tables.values():
            row = rows[(r.name, t.label)]
            if row.reference is None or row.floor is None:
                continue
            if abs(row.reference - row.floor) <= max(row.tie_width, 1e-12):
                apart = ("they score the same" if row.tie_width <= 0 else
                         f"they differ by {_fmt(abs(row.reference - row.floor), 3)}, no more than the "
                         f"{row.tie_width:g} within which two scores count as tied")
                rec.fail("C12", f"On `{r.name}`, {ref_word} scores {_fmt(row.reference, 3)} and the best answer "
                         f"made with no knowledge {_fmt(row.floor, 3)}: {apart}, so the result cannot tell a good "
                         f"answer from a guess ({t.label}).",
                         "Check `evaluate` for a bug first. Otherwise tell the scientist that this result cannot "
                         "tell a good answer from a guess, and suggest a main result that can; if this one should "
                         "stay, record their reason as this flag's note. " + WITH_THE_SCIENTIST, result=r.name,
                         world=t.label, part="cannot_separate",
                         reference_kind=v.final_evaluation.reference_kind or "true_answer",
                         where="sandbox.json: results", measured={"floor": row.floor, "reference": row.reference,
                                                                  "tie_width": row.tie_width}, **where)
                found = True
                break
    # An exact scoring has a tie width of 0, so only an exact tie "cannot separate". Said once per primary result
    # that states no `ties_within`; it is information, never a flag.
    first = next(iter(tables.values()))
    exact = [r.name for r in primary if r.ties_within is None and rows[(r.name, first.label)].tie_width <= 0]
    slowest = max((cw.scorer.seconds_per_evaluation for cw in vr.worlds), default=0.0)
    limit = float(v.final_evaluation.max_minutes or 10) * 60
    if slowest > limit:
        rec.fail("C12", f"One evaluation takes {slowest:.0f} seconds, longer than `final_evaluation.max_minutes` "
                 f"({limit / 60:g} minutes).", "Make the evaluation faster, or ask the core team about a longer "
                 "limit.", where="sandbox.py: evaluate", part="slow",
                 measured={"seconds": slowest, "limit_s": limit}, **where)
        found = True
    if v.report_is_evaluation and vr.interactive and "oracle" in rt.functions:
        cw = vr.worlds[0]
        field_name = next(n for n, f in v.final_submission.fields.items() if f.type == "request" and f.scored)
        ref = rt.reference(cw.world)
        request = (ref.answer.get(field_name) if ref is not None else None) or (
            plain(vr.examples.requests[0]) if vr.examples.requests else None)
        if request is not None:
            in_run = rt.oracle(cw.world, request, Call(mode="experiment"))
            final = cw.scorer.score({field_name: request})
            same = []
            if isinstance(in_run, Report):
                for r in primary:
                    a = in_run.report.get(r.from_report or r.name)
                    b = value_of(final, r.name)
                    if isinstance(a, (int, float)) and b is not None and abs(a - b) <= 1e-12 * max(1, abs(b)):
                        same.append(r.name)
            if same:
                rec.fail("C12", f"The final value of `{same[0]}` for the reference request equals the report the "
                         "agent gets for the same request during the run. The result is then a completion check: "
                         "the agent can read its score off its own reports.",
                         "Make the final-mode report differ from an in-run report (for example without the "
                         "run's noise, or on other data), or give the result `\"role\": \"completion\"`.",
                         result=same[0], where="sandbox.py: oracle; sandbox.json: results",
                         part="repeats_report", measured={"results": same}, **where)
                found = True
    if not found:
        rec.passed("C12", **where)
    for name in exact:
        rec.info("C12", f"`{name}`: the scoring is exact, so only an exact tie counts as \"cannot separate\"; state "
                 "the smallest difference that counts with `ties_within`.", part="exact_ties", result=name,
                 where="sandbox.json: results", measured={"tie_width": 0, "ties_within": None}, **where)


def _no_strategy(run, vr, kind) -> None:
    """D6: no reference strategy is declared. A flag in every profile, never a hard failure."""
    rec, where = run.rec, run.where(vr)
    if rec.for_test("D6", vr.name):
        return
    if any(s.role == "reference" and not s.load_error for s in vr.strategies):
        rec.passed("D6", **where)
        return
    human = sorted({h["name"] for t in (vr.facts.get("tables") or {}).values() for h in t.human
                    if h.get("scores")})
    extra = (" The human-designed baseline(s) " + ", ".join(human) + " are in the baseline table."
             if human else "")
    rec.fail("D6", "No scripted reference strategy is declared, so `check` cannot show that the experiments lead "
             "to a good answer within the budget (reachability not demonstrated)." + extra,
             "A reference strategy is encouraged, never required. Write one in `strategies/` where the "
             "scientist's \"how the question could be answered\" can be written down as steps, or record as "
             "this flag's note what other evidence shows that the experiments are informative. An answer that "
             "people designed can be added as a file in `baselines/` ({\"name\", \"made_by\", "
             "\"description\", \"answer\"}); `check` scores it and shows it in the baseline table.",
             reference_kind=kind or "true_answer", where="strategies/",
             measured={"reference_strategies": 0, "human_designed_baselines": human}, **where)


def _order_test(run, vr, tables) -> None:
    """C8: an order-free part of the answer gives the same score in shuffled order."""
    rec, rt, where, v = run.rec, vr.rt, run.where(vr), vr.variant
    targets = []
    schema = rt.request_schema() or {}
    for name, f in v.final_submission.fields.items():
        if not f.scored:
            continue
        if f.type == "set":
            targets.append((name, []))
        elif f.type == "request":
            for path in _unordered_paths(schema, []):
                targets.append((name, path))
    if not targets:
        vr.facts["order_test"] = "not applicable"
        rec.skipped("C8", "no scored part of the answer is order-free (a `set`, or a list marked `unordered` in "
                    "a `request` field)", **where)
        return
    moved = []
    for cw in vr.worlds:
        ref = rt.reference(cw.world)
        base = ref.answer if ref is not None else (plain(vr.examples.submission)
                                                   if isinstance(vr.examples.submission, dict) else None)
        if base is None:
            continue
        expected = cw.scorer.score(base)
        rng = np.random.default_rng([8, cw.seed or 0])
        for name, path in targets:
            if name not in base:
                continue
            for _ in range(3):
                shuffled = {**base, name: _shuffle_at(base[name], path, rng)}
                got = cw.scorer.score(shuffled)
                for r in cw.scorer.computed:
                    a, b = value_of(expected, r.name), value_of(got, r.name)
                    if (a is None) != (b is None) or (a is not None and abs(a - b) > 1e-9 * max(1, abs(a))):
                        moved.append((cw.label, name, r.name, a, b))
    if moved:
        w, name, result, a, b = moved[0]
        vr.facts["order_test"] = "fail"
        rec.fail("C8", f"The score of `{result}` changes when the order-free part `{name}` is sent in another "
                 f"order: {_fmt(a, 4)} and {_fmt(b, 4)} ({w}).",
                 "Make the evaluation independent of the order: never use the position of an item, and draw any "
                 "split from `context.rng()`.", result=result, world=w,
                 where="sandbox.py: " + ("oracle" if v.report_is_evaluation else "evaluate"),
                 measured={"canonical_order": a, "shuffled_order": b}, **where)
    else:
        vr.facts["order_test"] = "pass"
        rec.passed("C8", measured={"order_free_parts": [n for n, _ in targets]}, **where)


def _unordered_paths(schema, path) -> list:
    out = []
    if isinstance(schema, dict):
        if schema.get("unordered"):
            out.append(list(path))
        for k, sub in (schema.get("properties") or {}).items():
            out += _unordered_paths(sub, path + [k])
    return out


def _shuffle_at(value, path, rng):
    if not path:
        if isinstance(value, list):
            return [value[int(i)] for i in rng.permutation(len(value))]
        return value
    if isinstance(value, dict) and path[0] in value:
        return {**value, path[0]: _shuffle_at(value[path[0]], path[1:], rng)}
    return value


def answer_space(vr: VariantRun, result, public: dict) -> int | None:
    """How many different answers can change one result (C10), or None when the number is unbounded."""
    from broadbox.server import submission as answers

    from .generate import count_values

    v = vr.variant
    names = [n for n in (result.reads or tuple(v.final_submission.scored_fields)) if n in v.final_submission.fields]
    total = 1
    for name in names:
        f = v.final_submission.fields[name]
        d = f.declaration
        if not f.scored:
            continue
        try:
            if f.type == "selection":
                n, k = len(answers.public_list(public, d.get("from"))), int(d.get("k"))
                count = math.perm(n, k) if d.get("ordered") else math.comb(n, k)
            elif f.type == "ranking":
                count = math.factorial(len(answers.public_list(public, d.get("of"))))
            elif f.type == "choice":
                count = len(answers.public_list(public, d.get("from")))
            elif f.type == "request":
                count = count_values(vr.rt.request_schema() or {})
            elif f.type == "set":
                members = count_values(d.get("item") or {})
                count = math.comb(members, int(d["count"])) if members is not None and d.get("count") else None
            elif f.type == "values" and result.measure in ("rank_correlation", "kendall_tau_b", "top_k_overlap") \
                    and vr.rt.kit is not None:
                lists = [answers.public_list(public, k) for k in d.get("keys", ())]
                if result.per:
                    slots = vr.rt.kit.slots()
                    units = 1
                    for slot, items in zip(slots, lists):
                        if any(c in result.per for c in slot.columns):
                            units *= len(items)
                else:
                    units = math.prod(len(items) for items in lists)
                count = math.comb(units, int(result.k)) if result.measure == "top_k_overlap" and result.k \
                    else math.factorial(min(units, 30))
            else:
                count = None
        except Exception:  # noqa: BLE001 - a count that cannot be made is treated as unbounded
            count = None
        if count is None:
            return None
        total *= count
    return total if names else None


def _answer_space(run, vr, computed, tables) -> None:
    rec, where = run.rec, run.where(vr)
    limit = int(run.policy.release["small_space_answers"])
    public = vr.worlds[0].world.public
    small = []
    for r in computed:
        n = answer_space(vr, r, public)
        if n is not None and n < limit:
            small.append((r.name, n))
    vr.facts["small_answer_spaces"] = dict(small)
    if small:
        listed = "; ".join(f"`{name}` has {n:,} possible answers" for name, n in small)
        rec.fail("C10", f"{listed[0].upper() + listed[1:]}, fewer than {limit:,}. Scores released for many runs "
                 "could give the answer away.",
                 "Record as this flag's note whether BroadBox should keep these scores back until this set of "
                 "hidden answers is no longer used for scoring, asking the scientist where the answer turns on "
                 "the science; the core team decides.",
                 where="sandbox.json: final_submission.fields; results",
                 measured={"possible_answers": dict(small), "limit": limit}, **where)
    else:
        rec.passed("C10", **where)


def _ceilings(run, vr, computed, tables, rows) -> None:
    rec, where = run.rec, run.where(vr)
    bits, measured = [], {}
    first = next(iter(tables.values()))
    for r in computed:
        c = first.ceilings.get(r.name)
        row = rows[(r.name, first.label)]
        if isinstance(c, dict) and c.get("range"):
            lo, hi = c["range"]
            bits.append(f"{_fmt(lo, 3)} to {_fmt(hi, 3)} ({r.name})")
            measured[r.name] = {"reference": row.reference, "replicates": [lo, hi]}
        elif row.reference is not None:
            measured[r.name] = {"reference": row.reference}
    if bits:
        rec.info("C11", "Your replicates against each other (each replicate scored against the mean of the others), "
                 "about the best any answer can expect: " + ", ".join(bits) + ".", measured=measured, **where)
    elif measured:
        tops = ", ".join(f"{_fmt(m['reference'], 3)} ({name})" for name, m in measured.items())
        rec.info("C11", f"The top of the scale is the reference answer's score: {tops}. No replicates give a "
                 "noise ceiling.", measured=measured, **where)
    else:
        rec.skipped("C11", "there is no reference answer", **where)


def _seeds(run, vr, computed, tables, rows) -> None:
    rec, where, v = run.rec, run.where(vr), vr.variant
    seeds = int(v.final_evaluation.seeds)
    if seeds <= 1:
        rec.skipped("C9", "the evaluation uses one seed, so it is exact", **where)
        return
    first = next(iter(tables.values()))
    bits, measured = [], {}
    for r in computed:
        row = rows[(r.name, first.label)]
        if row.reference is None:
            continue
        measured[r.name] = {"mean": row.reference, "sd": row.reference_sd, "seeds": seeds,
                            "tie_width": row.tie_width,
                            "stated_ties_within": float(r.ties_within) if r.ties_within is not None else None}
        bits.append(f"`{r.name}`: reference answer {_fmt(row.reference, 3)}, standard deviation "
                    f"{_fmt(row.reference_sd or 0, 3)} over {seeds} seeds, tie width {row.tie_width:g}")
    minimum = int(run.policy.creator_bounds["evaluation.min_seeds"])
    tail = f" The policy asks for at least {minimum} seeds once scoring is repeated." if seeds < minimum else ""
    rec.info("C9", "; ".join(bits) + "." + tail if bits else "No reference answer to score repeatedly." + tail,
             measured=measured, **where)


# --- the gates and the JSON table ---------------------------------------------------------------------------------

def _gates(run, vr, kind, sample_only) -> None:
    rec = run.rec

    def gate_status(test):
        # A model with strong prior knowledge does not negate evidence that a reference strategy can learn.
        # Keep the prior-knowledge comparison in the baseline table and as its own advisory.
        findings = [f.status for f in rec.for_test(test, vr.name, vr.task)
                    if not (test == "D5" and f.part == "model_prior")]
        return worst(findings) if findings else None

    def state(tests):
        found = [gate_status(t) for t in tests]
        return [s for s in found if s]

    def why(test) -> str:
        """The reason a test gave for not running, so that the gate's line stands on its own."""
        f = next((f for f in rec.for_test(test, vr.name) if f.status in ("unchecked", "skipped") and f.reason),
                 None)
        if f is None:
            return f"the tests behind this gate did not run (see {test})"
        reason = f.reason.rstrip(".")
        return reason if len(reason) <= 260 else reason[:reason.rfind(". ", 0, 260) + 1 or 260].rstrip(".")

    g1_tests, g2_tests = ["D2", "D3", "D5"], ["C3", "C4", "C5"]
    has_reference = any(s.role == "reference" and not s.load_error for s in vr.strategies)
    if sample_only:
        g1 = {"status": "unchecked", "words": "not checked: the truth is not measured yet"}
        g2 = {"status": "unchecked", "words": "not checked on real data: the truth is not measured yet. The "
                                                "evaluation ran on the sample results (sample only)"}
    else:
        s1 = state(g1_tests)
        if not vr.interactive:
            g1 = {"status": "skipped", "words": "does not apply: this variant has no experiments (a budget of 0)"}
        elif not has_reference:
            g1 = {"status": "unchecked", "words": "reachability not demonstrated: no scripted reference strategy "
                                                    "is declared (see D6)"}
        elif "flag" in s1:
            flagged = [t for t in g1_tests if gate_status(t) == "flag"]
            if "D2" in flagged:
                g1 = {"status": "flag", "words": "not shown (see " + ", ".join(flagged) + ")"}
            else:
                g1 = {"status": "flag", "words": "shown for the reference strategy, with a flag (see "
                                                 + ", ".join(flagged) + ")"}
        elif "pass" in s1 and rec.status("D2", vr.name) == "pass":
            g1 = {"status": "pass", "words": "shown"}
        else:
            g1 = {"status": "unchecked", "words": "not checked: " + why("D2")}
        s2 = state(g2_tests)
        if "hard_failure" in s2 or "error" in s2:
            g2 = {"status": "hard_failure", "words": "not shown: something scores better than the true answer "
                                                       "(see C3)"}
        elif "flag" in s2:
            flagged = [t for t in g2_tests if gate_status(t) == "flag"]
            g2 = {"status": "flag", "words": "not shown (see " + ", ".join(flagged) + ")"}
        elif rec.status("C4", vr.name) == "pass" and rec.status("C3", vr.name) == "pass":
            g2 = {"status": "pass", "words": "shown"}
        else:
            g2 = {"status": "unchecked", "words": "not checked: " + why("C4" if rec.status("C3", vr.name) == "pass"
                                                                        else "C3")}
    vr.gates = {"gate_1": {**g1, "tests": g1_tests}, "gate_2": {**g2, "tests": g2_tests}}


def _baseline_json(run, vr, computed, tables, rows, sample_only, pooled=None) -> None:
    """The `baselines` field of the JSON report (13.8), per result and check world, as raw scores: the scaled
    score is no longer reported (2026-11-21). A coarse result also gets `pooled`: the comparison over the check
    worlds together, which is the one its tests use."""
    out = {}
    pooled = pooled or {}
    for r in computed:
        worlds = []
        coarse = pooled.get(r.name)
        for t in tables.values():
            row = rows[(r.name, t.label)]
            entry = {"world": t.label, "floor": row.floor, "bar": row.bar(), "sample_only": bool(sample_only),
                     "reference": None, "ceilings": {}, "strategies": [], "human_designed": [],
                     "model_without_experiments": [], "uninformed": [], "fixed": [], "placeholders": [],
                     "draws": t.draws,
                     "tie_width": row.tie_width}
            if t.reference is not None:
                entry["reference"] = {"kind": t.reference_kind, "score": row.reference, "sd": row.reference_sd,
                                      "status": (t.reference.get(r.name) or {}).get("status")}
            c = t.ceilings.get(r.name)
            if isinstance(c, dict) and c.get("range"):
                entry["ceilings"]["replicates"] = list(c["range"])
            for s in t.strategies:
                score = value_of(s["scores"], r.name)
                entry["strategies"].append({
                    "name": s["name"], "role": s["role"], "knows": s["knows"], "built_in": s["builtin"],
                    "score": score, "above_uninformed": None if coarse else row.above(score),
                    "experiments": s["experiments"],
                    "status": (s["scores"].get(r.name) or {}).get("status")})
            for key, made in (("human_designed", t.human), ("model_without_experiments", t.model)):
                for h in made:
                    score = value_of(h["scores"], r.name) if h["scores"] else None
                    item = {"name": h["name"], "made_by": h["made_by"], "description": h["description"],
                            "file": h["file"], "score": score,
                            "above_uninformed": None if coarse else row.above(score), "problem": h["problem"],
                            "status": (h["scores"].get(r.name) or {}).get("status") if h["scores"] else None}
                    if key == "model_without_experiments":
                        item["model"] = h.get("model")
                    entry[key].append(item)
            for fam in row.families:
                stats = fam.stats(r.direction, row.pct)
                stats["words"] = fam.words
                entry["uninformed"].append(stats)
            for f in row.fixed:
                item = {"shape": f["name"], "words": f["words"], "score": f["score"], "status": f["status"],
                        "kind": f["kind"]}
                entry["placeholders" if f["tagged"] and f["kind"] != "prior" else "fixed"].append(item)
            if row.example is not None:
                entry["example_submission"] = {"score": row.example["score"], "status": row.example["status"],
                                               "tagged": row.example["tagged"],
                                               "drafted_by_check": bool(vr.facts.get("example_is_draft"))}
            entry["other_world_reference"] = [{"from": o["from"], "score": value_of(o["scores"], r.name)}
                                              for o in t.other_reference]
            entry["not_applicable"] = list(t.not_applicable)
            worlds.append(entry)
        rng = result_range(r)
        out[r.name] = {"role": r.role, "direction": r.direction, "range": list(rng) if rng else None,
                       "worlds": worlds}
        if coarse:
            out[r.name]["pooled"] = coarse.to_dict(_strategy_means(r, tables), _model_means(r, tables))
    vr.baselines = out
