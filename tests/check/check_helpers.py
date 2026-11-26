"""Shared helpers for the tests of `broadbox check`.

Every test works on a temporary copy of a starter example or a fixture: `check` writes into the folder it
checks (its report, drafts, and the measured values of notes), and the repository's own files must stay as they
are.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from broadbox.check import load_policy, run_check
from broadbox.check.policy import Policy

REPO = Path(__file__).resolve().parents[2]
SOURCES = {
    "recorded-measurements": REPO / "examples" / "recorded-measurements",
    "gene-network": REPO / "examples" / "gene-network",
    "small-model": REPO / "examples" / "small-model",
    "wet-design": REPO / "examples" / "wet-design",
    "nutrient-effects": REPO / "tests" / "fixtures" / "nutrient-effects",
    "nutrient-effects-fixed": REPO / "tests" / "fixtures" / "nutrient-effects-fixed",
    # A program answer (contract 8.7): a decaying signal, and a secret set the program predicts.
    "program-predictor": REPO / "tests" / "fixtures" / "program-predictor",
    # Two sandboxes from the usability trials of 2026-11-18 (see tests/check/fixtures/README.md).
    "yeast-growth": REPO / "tests" / "check" / "fixtures" / "yeast-growth",
    "enzyme-inhibitor": REPO / "tests" / "check" / "fixtures" / "enzyme-inhibitor",
}
IGNORE = shutil.ignore_patterns("__pycache__", ".broadbox", "*.tar.gz", "runs")


def copy_sandbox(name: str, into: Path) -> Path:
    n = len(list(into.glob(f"{name}-*")))
    target = into / f"{name}-{n}"
    shutil.copytree(SOURCES[name], target, ignore=IGNORE)
    return target


def small_policy(**sampling) -> Policy:
    """The shipped policy with fewer random draws, for tests that need many evaluations to be quick."""
    base = load_policy()
    raw = json.loads(json.dumps(base.raw))
    raw["sampling"].update({"uninformed_draws": 12, "generated_requests": 6, **sampling})
    return Policy(version=base.version, profile=base.profile, sampling=raw["sampling"], thresholds=base.thresholds,
                  probes=base.probes, release=base.release, creator_bounds=base.creator_bounds, tests=base.tests,
                  raw=raw)


def check(folder, **options):
    options.setdefault("policy", small_policy())
    return run_check(folder, **options)


def by_id(result, variant=None) -> dict:
    """`{test id: entry}` of one variant (the first by default)."""
    variants = result.report["variants"]
    if not variants:     # the configuration did not load: the report lists the tests once, for the sandbox
        return {t["id"]: t for t in result.report["tests"]}
    entry = variants[0] if variant is None else next(v for v in variants if v["variant"] == variant)
    return {t["id"]: t for t in entry["tests"]}


def findings(result, test_id, variant=None) -> list:
    entry = by_id(result, variant)[test_id]
    return entry.get("findings") or [entry]


def statuses(result) -> dict:
    """`{test id: worst status over every variant}`."""
    from broadbox.check.outcome import worst

    out = {}
    for v in result.report["variants"] or [result.report]:
        for t in v["tests"]:
            out.setdefault(t["id"], []).append(t["status"])
    return {k: worst(v) for k, v in out.items()}


def edit(path: Path, old: str, new: str, count: int = 1) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text, f"{old!r} is not in {path.name}"
    path.write_text(text.replace(old, new, count), encoding="utf-8")
