"""Findings of the creator trials of 2026-11-20, at the level of `check`: a yeast growth table whose held-out
carbon sources were listed in a private file, and an organoid lab with a budget of 0 and judged results. The
review sheet's own sentences are tested in `tests/spec/test_spec_creator_trials.py`, and `pack` in
`tests/pack/test_pack_archives.py`."""

from __future__ import annotations

import json
import re

from check_helpers import by_id, check, edit, findings

from broadbox.check.static import placeholder_in
from broadbox.spec.ready import ONCE_FULL

NOT_YET = "NOT YET SUPPLIED: the lab adds this before submission"


def flat(text: str) -> str:
    return " ".join(text.split())


def held_to(folder, n: int) -> None:
    """Keep the first `n` cases of the yeast fixture's listed held-out set, and say so in the specification."""
    path = folder / "private" / "held_out_cases.json"
    path.write_text(json.dumps(json.loads(path.read_text())[:n], indent=1))
    edit(folder / "SPECIFICATION.md", "(35 cases;", f"({n} cases;")


# --- 2 and 3. a listed set from a private file, and which results the agent sees ----------------------------------

def test_the_sheet_counts_a_listed_set_and_names_the_results_kept_back_after_hand_in(sandbox):
    # The yeast trial: "a number of cases (not measured yet) ... listed by the team", and "the agent sees its
    # results right after it hands in its final submission" beside E18's "An agent is not shown these values".
    folder = sandbox("yeast-growth")
    held_to(folder, 6)
    result = check(folder)
    text = flat(result.text)
    assert ("Held out (cases kept back for scoring, whose true values the agent never sees): 6 cases in the set "
            "held_out_37C, each a new condition of things the agent can otherwise measure, listed by the team in "
            "private/held_out_cases.json;") in text
    assert "a number of cases" not in text
    e18 = by_id(result)["E18"]
    assert e18["measured"]["held"] == {"within_class_rank_correlation_at_37C": 6, "mean_abs_error": 6}
    assert ("the agent sees none of its results right after it hands in its final submission, because within class "
            "rank correlation at 37C and mean abs error rest on fewer than 10 cases and are kept back until BroadBox "
            "stops using those hidden answers for scoring;") in text
    assert "the agent sees its results right after" not in text


def test_with_ten_cases_or_more_the_sheet_says_the_agent_sees_its_results(sandbox):
    result = check(sandbox("yeast-growth"))                     # 35 listed cases
    text = flat(result.text)
    assert "35 cases in the set held_out_37C" in text and by_id(result)["E18"]["measured"]["held"] == {}
    assert "the agent sees its results right after it hands in its final submission;" in text
    assert "fewer than 10 cases" not in text.split("How the agent's final answer is scored")[0]


# --- 5. placeholder wording ----------------------------------------------------------------------------------------

def test_a_placeholder_in_capitals_with_its_own_words_keeps_the_sandbox_not_ready(sandbox):
    # The organoid trial: "to be filled in" was flagged, "NOT YET SUPPLIED: the lab adds this before submission"
    # was not, and the status said ready.
    folder = sandbox("wet-design")
    before = check(folder)
    assert not [f for f in findings(before, "H1") if f.get("part") == "placeholder"]
    assert before.readiness["status"] == ONCE_FULL
    public = json.loads((folder / "public.json").read_text())
    name = next(k for k, v in public.items() if isinstance(v, list) and v and isinstance(v[0], dict))
    for item in public[name]:
        item["family"] = NOT_YET
    (folder / "public.json").write_text(json.dumps(public, indent=2) + "\n")
    result = check(folder)
    flag = next(f for f in findings(result, "H1") if f.get("part") == "placeholder")
    assert flag["status"] == "flag" and flag.get("note_state") != "answered"
    assert flag["message"].startswith(f"{len(public[name])} values look like a placeholder: \"{NOT_YET}\" in "
                                      f"public.json: {name}[0].family")
    assert result.readiness["status"] == "Not ready for review: 1 flag without a note."


def test_placeholders_are_found_in_their_common_forms_and_real_answers_are_left_alone():
    found = [
        NOT_YET, "not yet supplied", "Not yet provided by the lab", "to be supplied", "To be added",
        "to be added by the lab", "to be added later", "to be filled in", "to be confirmed", "to be decided", "TBD",
        "tbd.", "TBC", "Family: TBC", "TODO", "todo: ask the PI", "fill in", "Fill in later", "[fill in]",
        "placeholder", "Placeholder: the family", "TO BE CONFIRMED", "NOT YET KNOWN", "none yet", "to come", "...",
        # In a long answer, where softer words alone are not enough:
        "The family of each of the twenty supplements is to be supplied by the lab before submission, from the "
        "freezer log.",
        "The family of each of the twenty supplements is not yet supplied; the lab keeps the records in its freezer "
        "log book.",
    ]
    for text in found:
        assert placeholder_in(text), text
    real = [
        # A hidden mechanism the scientist does not know is a valid answer (the template says so).
        "not known", "Not known; this is a lab dataset.", "The mechanism is not yet known.",
        "These combinations have not yet been measured by anyone.", "Results are not yet available publicly.",
        "four supplements, to be added together", "To be added to the medium at day 3",
        "Doses to be decided by the agent from the list", "the dose to be determined by the agent",
        "fill in the gaps of the growth curve", "Hits in this screen are to be confirmed by qPCR later in a second "
        "round of plates that the lab runs.", "The agent cannot yet measure it", "Unknown", "n/a",
        "none that I know", "the supplied medium", "a placebo arm",
    ]
    for text in real:
        assert placeholder_in(text) is None, (text, placeholder_in(text))


# --- 7. the first scored draft, before the Budget line is answered -------------------------------------------------

def test_a_blank_budget_line_gets_a_provisional_budget_and_the_sheet_says_so(sandbox):
    # The yeast trial: the first scored draft came before the Budget question. `check` said "`budget` is
    # required", the sheet said "nothing to describe", the assistant wrote `Budget: not sure` on the scientist's
    # behalf, and the flag then told her she had answered "not sure".
    folder = sandbox("yeast-growth")
    edit(folder / "SPECIFICATION.md", "\nBudget: not sure", "\nBudget: <how many experiments>")
    text = (folder / "sandbox.json").read_text()
    settings = re.sub(r'\n\s*"budget": \d+,', "", text, count=1)
    assert settings != text
    (folder / "sandbox.json").write_text(settings)

    # Step 1: no `budget` yet. One finding names the provisional number and leaves the line for the scientist.
    first = check(folder)
    hard = [f for t in first.report["tests"] for f in (t.get("findings") or [t]) if f["status"] == "hard_failure"]
    assert len(hard) == 1 and hard[0]["id"] == "H5" and hard[0]["part"] == "budget_provisional"
    assert hard[0]["message"] == (
        "The Budget line of the specification is not answered yet, and `sandbox.json` has no `budget`. Until the "
        "scientist answers, a provisional budget lets `check` describe and score the sandbox. It is a quarter of "
        "everything the agent could ask for: 27 of the 106 possible requests.")
    assert hard[0]["fix"] == (
        "Write `\"budget\": 27` in sandbox.json and run `check` again. Leave the Budget line as it is until the "
        "scientist answers it; then write the scientist's number on the Budget line and in sandbox.json.")
    assert hard[0]["measured"] == {"possible_requests": 106, "budget": 27}
    # The counts line says no line was answered "not sure"; nothing else names it.
    said = flat(first.text).replace("Lines you answered \"not sure\", left at BroadBox's standard setting: 0.", "")
    assert "`budget` is required" not in said and "not sure" not in said
    assert (folder / "sandbox.json").read_text() == settings

    # Step 2: the assistant writes what the finding says. The sandbox loads, is described and scored, and the
    # blank line stays an H1 hard failure until the scientist answers it.
    edit(folder / "sandbox.json", '"held_out": {', '"budget": 27,\n  "held_out": {')
    second = check(folder)
    text = flat(second.text)
    assert "does not load yet" not in text and by_id(second)["H5"]["status"] == "pass"
    assert ("Budget: 27 experiments, a quarter of the 106 the agent could ask for, rounded to a whole number. This is "
            "a provisional number, used until the Budget line of your specification is answered.") in text
    assert "Scores on the main result, " in text                   # the score scale is shown
    h1 = [f for f in findings(second, "H1") if f["status"] == "hard_failure"]
    assert [f["where"] for f in h1] == ["SPECIFICATION.md, line 40 (`Budget`)"]
    assert "still holds the template's prompt" in h1[0]["message"]
    assert by_id(second)["H3"]["status"] != "flag" or all(
        f.get("part") != "not_sure" for f in findings(second, "H3"))
    assert 'You did not answer "not sure" anywhere.' in text
    assert "You answered \"not sure\"" not in text and "answered `not sure`" not in text
