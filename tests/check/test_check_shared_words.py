"""E3 and E10 against BroadBox's own words (Kevin, 2026-11-24, after physim): a word that reaches the agent only
through BroadBox's own sentences is never a finding, and a word of the hidden data that the sandbox's own text
uses is a flag the scientist answers, not a hard failure."""

import json

from check_helpers import by_id, check, findings


def _private_word(folder, word):
    path = folder / "private" / "world.json"
    data = json.loads(path.read_text())
    data["label"] = word
    path.write_text(json.dumps(data))


def test_a_private_word_found_only_in_broadboxs_own_text_is_no_finding(sandbox):
    # physim's private manifest holds "evaluation", and so does BroadBox's evaluation statement.
    folder = sandbox("nutrient-effects-fixed")
    _private_word(folder, "evaluation")
    assert [f for f in findings(check(folder), "E3") if f["status"] != "pass"] == []


def test_a_private_word_in_the_sandboxs_own_text_is_a_flag_that_names_it(sandbox):
    folder = sandbox("nutrient-effects-fixed")
    _private_word(folder, "apparatus")
    (folder / "instructions.md").write_text("Use the apparatus to grow each nutrient's medium.\n")
    shared = [f for f in findings(check(folder), "E3") if f.get("part") == "shared_text"]
    assert len(shared) == 1 and shared[0]["status"] == "flag", shared
    assert "`apparatus` (from `private/world.json`)" in shared[0]["message"]
    assert shared[0]["measured"]["texts"] == ["apparatus"]


def test_a_giveaway_word_only_broadbox_uses_is_no_finding_and_the_sandboxs_own_use_is_a_flag(sandbox):
    folder = sandbox("nutrient-effects-fixed")
    data = json.loads((folder / "sandbox.json").read_text())
    data["giveaway_words"] = ["notebook"]           # the run rules name the notebook; the sandbox does not
    (folder / "sandbox.json").write_text(json.dumps(data))
    assert by_id(check(folder))["E10"]["status"] == "pass"
    data["final_submission"]["fields"]["effects"]["description"] += " Write them in your notebook first."
    (folder / "sandbox.json").write_text(json.dumps(data))
    e10 = by_id(check(folder))["E10"]
    assert e10["status"] == "flag" and e10["part"] == "giveaway_word" and "notebook" in e10["message"]
