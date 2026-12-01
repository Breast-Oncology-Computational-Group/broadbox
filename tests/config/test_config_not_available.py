"""Entries the contract defines but version 0.1 does not build are recognised and reported with the exact
sentence of contract section 18.6, as their own problem kind."""

import json

import pytest
from config_testdata import find, nutrient, recorded

from broadbox.config import NOT_AVAILABLE, availability, entry_paths, read_sandbox_text

SENTENCE = "this entry is not available in this version"


def read(data):
    return read_sandbox_text(json.dumps(data))


def test_the_sentence_is_exact():
    assert NOT_AVAILABLE == SENTENCE


@pytest.mark.parametrize("mutate, path", [
    (lambda d: d.update(budget_advisory=True), "budget_advisory"),
    (lambda d: d["experiment"].update(minimum=1), "experiment.minimum"),
    (lambda d: d["experiment"].update(notes_schema={"type": "object"}), "experiment.notes_schema"),
    (lambda d: d["experiment"].update(request_file={"max_mib": 5}), "experiment.request_file"),
    (lambda d: d.update(repeatability={"experiments": "exact"}), "repeatability"),
    (lambda d: d.update(report={"granularity": "each"}), "report.granularity"),
    (lambda d: d.update(notebook={"entry_before_first_experiment": True}), "notebook.entry_before_first_experiment"),
    (lambda d: d.update(notebook={"entry_before_submit": "after_last_experiment"}), "notebook.entry_before_submit"),
    (lambda d: d.update(limits={"report_bytes": 1000}), "limits.report_bytes"),
    (lambda d: d.update(executor={"isolation": "per_batch"}), "executor.isolation"),
    (lambda d: d.update(never_shown=["a"]), "never_shown"),
    (lambda d: d.update(bought=["a"]), "bought"),
    (lambda d: d["final_evaluation"].update(max_minutes=5), "final_evaluation.max_minutes"),
    (lambda d: d["final_evaluation"].update(check_settings={}), "final_evaluation.check_settings"),
    (lambda d: d["final_evaluation"].update(alternatives=[{}]), "final_evaluation.alternatives"),
    (lambda d: d["final_evaluation"].update(failed_request="uninformed"), "final_evaluation.failed_request"),
    (lambda d: d["final_evaluation"].update(hardware="L40S"), "final_evaluation.hardware"),
    (lambda d: d["final_evaluation"].update(reference={"replicates": "median"}),
     "final_evaluation.reference.replicates"),
    (lambda d: d.update(evaluation_unit={"runs_per_cell": 2}), "evaluation_unit"),
    (lambda d: d.update(summary={"result": "effect_error", "combine": "mean"}), "summary"),
    (lambda d: d.update(results_to_agent="at_release"), "results_to_agent"),
    (lambda d: d.update(results_to_agent="never"), "results_to_agent"),
    (lambda d: d.update(lab_batch={}), "lab_batch"),
    (lambda d: d["results"][0].update(depends_on="x"), "results[0].depends_on"),
    (lambda d: d["results"][0].update(needs_experiments=True), "results[0].needs_experiments"),
    (lambda d: d["results"][0].update(parts={"a": 1}), "results[0].parts"),
    (lambda d: d["results"][0].update(group="g"), "results[0].group"),
    (lambda d: d["final_submission"]["fields"]["effects"].update(abstain=True),
     "final_submission.fields.effects.abstain"),
    (lambda d: d["final_submission"]["fields"]["effects"].update(incomplete="accept"),
     "final_submission.fields.effects.incomplete"),
    (lambda d: d["final_submission"]["fields"]["effects"].update(placeholders=False),
     "final_submission.fields.effects.placeholders"),
    (lambda d: d.update(held_out={"s": {"mode": "secret", "kind": "new_world", "cases": "instances"}}),
     "held_out.s.strict"),
    (lambda d: d.update(variants=[{"name": "a", "withholds": "the hint"}]), "variants[0].withholds"),
    (lambda d: d.update(variants=[{"name": "a"}, {"name": "b", "after": "a", "carries": "notebook"}]),
     "variants[1].after"),
    (lambda d: d.update(stages=[{"name": "s", "reveals": ["w"], "final_submission": {"fields": {
        "f": {"type": "text", "description": "d"}}}}]), "stages[0].reveals"),
    (lambda d: d.update(stages=[{"name": "s", "results_to_agent": "after_lock", "final_submission": {"fields": {
        "f": {"type": "text", "description": "d"}}}}]), "stages[0].results_to_agent"),
])
def test_entry_not_built_is_reported_with_the_exact_sentence(mutate, path):
    data = nutrient()
    data.setdefault("final_evaluation", {})
    mutate(data)
    result = read(data)
    found = find(result, "not_available", path)
    assert found, [p.to_dict() for p in result.problems]
    assert SENTENCE in found[0].message
    assert found[0].severity == "hard_failure"
    assert not result.ok
    assert not find(result, "unknown_entry") and not find(result, "unknown_value")


def test_built_values_of_partly_built_entries_are_accepted():
    data = nutrient()
    data["final_evaluation"] = {"hardware": "cpu", "seeds": 3, "settings": {"training": "official"},
                                "reference": {"kind": "true_answer", "replicates": "mean"}}
    data["results_to_agent"] = "after_lock"
    data["repeats"] = "fresh"
    data["web_access"] = {"reason": "To read about nutrients."}
    data["elsewhere"] = {"reports": "no", "held_out": "no", "rule": "secret"}
    data["giveaway_words"] = ["yeast"]
    data["told"] = {"hints": ["One nutrient does nothing."]}
    data["budget"] = 0
    result = read(data)
    assert result.problems == ()
    fe = result.sandbox.task().variant("default").final_evaluation
    assert fe.seeds == 3 and fe.settings == {"training": "official"}
    assert result.sandbox.task().variant("default").effective["final_evaluation"]["check_settings"] == \
        {"training": "official"}


def test_a_result_may_declare_its_range_as_low_and_high_with_null_for_an_open_end():
    # Built on 2026-11-22 so the review sheet can state a result's possible range. Contract 5.7 writes `range` as
    # `[worst, best]`; this version reads `[low, high]` (config/AGENTS.md).
    for written, read_as in (([-1, 1], (-1, 1)), ([0, None], (0, None)), ([None, 100], (None, 100))):
        data = nutrient()
        data["results"][0]["range"] = written
        result = read(data)
        assert result.problems == (), [p.to_dict() for p in result.problems]
        assert result.sandbox.task().variant("default").results[0].range == read_as
    assert read(nutrient()).sandbox.task().variant("default").results[0].range is None
    for written, kind in (([1, 0], "invalid_value"), ([None, None], "invalid_value"), ([0], "wrong_type"),
                          (["0", 1], "wrong_type"), ([True, 1], "wrong_type"), ("0 to 1", "wrong_type")):
        data = nutrient()
        data["results"][0]["range"] = written
        result = read(data)
        assert [(p.kind, p.path) for p in result.problems] == [(kind, "results[0].range")], written


def test_when_missing_worst_needs_a_bounded_worst_end():
    # Built on 2026-11-26 (physim's reward). `effect_error` is lower-is-better, so its worst end is the high end.
    data = nutrient()
    data["results"][0].update(range=[0, 2], when_missing="worst")
    result = read(data)
    assert result.problems == (), [p.to_dict() for p in result.problems]
    declared = result.sandbox.task().variant("default").results[0]
    assert declared.when_missing == "worst" and declared.worst == 2
    for written in ([0, None], [None, 2]):
        data = nutrient()
        data["results"][0].update(range=written, when_missing="worst")
        problems = [(p.kind, p.path) for p in read(data).problems]
        assert problems == ([("contradiction", "results[0].when_missing")] if written[1] is None else []), written
    data = nutrient()
    data["results"][0]["when_missing"] = "worst"
    assert [p.path for p in read(data).problems] == ["results[0].when_missing"]


def test_wet_example_entries_are_built():
    data = {
        "name": "wet-design", "authors": ["a"], "oracle": {"kind": "wet"}, "budget": 0,
        "final_submission": {"fields": {
            "design": {"type": "selection", "from": "public:candidates", "k": 3, "description": "d"},
            "predicted_outcome": {"type": "number", "description": "d"},
            "rationale": {"type": "text", "role": "reviewed", "description": "d"}}},
        "results": [{"name": "hit_rate", "direction": "higher", "meaning": "m"}],
        "final_evaluation": {"reference": {"kind": "sample"}},
    }
    result = read(data)
    assert result.problems == ()
    variant = result.sandbox.task().variant("default")
    assert variant.final_evaluation.reference_kind == "sample"
    assert variant.results[0].truth == "measured"
    assert variant.framing.context == "real_names"
    assert variant.one_shot


def test_damp_one_round_design_entries_are_built():
    data = {
        "name": "small-model", "authors": ["a"],
        "oracle": {"kind": "damp", "model": {"trained_on": "t", "heldout_accuracy": "not measured",
                                             "heldout_in_training": "unknown", "valid_range": "lengths 10 to 50"}},
        "budget": 0, "elsewhere": {"reports": "computable", "held_out": "no", "rule": "public"},
        "experiment": {"request_schema": {"type": "object", "properties": {"seqs": {
            "type": "array", "unordered": True, "items": {"type": "string"}}}, "required": ["seqs"],
            "additionalProperties": False}},
        "final_submission": {"fields": {"library": {"type": "request", "description": "d"},
                                        "notes": {"type": "json", "role": "recorded", "description": "d",
                                                  "schema": {"type": "object"}}}},
        "results": [{"name": "fitness", "direction": "higher", "truth": "model_generated", "from_report": "mean",
                     "meaning": "m", "ties_within": 0.01}],
        "final_evaluation": {"seeds": 3, "settings": {"n": 1}},
    }
    result = read(data)
    assert result.problems == ()
    variant = result.sandbox.task().variant("default")
    assert variant.report_is_evaluation
    assert variant.results[0].from_report == "mean"
    assert variant.oracle.model.out_of_range == "refuse"


def test_every_entry_has_a_built_mark():
    marks = availability()
    assert set(marks) == set(entry_paths())
    assert marks["oracle.replay"] and marks["oracle.model"] and marks["variants"] and marks["tasks"]
    assert marks["stages"] and not marks["lab_batch"]                     # stages built on 2026-12-01
    # `reveals` and `results_to_agent` inside a stage stay not available (the cases above).
    assert marks["experiment.price"] and marks["sandbox_network"]          # both built on 2026-12-01


def test_recorded_example_with_entries_not_built_still_reads():
    data = recorded()
    data["budget_advisory"] = False
    result = read(data)
    assert [p.kind for p in result.problems] == ["not_available"]
    assert result.sandbox.task().variant("default").budget == 60


def test_one_at_a_time_is_a_built_entry_that_is_false_when_it_is_not_written():
    # Decision D24 of 2026-11-19: `experiment.one_at_a_time` is a Boolean entry, false by default, that a variant
    # may override. Built with slow experiments (`tests/server/test_server_slow_experiments.py`).
    result = read(nutrient())
    assert result.problems == ()
    assert result.sandbox.task().variant("default").effective["experiment"]["one_at_a_time"] is False
    assert "experiment.one_at_a_time" in entry_paths()
    assert availability()["experiment.one_at_a_time"] is True
    data = nutrient()
    data["variants"] = [{"name": "careful", "experiment": {"one_at_a_time": True}}, {"name": "plain"}]
    result = read(data)
    assert result.problems == ()
    assert result.sandbox.task().variant("careful").experiment.one_at_a_time is True
    assert result.sandbox.task().variant("plain").experiment.one_at_a_time is False
    # Written with a value that is no Boolean, it is still this entry and never an unknown one.
    data = nutrient()
    data["experiment"]["one_at_a_time"] = "yes"
    problems = read(data).problems
    assert problems and all(p.path == "experiment.one_at_a_time" for p in problems)
    assert not [p for p in problems if p.kind == "unknown_entry"]
    # A misspelling is an unknown entry, and the reader suggests the entry.
    data = nutrient()
    data["experiment"]["one_at_time"] = True
    unknown = find(read(data), "unknown_entry", "experiment.one_at_time")
    assert unknown and unknown[0].suggestion == "one_at_a_time"
