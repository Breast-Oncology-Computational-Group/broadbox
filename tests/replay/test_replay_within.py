"""`within` on a kit result: compare inside each group of the named key columns, then average the groups
(an addition to contract 5.7 and 5.8 made after the creator trials)."""

import json
import shutil
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from broadbox.runtime import open_runtime
from broadbox.strategy import run_strategy

ROOT = Path(__file__).resolve().parents[2]
RECORDED = ROOT / "examples" / "recorded-measurements"
YEAST = ROOT / "tests" / "check" / "fixtures" / "yeast-growth"
sys.path.insert(0, str(ROOT / "tests" / "strategy"))
from fakebox import FakeBox  # noqa: E402

AT_EACH_DOSE = {"name": "rank_at_each_dose", "direction": "higher", "measure": "rank_correlation",
                "within": ["dose"], "meaning": "How well the predictions rank the held-out compounds at each dose."}


def _copy(src, tmp_path, edit):
    folder = tmp_path / src.name
    shutil.copytree(src, folder, ignore=shutil.ignore_patterns("__pycache__", "*.tar.gz"))
    config = json.loads((folder / "sandbox.json").read_text())
    edit(config, folder)
    (folder / "sandbox.json").write_text(json.dumps(config))
    return folder


@pytest.fixture(scope="module")
def recorded_within(tmp_path_factory):
    folder = _copy(RECORDED, tmp_path_factory.mktemp("within"), lambda c, f: c["results"].append(AT_EACH_DOSE))
    rt = open_runtime(folder)
    assert rt.problems == []
    return rt, rt.build_world()


def test_ranking_inside_each_dose_scores_the_reference_answer_1(recorded_within):
    rt, world = recorded_within
    value = rt.evaluate(world, rt.reference(world).answer).results["rank_at_each_dose"]
    assert (value.status, value.value, value.n, value.of) == ("scored", 1.0, 8, 8)


def test_ranking_inside_each_dose_scores_global_mean_0_and_group_mean_in_between(recorded_within):
    rt, world = recorded_within
    scores = {}
    for strat in rt.strategies():
        box = FakeBox(rt, world, name=strat.name)
        assert run_strategy(strat, box).ok
        scores[strat.name] = rt.evaluate(world, box.locked).results["rank_at_each_dose"].value
    assert scores["global_mean"] == 0.0
    assert 0.0 < scores["group_mean"] < 1.0


def test_noise_ceiling_of_a_within_result_is_below_1(recorded_within):
    rt, world = recorded_within
    ceiling = rt.reference(world).ceiling["rank_at_each_dose"]
    assert 0.0 < ceiling["mean"] < 1.0


def test_groups_where_the_measure_says_nothing_are_left_out_and_counted_in_of(recorded_within):
    rt, _ = recorded_within
    result = SimpleNamespace(within=("dose",), measure="rank_correlation", k=None)
    items = [(("1",), 1.0, 1.0), (("1",), 2.0, 2.0),          # ranked perfectly
             (("3",), 1.0, 5.0), (("3",), 2.0, 5.0),          # every true value tied: left out
             (("10",), 3.0, 1.0),                             # one case: left out
             (("30",), 4.0, 1.0), (("30",), 4.0, 2.0)]        # predictions tied: kept, scores 0
    value = rt.kit._score_within(result, items)
    assert (value.status, value.value, value.n, value.of) == ("scored", 0.5, 2, 4)
    error = rt.kit._score_within(SimpleNamespace(within=("dose",), measure="mean_abs_error", k=None), items)
    assert (error.n, error.of) == (4, 4)


def _yeast_without_code(config, folder):
    (folder / "sandbox.py").unlink()
    config["results"] = [
        {"name": "rank_within_condition", "direction": "higher", "measure": "rank_correlation",
         "within": ["temp_C", "NaCl_M"],
         "meaning": "How well the predictions rank the held-out carbon sources at each temperature and salt level."},
        {"name": "mean_abs_error", "direction": "lower", "measure": "mean_abs_error", "meaning": "Average error."}]


def test_yeast_ranking_inside_each_condition_needs_no_evaluate(tmp_path):
    rt = open_runtime(_copy(YEAST, tmp_path, _yeast_without_code))
    assert rt.problems == [], [p.message for p in rt.problems]
    assert rt.supplied["evaluate"] == "replay kit"
    world = rt.build_world()
    results = rt.evaluate(world, rt.reference(world).answer).results
    assert results["rank_within_condition"].value == 1.0 and results["rank_within_condition"].of == 3
    assert results["mean_abs_error"].value == 0.0


def test_within_a_column_the_answer_does_not_key_is_reported_at_load(tmp_path):
    def edit(config, folder):
        config["final_submission"]["fields"]["predictions"]["keys"] = ["public:held_out_compounds"]
        config["results"].append(AT_EACH_DOSE)

    rt = open_runtime(_copy(RECORDED, tmp_path, edit))
    [problem] = [p for p in rt.problems if p.path.endswith(".within")]
    assert problem.path == "results[2].within"
    assert "no key for `dose`" in problem.message and "or remove `within`" in problem.message
