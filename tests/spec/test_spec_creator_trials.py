"""Findings of the creator trials of 2026-11-20 (a yeast growth table, and an organoid lab with a budget of 0 and
judged results), one test each, at the level of the specification and the review sheet. The `check` and `pack`
halves are in `tests/check/test_check_creator_trials.py` and `tests/pack/test_pack_archives.py`."""

from decimal import Decimal

from broadbox.config import read_sandbox_data
from broadbox.spec import ReviewFacts, read_specification, read_specification_text, ready_status, review_sheet
from broadbox.spec.ready import ONCE_FULL
from spec_testdata import RECORDED, ROOT, edited_spec, raw_config, sandbox_of, spec_text

WET = ROOT / "examples" / "wet-design"
WHY = ("Why the experiments are informative: drugs with the same target respond alike, so a well-chosen quarter of\n"
       "the conditions reveals patterns that carry over to unmeasured compounds.")


def closing(text: str, start: str) -> str:
    return " ".join(next(ln for ln in text.splitlines() if ln.startswith(start)).split())


# --- 2. which results the agent sees after it hands in ----------------------------------------------------------

def test_the_sheet_names_the_results_kept_back_after_hand_in_and_until_when():
    # Both trials: the sheet said "the agent sees its results right after it hands in its final submission",
    # while E18 said the results over fewer than 10 cases are kept back.
    spec, sandbox = read_specification(RECORDED), sandbox_of(RECORDED)
    every = review_sheet(spec, sandbox, facts=ReviewFacts(held_results={"potency_rank_correlation": 5,
                                                                        "mean_abs_error": 5})).paragraph
    assert ("the agent sees none of its results right after it hands in its final submission, because potency "
            "rank correlation and mean abs error rest on fewer than 10 cases and are kept back until BroadBox stops "
            "using those hidden answers for scoring;") in " ".join(every.split())
    assert "the agent sees its results right after" not in every
    one = review_sheet(spec, sandbox, facts=ReviewFacts(held_results={"mean_abs_error": 5})).paragraph
    assert ("the agent sees potency rank correlation right after it hands in its final submission, and not the other "
            "results, because mean abs error rests on fewer than 10 cases and is kept back until BroadBox stops using "
            "those hidden answers for scoring;") in " ".join(one.split())
    none = review_sheet(spec, sandbox, facts=ReviewFacts(held_results={})).paragraph
    assert "the agent sees its results right after it hands in its final submission;" in " ".join(none.split())
    # When `check` could not hand in an example, the sheet states the rule instead of a claim it cannot back.
    unknown = review_sheet(spec, sandbox).paragraph
    assert ("the agent sees its results right after it hands in its final submission (a result that rests on fewer "
            "than 10 cases is kept back until BroadBox stops using those hidden answers for scoring);") \
        in " ".join(unknown.split())


def test_a_lab_sandbox_says_its_results_wait_for_the_lab_and_the_judges():
    # The organoid trial: nothing is scored when the agent hands in. The box server shows "pending".
    text = review_sheet(read_specification(WET), sandbox_of(WET),
                        facts=ReviewFacts(held_results={"measured_viability": 4, "prediction_error": 4})).paragraph
    assert ("the agent sees none of its results right after it hands in its final submission, because measured "
            "viability and prediction error wait for the lab's measurement, and panel feasibility and panel "
            "scientific quality wait for the judges;") in " ".join(text.split())
    assert "fewer than 10 cases" not in text


def test_a_written_results_setting_is_not_listed_as_standard():
    raw = raw_config(RECORDED)
    raw["results_to_agent"] = "after_lock"
    text = review_sheet(read_specification(RECORDED), sandbox_of(RECORDED, raw)).paragraph
    assert "right after it hands in" not in text


# --- 3. a listed held-out set read from a private file -------------------------------------------------------------

def test_a_listed_set_from_a_private_file_gives_its_count_and_its_file():
    # The yeast trial: "a number of cases (not measured yet) ... listed by the team", although the five carbon
    # sources were measured and listed in private/held_out_cases.json.
    raw = raw_config(RECORDED)
    raw["held_out"] = {"held_out_sources": {"mode": "listed", "kind": "new_entity",
                                            "cases": "private:held_out_cases.json", "same_case": ["compound"]}}
    sandbox = sandbox_of(RECORDED, raw)
    text = " ".join(review_sheet(None, sandbox, facts=ReviewFacts(
        held_out_counts={"held_out_sources": 5})).paragraph.split())
    assert ("Held out (cases kept back for scoring, whose true values the agent never sees): 5 cases in the set "
            "held_out_sources, each a whole compound the agent can never measure, listed by the team in "
            "private/held_out_cases.json; the agent is told which they are, and the requests it could make for them "
            "are refused, at no cost") in text
    # Without a count the words are about the count, never "not measured".
    bare = " ".join(review_sheet(None, sandbox).paragraph.split())
    assert "Held out (cases kept back for scoring, whose true values the agent never sees): cases (how many is not " \
           "counted yet) in the set held_out_sources" in bare
    count = bare.split("Held out (")[1].split(";")[0]
    assert "not measured" not in count


# --- 4. a line still marked "(default)" ---------------------------------------------------------------------------

def test_a_line_at_its_standard_setting_is_not_called_unasked():
    # The organoid trial: hints had been asked about and still showed as "without being asked".
    text = review_sheet(read_specification(RECORDED), sandbox_of(RECORDED)).paragraph
    line = closing(text, "Still at BroadBox's standard setting")
    assert line.startswith("Still at BroadBox's standard setting (its line in your specification says \"(default)\", "
                           "or there is no line for it): web access off;")
    assert "no hints given to the agent" in line
    assert "without being asked" not in text and "never asked" not in text
    # Once the assistant removes "(default)" from an answered line, the line is not listed.
    answered = edited_spec(RECORDED, "Hints given to the agent: none (default)", "Hints given to the agent: none")
    line = closing(review_sheet(answered, sandbox_of(RECORDED)).paragraph, "Still at BroadBox's standard setting")
    assert "no hints given to the agent" not in line


# --- 6. the confirmed-draft mark in the middle of an answer -------------------------------------------------------

def test_a_confirmed_draft_mark_in_the_middle_of_an_answer_is_read_and_removed():
    # The organoid trial: the assistant put the mark right after the sentence it drafted, before the scientist's
    # own words. The reader looked for it only at the end of the answer, so the sheet showed the mark inside the
    # scientist's words and said "Answers drafted by your assistant and confirmed by you: none".
    drafted = ("Why the experiments are informative: This sandbox has no experiments, so it does not test learning "
               "from\nexperiments, and its results are labelled \"design without sandbox feedback\" (drafted by the "
               "assistant,\nconfirmed). Drugs with the same target respond alike, so a well-chosen quarter of\nthe "
               "conditions reveals patterns that carry over to unmeasured compounds.")
    spec = read_specification_text(spec_text(RECORDED).replace(WHY, drafted))
    ln = spec.line("A11")
    assert ln.drafted_mark and [d.label for d in spec.drafted] == ["Why the experiments are informative"]
    assert ln.value == ("This sandbox has no experiments, so it does not test learning from experiments, and its "
                        "results are labelled \"design without sandbox feedback\". Drugs with the same target respond "
                        "alike, so a well-chosen quarter of the conditions reveals patterns that carry over to "
                        "unmeasured compounds.")
    text = review_sheet(spec, sandbox_of(RECORDED)).paragraph
    assert "drafted by the assistant" not in text
    assert "Answers drafted by your assistant and confirmed by you: Why the experiments are informative." in text


def test_the_draft_mark_keeps_the_answers_punctuation_wherever_it_stands():
    def value(answer: str) -> str:
        spec = read_specification_text(spec_text(RECORDED).replace(WHY, "Why the experiments are informative: "
                                                                        + answer))
        ln = spec.line("A11")
        assert ln.drafted_mark, answer
        return ln.value

    mark = "(drafted by the assistant, confirmed)"
    assert value(f"A drafted sentence. {mark}. The scientist's words.") == \
        "A drafted sentence. The scientist's words."
    assert value(f"A drafted sentence. {mark} The scientist's words.") == "A drafted sentence. The scientist's words."
    assert value(f"A drafted sentence {mark}.") == "A drafted sentence."
    assert value(f"{mark} A drafted answer.") == "A drafted answer."
    assert value(f"The scientist's words.\n\n{mark} A drafted paragraph.") == \
        "The scientist's words.\n\nA drafted paragraph."
    assert value(f"A drafted answer. (Drafted by the assistant, CONFIRMED)") == "A drafted answer."
    # Without "confirmed" it is no mark: a draft the scientist has not confirmed is not counted as confirmed.
    spec = read_specification_text(spec_text(RECORDED).replace(
        WHY, "Why the experiments are informative: A drafted sentence (drafted by the assistant)."))
    assert not spec.line("A11").drafted_mark and spec.drafted == []


# --- 7. a provisional budget before the Budget line is answered ----------------------------------------------------

def test_a_provisional_budget_is_called_provisional_and_never_not_sure():
    # The yeast trial: the first scored draft came before the Budget question. The assistant wrote
    # `Budget: not sure` to get a number, and the sheet then said the scientist had answered "not sure".
    blank = edited_spec(RECORDED, "Budget: 60", "Budget: <how many experiments>")
    raw = raw_config(RECORDED)
    raw["budget"] = 27
    text = review_sheet(blank, sandbox_of(RECORDED, raw), facts=ReviewFacts(possible_requests=106)).paragraph
    assert ("Budget: 27 experiments, a quarter of the 106 the agent could ask for, rounded to a whole number. This is "
            "a provisional number, used until the Budget line of your specification is answered.") \
        in " ".join(text.split())
    assert 'You did not answer "not sure" anywhere.' in text
    assert text.count("not sure") == 1
    # An exact quarter needs no rounding words.
    raw["budget"] = 60
    exact = review_sheet(blank, sandbox_of(RECORDED, raw), facts=ReviewFacts(possible_requests=240)).paragraph
    assert ("Budget: 60 experiments, a quarter of the 240 the agent could ask for. This is a provisional number") \
        in " ".join(exact.split())
    # Once the line is answered the word goes.
    answered = review_sheet(read_specification(RECORDED), sandbox_of(RECORDED),
                            facts=ReviewFacts(possible_requests=240)).paragraph
    assert "provisional" not in answered


# --- 8. what the full test is, and who runs it --------------------------------------------------------------------

def test_the_status_without_docker_says_what_the_full_test_is_and_who_runs_it():
    # The yeast trial: the scientist asked what test, and who runs it.
    status = ready_status(hard_failures=0, flags=1, full_mode=False)
    assert status == ONCE_FULL == (
        "Ready for review once BroadBox's full test passes on the submitted version: after you submit, BroadBox "
        "itself runs these checks again inside a sealed copy of the sandbox.")
    assert ready_status(hard_failures=0, flags=1, flags_without_note=1, full_mode=False) == (
        "Not ready for review: 1 flag without a note.")


# --- the third round of creator trials (2026-11-20) ----------------------------------------------------------------

GENE = ROOT / "examples" / "gene-network"
TEMPLATE_QUESTION = ("Question: <the specific unknown: a mechanism, a rule, or something the agent should learn to "
                     "predict>")


def sheet_line(text: str, start: str) -> str:
    return " ".join(next(ln for ln in text.splitlines() if ln.strip().startswith(start)).split())


def test_a_drafted_question_is_called_drafted_and_confirmed_not_the_scientists_own_words():
    # Trial 8: the sheet said "The question, in your words:" for a Question it also listed as drafted.
    spec = edited_spec(RECORDED, "predict the dose-response of compounds it never measured?",
                       "predict the dose-response of compounds it never measured? (drafted by the assistant, "
                       "confirmed)")
    text = review_sheet(spec, sandbox_of(RECORDED)).paragraph
    assert sheet_line(text, "The question") == (
        "The question, drafted by your assistant and confirmed by you: From a limited number of measurements, can "
        "the agent learn how this cell line responds to drugs across doses, and predict the dose-response of "
        "compounds it never measured?")
    assert "in your words: From a limited" not in text
    own = review_sheet(read_specification(RECORDED), sandbox_of(RECORDED)).paragraph
    assert sheet_line(own, "The question").startswith("The question, in your words: From a limited number")
    # The same holds for the other line the sheet quotes.
    assert sheet_line(own, "Why the experiments").startswith("Why the experiments are informative, in your words:")
    why = edited_spec(RECORDED, "carry over to unmeasured compounds.",
                      "carry over to unmeasured compounds. (drafted by the assistant, confirmed)")
    assert sheet_line(review_sheet(why, sandbox_of(RECORDED)).paragraph, "Why the experiments").startswith(
        "Why the experiments are informative, drafted by your assistant and confirmed by you: drugs with the same")


def test_a_question_still_holding_the_template_prompt_is_not_answered_yet():
    # Trial 10: with SPECIFICATION.md present and its Question line still the template's, the sheet said "not
    # given, because no specification was read".
    text = spec_text(RECORDED).replace(
        "Question: From a limited number of measurements, can the agent learn how this cell line responds to drugs\n"
        "across doses, and predict the dose-response of compounds it never measured?", TEMPLATE_QUESTION)
    sheet = review_sheet(read_specification_text(text), sandbox_of(RECORDED)).paragraph
    assert sheet_line(sheet, "The question") == (
        "The question: not answered yet. The \"Question\" line of the specification still holds the template's "
        "prompt, the text in angle brackets.")
    assert "no specification was read" not in sheet
    missing = review_sheet(read_specification_text(text.replace(TEMPLATE_QUESTION + "\n", "")),
                           sandbox_of(RECORDED)).paragraph
    assert sheet_line(missing, "The question") == ("The question: not answered yet. The specification has no "
                                                   "\"Question\" line.")
    # Without any specification the old sentence is still the true one.
    none = review_sheet(None, sandbox_of(RECORDED)).paragraph
    assert sheet_line(none, "The question") == "The question: not given, because no specification was read."


def test_drafted_answers_are_listed_once_for_the_variant_they_belong_to():
    # Trial 10: "Answers drafted by your assistant and confirmed by you: The system, The system".
    text = spec_text(GENE).replace(
        "The system: a simulated network of genes named G1 to G6 in the small version and G1 to G9 in the large one.\n"
        "Each gene's level runs from 0 (off) to 1 (fully on) and depends on the levels of the genes that regulate it.\n"
        "Left alone, the network settles at rest. Every measurement carries a little random noise, so the same\n"
        "experiment run twice gives slightly different numbers.",
        "The system (small): six simulated genes (drafted by the assistant, confirmed).\n"
        "The system (large): nine simulated genes (drafted by the assistant, confirmed).")
    spec = read_specification_text(text)
    sandbox = sandbox_of(GENE)
    for variant in sandbox.variants:
        sheet = review_sheet(spec, sandbox, variant).paragraph
        assert sheet_line(sheet, "Answers drafted") == "Answers drafted by your assistant and confirmed by you: " \
                                                       "The system."


def test_the_sheet_gives_one_bar_for_better_than_guessing_and_the_result_s_range():
    # Rehearsal of 2026-11-22: one result met four numbers for chance (the best answer made with no knowledge
    # 0.00, a floor of 0.03, and a bar for each kind of random answer, 0.33 and 0.34), and never its range. The
    # sheet now gives one bar and the range; the rest is in part 3 of `check`'s report, for the assistant.
    from broadbox.spec import MainResultScores

    scores = MainResultScores(reference_answer=1.0, bar=0.34, reference_strategy=0.71,
                              reference_strategy_name="group_mean", reference_strategy_builtin=True,
                              beats_guessing=True)
    text = review_sheet(read_specification(RECORDED), sandbox_of(RECORDED),
                        facts=ReviewFacts(scores=scores)).paragraph
    assert sheet_line(text, "Scores on the main result") == (
        "Scores on the main result, potency rank correlation, where higher is better; it can range from -1 to 1:")
    assert sheet_line(text, "Better than guessing") == (
        "Better than guessing means scoring above 0.34: the most an answer made with no knowledge of the system "
        "reaches, even with luck.")
    lines = [ln.strip() for ln in text.splitlines()]
    assert lines.index(sheet_line(text, "Better than guessing")) + 1 == \
        lines.index("So group_mean beats guessing on this result.")
    for gone in ("Random answers", "on average", "one time in twenty", "The best answer made with no knowledge",
                 "floor"):
        assert gone not in text
    assert sheet_line(text, "Results") == ("Results: potency rank correlation (main, higher is better; it can range "
                                           "from -1 to 1) and mean abs error (lower is better; it can be 0 or more).")


def test_the_bar_is_below_where_lower_is_better_and_named_by_knowledge_with_a_budget_of_0():
    from broadbox.spec import MainResultScores

    data = raw_config(RECORDED)
    data["results"] = [dict(r, role="primary" if r["name"] == "mean_abs_error" else "supporting")
                       for r in data["results"]]
    lower = sandbox_of(RECORDED, data)
    text = review_sheet(read_specification(RECORDED), lower, facts=ReviewFacts(
        scores=MainResultScores(reference_answer=0.0, bar=0.23))).paragraph
    assert sheet_line(text, "Scores on the main result") == (
        "Scores on the main result, mean abs error, where lower is better; it can be 0 or more:")
    assert sheet_line(text, "Better than guessing") == (
        "Better than guessing means scoring below 0.23: the most an answer made with no knowledge of the system "
        "reaches, even with luck.")
    data["budget"] = 0
    one_round = sandbox_of(RECORDED, data)
    text = review_sheet(None, one_round, facts=ReviewFacts(scores=MainResultScores(reference_answer=0.0,
                                                                                   bar=0.23))).paragraph
    assert sheet_line(text, "Better than guessing") == (
        "Better than guessing means scoring below 0.23: the most an answer made with no knowledge of the system "
        "reaches, even with luck.")


def test_a_result_s_range_comes_from_its_declaration_else_from_the_kit_s_measure():
    from broadbox.spec import range_words, result_range

    data = raw_config(GENE)
    for r in data["results"]:
        r.pop("range", None)
    text = review_sheet(read_specification(GENE), sandbox_of(GENE, data)).paragraph
    assert sheet_line(text, "Results") == (
        "Results: wiring correlation (main, higher is better; its possible range is not stated) and direct over "
        "indirect (higher is better; its possible range is not stated).")
    data["results"][0]["range"] = [-1, 1]
    data["results"][1]["range"] = [0, None]
    declared = read_sandbox_data(data, GENE)
    assert declared.problems == ()
    results = declared.sandbox.variants[0].results
    assert [result_range(r) for r in results] == [(-1, 1), (0, None)]
    text = review_sheet(read_specification(GENE), declared.sandbox).paragraph
    assert sheet_line(text, "Results") == (
        "Results: wiring correlation (main, higher is better; it can range from -1 to 1) and direct over indirect "
        "(higher is better; it can be 0 or more).")
    # A declared range wins over the kit's measure, as a stated `ties_within` wins over the computed tie width.
    recorded = raw_config(RECORDED)
    recorded["results"][0]["range"] = [0, 1]
    first = sandbox_of(RECORDED, recorded).variants[0].results[0]
    assert first.measure == "rank_correlation" and result_range(first) == (0, 1)
    assert range_words((None, Decimal("37.5"))) == "it can be 37.5 or less"
    assert range_words(None) == "its possible range is not stated"


def test_results_kept_back_in_a_sandbox_that_draws_its_system_for_each_run_wait_for_the_round_to_end():
    text = review_sheet(read_specification(GENE), sandbox_of(GENE),
                        facts=ReviewFacts(held_results={"wiring_correlation": 4, "direct_over_indirect": 4},
                                          held_per_round=True)).paragraph
    assert ("because wiring correlation and direct over indirect rest on fewer than 10 compared values and are kept "
            "back until the submission round ends, since everyone who enters a round plays the same hidden "
            "systems") in " ".join(text.split())
    assert "until BroadBox stops using" not in text
