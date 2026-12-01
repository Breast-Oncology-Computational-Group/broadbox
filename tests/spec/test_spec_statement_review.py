"""The final-evaluation statement (4.8), the framing labels (3.4, 3.5), the review sheet (4.9) and the ready
status (15.7)."""

from broadbox.spec import (
    DESIGN_LABEL, JUDGED_LABEL, PREDICTION_LABEL, MainResultScores, NOT_MEASURED, ReviewFacts, TableSummary,
    final_evaluation_statement, framing_label, one_round_label, one_round_short, read_specification, ready_status,
    review_sheet, summary_label,
)
from spec_testdata import NUTRIENT, RECORDED, raw_config, sandbox_of

GENE_NETWORK = RECORDED.parent / "gene-network"


def recorded_variant(raw=None):
    return sandbox_of(RECORDED, raw).variants[0]


def test_statement_has_ten_numbered_lines():
    lines = final_evaluation_statement(recorded_variant())
    assert len(lines) == 10
    assert [line.split(".")[0] for line in lines] == [str(i) for i in range(1, 11)]


def test_statement_names_both_results_with_directions_and_marks_the_primary():
    lines = final_evaluation_statement(recorded_variant())
    three, four = lines[2], lines[3]
    assert "potency_rank_correlation: How well the predictions rank" in three
    assert "Higher is better" in three.split("mean_abs_error:")[0]
    assert "Lower is better" in three.split("mean_abs_error:")[1]
    assert "held_out_compounds" in three
    assert "one number for each compound" in three
    assert "potency_rank_correlation is the primary result" in four
    assert "The headline, the one result this task ranks by, is potency_rank_correlation" in four
    assert "mean_abs_error is a supporting result" in four
    assert "predictions is scored" in lines[4] and "claims is read by reviewers" in lines[4]
    assert "The truth behind the computed results is measured" in lines[5]
    assert "mean of the repeated measurements" in lines[5]
    assert lines[6] == ("7. This task ranks final submissions by potency_rank_correlation alone: two final "
                        "submissions with the same potency_rank_correlation rank equal, and mean_abs_error is shown "
                        "beside it without changing the order.")
    assert lines[7] == ("8. Scoring is exact: the same final submission always gets the same score. Tied true values "
                        "get their average rank in potency_rank_correlation.")


def test_statement_follows_the_settings():
    raw = raw_config(RECORDED)
    raw["results"][1]["role"] = "primary"
    raw["final_evaluation"] = {"seeds": 3}
    lines = final_evaluation_statement(recorded_variant(raw))
    assert "There is no headline" in lines[3]
    assert "are the primary results" in lines[3]
    assert "mean of 3 scorings" in lines[1]


def test_dry_statement_has_invented_truth():
    lines = final_evaluation_statement(sandbox_of(NUTRIENT).variants[0])
    assert "One number comes out" in lines[2]
    assert "set by the sandbox's own written rules" in lines[5]
    assert "It is compared with the hidden truth of this system." in lines[2]
    assert "mechanism" not in lines[2]
    assert "The sandbox's own scoring code computes this result." in lines[2]


def test_statement_describes_a_judged_result_from_its_rubric():
    raw = raw_config(RECORDED)
    raw["results"].append({"name": "panel_feasibility", "method": "judged", "direction": "higher", "truth": "none",
                           "meaning": "Whether the lab could run the design.", "rubric": "rubrics/panel.json"})
    rubric = {"judges": {"who": "people", "per_submission": 2}, "shown_to_agent": True,
              "questions": [{"id": "a", "text": "Could it run?"}, {"id": "b", "text": "Does it fit?"}]}
    lines = final_evaluation_statement(recorded_variant(raw), rubrics={"panel_feasibility": rubric})
    assert ("panel_feasibility: Whether the lab could run the design. Higher is better. It is judged, not computed, "
            "and has no truth to compare with: 2 people judge each submission, answering 2 questions. The agent is "
            "shown these questions.") in lines[2]
    assert "Judged: panel_feasibility" in lines[9]
    assert "none" not in lines[5]


def test_framing_labels():
    assert framing_label("real_physical", "coded_names") == "Known physical meaning; told the real thing, with coded names"
    assert framing_label("real_physical", "other_system") == "Concealed physical meaning; told it is another real system"
    assert framing_label("real_pattern", "other_system") == "No physical meaning; told it is another real system"
    assert framing_label("invented_modelled", "abstract") == (
        "No physical meaning; told it is an abstract description (invented, modelled on a real field)")
    assert summary_label("real_physical", "nothing") == "Concealed physical meaning"
    assert "draft" not in framing_label("invented", "nothing").lower()


def test_one_round_labels():
    assert one_round_label(recorded_variant()) is None
    raw = raw_config(RECORDED)
    raw["budget"] = 0
    v = recorded_variant(raw)
    assert one_round_label(v) == PREDICTION_LABEL
    assert one_round_short(v) == "prediction without sandbox feedback"
    assert DESIGN_LABEL.startswith("Design without sandbox feedback:")
    assert JUDGED_LABEL == "judged; no objective measure of discovery yet"


def test_review_sheet_without_measured_facts_says_not_measured_yet():
    sheet = review_sheet(read_specification(RECORDED), sandbox_of(RECORDED))
    text = sheet.text
    assert text.startswith("1. What should the agent discover?\n  The question, in your words: From a limited number")
    assert ("2. What system will it investigate, and what stays hidden?\n  Where the feedback comes from: recorded "
            "measurements; each experiment looks up your table (BroadBox's kind: replay).\n  What the hidden system "
            "is: a real physical system.\n  What the agent is told it is: "
            "the real thing, with coded names.\n  BroadBox's label for this framing (fixed wording): known physical "
            "meaning; told the real thing, with coded names. Known physical meaning means the system is real and the "
            "agent is told what it is") in text
    assert NOT_MEASURED in text
    assert "Budget: 60 experiments, the share of all possible requests it covers is not measured yet." in text
    assert "You said where else this exists: nowhere." in text
    assert "a well-read agent could guess" in text
    assert "Web access: off." not in text
    assert "Options you changed from BroadBox's standard settings (your answers above are not counted here): none." in text
    assert ("Options BroadBox has that your sandbox does not use: stages, versions, judged parts, prices, an experiment "
            "limit, new measurements on a repeat, give-away words, repeated scoring, a program as the answer, "
            "network for your code.") in text
    assert 'You did not answer "not sure" anywhere.' in text
    assert ("Still at BroadBox's standard setting (its line in your specification says \"(default)\", or there is "
            "no line for it): web access off; a repeated request returns the earlier result free;") in text
    assert "scripted reference strategy" in text
    assert ("How the agent's final answer is scored (the agent reads this text too):\nIn short: the answer the "
            "agent hands in is scored once, on potency rank correlation; mean abs error is shown beside it.\n1. ") \
        in text
    assert "10. " in text


def test_review_sheet_with_facts():
    facts = ReviewFacts(
        public_lists={"compound": list(range(40)), "dose": list(range(8))},
        example_request={"compound": "Compound 17", "dose": 1}, example_report={"viability": [0.4, 0.45, 0.43]},
        possible_requests=240, refused_requests=80,
        held_out_cases={"held_out_compounds": ["Compound 03", "Compound 06"]},
        scores=MainResultScores(reference_strategy=0.71, reference_strategy_name="group_mean",
                                reference_strategy_builtin=True, reference_answer=1.0, bar=0.55),
        table=TableSummary(key_counts={"compound": 40, "dose": 8}, replicates_per_condition=3,
                           combinations_never_measured=0, value_ranges={"viability": (0.02, 1.08)}, control_rows=0),
    )
    text = review_sheet(read_specification(RECORDED), sandbox_of(RECORDED), facts=facts).text
    assert "Budget: 60 experiments, a quarter of the 240 the agent could ask for." in text
    assert "the 80 requests it could make for them are refused, at no cost" in text
    assert "picked by BroadBox and listed below" in text
    assert "Held-out cases in held_out_compounds: Compound 03, Compound 06." in text
    # One raw score per line (2026-11-21: raw results are the record, and the scale with its "halfway" is gone),
    # then one bar for better than guessing (2026-11-22).
    assert ("\n  Scores on the main result, potency rank correlation, where higher is better; it can range from -1 "
            "to 1:\n"
            "    The true answer: 1.00.\n"
            "    group_mean, a short program built into BroadBox that runs the experiments sensibly, with no AI: "
            "0.71.\n"
            "    Better than guessing means scoring above 0.55: the most an answer made with no knowledge of the system "
            "reaches, even with luck.\n") in text
    assert "halfway" not in text and "scaled" not in text
    assert "The table: 40 compound values, 8 dose values, 3 replicates per condition, every combination measured, " \
           "viability from 0.02 to 1.08, no control rows." in text
    assert 'One request as the agent will see it: {"compound":"Compound 17","dose":1} returns' in text
    assert "No scripted reference strategy was written" not in text


def test_review_sheet_lists_not_sure_and_drafted_answers():
    text = (RECORDED / "SPECIFICATION.md").read_text(encoding="utf-8")
    text = text.replace("Results before the final answer: yes, after each experiment (default)",
                        "Results before the final answer: not sure")
    text = text.replace("three replicate wells.", "three replicate wells. (drafted by the assistant, confirmed)")
    from broadbox.spec import read_specification_text
    sheet = review_sheet(read_specification_text(text), sandbox_of(RECORDED)).text
    assert ('You answered "not sure" here, so BroadBox chose: Results before the final answer: yes, after each '
            "experiment.") in sheet
    assert "Answers drafted by your assistant and confirmed by you: One experiment." in sheet


def test_ready_status():
    assert ready_status(hard_failures=0, flags=2, defaults_without_decision=1) == (
        "Ready for review: 0 hard failures; 2 flags, both with notes; 1 default taken without a decision.")
    assert ready_status(hard_failures=0, flags=0) == (
        "Ready for review: 0 hard failures; 0 flags; 0 defaults taken without a decision.")
    assert ready_status(hard_failures=0, flags=2, defaults_without_decision=1, reviewer_fails=1) == (
        "Ready for review: 0 hard failures; 2 flags, both with notes; 1 reviewer fail, with a note; "
        "1 default taken without a decision.")
    assert ready_status(hard_failures=1, flags=1, flags_without_note=1) == (
        "Not ready for review: 1 hard failure; 1 flag without a note.")
    assert ready_status(hard_failures=0, flags=0, full_mode=False) == (
        "Ready for review once BroadBox's full test passes on the submitted version: after you submit, BroadBox "
        "itself runs these checks again inside a sealed copy of the sandbox.")
    assert ready_status(hard_failures=0, flags=3, defaults_without_decision=2) == (
        "Ready for review: 0 hard failures; 3 flags, all with notes; 2 defaults taken without a decision.")


def test_ready_status_with_exception_requests():
    # A hard failure with an exception request (a note the scientist confirmed) no longer blocks; the core team
    # decides on it. Without one it keeps "Not ready for review".
    assert ready_status(hard_failures=1, hard_failures_without_request=0, flags=2) == (
        "Waiting for the core team: 1 hard failure with an exception request; 2 flags, both with notes; 0 "
        "defaults taken without a decision.")
    # The counts are given in quick mode too: the core team reads them.
    assert ready_status(hard_failures=3, hard_failures_without_request=0, flags=0, full_mode=False) == (
        "Waiting for the core team: 3 hard failures, all with exception requests; 0 flags; 0 defaults taken "
        "without a decision.")
    assert ready_status(hard_failures=2, hard_failures_without_request=0, flags=1, reviewer_fails=0,
                        defaults_without_decision=1) == (
        "Waiting for the core team: 2 hard failures, both with exception requests; 1 flag, with a note; 0 reviewer "
        "fails; 1 default taken without a decision.")
    # Some without a request: the words say which still block. None with a request: the words stay as they were.
    assert ready_status(hard_failures=2, hard_failures_without_request=1, flags=0) == (
        "Not ready for review: 1 hard failure without an exception request.")
    assert ready_status(hard_failures=2, hard_failures_without_request=2, flags=0) == (
        "Not ready for review: 2 hard failures.")
    assert ready_status(hard_failures=1, flags=0) == "Not ready for review: 1 hard failure."
    # Every hard failure requested, and a flag still without a note: not ready, naming only the flag.
    assert ready_status(hard_failures=1, hard_failures_without_request=0, flags=1, flags_without_note=1) == (
        "Not ready for review: 1 flag without a note.")


def test_review_sheet_is_short_lines_under_the_six_headings():
    facts = ReviewFacts(possible_requests=240, refused_requests=80,
                        held_out_cases={"held_out_compounds": ["Compound 03", "Compound 06"]})
    sheet = review_sheet(read_specification(RECORDED), sandbox_of(RECORDED), facts=facts)
    lines = sheet.lines
    headings = [ln for ln in lines if ln[:1].isdigit()]
    assert headings == ["1. What should the agent discover?",
                        "2. What system will it investigate, and what stays hidden?",
                        "3. What experiments can it run?", "4. What should it submit?",
                        "5. How will we evaluate success?", "6. How do we know the sandbox works?"]
    assert lines[-5].startswith("Options you changed from BroadBox's standard settings (your answers above are not counted here):")
    assert lines[-4].startswith("Options BroadBox has that your sandbox does not use:")
    assert lines[-3] == 'You did not answer "not sure" anywhere.'
    assert lines[-2].startswith("Still at BroadBox's standard setting (its line in your specification says "
                                "\"(default)\", or there is no line for it): web access off;")
    assert lines[-1] == "Answers drafted by your assistant and confirmed by you: none."

    def group(n):
        start = lines.index(headings[n - 1])
        end = lines.index(headings[n]) if n < 6 else len(lines) - 5
        return lines[start + 1:end]

    assert all(ln.startswith("  ") for n in range(1, 7) for ln in group(n))
    assert "  Budget: 60 experiments, a quarter of the 240 the agent could ask for." in group(3)
    assert any(ln.startswith("  Held out (cases kept back for scoring, whose true values the agent never sees): 10 "
                             "cases") and "the 80 requests it could make for them are refused" in ln
               for ln in group(5))
    assert "  Held-out cases in held_out_compounds: Compound 03, Compound 06." in group(5)
    assert any("not measured yet" in ln for ln in group(5))
    assert any(ln.startswith("  Why the experiments are informative, in your words: drugs with the same target")
               for ln in group(6))
    assert "?." not in sheet.text
    assert sheet.held_out_lines == []
    assert sheet.text.endswith(sheet.statement[-1])


# Options the configuration reader refuses as "not available in this version" (REFERENCE.md, the list after the
# settings table): the review sheet must never offer them to a scientist.
# Prices are built since 2026-12-01.
# Stages are built since 2026-12-01 too.
NOT_BUILT_OPTIONS = ("notes on experiments", "a minimum",
                     "estimates for combinations never measured", "undetermined answers")
NOT_USED = "Options BroadBox has that your sandbox does not use: "


def test_options_not_used_lists_only_what_this_version_builds():
    examples = RECORDED.parent
    for name in ("recorded-measurements", "small-model", "gene-network", "wet-design"):
        folder = examples / name
        sandbox = sandbox_of(folder)
        for variant in sandbox.task("default").variants:
            lines = review_sheet(read_specification(folder), sandbox, variant).lines
            offered = [ln for ln in lines if ln.startswith(NOT_USED)]
            assert len(offered) == 1, (name, variant.name)
            listed = offered[0][len(NOT_USED):].rstrip(".").split(", ")
            assert not set(listed) & set(NOT_BUILT_OPTIONS), (name, variant.name, listed)


def test_options_not_used_line_lists_only_the_options_left_unused():
    # Repeated scoring and a program answer cannot go together (a program runs once per case), so a sandbox
    # using every other built option is offered only the program.
    raw = raw_config(GENE_NETWORK)       # two variants, and a repeat is a new measurement
    raw["experiment"]["limit"] = 5
    raw["giveaway_words"] = ["feedback loop"]
    raw["final_evaluation"] = {**raw.get("final_evaluation", {}), "seeds": 3}
    raw["results"].append({"name": "panel", "method": "judged", "direction": "higher",
                           "rubric": "rubrics/panel.json", "meaning": "Whether the account is sound."})
    sandbox = sandbox_of(GENE_NETWORK, raw)
    sheet = review_sheet(None, sandbox, sandbox.variants[0])
    assert [ln for ln in sheet.lines if ln.startswith(NOT_USED)] == \
        [NOT_USED + "stages, prices, a program as the answer, network for your code."]
    assert sheet.closing[0].startswith("Options you changed from BroadBox's standard settings")
    assert 'You did not answer "not sure" anywhere.' in sheet.closing


def test_line_1_says_which_answer_is_collected_as_the_box_server_does():
    one = final_evaluation_statement(recorded_variant())[0]
    assert ("collects the last answer the agent sent, whether to check_submission or to a submit that was refused, "
            "with its files as they were then, even if an earlier one was valid. If the agent sent none, BroadBox "
            "takes the files as they stand.") in one                     # decision D35
    assert "if it fails, it gets no number" in one
    assert "takes the last answer sent to check_submission" not in one


def test_the_plain_line_keeps_questions_for_the_scientist_apart_from_the_assistants_technical_points():
    # 2026-11-21: a flag is a question for the scientist or a technical point the assistant answers itself.
    from broadbox.spec import plain_status

    assert plain_status(hard_failures=0, flags=3, flags_without_note=2, flags_for_scientist=1,
                        flags_for_assistant=2, flags_without_note_for_scientist=1,
                        flags_without_note_for_assistant=1) == (
        "In plain words: 1 question from the checks still needs an answer you confirm. An answer is enough; nothing "
        "has to be fixed. 1 technical point from the checks is still open for your assistant, who fixes it or notes "
        "why it is intended. Do not submit yet.")
    assert plain_status(hard_failures=0, flags=2, flags_without_note=2, flags_for_scientist=0, flags_for_assistant=2,
                        flags_without_note_for_scientist=0, flags_without_note_for_assistant=2) == (
        "In plain words: 2 technical points from the checks are still open for your assistant, who fixes each or "
        "notes why it is intended. Do not submit yet.")
    assert plain_status(hard_failures=0, flags=2, flags_for_scientist=0, flags_for_assistant=2, full_mode=False) == (
        "In plain words: nothing found blocks submission, and the checks raised no question for you. The 2 technical "
        "points the checks raised for your assistant have their answers. After you submit, BroadBox repeats these "
        "checks itself, which needs nothing from you.")
    # Without the split, every flag is a question for the scientist, as before.
    assert plain_status(hard_failures=0, flags=1, flags_without_note=1) == (
        "In plain words: 1 question from the checks still needs an answer you confirm. An answer is enough; nothing "
        "has to be fixed. Do not submit yet.")
