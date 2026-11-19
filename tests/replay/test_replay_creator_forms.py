"""Formats and messages a creator meets with the replay kit (usability trial 1: a growth table with a listed
`new_condition` set read from a private file, and its own `evaluate`)."""

import json
import sys
from pathlib import Path

import pytest

from broadbox.runtime import open_runtime
from broadbox.strategy import run_strategy

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "strategy"))
from fakebox import FakeBox

SOURCES = {"Source A": "sugar", "Source B": "sugar", "Source C": "sugar",
           "Source D": "acid", "Source E": "acid", "Source F": "acid"}
TEMPS, SALTS = [25, 30, 37], ["0.0", "0.4"]
HELD = [{"carbon_source": s, "temp_C": 37, "NaCl_M": 0.4} for s in SOURCES]


def _rate(source, temp, salt, rep):
    base = (0.3 if SOURCES[source] == "sugar" else 0.1) + 0.01 * "ABCDEF".index(source[-1])
    return round(base * (1 - abs(temp - 30) / 30) * (1 - float(salt)) + 0.002 * rep, 4)


def _config(**changes):
    config = {
        "name": "growth-test", "authors": ["T. Tester"],
        "oracle": {"kind": "replay", "replay": {
            "table": "private:growth.csv", "key_columns": ["carbon_source", "temp_C", "NaCl_M"],
            "value_columns": ["growth_rate"], "replicate_column": "replicate", "group_column": "carbon_class"}},
        "budget": 12,
        "held_out": {"hot": {"mode": "listed", "kind": "new_condition", "cases": "private:held.json",
                             "same_case": ["carbon_source", "temp_C", "NaCl_M"]}},
        "final_submission": {"fields": {"predictions": {"type": "values", "keys": ["public:hot"], "min": 0,
                                                        "max": 1, "description": "Growth rate of each case."}}},
        "results": [{"name": "mean_abs_error", "direction": "lower", "measure": "mean_abs_error",
                     "meaning": "Average error."}],
    }
    config.update(changes)
    return config


@pytest.fixture
def make_growth(tmp_path):
    counter = [0]

    def make(held=HELD, config=None, sandbox_py=None, rows=None):
        counter[0] += 1
        folder = tmp_path / f"growth{counter[0]}"
        (folder / "private").mkdir(parents=True)
        (folder / "sandbox.json").write_text(json.dumps(config or _config()))
        (folder / "private" / "growth.csv").write_text("\n".join(rows or _rows()) + "\n")
        (folder / "private" / "held.json").write_text(held if isinstance(held, str) else json.dumps(held))
        if sandbox_py:
            (folder / "sandbox.py").write_text(sandbox_py)
        return folder

    return make


def _first_case(folder):
    rt = open_runtime(folder)
    assert rt.problems == [], [p.message for p in rt.problems]
    world = rt.build_world()
    return rt, world, world.hidden["held_out"]["hot"]


def test_held_out_file_may_give_inputs_only_and_the_kit_takes_truths_from_the_table(make_growth):
    _, _, cases = _first_case(make_growth([{"input": h} for h in HELD]))
    assert cases[0]["input"] == {"carbon_source": "Source A", "temp_C": 37, "NaCl_M": 0.4}
    assert cases[0]["truth"] == {"growth_rate": [_rate("Source A", 37, "0.4", r) for r in (1, 2, 3)]}


def test_held_out_file_may_give_each_case_as_a_plain_object_of_key_values(make_growth):
    _, _, cases = _first_case(make_growth(HELD))
    assert len(cases) == 6 and cases[0]["id"] == "hot-1" and "truth" in cases[0]


@pytest.mark.parametrize("form", ["number", "list", "object"])
def test_held_out_truth_may_be_one_number_a_list_of_replicates_or_per_value_column(make_growth, form):
    truth = {"number": 0.25, "list": [0.2, 0.3], "object": {"growth_rate": 0.25}}[form]
    rt, world, cases = _first_case(make_growth([{"input": h, "truth": truth} for h in HELD]))
    expected = [0.2, 0.3] if form == "list" else [0.25]
    assert cases[0]["truth"] == {"growth_rate": expected}
    reference = rt.reference(world).answer
    assert reference == {"predictions": {c["id"]: pytest.approx(0.25) for c in cases}}
    assert rt.evaluate(world, reference).results["mean_abs_error"].value == 0.0


def test_held_out_file_that_is_a_table_is_reported_with_one_correct_case(make_growth):
    rt = open_runtime(make_growth("carbon_source,temp_C,NaCl_M\nSource A,37,0.4\n"))
    [problem] = rt.problems
    assert problem.path == "held_out.hot.cases"
    assert "is not JSON" in problem.message and "looks like a table" in problem.message
    assert 'One correct case for this sandbox: {"input": {"carbon_source": "Source A", "temp_C": 25, ' \
           '"NaCl_M": 0}, "truth": [' in problem.message


def test_held_out_file_problems_are_listed_together_in_plain_words(make_growth):
    held = [{"input": {"carbon_source": "Source Z", "temp_C": 37, "NaCl_M": 0.4}}, {"cases": 1},
            {"input": {"carbon_source": "Source A"}}, {"input": {"carbon_source": "Source A", "temp_C": 37,
                                                                 "NaCl_M": 0.4}, "truth": "high"}]
    rt = open_runtime(make_growth(held))
    [problem] = rt.problems
    message = problem.message
    assert "has 4 problems" in message
    assert "Case 1: carbon_source 'Source Z' is not a value of `carbon_source`" in message
    assert "Case 2 is not a case" in message
    assert "Case 3: `input` must give every `same_case` column; it lacks `temp_C`, `NaCl_M`" in message
    assert "Case 4: the truth must be a number" in message
    assert "One correct case for this sandbox" in message
    for internal in ("KeyError", "Decimal", "Expecting value", "Traceback"):
        assert internal not in message


def test_held_out_case_with_no_row_and_no_truth_asks_for_its_truth(make_growth):
    rows = [line for line in _rows() if not line.startswith("Source A,sugar,37,0.4")]
    rt = open_runtime(make_growth(rows=rows))
    assert "Case 1: the table has no row for it, so give its `truth`." in rt.problems[0].message


def _rows():
    lines = ["carbon_source,carbon_class,temp_C,NaCl_M,replicate,growth_rate"]
    for s, cls in SOURCES.items():
        for t in TEMPS:
            for salt in SALTS:
                for rep in (1, 2, 3):
                    lines.append(f"{s},{cls},{t},{salt},{rep},{_rate(s, t, salt, rep)}")
    return lines


def test_kit_strategies_serve_held_out_conditions_named_by_several_keys(make_growth):
    rt, world, _ = _first_case(make_growth())
    assert rt.strategy_availability() == {"global_mean": None, "group_mean": None}
    scores = {}
    for strat in rt.strategies():
        box = FakeBox(rt, world, name=strat.name)
        run = run_strategy(strat, box)
        assert run.ok, run.error
        assert box.refusals == [] and len(box.log) <= 12
        scores[strat.name] = rt.evaluate(world, box.locked).results["mean_abs_error"].value
    assert scores["group_mean"] < scores["global_mean"]


def test_strategy_availability_says_why_group_mean_does_not_apply(make_growth):
    config = _config()
    del config["oracle"]["replay"]["group_column"]
    rt = open_runtime(make_growth(config=config))
    availability = rt.strategy_availability()
    assert availability["global_mean"] is None and "no `oracle.replay.group_column`" in availability["group_mean"]
    assert [s.name for s in rt.strategies()] == ["global_mean"]


def test_group_mapping_is_keyed_by_the_column_the_group_column_groups(make_growth):
    config = _config()
    config["held_out"]["hot"]["same_case"] = ["temp_C"]
    config["held_out"]["hot"]["kind"] = "new_condition"
    held = [{"input": {"temp_C": 37}}]
    rt = open_runtime(make_growth(held=held, config=config))
    assert not [p for p in rt.problems if "group" in p.message]
    assert rt.variant.public_lists["carbon_class"] == SOURCES


def test_group_column_that_groups_no_key_column_says_what_it_is_for(make_growth):
    rows = _rows()
    rows.append("Source A,acid,25,0.0,4,0.1")
    rt = open_runtime(make_growth(rows=rows))
    [message] = [p.message for p in rt.problems if "group column" in p.message]
    assert "it groups the held-out entities" in message
    assert "Set `oracle.replay.group_column`" in message and "or remove it" in message
    assert rt.strategy_availability()["group_mean"].startswith("`carbon_class` does not give one group")


OWN_EVALUATE = """
def evaluate(hidden, submission, context):
    return {"rank_within_class": 0.5}
"""


def test_own_evaluate_beside_a_measure_is_reported_once_when_the_sandbox_opens(make_growth):
    config = _config(results=[
        {"name": "rank_within_class", "direction": "higher", "meaning": "Ranks."},
        {"name": "mean_abs_error", "direction": "lower", "measure": "mean_abs_error", "meaning": "Error."}])
    rt = open_runtime(make_growth(config=config, sandbox_py=OWN_EVALUATE))
    [problem] = [p for p in rt.problems if p.path.endswith(".measure")]
    assert problem.path == "results[1].measure"
    assert "replaces the replay kit's for every result" in problem.message
    assert "return `mean_abs_error` from your `evaluate`" in problem.message
    world = rt.build_world()
    left_out = rt.evaluate(world, {"predictions": {}}).results["mean_abs_error"]
    assert left_out.status == "evaluation_error"
    assert "returned no value for the declared result `mean_abs_error`" in left_out.reason
