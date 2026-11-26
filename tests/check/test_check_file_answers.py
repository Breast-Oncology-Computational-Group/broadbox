"""`check` on sandboxes whose answers are handed in as files (contract 8.5): the example's files under
`examples/submission/`, the drafted ones, B5 on the inline part only, and near-misses written as files."""

from __future__ import annotations

import json

from check_helpers import by_id, check

from broadbox.runtime import open_runtime
from broadbox.server import formats

def predictions_as_file(folder) -> None:
    data = json.loads((folder / "sandbox.json").read_text())
    data["final_submission"]["fields"]["predictions"].update({"as": "file", "file": "predictions.csv"})
    (folder / "sandbox.json").write_text(json.dumps(data, indent=2))


def move_example_to_file(folder) -> str:
    """Move the example's `predictions` out of `submission.json` into `examples/submission/predictions.csv`."""
    example = json.loads((folder / "examples" / "submission.json").read_text())
    rt = open_runtime(folder)
    try:
        field = rt.variant.final_submission.fields["predictions"]
        public = rt.build_world().public
    finally:
        rt.close()
    target = folder / "examples" / "submission" / "predictions.csv"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(formats.write(field, example.pop("predictions"), public))
    (folder / "examples" / "submission.json").write_text(json.dumps(example, indent=2))
    return target.read_text()


def test_an_example_answer_with_a_csv_file_passes_and_b5_counts_only_the_typed_part(sandbox):
    folder = sandbox("recorded-measurements")
    predictions_as_file(folder)
    text = move_example_to_file(folder)
    assert text.startswith("held_out_compounds,dose,predictions\n")
    result = check(folder)
    tests = by_id(result)
    assert tests["B1"]["status"] == "pass", tests["B1"]
    assert tests["B2"]["status"] == "pass", tests["B2"]
    assert tests["B5"]["status"] == "pass", tests["B5"]
    assert result.report["counts"]["hard_failure"] == 0, [t for t in tests.values() if t["status"] == "hard_failure"]


def test_an_example_that_breaks_the_file_format_fails_b1_with_the_files_path(sandbox):
    folder = sandbox("recorded-measurements")
    predictions_as_file(folder)
    move_example_to_file(folder)
    path = folder / "examples" / "submission" / "predictions.csv"
    path.write_text(path.read_text().replace("held_out_compounds,dose,predictions", "compound,dose,value"))
    result = check(folder)
    assert by_id(result)["B1"]["status"] == "hard_failure"
    assert "examples/submission/predictions.csv" in json.dumps(result.report)


def test_check_drafts_the_examples_files_and_knows_them_as_its_draft(sandbox):
    folder = sandbox("recorded-measurements")
    predictions_as_file(folder)
    (folder / "examples" / "submission.json").unlink()
    result = check(folder)
    drafted = folder / "examples" / "submission" / "predictions.csv"
    assert drafted.is_file() and drafted.read_text().startswith("held_out_compounds,dose,predictions\n")
    assert json.loads((folder / "examples" / "submission.json").read_text()) == {"claims": ""}
    assert any("examples/submission/predictions.csv" in line for line in result.report["written_by_check"])
    assert by_id(result)["B1"]["status"] == "pass"
    text = drafted.read_text()
    again = check(folder)
    assert again.report["written_by_check"] == [] and drafted.read_text() == text


TABLE = {"type": "table", "file": "rows.csv", "max_rows": 5, "role": "recorded",
         "columns": {"nutrient": {"type": "choice", "from": "public:nutrients"},
                     "effect": {"type": "number", "min": -1, "max": 1},
                     "why": {"type": "text", "max_chars": 40}},
         "description": "Up to five nutrients you would test next, with your expected effect."}


def test_a_table_example_passes_and_its_near_misses_are_refused(sandbox):
    folder = sandbox("nutrient-effects-fixed")
    data = json.loads((folder / "sandbox.json").read_text())
    data["final_submission"]["fields"]["next"] = TABLE
    (folder / "sandbox.json").write_text(json.dumps(data, indent=2))
    target = folder / "examples" / "submission" / "rows.csv"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("nutrient,effect,why\nA,0.5,it helped once\nC,-0.2,it hindered\n")
    result = check(folder)
    tests = by_id(result)
    assert tests["B1"]["status"] == "pass", tests["B1"]
    assert tests["B2"]["status"] == "pass", tests["B2"]
    # The values field's near-misses, the missing fields, and four of the table: an unknown column, text in the
    # number column, an unknown choice, too many rows. A row missing a column cannot be written as CSV.
    assert tests["B2"]["measured"]["near_misses_refused"] >= 12


def test_a_b5_failure_says_to_declare_the_field_as_a_file(sandbox):
    folder = sandbox("nutrient-effects-fixed")
    example = json.loads((folder / "examples" / "submission.json").read_text())
    example["effects"] = {k: 0.123456789012345 for k in example["effects"]}
    data = json.loads((folder / "sandbox.json").read_text())
    data["final_submission"]["fields"]["notes"] = {"type": "text", "role": "recorded", "description": "Notes."}
    (folder / "sandbox.json").write_text(json.dumps(data))
    example["notes"] = "x" * 9000
    (folder / "examples" / "submission.json").write_text(json.dumps(example))
    b5 = by_id(check(folder))["B5"]
    assert b5["status"] == "hard_failure" and "as\": \"file\"" in b5["fix"]
