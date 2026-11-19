"""The wet starter example: budget 0, a lab measures the design after the run, and a panel judges it."""

from broadbox.config import read_rubric
from broadbox.spec import final_evaluation_statement, one_round_kind, one_round_short, read_specification
from spec_testdata import ROOT, sandbox_of

WET = ROOT / "examples" / "wet-design"


def wet():
    variant = sandbox_of(WET).variants[0]
    rubric, problems = read_rubric("rubrics/wet-panel.json", WET)
    assert problems == [] and rubric is not None
    rubrics = {r.name: rubric for r in variant.results if r.method == "judged"}
    return variant, rubrics


def test_the_wet_example_reads_and_agrees():
    from broadbox.spec import agreement_problems, completeness_problems, read_hidden_notes
    spec, sandbox = read_specification(WET), sandbox_of(WET)
    assert spec.problems == []
    assert completeness_problems(spec, sandbox, hidden_notes=read_hidden_notes(WET)) == []
    assert agreement_problems(spec, sandbox) == []


def test_a_one_shot_wet_variant_is_a_design_without_sandbox_feedback():
    variant, _ = wet()
    assert one_round_kind(variant) == "design"
    assert one_round_short(variant) == "design without sandbox feedback"


def test_judged_results_are_described_as_judged_with_their_own_questions():
    variant, rubrics = wet()
    three = final_evaluation_statement(variant, rubrics=rubrics)[2]
    feas = three.split("panel_feasibility:")[1].split("panel_scientific_quality:")[0]
    quality = three.split("panel_scientific_quality:")[1]
    for part, n in ((feas, 2), (quality, 3)):
        assert "It is judged, not computed, and has no truth to compare with" in part
        assert f"2 people judge each submission, answering {n} questions." in part
        assert "The agent is shown these questions." in part
        assert "hidden mechanism" not in part and "computed from" not in part
    assert "5 questions" not in three
    measured = three.split("measured_viability:")[1].split("prediction_error:")[0]
    assert "It is computed from the lab's measurement of the design." in measured


def test_a_one_shot_primary_result_is_not_called_evidence_of_learning():
    variant, rubrics = wet()
    lines = final_evaluation_statement(variant, rubrics=rubrics)
    joined = " ".join(lines)
    assert "learned something" not in joined
    assert "measured_viability is the primary result, the main measure of the final submission." in lines[3]
    assert "design without sandbox feedback" in lines[3]
    assert "do not measure learning from the sandbox's experiments" in lines[3]


def test_truth_lists_computed_results_only_and_says_pending():
    variant, rubrics = wet()
    six = final_evaluation_statement(variant, rubrics=rubrics)[5]
    assert "The truth behind the computed results is measured." in six
    assert "and none" not in six
    assert "stay pending until the lab's results arrive" in six
    assert "The panel's judgment can arrive before the lab's measurement." in six
    assert "panel_feasibility and panel_scientific_quality are judged and have no truth" in six


def test_ties_are_mentioned_only_where_a_result_ranks():
    variant, rubrics = wet()
    seven = final_evaluation_statement(variant, rubrics=rubrics)[6]
    assert seven == ("7. The sandbox's own scoring code computes measured_viability and prediction_error, so how they "
                     "treat ties is set by that code.")
    assert "ranks" not in seven
