"""Findings of the usability trials of 2026-11-18, one test each (see `src/broadbox/spec/AGENTS.md`)."""

from broadbox.spec import (
    ReviewFacts, agreement_problems, final_evaluation_statement, framing_label, not_sure_budget, read_specification,
    review_sheet,
)
from spec_testdata import NUTRIENT, RECORDED, edited_spec, raw_config, sandbox_of


def test_the_full_framing_label_with_its_meaning():
    assert framing_label("invented_modelled", "real_names") == (
        "No physical meaning; told the real thing, with real names (invented, modelled on a real field)")
    raw = raw_config(RECORDED)
    raw["framing"] = {"origin": "invented_modelled", "context": "real_names"}
    text = review_sheet(None, sandbox_of(RECORDED, raw)).paragraph
    assert ("BroadBox's label for this framing (fixed wording): no physical meaning; told the real thing, with "
            "real names (invented, modelled on a real field). No physical meaning means the system is invented, so "
            "nothing the agent learns is a fact about the real world, even where its rules are modelled on real "
            "biology.") in text


def test_a_result_over_the_mechanism_is_compared_with_the_hidden_truth():
    three = final_evaluation_statement(sandbox_of(NUTRIENT).variants[0])[2]
    assert "It is compared with the hidden truth of this system." in three
    assert "mechanism" not in three


def test_a_sandboxs_own_evaluate_makes_no_claim_about_ties():
    lines = final_evaluation_statement(sandbox_of(NUTRIENT).variants[0])
    assert "The sandbox's own scoring code computes this result." in lines[2]
    # Line 7 names the ranking in plain words; line 8 makes no claim about how the sandbox's code treats ties in
    # the true values (creator trials of 2026-11-20 replaced "how it treats ties is set by that code").
    assert lines[6] == ("7. This task ranks final submissions by effect_error alone: two final submissions with the "
                        "same effect_error rank equal.")
    assert lines[7] == "8. Scoring is exact: the same final submission always gets the same score."
    assert "true values" not in lines[7]


def test_a_listed_set_from_a_private_file_says_how_many_what_kind_and_that_the_agent_is_told():
    raw = raw_config(RECORDED)
    raw["held_out"] = {"held_out_37C": {"mode": "listed", "kind": "new_condition", "cases": "private:held_37C.json"}}
    facts = ReviewFacts(held_out_counts={"held_out_37C": 6})
    text = review_sheet(None, sandbox_of(RECORDED, raw), facts=facts).paragraph
    assert ("Held out (cases kept back for scoring, whose true values the agent never sees): 6 cases in the set "
            "held_out_37C, each a new condition of things the agent can otherwise measure, listed by the team in "
            "private/held_37C.json; the agent is told which they are, and the requests it could make for them are "
            "refused, at no cost") in text
    assert "a number of cases" not in text


def test_one_rule_for_a_not_sure_budget():
    assert [not_sure_budget(n) for n in (240, 106, 105, 2, 1)] == [60, 27, 26, 1, 1]
    spec = edited_spec(RECORDED, "Budget: 60", "Budget: not sure")
    raw = raw_config(RECORDED)
    raw["budget"] = 27
    assert agreement_problems(spec, sandbox_of(RECORDED, raw), possible_requests=106) == []
    raw["budget"] = 26
    [p] = agreement_problems(spec, sandbox_of(RECORDED, raw), possible_requests=106)
    assert "a quarter of the 106 possible requests, 27" in p.spec_value
    raw["budget"] = 27
    text = review_sheet(spec, sandbox_of(RECORDED, raw), facts=ReviewFacts(possible_requests=106)).paragraph
    assert ("Budget: 27 experiments, a quarter of the 106 the agent could ask for, rounded to a whole number (the "
            'rule for a budget answered "not sure").') in text
    assert ('You answered "not sure" here, so BroadBox chose: Budget: 27 experiments, a quarter of the 106 the '
            "agent could ask for.") in text


def test_closing_lines_separate_not_sure_from_standard_settings():
    text = review_sheet(read_specification(NUTRIENT), sandbox_of(NUTRIENT)).paragraph
    assert 'You did not answer "not sure" anywhere.' in text
    assert ("Still at BroadBox's standard setting (its line in your specification says \"(default)\", or there is "
            "no line for it): web access off; nothing held out; a repeated request returns the earlier result free; "
            "no hints given to the agent;") in text
    assert "Options you changed from BroadBox's standard settings (your answers above are not counted here): none." in text
    assert "Defaults taken without a decision" not in text and "Web access: off." not in text
    spec = edited_spec(NUTRIENT, "Held-out cases: none (default)", "Held-out cases: none")
    assert "nothing held out" not in review_sheet(spec, sandbox_of(NUTRIENT)).paragraph


def test_the_four_terms_are_explained_once_and_kept_apart():
    text = review_sheet(read_specification(RECORDED), sandbox_of(RECORDED)).paragraph
    for words in ("an uninformed baseline (an answer made with no knowledge of the hidden system)",
                  "a scripted reference strategy (a short program with no AI model that plays the sandbox)",
                  "the reference answer (the answer the evaluation should rate best)",
                  "Held out (cases kept back for scoring, whose true values the agent never sees)"):
        assert text.count(words) == 1, words
