"""Scripted strategies (contract 6.9, 13.6): the `@strategy` decorator, discovery and the runner.

A strategy is `play(box, rng)`. `box` offers the agent's six tools under the same names and nothing else; each
returns the result object of contract 7.2 as a Python dict. The interface a strategy may rely on:

    box.describe(section=None)                    -> {"ok": True, ..., "public": {<public description>}, "budget": {...}}
    box.run_experiment(request, rationale=None)   -> {"ok": True, "experiment": n, "report": {...}, ...} or a refusal
    box.status(**paging)                          -> the run's state
    box.write_notebook(entry)                     -> {"ok": True, "entry": n, ...}
    box.check_submission(answer)                  -> whether the answer would be accepted
    box.submit(answer)                            -> the lock receipt, or a refusal

A strategy writes no reasoning: the box a strategy plays through fills each experiment's rationale and the two
platform notebook entries (before the first experiment; after the last one, before `submit`) with fixed text
that names the strategy. A strategy may still write its own notebook entries.
"""

from __future__ import annotations

import traceback
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

ROLES = ("reference", "shortcut", "uninformed")
MARK = "__broadbox_strategy__"


@dataclass(frozen=True)
class StrategyInfo:
    role: str
    knows: str
    expect: float | None = None


def strategy(*, role: str, knows: str, expect: float | None = None):
    """Mark `play(box, rng)` as a scripted strategy. `role`: `reference`, `shortcut` or `uninformed`. `knows`:
    one plain sentence on the head start it has. `expect` is accepted so that strategies written for test D4's
    removed `reach` part still load; nothing reads it (2026-11-21: raw scores are the record)."""
    if role not in ROLES:
        raise ValueError(f"`role` is one of {', '.join(ROLES)}; got {role!r}")
    if not isinstance(knows, str) or not knows.strip():
        raise ValueError("`knows` is one plain sentence on what head start the strategy has")
    if expect is not None and (isinstance(expect, bool) or not isinstance(expect, (int, float))):
        raise ValueError("`expect` is a number, or leave it out: nothing reads it in this version")

    def mark(fn):
        setattr(fn, MARK, StrategyInfo(role, knows.strip(), None if expect is None else float(expect)))
        return fn

    return mark


class Box(Protocol):
    def describe(self, section: str | None = None) -> dict: ...
    def run_experiment(self, request: dict, rationale: str | None = None) -> dict: ...
    def status(self, **paging) -> dict: ...
    def write_notebook(self, entry: str) -> dict: ...
    def check_submission(self, answer: dict) -> dict: ...
    def submit(self, answer: dict) -> dict: ...


@dataclass(frozen=True)
class Strategy:
    name: str
    role: str
    knows: str
    expect: float | None
    play: Callable | None = field(repr=False)
    source: str = ""
    load_error: str | None = field(default=None, repr=False)


@dataclass(frozen=True)
class StrategyRun:
    """What one strategy run produced. `ok` is true when its answer was accepted and locked."""

    name: str
    role: str
    answer: Any
    receipt: dict | None
    ok: bool
    error: str | None = None


def discover(folder, kit=None) -> list[Strategy]:
    """The strategies of a sandbox: each marked function in `strategies/*.py`, then the replay kit's
    `global_mean` and `group_mean` (the latter only with a `group_column`, 5.8)."""
    from broadbox.runtime.loader import load_file

    found: list[Strategy] = []
    folder = Path(folder)
    for path in sorted((folder / "strategies").glob("*.py")):
        if path.name.startswith("_"):
            continue
        rel = f"strategies/{path.name}"
        try:
            module = load_file(path, label=f"strategies.{path.stem}")
        except BaseException:  # noqa: BLE001
            found.append(Strategy(path.stem, "", "", None, None, rel, traceback.format_exc()))
            continue
        for attr in sorted(vars(module)):
            fn = getattr(module, attr)
            info = getattr(fn, MARK, None)
            if callable(fn) and isinstance(info, StrategyInfo) and getattr(fn, "__module__", "") == module.__name__:
                name = path.stem if attr == "play" else f"{path.stem}.{attr}"
                found.append(Strategy(name, info.role, info.knows, info.expect, fn, rel))
    if kit is not None:
        from broadbox.replay.strategies import kit_strategies

        found.extend(kit_strategies(kit))
    return found


def run_strategy(strat: Strategy, box: Box, *, seed: int = 0, rng=None) -> StrategyRun:
    """Play one strategy through `box`, then hand in its answer with `box.submit` (6.9: the answer is checked
    and locked like an agent's). Never raises."""
    import numpy as np

    if strat.play is None:
        return StrategyRun(strat.name, strat.role, None, None, False, strat.load_error or "not loaded")
    rng = rng if rng is not None else np.random.default_rng(seed)
    try:
        answer = strat.play(box, rng)
    except BaseException:  # noqa: BLE001
        return StrategyRun(strat.name, strat.role, None, None, False, traceback.format_exc())
    if not isinstance(answer, dict):
        return StrategyRun(strat.name, strat.role, answer, None, False,
                           f"`play` returned {type(answer).__name__}; it returns the final submission, an object")
    try:
        receipt = box.submit(answer)
    except BaseException:  # noqa: BLE001
        return StrategyRun(strat.name, strat.role, answer, None, False, traceback.format_exc())
    ok = isinstance(receipt, dict) and bool(receipt.get("ok"))
    return StrategyRun(strat.name, strat.role, answer, receipt, ok,
                       None if ok else "the final submission was refused")


def public_description(describe_result: dict) -> dict:
    """The public description inside a `describe` result: under `public`, or under `experiments.public`."""
    if not isinstance(describe_result, dict):
        return {}
    if isinstance(describe_result.get("public"), dict):
        return describe_result["public"]
    exp = describe_result.get("experiments")
    if isinstance(exp, dict) and isinstance(exp.get("public"), dict):
        return exp["public"]
    return {}
