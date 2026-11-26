"""Slow sandboxes for testing how `check` spends its time (2026-11-25): copies of the test fixtures with a delay
planted in the sandbox's own code, the way the planted-defect tests plant a defect. The suite uses tiny delays;
`maintainers/bench_check.py` uses real ones."""

from __future__ import annotations

import itertools
import json
import math
import re
from pathlib import Path

SLEEP = "    __import__(\"time\").sleep({seconds})       # planted delay\n"


def plant_delay(folder: Path, function: str, seconds: float, file: str = "sandbox.py") -> None:
    """Make `function` in `file` sleep for `seconds` on every call."""
    path = folder / file
    text = path.read_text(encoding="utf-8")
    found = re.search(rf"^def {function}\(.*\n", text, re.M)
    assert found, f"no `def {function}(` in {path}"
    path.write_text(text[:found.end()] + SLEEP.format(seconds=seconds) + text[found.end():], encoding="utf-8")


def slow_oracle(folder: Path, seconds: float) -> None:
    plant_delay(folder, "oracle", seconds)


def slow_evaluate(folder: Path, seconds: float) -> None:
    plant_delay(folder, "evaluate", seconds)


def slow_program(folder: Path, seconds: float) -> None:
    """The example program answer of the `program-predictor` fixture sleeps on every prediction."""
    plant_delay(folder, "predict", seconds, file="examples/submission/predictor/predictor.py")


def many_hidden_cases(folder: Path, n: int) -> None:
    """The `program-predictor` fixture's secret held-out set gets `n` different cases."""
    rate = json.loads((folder / "private" / "rate.json").read_text())["rate"]
    by_length = {k: itertools.combinations(range(9), k) for k in range(1, 6)}
    cases = []
    for i in range(n):
        amplitude, times = (1, 2, 4, 0.5)[i % 4], list(next(by_length[1 + i % 5]))
        cases.append({"input": {"amplitude": amplitude, "times": times},
                      "truth": [round(amplitude * math.exp(-rate * t), 4) for t in times]})
    (folder / "private" / "suite.json").write_text(json.dumps(cases, indent=1), encoding="utf-8")
