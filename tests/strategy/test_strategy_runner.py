from pathlib import Path

import pytest
from fakebox import FakeBox

from broadbox.runtime import open_runtime
from broadbox.strategy import (
    ROLES,
    discover,
    public_description,
    run_strategy,
    strategy,
)

ROOT = Path(__file__).resolve().parents[2]
NUTRIENT = ROOT / "tests" / "fixtures" / "nutrient-effects"
NUTRIENT_FIXED = ROOT / "tests" / "fixtures" / "nutrient-effects-fixed"
RECORDED = ROOT / "examples" / "recorded-measurements"


def _play(rt, world, name, budget=None):
    strat = next(s for s in rt.strategies() if s.name == name)
    box = FakeBox(rt, world, budget=budget, name=name)
    run = run_strategy(strat, box)
    assert run.ok, run.error
    return run, box, rt.evaluate(world, box.locked).results


def test_one_at_a_time_scores_0_2_on_the_fixed_world():
    rt = open_runtime(NUTRIENT_FIXED)
    _, box, results = _play(rt, rt.build_world(), "one_at_a_time")
    assert results["effect_error"].value == pytest.approx(0.2)
    assert len(box.log) == 8 and box.refusals == []


def test_one_at_a_time_scores_its_documented_error_on_built_worlds():
    rt = open_runtime(NUTRIENT)
    seen = set()
    for seed in range(12):
        world = rt.build_world(seed)
        _, _, results = _play(rt, world, "one_at_a_time")
        unmeasured = sum(abs(world.hidden["effects"][n]) for n in "HIJ") / 10
        assert results["effect_error"].value == pytest.approx(unmeasured)
        seen.add(round(results["effect_error"].value, 6))
    assert 0.2 in seen


def test_the_strategy_writes_no_rationale_and_the_box_fills_it_with_fixed_text():
    rt = open_runtime(NUTRIENT_FIXED)
    _, box, _ = _play(rt, rt.build_world(), "one_at_a_time")
    assert all(item["rationale"].startswith("Scripted strategy one_at_a_time") for item in box.log)
    assert box.notebook[0]["after"] == 0 and box.notebook[-1]["after"] == len(box.log)


def test_group_mean_beats_global_mean_within_a_budget_of_60():
    rt = open_runtime(RECORDED)
    world = rt.build_world()
    _, group_box, group = _play(rt, world, "group_mean", budget=60)
    _, global_box, glob = _play(rt, world, "global_mean", budget=60)
    assert len(group_box.log) <= 60 and len(global_box.log) <= 60
    assert group_box.refusals == [] and global_box.refusals == []
    assert group["potency_rank_correlation"].value > glob["potency_rank_correlation"].value
    assert group["mean_abs_error"].value < glob["mean_abs_error"].value


def test_global_mean_scores_a_rank_correlation_of_exactly_0():
    rt = open_runtime(RECORDED)
    _, _, results = _play(rt, rt.build_world(), "global_mean")
    assert results["potency_rank_correlation"].value == 0.0


def test_kit_strategies_never_measure_a_held_out_compound():
    rt = open_runtime(RECORDED)
    world = rt.build_world()
    held = set(world.public["held_out_compounds"])
    _, box, _ = _play(rt, world, "group_mean")
    assert not {item["request"]["compound"] for item in box.log} & held


def test_discovery_finds_creator_strategies_and_the_kits_two():
    assert [(s.name, s.role) for s in open_runtime(RECORDED).strategies()] == [
        ("global_mean", "shortcut"), ("group_mean", "reference")]
    found = discover(NUTRIENT_FIXED)
    assert [(s.name, s.role, s.source) for s in found] == [
        ("one_at_a_time", "reference", "strategies/one_at_a_time.py")]


def test_group_mean_does_not_run_without_a_group_column(tmp_path):
    import json
    import shutil

    folder = tmp_path / "nogroup"
    shutil.copytree(RECORDED, folder)
    config = json.loads((folder / "sandbox.json").read_text())
    del config["oracle"]["replay"]["group_column"]
    (folder / "sandbox.json").write_text(json.dumps(config))
    assert [s.name for s in open_runtime(folder).strategies()] == ["global_mean"]


def test_decorator_records_role_knows_and_expect():
    @strategy(role="shortcut", knows="nothing", expect=0.3)
    def play(box, rng):
        return {}

    info = play.__broadbox_strategy__
    assert (info.role, info.knows, info.expect) == ("shortcut", "nothing", 0.3)
    assert ROLES == ("reference", "shortcut", "uninformed")
    with pytest.raises(ValueError):
        strategy(role="clever", knows="x")
    with pytest.raises(ValueError):
        strategy(role="reference", knows="")


def test_runner_reports_a_strategy_that_crashes_or_is_refused():
    rt = open_runtime(NUTRIENT_FIXED)
    world = rt.build_world()

    @strategy(role="reference", knows="nothing")
    def crashes(box, rng):
        raise RuntimeError("boom")

    from broadbox.strategy import Strategy

    run = run_strategy(Strategy("crashes", "reference", "nothing", None, crashes), FakeBox(rt, world))
    assert not run.ok and "boom" in run.error
    box = FakeBox(rt, world)
    box.locked = {}
    run = run_strategy(Strategy("late", "reference", "nothing", None, lambda b, r: {"effects": {}}), box)
    assert not run.ok and run.receipt["code"] == "run_closed"


def test_public_description_is_found_in_a_describe_result():
    assert public_description({"public": {"a": 1}}) == {"a": 1}
    assert public_description({"experiments": {"public": {"b": 2}}}) == {"b": 2}
    assert public_description({}) == {}
