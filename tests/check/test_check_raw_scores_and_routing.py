"""The changes of 2026-11-21: who answers a flag (`answered_by`, notes with `"by": "assistant"`), raw scores
everywhere a person reads, a model's answer without experiments (`baselines/no-experiments.json`, D5 part
`model_prior`), D4 not run, and C12's line on exact scoring."""

from __future__ import annotations

import json
import re
from types import SimpleNamespace

import pytest
from check_helpers import by_id, check, edit, findings

from broadbox.check.report import FOR_ASSISTANT, NEEDS_SCIENTIST, NOTE_BY_ASSISTANT, NOTE_BY_SCIENTIST, PART_2
from broadbox.check.semantic import MODEL_KIND, NO_MODEL, read_baselines
from broadbox.config import read_sandbox
from broadbox.runtime import open_runtime
from broadbox.spec.ready import ONCE_FULL

E10_NOTE = {"test": "E10", "variant": None, "note": "No word names the rule; the nutrients are letters."}


def flat(text: str) -> str:
    return " ".join(text.split())


def add_notes(folder, notes) -> None:
    text = (folder / "sandbox.json").read_text()
    (folder / "sandbox.json").write_text(text.rstrip()[:-1].rstrip() + ',\n  "check_notes": ' + json.dumps(notes)
                                         + "\n}\n")


def set_notes(folder, notes) -> None:
    data = json.loads((folder / "sandbox.json").read_text())
    data["check_notes"] = notes
    (folder / "sandbox.json").write_text(json.dumps(data, indent=2) + "\n")


def part_2(result) -> str:
    text = result.text
    return flat(text[text.index(PART_2):text.index("3. The two gates")])


# --- who answers a flag ----------------------------------------------------------------------------------------

def test_a_technical_flag_is_for_the_assistant_who_may_answer_it_with_a_note_by_the_assistant(sandbox):
    # wet-design's only flag, C10, is technical. The shipped note has no `by`: the scientist confirmed it.
    folder = sandbox("wet-design")
    result = check(folder, write=False)
    c10 = by_id(result)["C10"]
    assert c10["status"] == "flag" and c10["answered_by"] == "assistant"
    assert c10["note_by"] == "scientist" and c10["note_state"] == "answered"
    readiness = result.readiness
    assert (readiness["flags_for_scientist"], readiness["flags_for_assistant"]) == (0, 1)
    assert readiness["flags_answered_by_assistant"] == 0 and readiness["status"] == ONCE_FULL
    text = flat(result.text)
    assert "Questions for you (flags): 0. Technical flags your assistant answers: 1, answered." in text
    assert f"{NOTE_BY_SCIENTIST}: \"Yes, hold them." in text
    assert readiness["plain"] == (
        "In plain words: nothing found blocks submission, and the checks raised no question for you. The technical "
        "point the checks raised for your assistant has its answer. After you submit, BroadBox repeats these checks "
        "itself, which needs nothing from you.")
    # The same note written by the assistant still answers it, and the report and the JSON say who answered.
    data = json.loads((folder / "sandbox.json").read_text())
    data["check_notes"][0]["by"] = "assistant"
    (folder / "sandbox.json").write_text(json.dumps(data, indent=2) + "\n")
    result = check(folder, write=False)
    c10 = by_id(result)["C10"]
    assert c10["note_by"] == "assistant" and c10["note_state"] == "answered"
    assert result.readiness["flags_answered_by_assistant"] == 1 and result.readiness["status"] == ONCE_FULL
    assert f"{NOTE_BY_ASSISTANT}: \"Yes, hold them." in flat(result.text)
    # Without a note: "For the assistant" with what to do, the question kept for when it turns on the science.
    del data["check_notes"]
    (folder / "sandbox.json").write_text(json.dumps(data, indent=2) + "\n")
    result = check(folder, write=False)
    entry = part_2(result)
    assert "For the assistant: Record as this flag's note whether BroadBox should keep these scores back" in entry
    assert FOR_ASSISTANT in entry and "Ask the scientist:" not in entry
    assert "If the answer turns on the science, ask the scientist instead: \"This score can be reached" in entry
    assert "{\"test\": \"C10\", \"variant\": null, \"by\": \"assistant\", \"note\": \"...\"}" in entry
    assert result.readiness["flags_without_note_for_assistant"] == 1
    assert result.readiness["status"] == "Not ready for review: 1 flag without a note."
    assert result.readiness["plain"] == (
        "In plain words: 1 technical point from the checks is still open for your assistant, who fixes it or notes "
        "why it is intended. Do not submit yet.")
    assert "Technical flags your assistant answers: 1, not answered yet." in flat(result.text)


def test_a_note_by_the_assistant_does_not_answer_a_question_for_the_scientist(sandbox):
    folder = sandbox("nutrient-effects")
    add_notes(folder, [{**E10_NOTE, "by": "assistant"}])
    result = check(folder)
    e10 = by_id(result)["E10"]
    assert e10["answered_by"] == "scientist" and e10["note_by"] == "assistant"
    assert e10["note_state"] == "needs_scientist"
    assert result.readiness["flags_without_note"] == result.readiness["flags_without_note_for_scientist"] == 1
    assert result.readiness["status"] == "Not ready for review: 1 flag without a note."
    entry = part_2(result)
    assert "Ask the scientist: \"The agent is told something other than what your system really is." in entry
    assert f"{NOTE_BY_ASSISTANT}: \"{E10_NOTE['note']}\"" in entry and NEEDS_SCIENTIST in entry
    # Once the scientist confirms an answer, their note stands beside the flag and the assistant's is not used.
    set_notes(folder, [{**E10_NOTE, "by": "assistant"}, E10_NOTE])
    result = check(folder)
    e10 = by_id(result)["E10"]
    assert e10["note_by"] == "scientist" and e10["note_state"] == "answered"
    assert result.report["unused_notes"] == [
        "The note on E10 is not used: another note on the same test stands beside its findings."]


def test_one_test_can_carry_a_note_of_each_kind_for_parts_that_go_to_different_people(sandbox):
    # H3: a named shortcut with no strategy is technical; a choice answered "not sure" is the scientist's.
    folder = sandbox("nutrient-effects-fixed")
    edit(folder / "SPECIFICATION.md", "Shortcuts: none that I know (default)",
         "Shortcuts: an agent could guess that every nutrient helps a little.")
    edit(folder / "SPECIFICATION.md", "Results before the final answer: yes, after each experiment (default)",
         "Results before the final answer: not sure")
    shortcut = {"test": "H3", "variant": None, "by": "assistant",
                "note": "Guessing that every nutrient helps scores like any constant answer, which the table shows."}
    add_notes(folder, [shortcut])
    result = check(folder)
    h3 = {f["part"]: f for f in findings(result, "H3")}
    assert h3["shortcut"]["answered_by"] == "assistant" and h3["shortcut"]["note_state"] == "answered"
    assert h3["not_sure"]["answered_by"] == "scientist" and h3["not_sure"]["note_state"] == "needs_scientist"
    readiness = result.readiness
    assert readiness["flags_without_note_for_scientist"] == 2       # E10, and H3's question
    assert readiness["flags_without_note_for_assistant"] == 0
    set_notes(folder, [shortcut, {"test": "H3", "variant": None,
                                  "note": "Results after each experiment, as BroadBox chose."}, E10_NOTE])
    result = check(folder)
    h3 = {f["part"]: f for f in findings(result, "H3")}
    assert h3["shortcut"]["note_by"] == "assistant" and h3["not_sure"]["note_by"] == "scientist"
    assert {f["note_state"] for f in h3.values()} == {"answered"} and result.report["unused_notes"] == []
    assert result.readiness["flags_without_note"] == 0
    # H3's shortcut part is a scientific advisory (2026-11-24): counted apart, never among the assistant's flags.
    assert (result.readiness["flags_for_scientist"], result.readiness["flags_for_assistant"]) == (2, 0)
    assert result.readiness["advisory_flags"] == 1 and result.readiness["advisory_flags_without_note"] == 0
    assert "Questions for you (flags): 2, both answered. Scientific advisories (optional notes): 1, 0 without a " \
        "note." in flat(result.text)


def test_a_note_by_the_assistant_on_a_hard_failure_is_no_exception_request(sandbox):
    folder = sandbox("nutrient-effects")
    edit(folder / "SPECIFICATION.md", "Budget: 8", "Budget: 9")
    add_notes(folder, [{"test": "H1", "variant": None, "by": "assistant", "note": "9 written, 8 run."}, E10_NOTE])
    result = check(folder)
    h1 = by_id(result)["H1"]
    assert h1["status"] == "hard_failure" and h1["exception_request"] is False
    assert h1["note_state"] == "needs_scientist" and h1["note_by"] == "assistant"
    assert result.readiness["status"].startswith("Not ready for review: 1 hard failure")
    part_1 = flat(result.text[result.text.index("1. Hard failures"):result.text.index(PART_2)])
    assert "A note with \"by\": \"assistant\" is never an exception request." in part_1
    assert "This is no exception request: only the scientist can ask for an exception." in part_1


# --- raw scores --------------------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def recorded(tmp_path_factory):
    from check_helpers import copy_sandbox

    folder = copy_sandbox("recorded-measurements", tmp_path_factory.mktemp("raw"))
    return folder, check(folder, write=False)


def test_no_scaled_score_is_printed_or_reported(recorded):
    _, result = recorded
    assert "scaled" not in result.text and "halfway" not in result.text
    assert "1.00 is the reference answer" not in result.text
    assert "scaled" not in json.dumps(result.report["variants"][0]["baselines"])
    world = result.report["variants"][0]["baselines"]["potency_rank_correlation"]["worlds"][0]
    assert {s["name"]: s["score"] for s in world["strategies"]}["group_mean"] > 0.5
    assert result.report["variants"][0]["facts"]["best_reference_strategy"]["name"] == "group_mean"
    headers = [line for line in result.text.splitlines() if line.strip() == "score"]
    assert headers and all(line == " " * 52 + f"{'score':>14}" for line in headers)     # one column, raw


def test_the_review_sheet_gives_raw_lines_and_says_whether_the_short_program_beats_guessing(recorded):
    _, result = recorded
    sheet = result.report["review_sheet"]
    block = sheet[sheet.index("Scores on the main result"):sheet.index("6. How do we know")]
    lines = [line.strip() for line in block.splitlines()]
    assert lines[0] == ("Scores on the main result, potency rank correlation, where higher is better; it can range "
                        "from -1 to 1:")
    assert lines[1] == "The true answer: 1.00."
    assert re.fullmatch(r"group_mean, a short program built into BroadBox that runs the experiments sensibly, with "
                        r"no AI: 0\.\d\d\.", lines[2])
    assert re.fullmatch(r"global_mean, a shortcut \(a way to score well without learning the system\): -?0\.\d\d\.",
                        lines[3])
    assert re.fullmatch(r"Better than guessing means scoring above 0\.\d\d: the most an answer made with no "
                        r"knowledge of the system reaches, even with luck\.", lines[4])
    assert lines[-1] == "So group_mean beats guessing on this result."
    assert len(lines) == 6


def test_the_bar_on_the_sheet_is_the_one_d2_compares_with_and_part_3_says_which_row_sets_it(recorded):
    # Rehearsal of 2026-11-22: one number for chance. It is the best of every fixed uninformed answer and every
    # random family's 95th percentile, which is what "above uninformed" and D2 compare with.
    _, result = recorded
    variant = result.report["variants"][0]
    table = variant["baselines"]["potency_rank_correlation"]
    assert table["range"] == [-1, 1] and variant["baselines"]["mean_abs_error"]["range"] == [0, None]
    world = table["worlds"][0]
    d2 = by_id(result)["D2"]
    assert d2["status"] == "pass"
    marks = [v for v in d2["measured"]["p95"].values() if v is not None] + [d2["measured"]["best_fixed"]]
    assert world["bar"] == pytest.approx(max(marks))
    for s in world["strategies"]:
        assert s["above_uninformed"] == (s["score"] > world["bar"])
    sheet = result.report["review_sheet"]
    assert f"Better than guessing means scoring above {world['bar']:.2f}:" in sheet
    for gone in ("Random answers", "The best answer made with no knowledge", "one time in twenty", "Floor"):
        assert gone not in sheet
    # Part 3 says which row sets it, and what it is.
    part_3 = result.text[result.text.index("3. The two gates"):result.text.index("4. Not tested")]
    setting = [line for line in part_3.splitlines() if "sets the review sheet's bar for better than guessing" in line]
    # Which kind of random answer sets it depends on how many draws fit the time allowance.
    families = {f"uninformed, {u['words'] if u['family'] != 'reference_permuted' else 'true values permuted'}"
                for u in world["uninformed"] if u["p95"] == world["bar"]}
    assert len(setting) == 1 and re.match(r"\s+(uninformed, .+?)\s{2,}", setting[0]).group(1) in families
    assert f"95th percentile {world['bar']:.2f}, best" in setting[0]
    legend = " ".join(part_3[part_3.index("How to read the tables"):part_3.index("Gate 1")].split())
    assert ("The review sheet gives one bar for better than guessing on the main result: the best of every fixed "
            "answer's score and every kind of random answer's 95th percentile (what it reaches one time in twenty). "
            "It is what \"above uninformed\" means, and the bar test D2 uses.") in legend
    assert "the review sheet quotes" not in result.text


def test_a_one_round_variant_gives_no_verdict_since_there_are_no_experiments_to_run(sandbox):
    result = check(sandbox("small-model"), write=False)
    sheets = {v["variant"]: v["review_sheet"] for v in result.report["variants"]}
    one_shot = sheets["one_shot"][sheets["one_shot"].index("Scores on the main result"):]
    assert "one_at_a_time, a short program written for this sandbox that plays the sandbox sensibly" in one_shot
    assert "beats guessing" not in one_shot and "beat guessing on this result" not in one_shot
    assert "textbook_buffer, a shortcut (a way to score well without learning the system): 55.00." in one_shot
    feedback = sheets["with_feedback"]
    assert "one_at_a_time, a short program written for this sandbox that runs the experiments sensibly" in feedback
    assert re.search(r"So one_at_a_time (beats|does not beat) guessing on this result\.", feedback)


def test_d4_is_not_run_and_its_reach_line_is_gone(recorded):
    _, result = recorded
    d4 = by_id(result)["D4"]
    assert d4["status"] == "not_run" and "D4" in {t["id"] for t in result.report["not_run_in_this_version"]}
    assert "of the way from the floor" not in result.text and "standard target" not in result.text


def test_c12_says_once_that_exact_scoring_counts_only_an_exact_tie(recorded):
    _, result = recorded
    text = flat(result.text)
    assert ("C12 `potency_rank_correlation`: the scoring is exact, so only an exact tie counts as \"cannot "
            "separate\"; state the smallest difference that counts with `ties_within`.") in text
    assert "`mean_abs_error`: the scoring is exact" not in text          # a supporting result is not the main one
    assert by_id(result)["C12"]["status"] == "pass"


def test_c12_cannot_separate_is_worded_in_raw_numbers_and_ties_within_ends_the_exact_line(sandbox):
    folder = sandbox("nutrient-effects-fixed")
    edit(folder / "sandbox.json", '{"name": "effect_error", "direction": "lower",',
         '{"name": "effect_error", "direction": "lower", "ties_within": 5,')
    result = check(folder, write=False)
    c12 = by_id(result)["C12"]
    assert c12["status"] == "flag" and c12["part"] == "cannot_separate" and c12["answered_by"] == "scientist"
    assert re.match(r"On `effect_error`, the true answer scores 0\.000 and the best answer made with no knowledge "
                    r"\d\.\d{3}: they differ by \d\.\d{3}, no more than the 5 within which two scores count as tied, "
                    r"so the result cannot tell a good answer from a guess\.", c12["message"])
    assert c12["question"] == ("On the main score, a guess gets about the same as the true answer. Is this score the "
                               "right main evidence that an agent learned something about your system?")
    assert "the scoring is exact" not in result.text


def test_d5_is_worded_in_raw_numbers_and_keeps_the_measured_values_notes_rest_on(sandbox):
    result = check(sandbox("gene-network"), write=False)
    d5 = by_id(result, "small")["D5"]
    assert d5["status"] == "flag" and d5["answered_by"] == "scientist" and d5["note_state"] == "answered"
    assert re.search(r"On the check world of seed 1, the shortcut scores (\d\.\d\d) and the sensible program "
                     r"`pin_and_regress` (\d\.\d\d), against (-?\d\.\d\d) for the best guess: the shortcut gets "
                     r"\d\.\d\d of the \d\.\d\d that experimenting adds\.$", d5["message"])
    assert "scaled" not in d5["message"]
    # The note confirmed before 2026-11-21 recorded these values, so they stay, in the JSON only.
    assert set(d5["measured"]) == {"shortcut", "score", "above_uninformed", "scaled",
                                   "best_reference_strategy_scaled"}


# --- a model's answer without experiments ----------------------------------------------------------------------

def write_model_answer(folder, answer, name="no-experiments.json", **extra) -> None:
    (folder / "baselines").mkdir(exist_ok=True)
    (folder / "baselines" / name).write_text(json.dumps({
        "name": "what a model knows", "made_by": "the coding assistant's subagent",
        "description": "Answered from the opening message and describe only.", "kind": MODEL_KIND,
        "model": "test-model-1", "answer": answer, **extra}))


def true_answer(folder) -> dict:
    rt = open_runtime(folder)
    try:
        return rt.reference(rt.build_world(None)).answer
    finally:
        rt.close()


def test_a_model_that_knows_the_answer_without_experiments_is_a_question_for_the_scientist(sandbox):
    folder = sandbox("recorded-measurements")
    write_model_answer(folder, {**true_answer(folder), "claims": "From what I already know."})
    result = check(folder, write=False)
    model = next(f for f in findings(result, "D5") if f.get("part") == "model_prior")
    assert model["status"] == "flag" and model["answered_by"] == "scientist"
    assert model["advisory"] is True
    assert result.readiness["advisory_flags_without_note"] >= 1
    assert result.report["variants"][0]["gates"]["gate_1"]["status"] == "pass"
    assert re.fullmatch(r"A model that answered from what it already knows, with no experiments, scores 1\.00, "
                        r"against 0\.\d\d for a short program that runs the experiments\. What does the model "
                        r"already know, and what would additional experiments establish\?",
                        model["question"])
    assert re.search(r"A model's answer without experiments \(`baselines/no-experiments\.json`, from test-model-1\) "
                     r"beats random guessing on `potency_rank_correlation` and gets more than half of what "
                     r"experimenting adds\. The model's answer scores 1\.00 and the sensible program `group_mean` "
                     r"0\.\d\d, against -?0\.\d\d for the best guess", model["message"])
    assert model["measured"]["model"] == "test-model-1" and model["measured"]["compare"] == "sensible_program"
    assert "scaled" not in json.dumps(model["measured"])
    # Kept apart from the human-designed baselines everywhere.
    world = result.report["variants"][0]["baselines"]["potency_rank_correlation"]["worlds"][0]
    assert world["human_designed"] == [] and world["model_without_experiments"][0]["model"] == "test-model-1"
    assert world["model_without_experiments"][0]["score"] == 1.0
    text = flat(result.text)
    assert "a model's answer without experiments what a model knows 1.00 above uninformed" in text
    assert "Five kinds of row:" in text and "came from test-model-1" in text
    assert "what a model knows, a model's answer without experiments (from test-model-1): 1.00." in \
        result.report["review_sheet"]
    assert "an answer a person designed" not in result.report["review_sheet"]
    assert NO_MODEL not in result.report["variants"][0]["not_tested"]


def test_a_model_answer_that_does_not_beat_guessing_passes_and_none_at_all_is_said_in_part_4(sandbox, tmp_path):
    folder = sandbox("recorded-measurements")
    example = json.loads((folder / "examples" / "submission.json").read_text())
    write_model_answer(folder, example)                     # one curve for every compound: ranks nothing
    result = check(folder, write=False)
    d5 = {f.get("part"): f for f in findings(result, "D5")}
    assert by_id(result)["D5"]["status"] == "pass"
    assert result.report["variants"][0]["baselines"]["potency_rank_correlation"]["worlds"][0][
        "model_without_experiments"][0]["above_uninformed"] is False
    assert "model_prior" not in d5 or d5["model_prior"]["status"] == "pass"
    (folder / "baselines" / "no-experiments.json").unlink()
    without = check(folder, write=False)
    assert by_id(without)["D5"]["status"] == "pass" and NO_MODEL in without.report["variants"][0]["not_tested"]


def test_with_no_sensible_program_a_model_answer_is_compared_with_the_true_answer(sandbox):
    folder = sandbox("nutrient-effects-fixed")
    (folder / "strategies" / "one_at_a_time.py").unlink()
    write_model_answer(folder, json.loads((folder / "private" / "reference.json").read_text()))
    result = check(folder, write=False)
    model = next(f for f in findings(result, "D5") if f.get("part") == "model_prior")
    assert model["status"] == "flag" and model["measured"]["compare"] == "reference_answer"
    assert "against 0.00 for the true answer." in model["question"]
    assert "No reference strategy runs, so the true answer stands in for the sensible program" in model["message"]
    # D6 still counts only human-designed baselines as its other evidence.
    assert by_id(result)["D6"]["measured"]["human_designed_baselines"] == []


def test_the_baselines_folder_keeps_a_models_answer_apart_and_reads_its_variant_from_the_file_name(sandbox):
    folder = sandbox("gene-network")
    answer = json.loads((folder / "examples" / "submission.json").read_text())
    write_model_answer(folder, answer, name="no-experiments-small.json")
    write_model_answer(folder, answer, name="no-experiments.json", kind=None)
    (folder / "baselines" / "bench.json").write_text(json.dumps({
        "name": "by hand", "made_by": "A. Scientist", "description": "Drawn by hand.", "answer": answer}))
    (folder / "baselines" / "odd.json").write_text(json.dumps({
        "name": "odd", "made_by": "A. Scientist", "description": "A kind no one knows.", "kind": "machine",
        "answer": answer}))
    run = SimpleNamespace(folder=folder, sandbox=read_sandbox(folder).sandbox)
    read = {e["file"]: e for e in read_baselines(run)}
    small = read["baselines/no-experiments-small.json"]
    assert small["kind"] == "model" and small["variant"] == "small" and small["problem"] is None
    assert small["model"] == "test-model-1"
    unnamed = read["baselines/no-experiments.json"]
    assert unnamed["kind"] == "model" and "lacks `\"kind\": \"model_without_experiments\"`" in unnamed["problem"]
    assert read["baselines/bench.json"]["kind"] == "human" and read["baselines/bench.json"]["problem"] is None
    assert "`kind` can only be `model_without_experiments`" in read["baselines/odd.json"]["problem"]


# --- what pack and the counts line say -------------------------------------------------------------------------

def test_the_counts_line_and_packs_closing_line_name_the_assistants_technical_flags(tmp_path):
    from broadbox.check.report import counts_line
    from broadbox.commands.pack import what_to_do

    readiness = {"hard_failures": 0, "hard_failures_with_request": 0, "flags": 2, "flags_without_note": 1,
                 "flags_for_scientist": 1, "flags_without_note_for_scientist": 0, "flags_for_assistant": 1,
                 "flags_without_note_for_assistant": 1, "defaults_without_decision": 0,
                 "status": "Not ready for review: 1 flag without a note."}
    assert counts_line(readiness) == (
        "Problems that block submission (hard failures): 0. Questions for you (flags): 1, answered. Technical flags "
        "your assistant answers: 1, not answered yet. Lines you answered \"not sure\", left at BroadBox's standard "
        "setting: 0.")
    closing = what_to_do(readiness, SimpleNamespace(private=None))
    assert ("for each technical flag marked \"For the assistant\" without a note, fix it, or record a note with "
            "\"by\": \"assistant\" that says why it is intended") in closing
    assert "draft a note, show it to the scientist" not in closing


def test_d5s_rule_and_sentence_in_raw_numbers_in_either_direction():
    from broadbox.check.semantic import _comparison, _gain, _too_much

    # Higher is better: the shortcut gains 0.40 over the best guess, the program 0.53; half of that is 0.265.
    assert _gain(0.70, 0.30, "higher") == pytest.approx(0.40) and _too_much(0.40, 0.53, 0.5)
    assert not _too_much(0.25, 0.53, 0.5) and _too_much(0.01, None, 0.5)     # nothing to compare with: any gain
    assert _comparison("the shortcut", 0.70, 0.30, "fit", 0.83, 1.0, "the true answer", "higher") == (
        "the shortcut scores 0.70 and the sensible program `fit` 0.83, against 0.30 for the best guess: the shortcut "
        "gets 0.40 of the 0.53 that experimenting adds")
    # Lower is better (an error): gains are reductions of the error.
    assert _gain(0.10, 0.30, "lower") == pytest.approx(0.20)
    assert _comparison("the shortcut", 0.10, 0.30, None, None, 0.0, "the best answer known so far", "lower") == (
        "the shortcut scores 0.10 and the best answer known so far 0.00, against 0.30 for the best guess: the "
        "shortcut gets 0.20 of the 0.30 by which the best answer known so far beats the best guess. No reference "
        "strategy runs, so the best answer known so far stands in for the sensible program")
    assert _comparison("the model's answer", 0.5, 0.3, None, None, None, "the true answer", "higher").endswith(
        "and there is neither a sensible program nor a reference answer to compare it with")


def test_the_best_answer_made_with_no_knowledge_is_named_in_words_a_scientist_knows(sandbox):
    from broadbox.check.uninformed import Sampler

    rt = open_runtime(sandbox("recorded-measurements"))
    try:
        world = rt.build_world(None)
        sampler = Sampler(rt.variant, world.public, reference=rt.reference(world).answer)
        words = {a.name: a.words for a in sampler.prior()}
    finally:
        rt.close()
    assert words == {"prior_mean": "every case given the average of the true values",
                     "prior_median": "every case given the median of the true values"}
