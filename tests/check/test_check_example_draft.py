"""The example final submission: the hint when its keys no longer match a public list (a renamed sandbox draws
other held-out cases), and the draft `check` writes when the file is absent (an addition to contract v3)."""

from __future__ import annotations

import json

from check_helpers import by_id, check, edit

from broadbox.check import run_check
from broadbox.check.drafts import REPLACE
from broadbox.runtime import open_runtime

READY = "Ready for review once BroadBox's full test passes on the submitted version."


def rename(folder, old="drug-response-replay", new="my-own-screen") -> None:
    edit(folder / "sandbox.json", f'"name": "{old}"', f'"name": "{new}"')


def held_out(folder) -> list:
    rt = open_runtime(folder)
    try:
        return list(rt.build_world().public["held_out_compounds"])
    finally:
        rt.close()


def example(folder, name="submission.json"):
    return json.loads((folder / "examples" / name).read_text())


def example_row(result, variant=None) -> dict:
    entry = result.report["variants"][0] if variant is None else next(
        v for v in result.report["variants"] if v["variant"] == variant)
    return next(iter(entry["baselines"].values()))["worlds"][0]["example_submission"]


def test_a_renamed_sandbox_is_told_why_its_copied_example_answer_no_longer_fits(sandbox):
    # The pick of held-out cases is seeded from the sandbox's name (contract 9.3), so a creator who copies the
    # example and sets a new name gets other held-out compounds, and the copied answer has the old keys.
    folder = sandbox("recorded-measurements")
    before = held_out(folder)
    rename(folder)
    now = held_out(folder)
    assert now != before and "Compound 03" in before and "Compound 03" not in now
    copied = (folder / "examples" / "submission.json").read_text()
    result = check(folder)
    b1 = by_id(result)["B1"]
    assert b1["status"] == "hard_failure" and result.exit_code == 1
    assert "unknown key Compound 03" in b1["message"]
    assert "The keys of `predictions` in the example do not match the public list `held_out_compounds`" in b1["fix"]
    assert ("BroadBox picks the held-out cases from the sandbox's `name`, so the list changed when the name "
            "changed.") in b1["fix"]
    assert "delete `examples/submission.json` and run `check` again, which drafts a new one" in b1["fix"]
    assert b1["measured"]["keys_not_in_list"] == ["predictions: held_out_compounds"]
    assert "so the list changed when the name changed" in " ".join(result.text.split())
    assert (folder / "examples" / "submission.json").read_text() == copied       # a creator's file is not touched

    # With the example deleted, `check` drafts one for the current pick, and the run is clean.
    (folder / "examples" / "submission.json").unlink()
    result = run_check(folder)
    assert result.exit_code == 0 and by_id(result)["B1"]["status"] == "pass"
    assert result.report["counts"]["hard_failure"] == result.report["counts"]["flag"] == 0
    assert result.readiness["status"] == READY and READY in result.text
    draft = example(folder)
    assert list(draft) == ["predictions", "claims"] and draft["claims"] == ""
    assert list(draft["predictions"]) == now
    doses = ["0.01", "0.03", "0.1", "0.3", "1", "3", "10", "30"]
    assert all(list(curve) == doses and set(curve.values()) == {0.75} for curve in draft["predictions"].values())
    written = result.report["written_by_check"]
    assert any(line.startswith("Drafted `examples/submission.json`, the example final submission")
               and line.endswith(REPLACE) for line in written)
    assert "replace them with it" in REPLACE and "placeholders" in REPLACE
    assert "Written by check: Drafted `examples/submission.json`" in " ".join(result.text.split())
    # The baseline table says whose answer it is.
    assert example_row(result)["drafted_by_check"] is True
    assert "the example final submission (check's draft)" in result.text
    assert "the creator's example" not in result.text
    # A second run writes nothing and still knows the draft.
    text = (folder / "examples" / "submission.json").read_text()
    again = run_check(folder)
    assert again.report["written_by_check"] == [] and again.exit_code == 0
    assert (folder / "examples" / "submission.json").read_text() == text
    assert example_row(again)["drafted_by_check"] is True


def test_checks_own_unedited_draft_follows_the_lists_and_an_edited_one_is_left_alone(sandbox):
    folder = sandbox("recorded-measurements")
    (folder / "examples" / "submission.json").unlink()
    check(folder)
    first = held_out(folder)
    assert list(example(folder)["predictions"]) == first
    # The name changes, and with it the pick: the unedited draft is written again for the new list.
    rename(folder)
    result = check(folder)
    second = held_out(folder)
    assert second != first and list(example(folder)["predictions"]) == second
    assert by_id(result)["B1"]["status"] == "pass"
    assert any(line.startswith("Wrote `examples/submission.json` again. It was check's own draft, unchanged")
               for line in result.report["written_by_check"])
    assert example_row(result)["drafted_by_check"] is True
    # The scientist's realistic example replaces the placeholders: from then on the file is the creator's.
    answer = example(folder)
    answer["claims"] = "Compounds of one target class respond alike."
    answer["predictions"][second[0]]["1"] = 0.4
    (folder / "examples" / "submission.json").write_text(json.dumps(answer, indent=2))
    kept = (folder / "examples" / "submission.json").read_text()
    result = check(folder)
    assert by_id(result)["B1"]["status"] == "pass" and result.report["written_by_check"] == []
    assert example_row(result)["drafted_by_check"] is False
    assert "the example final submission (examples/)" in result.text
    rename(folder, "my-own-screen", "a-third-name")
    result = check(folder)
    assert (folder / "examples" / "submission.json").read_text() == kept
    assert by_id(result)["B1"]["status"] == "hard_failure"
    assert "so the list changed when the name changed" in by_id(result)["B1"]["fix"]


def test_the_same_text_as_the_draft_is_known_as_the_draft_without_the_record(sandbox):
    # `.broadbox/` is not under version control. A clone has the drafted file and no record of it.
    folder = sandbox("recorded-measurements")
    (folder / "examples" / "submission.json").unlink()
    check(folder)
    (folder / ".broadbox" / "drafts.json").unlink()
    result = check(folder)
    assert example_row(result)["drafted_by_check"] is True and result.report["written_by_check"] == []
    assert "examples/submission.json" in json.loads((folder / ".broadbox" / "drafts.json").read_text())


def test_variants_whose_answers_have_other_keys_get_one_draft_each(sandbox):
    folder = sandbox("gene-network")
    (folder / "examples" / "submission.json").unlink()
    (folder / "examples" / "large" / "submission.json").unlink()
    result = check(folder)
    assert not (folder / "examples" / "submission.json").exists()
    small, large = example(folder, "small/submission.json"), example(folder, "large/submission.json")
    assert len(small["wiring"]) == 30 and len(large["wiring"]) == 72
    assert set(small["wiring"].values()) == {0} and "G9->G1" in large["wiring"]     # the middle of -1 to 1
    written = " ".join(result.report["written_by_check"])
    assert "Drafted `examples/small/submission.json`, the example final submission for that variant" in written
    assert "Drafted `examples/large/submission.json`" in written
    for variant in ("small", "large"):
        assert by_id(result, variant)["B1"]["status"] == "pass"
        assert example_row(result, variant)["drafted_by_check"] is True
    assert result.exit_code == 0


def test_a_shared_example_that_does_not_fit_one_variant_points_at_that_variants_own_file(sandbox):
    folder = sandbox("gene-network")
    (folder / "examples" / "large" / "submission.json").unlink()
    result = check(folder)
    fix = by_id(result, "large")["B1"]["fix"]
    assert "do not match the public list `pairs`" in fix and "name changed" not in fix
    assert "write this variant's own example in `examples/large/submission.json`" in fix
    assert "delete" not in fix                          # the shared file is the other variant's good example
    assert not (folder / "examples" / "large" / "submission.json").exists()


def test_a_one_round_design_is_drafted_from_the_example_request(sandbox):
    folder = sandbox("small-model")
    (folder / "examples" / "submission.json").unlink()
    result = check(folder)
    request = json.loads((folder / "examples" / "request.json").read_text())
    draft = example(folder)
    assert list(draft) == ["design"]
    recipe = lambda r: (float(r["ph"]), r["nacl_mm"], r["glycerol_percent"], r["additive"])  # noqa: E731
    assert sorted(map(recipe, draft["design"]["recipes"])) == sorted(map(recipe, request["recipes"]))
    assert by_id(result, "one_shot")["B1"]["status"] == by_id(result, "with_feedback")["B1"]["status"] == "pass"
    assert result.exit_code == 0


def test_a_selection_a_number_and_a_text_are_drafted_with_valid_placeholders(sandbox):
    folder = sandbox("wet-design")
    (folder / "examples" / "submission.json").unlink()
    result = check(folder)
    assert example(folder) == {"design": ["Drug A", "Drug B", "Drug C"], "predicted_outcome": 0.75,
                               "rationale": ""}
    assert by_id(result)["B1"]["status"] == "pass" and result.exit_code == 0


def test_an_answer_that_cannot_be_filled_in_is_not_drafted_and_the_report_says_why(sandbox):
    folder = sandbox("nutrient-effects-fixed")
    edit(folder / "sandbox.json", '"type": "values", "keys": ["public:nutrients"], "min": -1, "max": 1,',
         '"type": "json", "schema": {"type": "object"},')
    (folder / "examples" / "submission.json").unlink()
    result = check(folder)
    assert not (folder / "examples" / "submission.json").exists()
    b1 = by_id(result)["B1"]
    assert b1["status"] == "hard_failure" and b1["where"] == "examples/submission.json"
    assert "`check` could not draft it" in b1["message"] and "open type `json`" in b1["message"]
    assert b1["fix"].startswith("Add one example final submission in the answer format")
    assert any("could not draft it" in line and "Write the example final submission yourself" in line
               for line in result.report["notices"])
    assert not any("submission" in line for line in result.report["written_by_check"])


def test_no_write_drafts_nothing_and_says_how_to_get_the_draft(sandbox):
    folder = sandbox("recorded-measurements")
    (folder / "examples" / "submission.json").unlink()
    result = check(folder, write=False)
    assert not (folder / "examples" / "submission.json").exists()
    b1 = by_id(result)["B1"]
    assert b1["status"] == "hard_failure" and "`examples/submission.json` is missing." in b1["message"]
    assert "Run `broadbox check` without `--no-write`, which drafts one" in b1["fix"]
