"""Findings of the confirmation trials of 2026-11-19, one test each."""

from broadbox.spec import ReviewFacts, TableSummary, final_evaluation_statement, review_sheet
from spec_testdata import NUTRIENT, RECORDED, edited_spec, raw_config, sandbox_of


def test_the_not_sure_rule_is_mentioned_only_for_a_not_sure_budget():
    raw = raw_config(RECORDED)
    raw["budget"] = 27
    written = edited_spec(RECORDED, "Budget: 60", "Budget: 27")
    text = review_sheet(written, sandbox_of(RECORDED, raw), facts=ReviewFacts(possible_requests=107)).paragraph
    assert "not sure" not in text.split("You did not answer")[0].split("You answered")[0]
    assert "Budget: 27 experiments, 27 of the 107 the agent could ask for (about 25%)." in text
    not_sure = edited_spec(RECORDED, "Budget: 60", "Budget: not sure")
    text = review_sheet(not_sure, sandbox_of(RECORDED, raw), facts=ReviewFacts(possible_requests=107)).paragraph
    assert '(the rule for a budget answered "not sure")' in text


def test_a_share_below_one_percent_is_never_rounded_up_to_a_wrong_number():
    raw = raw_config(RECORDED)
    raw["budget"] = 30
    text = review_sheet(None, sandbox_of(RECORDED, raw), facts=ReviewFacts(possible_requests=5760)).paragraph
    assert "Budget: 30 experiments, 30 of the 5,760 the agent could ask for (about 0.5%)." in text
    assert "about 1%" not in text


def test_options_line_says_whose_standard_and_what_it_leaves_out():
    text = review_sheet(None, sandbox_of(NUTRIENT)).paragraph
    assert ("Options you changed from BroadBox's standard settings (your answers above are not counted here): "
            "none.") in text


def test_combinations_without_a_measurement_are_not_called_never_measured():
    facts = ReviewFacts(table=TableSummary(key_counts={"compound": 40, "dose": 8}, combinations_never_measured=3))
    text = review_sheet(None, sandbox_of(RECORDED), facts=facts).paragraph
    assert "3 combinations have no measurement in the table" in text
    assert "never measured" not in text.split("Options BroadBox has that your sandbox does not use:")[0]


def test_a_model_generated_truth_with_the_sandboxs_own_evaluate():
    raw = raw_config(NUTRIENT)
    raw["oracle"] = {"kind": "damp", "model": {"trained_on": "x", "heldout_accuracy": "y",
                                                "heldout_in_training": "no"}}
    raw["results"][0]["truth"] = "model_generated"
    three = final_evaluation_statement(sandbox_of(NUTRIENT, raw).variants[0])[2]
    assert "It is compared with the model's prediction, which is not a measurement of the real system." in three
    assert "hidden truth of this system" not in three


def test_a_result_ranked_within_groups_says_so():
    raw = raw_config(RECORDED)
    del raw["results"][0]["per"]
    raw["results"][0]["within"] = "dose"
    v = sandbox_of(RECORDED, raw).variants[0]
    assert v.result("potency_rank_correlation").within == ("dose",)
    three = final_evaluation_statement(v)[2]
    part = three.split("potency_rank_correlation:")[1].split("mean_abs_error:")[0]
    assert ("It is the Spearman rank correlation between the predicted and the true values (tied values get their "
            "average rank; 0 when either side is all one value), computed separately within each dose (the cases "
            "that share one value of dose) and then averaged over those groups; a group with too few cases to "
            "compare is left out.") in part
    assert "comparing one number for each" not in part
