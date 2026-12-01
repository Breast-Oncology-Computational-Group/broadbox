"""`held_out.<set>.resolution` (contract 5.6, 9.2, 9.3; built 2026-12-01): the entry, the request path's
same-case rule by distance, and check's E5, E6 and E7 (its `near_copy` half)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from check_helpers import SOURCES, by_id, check

from broadbox.config import read_sandbox
from broadbox.server import open_run

LINEAR = """
def oracle(request, hidden, context):
    x = request["level"]
    return {"curve": [x, 2 * x, 3 * x, 4 * x]}

def evaluate(hidden, submission, context):
    return {"effect_error": 0.0}
"""

WIGGLY = """
import math

def oracle(request, hidden, context):
    x = request["level"]
    return {"curve": [math.sin(7 * x * k) for k in (1, 2, 3, 4)]}

def evaluate(hidden, submission, context):
    return {"effect_error": 0.0}
"""


def _sandbox(tmp_path: Path, oracle=LINEAR, resolution=None, name="box", level=None, case=5) -> Path:
    folder = tmp_path / name
    shutil.copytree(SOURCES["nutrient-effects-fixed"], folder,
                    ignore=shutil.ignore_patterns("__pycache__", "strategies", "refused"))
    data = json.loads((folder / "sandbox.json").read_text(encoding="utf-8"))
    data["experiment"]["request_schema"] = {
        "type": "object", "required": ["level"], "additionalProperties": False,
        "properties": {"level": level or {"type": "number", "minimum": 0, "maximum": 10,
                                          "description": "The level of the inducer."}}}
    data["experiment"]["report_schema"] = {
        "type": "object", "required": ["curve"], "additionalProperties": False,
        "properties": {"curve": {"type": "array", "items": {"type": "number"}}}}
    held = {"mode": "listed", "kind": "new_condition", "cases": "private:held.json", "same_case": ["level"]}
    if resolution is not None:
        held["resolution"] = {"level": resolution}
    data["held_out"] = {"held": held}
    (folder / "sandbox.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
    (folder / "sandbox.py").write_text(oracle, encoding="utf-8")
    (folder / "private" / "held.json").write_text(json.dumps([{"input": {"level": case}, "truth": 1}]),
                                                  encoding="utf-8")
    (folder / "examples" / "request.json").write_text(json.dumps({"level": 2}), encoding="utf-8")
    (folder / "examples" / "report.json").write_text(json.dumps({"curve": [2, 4, 6, 8]}), encoding="utf-8")
    return folder


# --- the entry ----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("rule", [{"abs": 0.5}, {"ratio": 2}])
def test_a_numeric_resolution_reads_clean(tmp_path, rule):
    result = read_sandbox(_sandbox(tmp_path, resolution=rule))
    assert not [p for p in result.problems if "resolution" in p.path], [p.to_dict() for p in result.problems]
    [variant] = result.sandbox.task().variants
    assert variant.held_out["held"].declaration["resolution"] == {"level": rule}


@pytest.mark.parametrize("rule", [{"abs": 0.5, "ratio": 2}, {"ratio": 1}, {"abs": 0}, {"hamming": 0},
                                  {"edit": 1.5}, {}, {"near": 1}])
def test_a_resolution_with_no_rule_two_rules_or_a_bad_bound_does_not_load(tmp_path, rule):
    result = read_sandbox(_sandbox(tmp_path, resolution=rule))
    assert any("resolution" in p.path and p.severity == "hard_failure" for p in result.problems), \
        [p.to_dict() for p in result.problems]
    assert not any("not available" in p.message for p in result.problems if "resolution" in p.path)


def test_a_resolution_on_a_field_outside_same_case_is_a_contradiction(tmp_path):
    folder = _sandbox(tmp_path, resolution={"abs": 0.5})
    data = json.loads((folder / "sandbox.json").read_text())
    data["held_out"]["held"]["resolution"]["dose"] = {"abs": 1}
    (folder / "sandbox.json").write_text(json.dumps(data))
    result = read_sandbox(folder)
    assert any(p.path.endswith("resolution.dose") and "same_case" in p.message for p in result.problems)


# --- the request path -----------------------------------------------------------------------------------------

def test_a_request_within_the_resolution_is_refused_free_and_one_outside_runs(tmp_path):
    box = open_run(_sandbox(tmp_path, resolution={"abs": 0.5}), run_dir=tmp_path / "run", backend="inline")
    try:
        assert box.write_notebook({"entry": "Working theory: the curve grows with the level."}).content["ok"]
        for level in (5, 5.5, 4.5, 5.0000001, 4.75):
            out = box.run_experiment({"request": {"level": level}, "rationale": "Near the held-out level."})
            assert out.content["code"] == "held_out" and out.content["charged"] is False, level
        assert box.run_experiment({"request": {"level": 5.6}, "rationale": "Just outside."}).content["ok"]
    finally:
        box.shutdown()


def test_a_ratio_compares_by_factor(tmp_path):
    box = open_run(_sandbox(tmp_path, resolution={"ratio": 2}), run_dir=tmp_path / "run", backend="inline")
    try:
        assert box.write_notebook({"entry": "Working theory: the curve grows with the level."}).content["ok"]
        for level, refused in ((2.5, True), (10, True), (2.4, False)):
            out = box.run_experiment({"request": {"level": level}, "rationale": "Around the held-out level."})
            assert (out.content.get("code") == "held_out") is refused, level
    finally:
        box.shutdown()


# --- check: E5, E6, E7 --------------------------------------------------------------------------------------------

def test_e5_fails_without_a_resolution_and_passes_with_one(tmp_path):
    without = check(_sandbox(tmp_path, name="a"), mode="quick", only=frozenset({"E5"}))
    assert by_id(without)["E5"]["status"] == "hard_failure"
    with_rule = check(_sandbox(tmp_path, resolution={"abs": 0.5}, name="b"), mode="quick", only=frozenset({"E5"}))
    assert by_id(with_rule)["E5"]["status"] == "pass"


def test_e5_fails_a_text_rule_on_a_number(tmp_path):
    result = check(_sandbox(tmp_path, resolution={"hamming": 1}), mode="quick", only=frozenset({"E5"}))
    e5 = by_id(result)["E5"]
    assert e5["status"] == "hard_failure" and "`hamming`" in json.dumps(e5)


def test_e6_refuses_copies_moved_by_half_the_resolution(tmp_path):
    result = check(_sandbox(tmp_path, resolution={"abs": 0.5}), mode="quick", only=frozenset({"E6"}))
    e6 = by_id(result)["E6"]
    assert e6["status"] == "pass" and e6["measured"]["requests_refused"] >= 3


def test_e7_flags_an_allowed_neighbour_that_reproduces_the_case(tmp_path):
    result = check(_sandbox(tmp_path, resolution={"abs": 0.5}), mode="quick", only=frozenset({"E7"}))
    e7 = by_id(result)["E7"]
    assert e7["status"] == "flag", e7
    text = json.dumps(e7)
    assert "Widen the same-case rule" in text and "near_copy" in text


def test_e7_passes_when_neighbours_give_a_different_report(tmp_path):
    result = check(_sandbox(tmp_path, oracle=WIGGLY, resolution={"abs": 0.5}), mode="quick",
                   only=frozenset({"E7"}))
    e7 = by_id(result)["E7"]
    assert e7["status"] == "pass", e7
    assert e7["measured"]["near_requests_tried"] >= 4


# --- regressions from the code review of 2026-12-01 ----------------------------------------------------------------

SIGNED = {"type": "number", "minimum": -10, "maximum": 10, "description": "The level of the inducer."}
GRID = {"type": "number", "minimum": 0, "maximum": 10, "multipleOf": 0.25, "description": "The level of the inducer."}


def _runs(folder, tmp_path, levels, name="run"):
    box = open_run(folder, run_dir=tmp_path / name, backend="inline")
    try:
        assert box.write_notebook({"entry": "Working theory: the curve grows with the level."}).content["ok"]
        return {level: box.run_experiment({"request": {"level": level}, "rationale": "Near the case."}).content
                for level in levels}
    finally:
        box.shutdown()


def test_a_ratio_protects_a_negative_held_out_value(tmp_path):
    # Before the fix a `ratio` rule fell back to an exact match for values at or below 0: -5.2 ran next to -5.
    folder = _sandbox(tmp_path, resolution={"ratio": 1.1}, level=SIGNED, case=-5)
    out = _runs(folder, tmp_path, (-5.2, -4.6, -6, 5))
    assert out[-5.2]["code"] == "held_out" and out[-4.6]["code"] == "held_out"
    assert out[-6]["ok"] and out[5]["ok"]
    result = check(folder, mode="quick", only=frozenset({"E5", "E6"}))
    assert by_id(result)["E5"]["status"] == "pass"
    e6 = by_id(result)["E6"]
    assert e6["status"] == "pass" and e6["measured"]["requests_refused"] >= 3


def test_e5_fails_a_ratio_rule_with_a_held_out_case_at_0(tmp_path):
    result = check(_sandbox(tmp_path, resolution={"ratio": 2}, level=SIGNED, case=0), mode="quick",
                   only=frozenset({"E5"}))
    e5 = by_id(result)["E5"]
    assert e5["status"] == "hard_failure" and "at 0" in json.dumps(e5) and "`abs`" in json.dumps(e5)


def test_a_resolution_applies_on_a_grid_too(tmp_path):
    # Before the fix a field with a grid ignored its declared resolution: 5.25 ran next to a held-out 5.
    folder = _sandbox(tmp_path, resolution={"abs": 1}, level=GRID)
    out = _runs(folder, tmp_path, (5.25, 6, 4, 6.25, 3.75))
    assert all(out[v]["code"] == "held_out" for v in (5.25, 6, 4))
    assert out[6.25]["ok"] and out[3.75]["ok"]
    result = check(folder, mode="quick", only=frozenset({"E6", "E7"}))
    assert by_id(result)["E6"]["status"] == "pass"
    e7 = by_id(result)["E7"]
    assert e7["status"] in ("pass", "flag") and e7["measured"]["near_requests_tried"] >= 2


def test_an_edit_resolution_matches_the_full_distance_and_is_fast_on_long_text():
    import random
    import time

    from broadbox.runtime.heldout import _edit_distance, _within_edit

    rng = random.Random(7)
    for _ in range(400):
        a = "".join(rng.choice("ACGT") for _ in range(rng.randint(0, 12)))
        b = "".join(rng.choice("ACGT") for _ in range(rng.randint(0, 12)))
        for k in (0, 1, 2, 3):
            assert _within_edit(a, b, k) == (_edit_distance(a, b) <= k), (a, b, k)
    long_a = "".join(rng.choice("ACGT") for _ in range(2000))
    long_b = long_a[:1000] + "T" + long_a[1001:]
    started = time.monotonic()
    assert _within_edit(long_a, long_b, 2) and not _within_edit(long_a, long_a[::-1], 2)
    assert not _within_edit(long_a, long_a[:1990], 2)
    assert time.monotonic() - started < 0.2
