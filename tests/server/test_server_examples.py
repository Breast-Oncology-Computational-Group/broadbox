"""The starter example and the two nutrient fixtures, played end to end through the real box server."""

import json

import pytest
from server_helpers import (
    HELD_OUT,
    NAMES,
    NUTRIENT,
    NUTRIENT_FIXED,
    RECORDED,
    ZEROS,
    assert_books_balance,
    experiment,
    is_free_refusal,
)

from broadbox.runtime import open_runtime
from broadbox.server import StrategyBox, run_strategy


@pytest.mark.parametrize("name, rank_correlation, error", [("group_mean", 0.883, 0.120), ("global_mean", 0.0, 0.208)])
def test_the_recorded_example_played_by_a_kit_strategy_scores_the_runtimes_numbers(tmp_path, name, rank_correlation,
                                                                                   error):
    out = run_strategy(RECORDED, name, run_dir=tmp_path / "run")
    assert out.ok and out.error is None and out.receipt["locked"] is True
    results = out.results
    assert results["potency_rank_correlation"]["value"] == pytest.approx(rank_correlation, abs=0.0005)
    assert results["mean_abs_error"]["value"] == pytest.approx(error, abs=0.0005)
    if name == "global_mean":
        assert results["potency_rank_correlation"]["value"] == 0.0        # exactly 0, not about 0
    assert (results["potency_rank_correlation"]["n"], results["mean_abs_error"]["n"]) == (10, 80)
    for result in results.values():
        assert result["status"] == "scored" and result["sd"] == 0.0 and len(result["per_seed"]) == 1
        assert (result["cases"], result["held"], result["truth"]) == (10, False, "measured")
    assert results["potency_rank_correlation"]["role"] == "primary" and out.evaluation["headline"] == \
        "potency_rank_correlation"
    # 60 experiments charged, none refused, and the books balance.
    record = out.run_record
    assert record["experiments"] == {"charged": 60, "repeats": 0, "refused": {}, "faults": {}, "undelivered": 0,
                                     "slow": 0, "stopped_running": 0, "late_reports": 0,
                                     "credits_spent": "60", "credits_left": "0", "notebook_entries": 2}
    assert out.experiments_charged == 60
    assert record["outcome"]["submission"]["final"]["experiments_at_lock"] == 60
    assert record["outcome"]["evaluation"] == {"status": "scored", "records": [out.evaluation["id"]]}
    assert record["outcome"]["result_class"] == "answered"
    assert sorted(out.submission["predictions"]) == HELD_OUT and len(out.submission["predictions"][HELD_OUT[0]]) == 8
    lines = (tmp_path / "run" / "lab" / "experiments.jsonl").read_text().splitlines()
    assert len(lines) == 60 and json.loads(lines[-1])["experiment"] == 60
    assert not {json.loads(line)["request"]["compound"] for line in lines} & set(HELD_OUT)


def test_the_scores_equal_what_the_runtime_gives_for_the_same_answer(tmp_path):
    out = run_strategy(RECORDED, "group_mean", run_dir=tmp_path / "run")
    rt = open_runtime(RECORDED)
    direct = rt.evaluate(rt.build_world(), out.submission).results
    for name, result in out.results.items():
        assert result["value"] == direct[name].value and (result["n"], result["of"]) == (direct[name].n, direct[name].of)


def test_on_the_recorded_example_a_held_out_compound_is_refused_and_a_repeat_is_free(open_box):
    import numpy as np

    server = open_box(RECORDED)
    strategy = next(s for s in server.rt.strategies() if s.name == "group_mean")
    box = StrategyBox(server, "group_mean")
    described = box.describe()
    assert described["budget"] == {"experiments_run": 0, "experiments_left": 60}
    assert sorted(described["public"]["held_out_compounds"]) == HELD_OUT
    answer = strategy.play(box, np.random.default_rng(0))                 # 60 reads, no hand-in yet
    assert server.status({}).content["budget"] == {"experiments_run": 60, "experiments_left": 0}
    first = server.status({"experiment": 1}).content["experiment"]
    # A held-out compound is refused with `held_out`, also with no credits left: step 6 comes before the quote.
    held = server.run_experiment(experiment(HELD_OUT[4], 0.3))
    assert is_free_refusal(held, "held_out")["budget"] == {"experiments_run": 60, "experiments_left": 0}
    # A repeat is free, also with no credits left.
    repeat = box.run_experiment({"dose": first["request"]["dose"], "compound": first["request"]["compound"]})
    assert repeat["repeat_of"] == 1 and repeat["cost"] == 0 and repeat["report"] == first["report"]
    measured = {(line["request"]["compound"], line["request"]["dose"]) for line in map(
        json.loads, (server.run_dir / "lab" / "experiments.jsonl").read_text().splitlines())}
    unmeasured = next(dose for dose in (30, 10, 3, 1) if ("Compound 17", dose) not in measured)
    assert is_free_refusal(server.run_experiment(experiment("Compound 17", unmeasured)), "over_budget")
    assert box.submit(answer)["locked"] is True
    record = server.run_record()["experiments"]
    assert (record["charged"], record["repeats"], record["refused"]) == (60, 1, {"held_out": 1, "over_budget": 1})
    results = server.evaluate()["results"]
    assert results["potency_rank_correlation"]["value"] == pytest.approx(0.883, abs=0.0005)
    assert results["mean_abs_error"]["value"] == pytest.approx(0.120, abs=0.0005)
    assert_books_balance(server)


@pytest.mark.parametrize("backend", ["inline", "worker"])
def test_the_fixed_nutrient_world_gives_0_2_to_one_at_a_time_and_0_7_to_all_zeros(tmp_path, open_box, backend):
    out = run_strategy(NUTRIENT_FIXED, "one_at_a_time", run_dir=tmp_path / "strategy", backend=backend)
    assert out.ok and out.results["effect_error"]["value"] == pytest.approx(0.2)
    assert out.run_record["experiments"]["charged"] == 8 and out.run_record["experiments"]["refused"] == {}
    assert out.submission == {"effects": {"A": 1, "B": -1, "C": 0, "D": 1, "E": -1, "F": 0, "G": 1, "H": 0, "I": 0,
                                          "J": 0}}

    box = open_box(NUTRIENT_FIXED, backend=backend)
    box.write_notebook({"entry": "No experiments; every effect is stated as zero."})
    assert box.submit({"answer": ZEROS}).content["locked"] is True
    record = box.evaluate()
    assert record["results"]["effect_error"]["value"] == pytest.approx(0.7)
    assert record["placeholder"] == "full" and box.run_record()["outcome"]["result_class"] == "placeholder"


def test_the_seeded_nutrient_worlds_give_the_same_two_scores(tmp_path, open_box):
    rt = open_runtime(NUTRIENT, store=tmp_path / "worlds")
    seeds = [s for s in range(40) if sum(abs(rt.build_world(s).hidden["effects"][n]) for n in "HIJ") == 2][:2]
    assert len(seeds) == 2
    for seed in seeds:
        out = run_strategy(rt, "one_at_a_time", seed=seed)
        assert out.ok and out.results["effect_error"]["value"] == pytest.approx(0.2)
        box = open_box(rt, seed=seed)
        box.write_notebook({"entry": "All zeros."})
        box.submit({"answer": ZEROS})
        assert box.evaluate()["results"]["effect_error"]["value"] == pytest.approx(0.7)
        assert box.run_record()["world"]["world_id"] == out.run_record["world"]["world_id"]   # one stored world


def test_two_runs_on_one_world_share_its_fingerprint_and_nothing_else(tmp_path, open_box):
    rt = open_runtime(NUTRIENT, store=tmp_path / "worlds")
    one, two = open_box(rt, seed=5), open_box(rt, seed=5)
    other = open_box(rt, seed=6)
    a, b, c = (s.run_record() for s in (one, two, other))
    assert a["world"]["fingerprint"] == b["world"]["fingerprint"] != c["world"]["fingerprint"]
    assert a["run_id"] != b["run_id"] and a["sandbox"]["config_digest"] == c["sandbox"]["config_digest"]
    one.write_notebook({"entry": "x"})
    one.run_experiment({"request": {"nutrients": ["A"]}, "rationale": "r"})
    assert two.status({}).content["budget"] == {"experiments_run": 0, "experiments_left": 8}
    assert NAMES == one.describe({}).content["public"]["nutrients"]
