"""Time `broadbox check` on slow sandboxes (2026-11-25): copies of the test fixtures with real delays planted in
the sandbox's code. Run from the repository: `uv run python maintainers/bench_check.py [--depth light] [name ...]`.

Each case prints its wall time; `check`'s own timings are in the report once it records them."""

from __future__ import annotations

import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests" / "check"))

import slow_boxes  # noqa: E402

from broadbox.check import run_check  # noqa: E402

CASES = {
    "slow-oracle": ("nutrient-effects", lambda f: slow_boxes.slow_oracle(f, 0.5)),
    "slow-evaluate": ("nutrient-effects", lambda f: slow_boxes.slow_evaluate(f, 0.2)),
    "slow-program": ("program-predictor", lambda f: slow_boxes.slow_program(f, 0.3)),
    "many-hidden-cases": ("program-predictor", lambda f: (slow_boxes.slow_oracle(f, 0.5),
                                                          slow_boxes.many_hidden_cases(f, 40))),
}


def main(names, depth: str = "standard") -> None:
    for name in names or CASES:
        base, plant = CASES[name]
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d) / base
            shutil.copytree(ROOT / "tests" / "fixtures" / base, folder,
                            ignore=shutil.ignore_patterns("__pycache__", ".broadbox"))
            plant(folder)
            started = time.perf_counter()
            result = run_check(folder, write=False, depth=depth)
            seconds = time.perf_counter() - started
            totals: dict = {}
            for t in result.report.get("timings") or []:
                key = ", ".join(t["tests"]) or t["stage"]
                totals[key] = totals.get(key, 0) + t["seconds"]
            slowest = sorted(totals.items(), key=lambda kv: -kv[1])[:5]
            print(f"{name:20s} {seconds:7.1f} s  exit {result.exit_code}  "
                  + "; ".join(f"{k} {s:.0f} s" for k, s in slowest), flush=True)


if __name__ == "__main__":
    args = sys.argv[1:]
    depth = "standard"
    if args[:1] == ["--depth"]:
        depth, args = args[1], args[2:]
    main(args, depth)
