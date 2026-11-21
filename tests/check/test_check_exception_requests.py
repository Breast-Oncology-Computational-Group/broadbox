"""Exception requests on hard failures, and two hard failures that became flags (decision of 2026-11-20).

`check` is code that reasons over nothing, so it may fail a sound sandbox that is outside what it foresaw. A note
in `check_notes` on a hard failure is an exception request: the scientist confirmed that `check` is wrong for this
sandbox, and the core team decides. The request never changes a status, and `check` still exits with 1.
"""

from __future__ import annotations

import json

from check_helpers import by_id, check, edit

from broadbox.check.notes import _measured
from broadbox.check.report import PART_2
from broadbox.check.outcome import FLAG, HARD_FAILURE, Finding
from broadbox.spec.ready import WAITING

H1_REQUEST = {"test": "H1", "variant": None, "note": "The scientist wants 9 written and 8 run; check cannot know."}
E10_NOTE = {"test": "E10", "variant": None, "note": "No word names the rule; the nutrients are letters."}


def add_notes(folder, notes) -> None:
    text = (folder / "sandbox.json").read_text()
    (folder / "sandbox.json").write_text(text.rstrip()[:-1].rstrip() + ',\n  "check_notes": ' + json.dumps(notes)
                                         + "\n}\n")


def notes_of(folder) -> list:
    return json.loads((folder / "sandbox.json").read_text())["check_notes"]


def flat(text: str) -> str:
    return " ".join(text.split())


def part_1(result) -> str:
    text = result.text
    return flat(text[text.index("1. Hard failures"):text.index(PART_2)])


def budget_disagrees(sandbox):
    folder = sandbox("nutrient-effects")
    edit(folder / "SPECIFICATION.md", "Budget: 8", "Budget: 9")
    return folder


# --- the request ----------------------------------------------------------------------------------------------------

def test_a_hard_failure_without_a_request_says_so_and_keeps_not_ready(sandbox):
    folder = budget_disagrees(sandbox)
    add_notes(folder, [E10_NOTE])
    result = check(folder)
    h1 = by_id(result)["H1"]
    assert h1["status"] == "hard_failure" and h1["exception_request"] is False and "note" not in h1
    printed = part_1(result)
    assert printed.startswith("1. Hard failures: fix each one, or ask the core team for an exception A hard failure "
                              "blocks submission until it is fixed or has an exception request. Fix it if you can. "
                              "If `check` is wrong for this sandbox, or met a case it did not foresee, draft a note "
                              "that says why, show it to the scientist, and record it only once they confirm it, in "
                              "`check_notes` of `sandbox.json` as {\"test\": \"<id>\", \"variant\": null, \"note\": "
                              "\"...\"}. That note is the exception request. The core team then decides on it, "
                              "before it reviews the sandbox.")
    assert "No exception requested." in printed
    counts, readiness = result.report["counts"], result.readiness
    assert counts["hard_failures_without_request"] == 1 and counts["hard_failures_with_request"] == 0
    assert readiness["hard_failures_without_request"] == 1 and readiness["hard_failures_with_request"] == 0
    assert readiness["status"] == "Not ready for review: 1 hard failure."
    assert readiness["plain"] == (
        "In plain words: 1 problem blocks submission. Your assistant fixes what it can; where BroadBox's test does "
        "not fit your sandbox, it drafts a request for an exception for you to confirm. Do not submit yet.")
    assert "Problems that block submission (hard failures): 1. Questions" in flat(result.text)
    assert result.exit_code == 1


def test_a_note_on_a_hard_failure_is_an_exception_request_and_the_status_waits_for_the_core_team(sandbox):
    folder = budget_disagrees(sandbox)
    add_notes(folder, [H1_REQUEST, E10_NOTE])
    result = check(folder)
    h1 = by_id(result)["H1"]
    assert h1["status"] == "hard_failure" and h1["severity"] == "hard_failure"     # a request changes no status
    assert h1["exception_request"] is True and h1["note"] == H1_REQUEST["note"] and h1["note_state"] == "answered"
    assert f"Exception requested: \"{H1_REQUEST['note']}\"" in part_1(result)
    counts, readiness = result.report["counts"], result.readiness
    assert counts["hard_failure"] == 1 and counts["hard_failures_with_request"] == 1
    assert counts["hard_failures_without_request"] == 0 and readiness["hard_failures_with_request"] == 1
    assert readiness["status"] == (f"{WAITING}: 1 hard failure with an exception request; 1 flag, with a note; 0 "
                                   "defaults taken without a decision.")
    assert readiness["plain"] == (
        "In plain words: 1 problem would normally block submission, but it has your request for an exception, "
        "saying why BroadBox's test does not fit this sandbox. You can submit; the core team decides on the request "
        "before it reviews the sandbox. After you submit, BroadBox also repeats these checks itself, which needs "
        "nothing from you.")
    text = flat(result.text)
    assert text.endswith(readiness["status"] + " " + readiness["plain"])
    assert "Problems that block submission (hard failures): 1, with a request for an exception." in text
    assert result.exit_code == 1                     # `check` exits with 1 on any hard failure, requested or not
    # `check` wrote the request's part and place as its `measured`, with no line number.
    assert notes_of(folder)[0]["measured"] == {"where": "SPECIFICATION.md (`Budget`); sandbox.json: budget"}
    assert any("A noted flag or hard failure is shown as new again" in line for line in result.report["written_by_check"])


def test_a_request_still_holds_when_lines_move_and_counts_as_none_when_its_failure_moves(sandbox):
    folder = budget_disagrees(sandbox)
    add_notes(folder, [H1_REQUEST, E10_NOTE])
    check(folder)
    # Lines added above the Budget line move it; the request is about the same line.
    text = (folder / "SPECIFICATION.md").read_text()
    (folder / "SPECIFICATION.md").write_text("\n\n" + text)
    moved = check(folder)
    assert by_id(moved)["H1"]["note_state"] == "answered" and moved.readiness["status"].startswith(WAITING)
    # The budget is now fixed and another line fails: the request was confirmed for something else.
    (folder / "SPECIFICATION.md").write_text(text.replace("Budget: 9", "Budget: 8")[
        :text.index("Why the experiments are informative")])
    other = check(folder)
    h1 = by_id(other)["H1"]
    assert h1["status"] == "hard_failure" and h1["note_state"] == "changed" and h1["exception_request"] is False
    assert other.report["counts"]["hard_failures_without_request"] == 1
    assert other.readiness["status"] == "Not ready for review: 1 hard failure."
    printed = part_1(other)
    assert f"Exception requested: \"{H1_REQUEST['note']}\"" in printed
    assert ("This hard failure changed since the request was written, so the request counts as none. Show the "
            "scientist the hard failure again, update the note if they still ask for the exception, and delete the "
            "note's `measured` entry in `sandbox.json`; `check` writes it again.") in printed
    assert notes_of(folder)[0]["measured"]["where"] == "SPECIFICATION.md (`Budget`); sandbox.json: budget"


def test_only_hard_failures_without_a_request_are_named_when_some_have_one(sandbox):
    folder = budget_disagrees(sandbox)
    (folder / "instructions.md").write_text("Find what each nutrient does. You have {{bugdet}} experiments.\n")
    add_notes(folder, [H1_REQUEST, E10_NOTE])
    result = check(folder)
    assert by_id(result)["B6"]["status"] == "hard_failure" and by_id(result)["B6"]["exception_request"] is False
    assert result.report["counts"]["hard_failures_with_request"] == 1
    assert result.report["counts"]["hard_failures_without_request"] == 1
    assert result.readiness["status"] == "Not ready for review: 1 hard failure without an exception request."
    assert "Problems that block submission (hard failures): 2, 1 with a request for an exception." \
        in flat(result.text)


def test_a_note_that_matches_nothing_is_reported_and_a_reviewers_note_is_left_alone(sandbox):
    folder = budget_disagrees(sandbox)
    add_notes(folder, [H1_REQUEST, E10_NOTE, {"test": "A3", "variant": None, "note": "The oracle is slow."},
                       {"test": "V4", "variant": None, "note": "A note on a reviewer's question."}])
    result = check(folder)
    assert result.report["unused_notes"] == ["The note on A3 matches no flag or hard failure of this run."]
    assert "The note on A3 matches no flag or hard failure of this run." in result.text
    assert "measured" not in notes_of(folder)[2] and "measured" not in notes_of(folder)[3]


def test_a_settings_file_that_does_not_load_holds_no_request(sandbox):
    # A note with no words is the reader's own hard failure (H5), so `sandbox.json` does not load, and nothing
    # in it is read as a request: not the empty note, and not a note on H5 itself.
    folder = budget_disagrees(sandbox)
    add_notes(folder, [{"test": "H1", "variant": None, "note": "  "},
                       {"test": "H5", "variant": None, "note": "Please accept this file as it is."}])
    result = check(folder)
    h5 = by_id(result)["H5"]
    assert h5["status"] == "hard_failure" and h5["exception_request"] is False and "check_notes" in h5["where"]
    assert result.readiness["hard_failures_with_request"] == 0
    assert result.readiness["status"].startswith("Not ready for review")
    assert all("measured" not in note for note in notes_of(folder))
    printed = part_1(result)
    assert ("A hard failure blocks submission until it is fixed or has an exception request. `sandbox.json` does not "
            "load yet, so `check` cannot read an exception request from it: fix what stops it loading first.") in printed
    assert "exception requested" not in printed.lower() and "That note is the exception request" not in printed


def test_a_hard_failure_records_its_place_and_a_flag_its_measured_values():
    # A hard failure often measures counts that grow with the number of check worlds (3 in quick mode, 5 in full
    # mode, which `pack` runs with Docker): a request confirmed after a quick run must still hold in full mode.
    quick = Finding("A3", HARD_FAILURE, HARD_FAILURE, where="sandbox.py: oracle", measured={"worlds": 3, "failed": 4})
    full = Finding("A3", HARD_FAILURE, HARD_FAILURE, where="sandbox.py: oracle", measured={"worlds": 5, "failed": 7})
    assert _measured(quick) == _measured(full) == {"where": "sandbox.py: oracle"}
    placed = Finding("E3", HARD_FAILURE, HARD_FAILURE, part="never_shown", where="notes.md, near line 12")
    assert _measured(placed) == {"part": "never_shown", "where": "notes.md"}
    flag = Finding("E10", FLAG, FLAG, part="empty_list", where="sandbox.json: giveaway_words",
                   measured={"framing": "No physical meaning", "giveaway_words": 0})
    assert _measured(flag) == {"framing": "No physical meaning", "giveaway_words": 0}


# --- E16 and B8 are flags --------------------------------------------------------------------------------------------

def test_web_access_with_results_found_elsewhere_is_a_flag_with_a_question(sandbox):
    folder = sandbox("small-model")
    edit(folder / "sandbox.json", '"report": {"scores_hidden_sets": true},',
         '"report": {"scores_hidden_sets": true},\n  "web_access": {"reason": "to read about buffers"},')
    result = check(folder)
    e16 = by_id(result, "with_feedback")["E16"]
    assert e16["status"] == "flag" and e16["severity"] == "flag"
    assert e16["question"] == ("The agent can use the web, and what an experiment returns can be found or worked "
                               "out elsewhere, from published results or a known model. Is it intended that the "
                               "agent may look results up instead of running the experiments?")
    assert "record that in this flag's note" in e16["fix"]
    assert e16["measured"] == {"web_access": True, "elsewhere.reports": "computable"}
    assert "hard_failure" not in {t["status"] for v in result.report["variants"] for t in v["tests"]}
    assert result.exit_code == 0


def test_a_field_named_drug_release_is_a_flag_with_a_question_and_never_blocks(sandbox):
    folder = sandbox("nutrient-effects")
    edit(folder / "sandbox.json", '"description": "The effect of each nutrient on growth, from hinders to helps."\n',
         '"description": "The effect of each nutrient on growth, from hinders to helps."\n      },\n'
         '      "drug_release": {"type": "text", "role": "reviewed", "required": false, '
         '"description": "How the supplement is released into the medium."\n')
    result = check(folder)
    b8 = by_id(result)["B8"]
    assert b8["status"] == "flag" and b8["part"] == "consent_field" and b8["measured"] == {"field": "drug_release"}
    assert b8["question"] == ("One part of the final answer has a name that sounds like publishing, visibility, "
                              "release or consent. BroadBox settles those when a run starts, so an answer never asks "
                              "for them. Does this part mean something else, such as how a drug is released?")
    assert "keep it and record that in this flag's note" in b8["fix"]
    assert result.exit_code == 0 and result.report["counts"]["hard_failure"] == 0
    flags = flat(result.text[result.text.index(PART_2):])
    # A technical flag since 2026-11-21: for the assistant, with the question kept for when it turns on the science.
    assert "B8 No final-submission field" in flags and "For the assistant: " in flags
    assert "ask the scientist instead: \"One part of the final answer" in flags
