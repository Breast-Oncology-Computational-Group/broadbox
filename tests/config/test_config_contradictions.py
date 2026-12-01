"""Test H5: entries that contradict each other (contract section 5.1), each where it can be detected.

Contradictions that need another file are exposed as helpers and tested with the facts passed in.
"""

import json

import pytest
from config_testdata import find, nutrient, recorded

from broadbox.config import (
    function_problems,
    private_variants_problems,
    read_sandbox,
    read_sandbox_text,
    reference_file_problems,
    required_functions,
)


def contradictions(result):
    found = find(result, "contradiction")
    assert found, [p.to_dict() for p in result.problems]
    assert all(p.severity == "hard_failure" and p.test == "H5" for p in found)
    return found


def design_sandbox(**extra):
    data = {
        "name": "small-model", "authors": ["a"], "oracle": {"kind": "damp", "model": {
            "trained_on": "t", "heldout_accuracy": "not measured", "heldout_in_training": "no"}},
        "budget": 0,
        "experiment": {"request_schema": {"type": "object", "properties": {"seqs": {"type": "array"}},
                                          "required": ["seqs"], "additionalProperties": False}},
        "final_submission": {"fields": {"library": {"type": "request", "description": "The design."}}},
        "results": [{"name": "score", "direction": "higher", "truth": "model_generated", "meaning": "m"}],
    }
    data.update(extra)
    return data


def test_cost_function_together_with_price(write_sandbox):
    data = nutrient()
    data["experiment"]["price"] = 2
    sandbox = write_sandbox(data).sandbox
    [p] = function_problems(sandbox, {"oracle", "evaluate", "cost"})
    assert p.path == "experiment.price" and "`cost`" in p.message
    assert function_problems(sandbox, {"oracle", "evaluate"}) == []


def test_minimum_above_limit(write_sandbox):
    data = nutrient()
    data["experiment"].update(minimum=5, limit=3)
    [p] = contradictions(write_sandbox(data))
    assert p.path == "experiment.minimum" and "above `experiment.limit`" in p.message


def test_minimum_above_what_the_budget_buys(write_sandbox):
    data = nutrient()
    data["experiment"].update(minimum=5, price=2)
    [p] = contradictions(write_sandbox(data))
    assert "above the 4 experiments a budget of 8 buys at a price of 2" in p.message


def test_max_seconds_has_no_fixed_ceiling_but_must_fit_in_the_run(write_sandbox):
    # Decision D24 of 2026-11-19: an experiment may take hours; one longer than the run could never finish.
    data = nutrient()
    data["experiment"]["max_seconds"] = 7200
    data["limits"] = {"run_minutes": 180}
    assert not find(write_sandbox(data), "contradiction")
    data["limits"] = {"run_minutes": 60}
    [p] = contradictions(write_sandbox(data))
    assert p.path == "experiment.max_seconds" and "could never finish" in p.message


def test_minimum_in_a_variant_above_its_budget(write_sandbox):
    data = nutrient()
    data["variants"] = [{"name": "small", "budget": 2, "experiment": {"minimum": 3}}, {"name": "large"}]
    [p] = contradictions(write_sandbox(data))
    assert p.path == "variants[0].experiment.minimum" and "variant `small`" in p.message


def test_stage_budget_other_than_zero(write_sandbox):
    data = nutrient()
    del data["final_submission"]
    data["stages"] = [{"name": "one", "final_submission": data_fields()},
                      {"name": "two", "budget": 3, "final_submission": data_fields()}]
    [p] = contradictions(write_sandbox(data))
    assert p.path == "stages[1].budget"


def data_fields():
    return {"fields": {"effects": {"type": "values", "keys": ["public:nutrients"], "min": -1, "max": 1,
                                   "description": "d"}}}


def test_kind_none_with_budget_and_computed_result(write_sandbox):
    data = nutrient()
    data["oracle"]["kind"] = "none"
    found = contradictions(write_sandbox(data))
    assert {p.path for p in found} == {"budget", "results[0]"}


def test_kind_none_with_a_function(write_sandbox):
    data = nutrient()
    data["oracle"]["kind"] = "none"
    data["budget"] = 0
    sandbox = write_sandbox(data).sandbox
    assert required_functions(sandbox) == {}
    [p] = function_problems(sandbox, {"evaluate"})
    assert "writes no function" in p.message


def test_missing_functions_the_file_calls_for(write_sandbox):
    sandbox = write_sandbox(design_sandbox()).sandbox
    assert set(required_functions(sandbox)) == {"oracle"}
    [p] = function_problems(sandbox, set())
    assert p.path == "final_submission.fields.library.type"
    data = recorded()
    del data["results"][1]["measure"]
    sandbox = write_sandbox(data).sandbox
    needed = required_functions(sandbox)
    assert set(needed) == {"evaluate"} and "names no `measure`" in needed["evaluate"]
    data = nutrient()
    data["held_out"] = {"challenge": {"mode": "listed", "kind": "new_condition"}}
    assert "instances" in required_functions(write_sandbox(data).sandbox)


def test_public_name_in_request_schema_that_is_not_a_public_setting(write_sandbox):
    data = nutrient()
    data["experiment"]["request_schema"]["properties"]["nutrients"]["maxItems"] = "public:max_added"
    data["variants"] = [{"name": "a", "settings": {"max_added": 3}}, {"name": "b"}]
    result = write_sandbox(data)
    [p] = contradictions(result)
    assert p.path == "experiment.request_schema" and "variant `b`" in p.message
    a = result.sandbox.task().variant("a")
    assert a.experiment.request_schema["properties"]["nutrients"]["maxItems"] == 3


def test_framing_in_both_files(write_sandbox):
    data = nutrient()
    data["variants"] = [{"name": "told", "framing": {"context": "other_system"}}, {"name": "plain"}]
    sandbox = write_sandbox(data).sandbox
    [p] = private_variants_problems(sandbox, {"told": {"framing": {"origin": "invented"}}, "plain": {}})
    assert p.path == "variants[0].framing.context"
    assert private_variants_problems(sandbox, {"plain": {"framing": {"origin": "invented"}}}) == []


def test_result_name_with_other_characters(write_sandbox):
    data = nutrient()
    data["results"][0]["name"] = "effect-error"
    [p] = contradictions(write_sandbox(data))
    assert p.path == "results[0].name" and "`effect_error`" in p.message


def test_per_naming_a_column_that_is_not_a_key_column(write_sandbox):
    data = recorded()
    data["results"][0]["per"] = "viability"
    [p] = contradictions(write_sandbox(data))
    assert p.path == "results[0].per"


def test_task_that_sets_a_sandbox_entry(write_sandbox):
    data = nutrient()
    data["tasks"] = [{"name": "only", "authors": ["x"], "check_notes": [{"test": "D5", "note": "x"}]}]
    found = contradictions(write_sandbox(data))
    assert {p.path for p in found} == {"tasks[0].authors", "tasks[0].check_notes"}


def test_stage_results_after_lock_in_a_task_that_never_shows(write_sandbox):
    data = nutrient()
    del data["final_submission"]
    data["results_to_agent"] = "never"
    data["stages"] = [{"name": "one", "results_to_agent": "after_lock", "final_submission": data_fields()}]
    [p] = contradictions(write_sandbox(data))
    assert p.path == "stages[0].results_to_agent"


def test_interactive_design_without_scores_hidden_sets_or_held_out_set(write_sandbox):
    result = write_sandbox(design_sandbox(budget=30))
    [p] = contradictions(result)
    assert p.path == "budget" and "scores_hidden_sets" in p.message
    ok = write_sandbox(design_sandbox(budget=30, report={"scores_hidden_sets": True}))
    assert ok.problems == ()
    assert ok.sandbox.task().variant("default").effective["report"]["scores_hidden_sets"] is True


def test_small_model_shape_one_round_and_interactive_variants(write_sandbox):
    data = design_sandbox(budget=0, report={"scores_hidden_sets": True},
                          variants=[{"name": "one_round"}, {"name": "with_experiments", "budget": 20}],
                          final_evaluation={"seeds": 3, "reference": {
                              "kind": "best_known", "chosen": "The best of 14 strategies, chosen after scoring."}})
    result = write_sandbox(data)
    assert result.problems == ()
    one_round, interactive = result.sandbox.task().variants
    assert one_round.one_shot and not interactive.one_shot
    assert interactive.final_evaluation.reference_kind == "best_known"
    assert interactive.effective["final_evaluation"]["reference"]["chosen"].startswith("The best of 14")
    without = dict(data, report={})
    [p] = contradictions(write_sandbox(without))
    assert p.path == "variants[1].budget" and "variant `with_experiments`" in p.message


def test_report_granularity_stays_not_available(write_sandbox):
    result = write_sandbox(design_sandbox(report={"granularity": "each", "scores_hidden_sets": False}))
    [p] = result.problems
    assert p.kind == "not_available" and p.path == "report.granularity"


@pytest.mark.parametrize("oracle_kind, reference", [
    ("dry", {"kind": "true_answer"}), ("dry", {"kind": "best_known", "chosen": "The best known rule fit."}),
    ("dry", {"kind": "sample"}), ("wet", {"kind": "sample"}), ("wet", {"kind": "true_answer"}),
    ("wet", {"kind": "best_known", "chosen": "The design the lab ran last year."}),
])
def test_every_reference_kind_is_accepted(write_sandbox, oracle_kind, reference):
    data = nutrient()
    data["oracle"]["kind"] = oracle_kind
    data["final_evaluation"] = {"reference": reference}
    result = write_sandbox(data)
    assert result.problems == ()
    assert result.sandbox.task().variant("default").final_evaluation.reference_kind == reference["kind"]


def test_reference_default_per_oracle_kind_is_unchanged(write_sandbox):
    assert write_sandbox(nutrient()).sandbox.task().variant("default").final_evaluation.reference_kind == \
        "true_answer"
    data = nutrient()
    data["oracle"]["kind"] = "wet"
    assert write_sandbox(data).sandbox.task().variant("default").final_evaluation.reference_kind == "sample"


def test_best_known_needs_chosen_and_chosen_needs_best_known(write_sandbox):
    data = nutrient()
    data["final_evaluation"] = {"reference": {"kind": "best_known"}}
    [p] = write_sandbox(data).problems
    assert (p.kind, p.path) == ("missing_entry", "final_evaluation.reference.chosen")
    data["final_evaluation"] = {"reference": {"chosen": "The best of 14 strategies."}}
    [p] = write_sandbox(data).problems
    assert (p.kind, p.path) == ("contradiction", "final_evaluation.reference.chosen")
    assert "`true_answer`" in p.message


def test_reference_file_for_some_variants_only(write_sandbox, tmp_path):
    data = nutrient()
    data["variants"] = [{"name": "a"}, {"name": "b"}]
    sandbox = write_sandbox(data).sandbox
    (sandbox.folder / "private" / "a").mkdir(parents=True)
    (sandbox.folder / "private" / "a" / "reference.json").write_text("{}")
    [p] = reference_file_problems(sandbox, has_instances=False)
    assert p.path == "private/b/reference.json"
    assert reference_file_problems(sandbox, has_instances=True) == []
    (sandbox.folder / "private" / "b").mkdir()
    (sandbox.folder / "private" / "b" / "reference.json").write_text("{}")
    assert reference_file_problems(sandbox, has_instances=False) == []


def test_impute_on_a_field_with_no_finite_range(write_sandbox):
    data = nutrient()
    field = data["final_submission"]["fields"]["effects"]
    del field["max"]
    field["incomplete"] = "accept"
    result = write_sandbox(data)
    [p] = contradictions(result)
    assert p.path == "results[0].missing_cases"
    assert find(result, "not_available", "final_submission.fields.effects.incomplete")


def test_other_rules_of_the_entry_tables(write_sandbox):
    data = nutrient()
    data["results"][0]["measure"] = "rmse"
    data["oracle"]["gap_rule"] = "refuse"
    data["results"][0]["from_report"] = "growth"
    found = {p.path for p in contradictions(write_sandbox(data))}
    assert found == {"results[0].measure", "oracle.gap_rule", "results[0].from_report"}


def test_pick_without_the_replay_kit_and_secret_settings_in_listed_mode(write_sandbox):
    data = nutrient()
    data["held_out"] = {"c": {"mode": "listed", "kind": "new_world", "cases": {"pick": 3}, "strict": "report_only"}}
    found = {p.path for p in contradictions(write_sandbox(data))}
    assert found == {"held_out.c.cases", "held_out.c.strict"}


def test_contradictions_are_reported_once_and_never_raise(tmp_path):
    folder = tmp_path / "s"
    folder.mkdir()
    data = nutrient()
    data["experiment"].update(minimum=5, limit=3)
    data["variants"] = [{"name": "a"}, {"name": "b"}]
    (folder / "sandbox.json").write_text(json.dumps(data))
    result = read_sandbox(folder)
    [p] = find(result, "contradiction")
    assert "experiment.minimum" in p.message and "variant" not in p.message


def test_a_finding_for_some_variants_names_them():
    data = nutrient()
    data["variants"] = [{"name": "a", "budget": 2, "experiment": {"minimum": 3}},
                        {"name": "b", "budget": 2, "experiment": {"minimum": 3}}, {"name": "c"}]
    paths = [(p.path, p.message.endswith("(variant `a`).") or p.message.endswith("(variant `b`)."))
             for p in find(read_sandbox_text(json.dumps(data)), "contradiction")]
    assert paths == [("variants[0].experiment.minimum", True), ("variants[1].experiment.minimum", True)]


def test_a_dropped_value_does_not_cascade(write_sandbox):
    data = recorded()
    data["oracle"]["kind"] = "replya"
    result = write_sandbox(data)
    assert [p.kind for p in result.problems] == ["unknown_value"]


def test_headline_over_and_column_rules(write_sandbox):
    data = recorded()
    data["headline"] = "mean_abs_error"
    data["held_out"]["second"] = {"mode": "listed", "kind": "new_entity", "cases": {"pick": 2},
                                  "same_case": ["compound"]}
    data["oracle"]["replay"]["value_columns"].append("growth")
    result = write_sandbox(data)
    assert find(result, "invalid_value", "headline")
    assert find(result, "missing_entry", "results[0].over") and find(result, "missing_entry", "results[1].over")
    assert find(result, "missing_entry", "results[0].column")


def test_variant_only_entry_at_the_top_level_is_misplaced(write_sandbox):
    data = nutrient()
    data["withholds"] = "the hint"
    [p] = find(write_sandbox(data), "misplaced_entry")
    assert p.path == "withholds" and "variant" in p.message


def test_with_stages_the_top_level_final_submission_is_absent(write_sandbox):
    data = nutrient()
    data["stages"] = [{"name": "one", "final_submission": data_fields()}]
    [p] = contradictions(write_sandbox(data))
    assert p.path == "final_submission.fields"


def test_within_naming_a_column_that_is_not_a_key_column(write_sandbox):
    data = recorded()
    del data["results"][0]["per"]
    data["results"][0]["within"] = ["doze"]
    [p] = contradictions(write_sandbox(data))
    assert p.path == "results[0].within"
    assert "not a key column" in p.message and "Did you mean `dose`?" in p.message


def test_within_together_with_per_in_one_result(write_sandbox):
    data = recorded()
    data["results"][0]["within"] = "dose"
    [p] = contradictions(write_sandbox(data))
    assert p.path == "results[0].within"
    assert "cannot be used together" in p.message and "declare two results" in p.message


def test_within_applies_only_with_the_replay_kit(write_sandbox):
    data = nutrient()
    data["results"][0]["within"] = ["nutrients"]
    [p] = contradictions(write_sandbox(data))
    assert p.path == "results[0].within" and "only with `oracle.replay`" in p.message


def test_within_is_read_as_a_list_of_key_columns(write_sandbox):
    data = recorded()
    data["results"][0].pop("per")
    data["results"][0]["within"] = "dose"
    result = write_sandbox(data)
    assert result.ok, [p.to_dict() for p in result.problems]
    assert result.sandbox.task().variant("default").results[0].within == ("dose",)
