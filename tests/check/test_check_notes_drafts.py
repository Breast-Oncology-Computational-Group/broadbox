"""Notes on flags (contract 13.8), and what `check` drafts for the creator (5.4, 12.4, 15.3 step 3)."""

from __future__ import annotations

import json

from check_helpers import by_id, check, edit

from broadbox.check import run_check
from broadbox.check.drafts import schema_of
from broadbox.check.jsonedit import insert_member, locate
from broadbox.spec.ready import ONCE_FULL

E10_NOTE = {"test": "E10", "variant": None, "note": "No word names the rule; the nutrients are letters."}


def add_notes(folder, notes) -> None:
    text = (folder / "sandbox.json").read_text()
    body = text.rstrip()[:-1].rstrip() + ',\n  "check_notes": ' + json.dumps(notes) + "\n}\n"
    (folder / "sandbox.json").write_text(body)


def notes_of(folder) -> list:
    return json.loads((folder / "sandbox.json").read_text())["check_notes"]


# --- notes --------------------------------------------------------------------------------------------------

def test_a_flag_without_a_note_is_counted_and_the_status_names_it(sandbox):
    result = check(sandbox("nutrient-effects"))
    assert by_id(result)["E10"]["status"] == "flag" and "note" not in by_id(result)["E10"]
    assert result.report["counts"]["flag"] == 1 and result.report["counts"]["flags_without_note"] == 1
    assert result.report["readiness"]["flags_without_note"] == 1
    assert " ".join(result.text.split()).endswith("Not ready for review: 1 flag without a note. "
                                                  + result.readiness["plain"])
    assert "No note yet. Write the note the scientist confirmed in `check_notes`" in " ".join(result.text.split())
    assert "record only what they confirm or correct" in " ".join(result.text.split())
    assert result.exit_code == 0          # a flag never blocks


def test_a_note_answers_its_flag_and_check_writes_the_measured_values_once(sandbox):
    folder = sandbox("nutrient-effects")
    add_notes(folder, [E10_NOTE])
    before = (folder / "sandbox.json").read_text()
    result = check(folder)
    e10 = by_id(result)["E10"]
    assert e10["status"] == "flag" and e10["note"] == E10_NOTE["note"] and e10["note_state"] == "answered"
    assert result.report["counts"]["flag"] == 1 and result.report["counts"]["flags_without_note"] == 0
    assert result.readiness["status"] == ONCE_FULL
    assert result.readiness["status"] in " ".join(result.text.split())
    assert "Questions for you (flags): 1, answered." in " ".join(result.text.split())
    assert f"Note, confirmed by the scientist: \"{E10_NOTE['note']}\"" in " ".join(result.text.split())
    # `check` wrote `measured`, and nothing else in the file changed.
    written = notes_of(folder)[0]
    assert written["measured"] == e10["measured"] == {"framing": "No physical meaning", "giveaway_words": 0}
    after = (folder / "sandbox.json").read_text()
    assert after.replace(', "measured": ' + json.dumps(written["measured"]), "") == before
    assert any("measured values beside 1 note" in line for line in result.report["written_by_check"])
    again = check(folder)
    assert (folder / "sandbox.json").read_text() == after and again.report["written_by_check"] == []


def test_a_noted_flag_is_new_again_when_its_measured_values_change(sandbox):
    folder = sandbox("nutrient-effects")
    add_notes(folder, [{**E10_NOTE, "measured": {"framing": "Concealed physical meaning", "giveaway_words": 0}}])
    result = check(folder)
    assert by_id(result)["E10"]["note_state"] == "changed"
    assert result.report["counts"]["flags_without_note"] == 1
    assert " ".join(result.text.split()).endswith("Not ready for review: 1 flag without a note. "
                                                  + result.readiness["plain"])
    assert "The measured values changed since this note was written" in " ".join(result.text.split())
    assert notes_of(folder)[0]["measured"]["framing"] == "Concealed physical meaning"   # never rewritten


def test_a_note_on_a_hard_failure_is_an_exception_request_and_never_changes_a_status(sandbox):
    # Since 2026-11-20 a note on a hard failure is an exception request (see test_check_exception_requests.py).
    folder = sandbox("nutrient-effects")
    edit(folder / "SPECIFICATION.md", "Budget: 8", "Budget: 9")
    add_notes(folder, [{"test": "H1", "variant": None, "note": "The budget is meant."}, E10_NOTE])
    result = check(folder)
    assert by_id(result)["H1"]["status"] == "hard_failure" and result.exit_code == 1
    assert by_id(result)["H1"]["exception_request"] is True and by_id(result)["H1"]["note_state"] == "answered"
    assert "measured" in notes_of(folder)[0]
    assert result.report["unused_notes"] == []
    assert result.readiness["status"].startswith("Waiting for the core team: 1 hard failure with an exception "
                                                 "request; 1 flag, with a note;")
    assert result.readiness["status"] in " ".join(result.text.split())


def test_a_note_for_one_variant_answers_that_variant_only(sandbox):
    folder = sandbox("gene-network")
    text = (folder / "sandbox.json").read_text()
    start = text.index(',\n  "check_notes"')
    (folder / "sandbox.json").write_text(text[:start] + "\n}\n")
    add_notes(folder, [{"test": "D5", "variant": "small", "note": "Intended for the small network."},
                       {"test": "E10", "variant": None, "note": "No such word."},
                       {"test": "V4", "variant": None, "note": "A note on a reviewer's question."}])
    result = run_check(folder)
    assert by_id(result, "small")["D5"]["note_state"] == "answered"
    assert "note" not in by_id(result, "large")["D5"]
    assert by_id(result, "small")["E10"]["note_state"] == by_id(result, "large")["E10"]["note_state"] == "answered"
    # D5 for "large" has no note, but D5 is a scientific advisory: it needs none, and is counted apart.
    assert result.report["counts"]["flag"] == 2 and result.report["counts"]["flags_without_note"] == 0
    assert result.readiness["flags"] == 1 and result.readiness["flags_without_note"] == 0
    assert result.readiness["advisory_flags"] == 1 and result.readiness["advisory_flags_without_note"] == 1
    assert result.readiness["status"] == ONCE_FULL
    assert "{\"test\": \"D5\", \"variant\": \"large\", \"note\": \"...\"}" in " ".join(result.text.split())
    assert result.report["unused_notes"] == []        # the reviewer's note is left to `broadbox review`
    measured = notes_of(folder)[1]["measured"]
    assert set(measured) == {"small, empty_list", "large, empty_list"}


# --- drafts -------------------------------------------------------------------------------------------------

def test_check_drafts_the_report_format_from_the_example_report_and_never_changes_one_that_exists(sandbox):
    # Contract 5.3: the coding assistant wrote every entry except `experiment.report_schema`, which `check`
    # drafted from the example report {"growth": 5}.
    folder = sandbox("nutrient-effects")
    original = (folder / "sandbox.json").read_text()
    data = json.loads(original)
    drafted = data["experiment"].pop("report_schema")
    start = original.index('    "report_schema"')
    end = original.index("  },\n  \"final_submission\"")
    without = original[:start].rstrip().rstrip(",") + "\n" + original[end:]
    assert json.loads(without) == data
    (folder / "sandbox.json").write_text(without)
    result = check(folder)
    assert json.loads((folder / "sandbox.json").read_text())["experiment"]["report_schema"] == drafted
    assert any("Drafted `experiment.report_schema`" in line for line in result.report["written_by_check"])
    assert "Written by check: Drafted `experiment.report_schema`" in " ".join(result.text.split())
    assert by_id(result)["A7"]["status"] == "pass" and result.exit_code == 0
    # The rest of the file kept its text, and a second run leaves the entry alone.
    assert (folder / "sandbox.json").read_text().startswith(without[:without.index('"request_schema"')])
    kept = (folder / "sandbox.json").read_text()
    edit(folder / "sandbox.json", '{"type": "integer"}', '{"type": "number"}')
    changed = (folder / "sandbox.json").read_text()
    assert changed != kept and check(folder).report["written_by_check"] == []
    assert (folder / "sandbox.json").read_text() == changed


def test_the_drafted_form_holds_types_and_required_keys():
    assert schema_of({"growth": 5}) == {"type": "object", "properties": {"growth": {"type": "integer"}},
                                        "required": ["growth"], "additionalProperties": False}
    assert schema_of({"viability": [0.4, 1, 0.43], "ok": True, "label": "a"})["properties"] == {
        "viability": {"type": "array", "items": {"type": "number"}}, "ok": {"type": "boolean"},
        "label": {"type": "string"}}


def test_check_drafts_the_instruction_file_and_never_overwrites_it(sandbox):
    # Contract 15.3 step 3 and 15.4 rule 9: BroadBox drafts the instruction file, and the creator reviews it.
    folder = sandbox("nutrient-effects")
    assert not (folder / "instructions.md").exists()
    first = check(folder)
    text = (folder / "instructions.md").read_text()
    from broadbox.text import DRAFT_NOTE, read_instructions
    assert text.startswith(DRAFT_NOTE)       # a note to the editor; the agent never sees it
    assert read_instructions(text).task.startswith("The question this task asks: Which of ten nutrients help the "
                                                   "growth")
    assert "One experiment: " in text
    assert any("Drafted `instructions.md`" in line for line in first.report["written_by_check"])
    digest = first.report["variants"][0]["digests"]["instructions"]
    second = check(folder)
    assert second.report["written_by_check"] == [] and (folder / "instructions.md").read_text() == text
    assert second.report["variants"][0]["digests"]["instructions"] == digest   # the draft is the default text
    (folder / "instructions.md").write_text("Our own words. You have {{budget}} experiments.\n")
    third = check(folder)
    assert (folder / "instructions.md").read_text() == "Our own words. You have {{budget}} experiments.\n"
    assert third.report["variants"][0]["digests"]["instructions"] != digest and third.report["notices"] == []


def test_an_unedited_draft_is_written_again_when_the_specification_changes_and_an_edited_one_never(sandbox):
    # A usability trial: `check`'s own draft went stale when the specification changed, its old variable was
    # reported as unknown, and the assistant had to delete the file by hand each time.
    folder = sandbox("nutrient-effects")
    check(folder)
    draft = (folder / "instructions.md").read_text()
    edit(folder / "SPECIFICATION.md", "Which of ten nutrients help the growth", "Which of the ten nutrients help the growth")
    # A run that writes nothing says what a run that writes would do.
    dry = check(folder, write=False)
    assert (folder / "instructions.md").read_text() == draft
    assert any("A run without `--no-write` writes it again" in line for line in dry.report["notices"])
    result = check(folder)
    fresh = (folder / "instructions.md").read_text()
    assert fresh != draft and "Which of the ten nutrients help the growth" in fresh
    line = ("Wrote `instructions.md` again because the specification changed; show the new text to the "
            "scientist.")
    assert any(line in written for written in result.report["written_by_check"])
    assert "Written by check: " + line in " ".join(result.text.split())
    assert by_id(result)["B6"]["status"] == "pass" and result.report["notices"] == []
    assert check(folder).report["written_by_check"] == []          # nothing changed since: nothing is written
    # Once anyone edits the file it is theirs, whatever the specification says later.
    (folder / "instructions.md").write_text(fresh + "\nOur own closing sentence.\n")
    edit(folder / "SPECIFICATION.md", "Which of the ten nutrients help the growth", "Which of ten nutrients help the growth")
    after = check(folder)
    assert (folder / "instructions.md").read_text() == fresh + "\nOur own closing sentence.\n"
    assert after.report["written_by_check"] == [] and after.report["notices"] == []


def test_a_stale_variable_in_checks_own_draft_never_blocks(sandbox):
    # The draft as an earlier version of BroadBox wrote it, with a variable that no longer exists.
    folder = sandbox("nutrient-effects")
    check(folder)
    stale = (folder / "instructions.md").read_text().rstrip() + "\n\nHeld out: {{held_out.sources.cases.pick}}.\n"
    (folder / "instructions.md").write_text(stale)
    record = folder / ".broadbox" / "drafts.json"
    import hashlib
    data = json.loads(record.read_text())
    data["instructions.md"] = "sha256:" + hashlib.sha256(stale.encode()).hexdigest()
    record.write_text(json.dumps(data))
    result = check(folder)
    assert "{{held_out.sources.cases.pick}}" not in (folder / "instructions.md").read_text()
    assert by_id(result)["B6"]["status"] == "pass" and result.exit_code == 0
    # The same text in a file that a creator wrote is the creator's to correct.
    (folder / ".broadbox" / "drafts.json").unlink()
    (folder / "instructions.md").write_text(stale)
    theirs = check(folder)
    assert by_id(theirs)["B6"]["status"] == "hard_failure" and (folder / "instructions.md").read_text() == stale


def test_variants_that_need_different_task_text_get_their_drafts_outside_the_sandbox_files(sandbox):
    folder = sandbox("small-model")
    result = check(folder)
    assert not (folder / "instructions.md").exists()
    drafts = sorted(p.name for p in (folder / ".broadbox" / "drafts").iterdir())
    assert drafts == ["instructions-one_shot.md", "instructions-with_feedback.md"]
    one_shot = (folder / ".broadbox" / "drafts" / "instructions-one_shot.md").read_text()
    assert "The design you hand in: " in one_shot and "{{" not in one_shot    # listed values stay as written
    assert "sodium chloride (0, 25, 50, 100, 150, 250 or 500 mM)" in one_shot
    assert any("need different text" in line for line in result.report["notices"])


# --- adding one member to sandbox.json ----------------------------------------------------------------------

def test_insert_member_adds_one_member_and_keeps_every_other_character():
    text = '{\n  "name": "x",\n  "budget": 0.50,\n  "check_notes": [\n    {"test": "D5", "note": "a \\"b\\""}\n  ]\n}\n'
    new = insert_member(text, ["check_notes", 0], "measured", {"score": 0.25})
    assert new == text.replace('"a \\"b\\""}', '"a \\"b\\"", "measured": {"score": 0.25}}')
    assert '"budget": 0.50' in new                                  # exact numbers are untouched
    assert insert_member(new, ["check_notes", 0], "measured", {"score": 1}) is None    # never changed
    assert insert_member(text, ["check_notes", 3], "measured", {}) is None
    assert insert_member('{"experiment": {}}', ["experiment"], "report_schema", {"type": "object"}) == (
        '{"experiment": {"report_schema": {"type": "object"}}}')
    multi = insert_member('{\n  "a": 1,\n  "b": {\n    "c": 2\n  }\n}', [], "d", [1])
    assert multi == '{\n  "a": 1,\n  "b": {\n    "c": 2\n  },\n  "d": [1]\n}'
    assert locate(text, ["check_notes", 0, "note"]).kind == "scalar" and locate(text, ["nope"]) is None


def test_a_note_stays_answered_when_another_mode_builds_another_number_of_check_worlds(sandbox):
    # Quick mode builds 3 check worlds and full mode 5. A flag's measured values are those of the first world
    # that shows it, so a note written after a quick run still answers the flag in BroadBox's full run.
    from check_helpers import small_policy

    folder = sandbox("gene-network")
    shipped = small_policy(uninformed_draws=100, generated_requests=20)
    fewer = small_policy(uninformed_draws=100, generated_requests=20, check_worlds_quick=2)
    for policy in (shipped, fewer):
        result = check(folder, policy=policy, write=False)
        assert len(result.report["variants"][0]["worlds"]) == policy.sampling["check_worlds_quick"]
        for variant in ("small", "large"):
            assert by_id(result, variant)["D5"]["note_state"] == "answered"
        assert result.report["readiness"]["flags_without_note"] == 0
