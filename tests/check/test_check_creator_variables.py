"""Variables in field descriptions and result meanings reach `check` like those in the instruction file."""

from check_helpers import check, copy_sandbox, edit, findings

DESCRIPTION = '"description": "The effect of each nutrient on growth, from hinders to helps."'
MEANING = '"meaning": "Average distance between the stated and the true effect of each nutrient."'


def test_an_unknown_variable_in_a_description_fails_b6_with_its_place(tmp_path):
    folder = copy_sandbox("nutrient-effects", tmp_path)
    edit(folder / "sandbox.json", DESCRIPTION,
         '"description": "The effect of each nutrient on growth, judged after {{budjet}} recipes."')
    result = check(folder)
    found = [f for f in findings(result, "B6") if f["status"] == "hard_failure"]
    assert found
    text = " ".join(str(f.get(k) or "") for f in found for k in ("message", "fix", "where"))
    assert "{{budjet}}" in text and "final_submission.fields.effects.description" in text


def test_a_variable_in_a_description_and_a_meaning_is_filled_and_not_flagged(tmp_path):
    folder = copy_sandbox("nutrient-effects", tmp_path)
    edit(folder / "sandbox.json", DESCRIPTION,
         '"description": "The effect of each nutrient on growth, judged after {{budget}} recipes."')
    edit(folder / "sandbox.json", MEANING,
         '"meaning": "Average distance between the stated and the true effect, after {{budget}} recipes."')
    result = check(folder)
    assert all(f["status"] != "hard_failure" for f in findings(result, "B6"))
    f2 = [f for f in findings(result, "F2") if f["status"] in ("flag", "hard_failure")]
    assert not any("effects.description" in str(f.get("where")) or "meaning" in str(f.get("where")) for f in f2)
    text = result.text
    sheet = text[text.index("What BroadBox understood"):text.index("1. Must be fixed before submission")]
    assert "{{" not in sheet and "after 8 recipes" in " ".join(sheet.split())
