"""The small-model starter example: results read from the model's report on a design (contract 10.1, 10.8,
reviewer question V16), and the review sheet's three framing properties."""

from broadbox.spec import final_evaluation_statement, review_sheet
from spec_testdata import ROOT, sandbox_of

SMALL = ROOT / "examples" / "small-model"


def variant(name="with_feedback"):
    return sandbox_of(SMALL).task().variant(name)


def test_results_from_the_report_say_where_the_number_comes_from():
    three = final_evaluation_statement(variant())[2]
    assert "hidden mechanism" not in three
    mean = three.split("mean_tm:")[1].split("best_tm:")[0]
    assert ("After the lock, the oracle scores the final design once more, and this result is the number mean_tm "
            "in that report.") in mean
    assert "It is the model's prediction, never a measurement of the real system." in mean
    assert "the number best_tm in that report" in three.split("best_tm:")[1]


def test_no_replicates_sentence_for_a_models_output():
    six = final_evaluation_statement(variant())[5]
    assert "repeated measurements" not in six
    assert "produced by a predictive model" in six
    assert "not a measurement of the real system" in six


def test_learning_wording_follows_the_budget():
    assert "learned something" in final_evaluation_statement(variant("with_feedback"))[3]
    one_shot = final_evaluation_statement(variant("one_shot"))[3]
    assert "learned" not in one_shot and "design without sandbox feedback" in one_shot


def test_review_sheet_states_the_three_framing_properties_once_each():
    sandbox = sandbox_of(SMALL)
    text = review_sheet(None, sandbox, variant()).paragraph
    assert ("\n  Where the feedback comes from: a predictive model; the model answers each experiment (BroadBox's "
            "kind: damp).\n  What the hidden system is: invented, modelled on "
            "a real field.\n  What the agent is told it is: the real thing, with coded names.\n  BroadBox's label for "
            "this framing (fixed wording): no "
            "physical meaning; told the real thing, with coded names (invented, modelled on a real field). No "
            "physical meaning means the system is invented, so nothing the agent learns is a fact about the real "
            "world, even where its rules are modelled on real biology.\n") in text
    assert "trained on real data" not in text
    assert text.count("What the hidden system is:") == 1


def test_used_for_reads_on_after_the_colon():
    five = final_evaluation_statement(variant())[4]
    assert five.startswith("5. design is scored: the model predicts the melting temperature")
