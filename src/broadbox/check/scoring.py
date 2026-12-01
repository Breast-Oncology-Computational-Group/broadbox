"""Scoring one answer on one check world, and the numbers of contract 13.5 and 10.11: the floor, "above
uninformed" and the scaled score.

`check` scores hundreds of uninformed answers per world. Each goes through the box server's own submission
checks first (`check_submission` on an open run, test C2) and is then scored here with the runtime's
`evaluate`, or its final-mode `oracle` call when the report is the evaluation, under the same evaluation seeds
the box server uses. A self-test compares this path with the box server's own evaluation of the example final
submission; a difference is an `error`. The reference answer reaches the evaluation directly, without the
submission checks (contract 6.4).
"""

from __future__ import annotations

from broadbox.config import flatten_by_stage

import math
import re
import statistics
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from broadbox import records
from broadbox.runtime import Call, Fault, Report, evaluation_seeds
from broadbox.server import formats
from broadbox.server.platform import LOCAL_EVALUATION_SECRET
from broadbox.text import schema_problems

SCORING_VERSION = 1


def sign(direction: str | None) -> int:
    """+1 when higher is better, -1 when lower is better."""
    return -1 if direction == "lower" else 1


def better(a: float, b: float, direction, tolerance: float = 0.0) -> bool:
    """`a` is better than `b` by more than `tolerance`, in the declared direction."""
    s = sign(direction)
    return s * a > s * b + tolerance + 1e-12 * max(1.0, abs(a), abs(b))


def at_least(a: float, b: float, direction) -> bool:
    """`a` is as good as `b` or better."""
    s = sign(direction)
    return s * a >= s * b - 1e-12 * max(1.0, abs(a), abs(b))


def best(values, direction):
    values = [v for v in values if v is not None]
    if not values:
        return None
    return max(values) if sign(direction) > 0 else min(values)


def percentile_toward_better(values, pct: float, direction) -> float | None:
    """The value that `pct` percent of `values` do not beat: the 95th percentile for a higher-is-better result,
    the 5th for a lower-is-better one (linear interpolation between draws)."""
    values = [v for v in values if v is not None]
    if not values:
        return None
    return float(np.percentile(values, pct if sign(direction) > 0 else 100 - pct))


def fault_summary(fault: Fault, folder=None) -> str:
    """A fault in words that hold nothing hidden: the function, the kind of failure, and the file and line of
    creator code. The message of an exception may quote hidden values, so it stays in the host-side log."""
    reason = {"exception": "raised an exception", "invalid_input": "raised InvalidInput",
              "timeout": "ran past its time limit", "bad_return": "returned something that is not a valid result",
              "crashed": "crashed its process", "not_defined": "is not defined",
              "worker_lost": "stopped answering"}.get(fault.reason, fault.reason)
    text = f"`{fault.function or 'creator code'}` {reason}"
    detail = fault.detail or ""
    if fault.reason in ("exception", "invalid_input"):
        last = detail.strip().splitlines()[-1] if detail.strip() else ""
        kind = re.match(r"([A-Za-z_][\w.]*)", last)
        if kind and fault.reason == "exception":
            text += f" ({kind.group(1)})"
        root = str(Path(folder).resolve()) if folder is not None else None
        frames = re.findall(r'File "([^"]+)", line (\d+), in (\S+)', detail)
        own = [f for f in frames if root and str(Path(f[0]).resolve()).startswith(root)]
        if own:
            name = Path(own[-1][0]).resolve().relative_to(root).as_posix()
            text += f" at {name} line {own[-1][1]}, in `{own[-1][2]}`"
    elif fault.reason == "bad_return" and detail:
        first = detail.strip().splitlines()[0][:200]
        if "`" in first:   # the runtime's own sentence about the shape, which quotes no value
            text += f": {first}"
    return text


@dataclass
class FaultLog:
    """Faults of creator code seen during `check`, with their full detail. Written to a host-side file in
    `.broadbox/`; the printed report holds only `fault_summary`."""

    entries: list = field(default_factory=list)

    def add(self, where: str, fault: Fault) -> None:
        self.entries.append({"where": where, "function": fault.function, "reason": fault.reason,
                             "detail": fault.detail})

    def text(self) -> str:
        out = []
        for e in self.entries:
            out.append(f"--- {e['where']}: `{e['function']}` ({e['reason']})\n{e['detail']}\n")
        return "\n".join(out)


@dataclass
class Predictions:
    """A program answer's frozen predictions (8.7 phase 1), as `evaluate` receives them in phase 2: `values` by
    field, with numpy arrays as `wire.ArrayFile` names in `files_dir`; `decided`, the results BroadBox sets itself
    when a request has no prediction; and each field's count of requests by status."""

    values: dict = field(default_factory=dict)
    files_dir: str | None = None
    decided: dict = field(default_factory=dict)
    statuses: dict = field(default_factory=dict)


def frozen_predictions(server) -> Predictions:
    """The frozen predictions of a locked run whose evaluation has run. The same rule as the box server's
    (`server.evaluation._programs`): a request still `executor_error` makes the results that read the field
    `evaluation_error`, any other request without a prediction makes them `invalid`."""
    from broadbox.server import programs

    out = Predictions()
    canonical = server.locked_submission() or {}
    computed = [r for r in server.variant.results if r.method == "computed"]
    for name, f in server.variant.final_submission.program_fields.items():
        readers = [r for r in computed if name in r.reads]
        if not isinstance(canonical.get(name), dict) or not readers:
            continue
        record = programs.phase_one(server, f, canonical[name], None)    # written by `evaluate`; read back here
        statuses, requests = record["statuses"], record["requests"]
        out.statuses[name] = dict(statuses)
        out.files_dir = str(programs.predictions_folder(server))
        answered = statuses.get("ok", 0)
        if statuses.get("executor_error"):
            reason = f"the executor could not run the program on {statuses['executor_error']} of {requests} requests"
            out.decided.update({r.name: records.evaluation_error(reason) for r in readers})
        elif answered < requests:
            for r in readers:
                out.decided.setdefault(r.name, {"status": "invalid",
                                                "reason": f"{answered} of {requests} requests answered"})
        else:
            out.values[name] = programs.submission_value(server, record)
    return out


def evaluation_secret(rt) -> bytes:
    """The secret `check` derives evaluation seeds from: the runtime's, else the public check secret. `check`
    gives it to every run it opens, so a strategy played through the box server is scored with the same seeds
    as the reference answer scored here. (A run opened without a secret draws a random one of its own.)"""
    return rt.host_secret or LOCAL_EVALUATION_SECRET


class Scorer:
    """Scores answers on one world, with an empty experiment log unless one is given.

    A program answer has no predictions until the box server's executor has run it (8.7 phase 1). `programs`,
    given an answer, returns its `Predictions` (see `check.programs.predictions_for`) or a sentence saying why
    it cannot be run; the answer is then scored here on those predictions (phase 2)."""

    def __init__(self, rt, world, *, result_set=None, faults: FaultLog | None = None, where: str = "",
                 programs=None):
        self.rt = rt
        self.world = world
        self.variant = rt.variant
        self.result_set = result_set
        self.faults = faults if faults is not None else FaultLog()
        self.where = where
        self.programs = programs
        self.computed = [r for r in self.variant.results if r.method == "computed"]
        self.seeds = evaluation_seeds(evaluation_secret(rt), world.record["world_set"],
                                      SCORING_VERSION, int(self.variant.final_evaluation.seeds))
        self.calls = 0
        self.seconds = 0.0
        self.last_fault: Fault | None = None
        self._request_field = next((n for n, f in self.variant.final_submission.fields.items()
                                    if f.type == "request" and f.scored), None)

    @property
    def seconds_per_evaluation(self) -> float:
        return self.seconds / self.calls if self.calls else 0.0

    def _once(self, scored: dict, seed, log, files_dir=None) -> dict | Fault:
        call = Call(mode="final", log=list(log), evaluation_seed=seed, result_set=self.result_set,
                    **({"files_dir": files_dir} if files_dir is not None else {}))
        if self.variant.report_is_evaluation:
            out = self.rt.oracle(self.world, scored.get(self._request_field), call)
            if isinstance(out, Fault):
                return out
            if not isinstance(out, Report):
                return Fault("bad_return", f"`oracle` returned `{out.kind}` in final mode", "oracle")
            schema = self.variant.experiment.report_schema
            from broadbox.server import report_files
            from broadbox.server.lab import experiment_folder

            mismatch = schema_problems(report_files.with_paths(out.report, experiment_folder(0)), schema,
                                       root="report") if schema else []
            values = {}
            for r in self.computed:
                name = r.from_report or r.name
                value = out.report.get(name)
                if mismatch:
                    values[r.name] = records.evaluation_error("the final-mode report does not match "
                                                              "`experiment.report_schema`")
                elif isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                    values[r.name] = records.evaluation_error(f"the final-mode report has no finite number in "
                                                              f"`{name}`")
                else:
                    values[r.name] = {"status": "scored", "value": float(value)}
            return values
        out = self.rt.evaluate(self.world, scored, call)
        if isinstance(out, Fault):
            return out
        return {n: v.to_dict() for n, v in out.results.items()}

    def score(self, answer: dict, *, log=(), seeds=None, predictions: Predictions | None = None) -> dict:
        """`{result name: {"status", "value", "per_seed", "sd", "reason"}}` for the computed results.

        `answer` may hold every field; only the scored ones are passed on. A fault of creator code gives every
        result the status `evaluation_error` and is kept in `last_fault`. A program field is scored on
        `predictions` when given (a locked run's own), else on what `programs` returns for the answer.
        """
        fields = self.variant.final_submission.fields
        answer = flatten_by_stage(self.variant, answer)       # a whole staged answer keyed by stage name
        scored = {n: v for n, v in answer.items() if n in fields and fields[n].scored}
        programs = [n for n, v in scored.items() if fields[n].type == "program" and v is not None]
        if programs and predictions is None:
            predictions = self.programs(answer) if self.programs is not None else \
                "a program answer is scored only after the box server has run it"
            if isinstance(predictions, str):
                return {r.name: {"status": "not_comparable", "reason": predictions} for r in self.computed}
        decided, files_dir = {}, None
        if predictions is not None:
            scored = {n: v for n, v in scored.items() if fields[n].type != "program"}
            scored.update(predictions.values)
            decided, files_dir = predictions.decided, predictions.files_dir
        try:
            scored = formats.for_creator(self.variant, scored)
        except formats.Unwritable as e:
            # A locked answer from another run whose `file` field's copy is not at hand: it cannot be scored here.
            return {r.name: {"status": "not_comparable", "reason": str(e)} for r in self.computed}
        asked = [r for r in self.computed if r.name not in decided]
        if not asked:
            return {r.name: dict(decided[r.name]) for r in self.computed}
        per_seed = {r.name: [] for r in asked}
        self.last_fault = None
        started = time.perf_counter()
        for seed in (self.seeds if seeds is None else seeds):
            values = self._once(scored, seed, log, files_dir)
            if isinstance(values, Fault):
                self.last_fault = values
                self.faults.add(self.where, values)
                break
            for r in asked:
                per_seed[r.name].append(values.get(r.name) or records.evaluation_error("creator code left it out"))
        self.seconds += time.perf_counter() - started
        self.calls += 1
        if self.last_fault is not None:
            reason = fault_summary(self.last_fault, self.rt.folder)
            return {r.name: dict(decided[r.name]) if r.name in decided else
                    {"status": "evaluation_error", "reason": reason} for r in self.computed}
        return {r.name: dict(decided[r.name]) if r.name in decided else records.combine(per_seed[r.name])
                for r in self.computed}


def value_of(scores: dict, result: str) -> float | None:
    entry = (scores or {}).get(result) or {}
    return float(entry["value"]) if entry.get("status") == "scored" and entry.get("value") is not None else None


@dataclass
class Family:
    """The scores of one random family on one result of one world."""

    name: str
    words: str
    scores: list

    def stats(self, direction, pct: float) -> dict:
        values = [v for v in self.scores if v is not None]
        if not values:
            return {"family": self.name, "draws": len(self.scores), "scored": 0}
        return {"family": self.name, "draws": len(self.scores), "scored": len(values),
                "median": statistics.median(values), "mean": statistics.fmean(values),
                "sd": statistics.stdev(values) if len(values) > 1 else 0.0,
                "p95": percentile_toward_better(values, pct, direction), "best": best(values, direction)}


def floor_of(fixed_scores, families, direction) -> float | None:
    """The floor (13.5): the best of every fixed uninformed answer's score and every random family's median."""
    candidates = [v for v in fixed_scores if v is not None]
    for fam in families:
        values = [v for v in fam.scores if v is not None]
        if values:
            candidates.append(statistics.median(values))
    return best(candidates, direction)


def bar_of(fixed_scores, families, direction, pct: float) -> float | None:
    """The bar `above_uninformed` compares with: the best of every fixed uninformed answer's score and every
    random family's 95th percentile. A score is above uninformed answers when it is better than this bar. The
    review sheet gives it as the one number for "better than guessing"."""
    marks = [v for v in fixed_scores if v is not None]
    marks += [percentile_toward_better(fam.scores, pct, direction) for fam in families]
    return best(marks, direction)


def above_uninformed(score, fixed_scores, families, direction, pct: float) -> bool | None:
    """Above the 95th percentile of every random family and above every fixed uninformed answer (13.5). None
    when there is nothing to compare with."""
    if score is None:
        return None
    marks = [v for v in fixed_scores if v is not None]
    for fam in families:
        p = percentile_toward_better(fam.scores, pct, direction)
        if p is not None:
            marks.append(p)
    if not marks:
        return None
    return all(better(score, m, direction) for m in marks)


def scaled(score, floor, reference, tie_width: float = 0.0) -> float | None:
    """`(raw - floor) / (reference - floor)` (10.11), or None when it is not available."""
    if score is None or floor is None or reference is None:
        return None
    if abs(reference - floor) <= max(tie_width, 1e-12):
        return None
    return (score - floor) / (reference - floor)
