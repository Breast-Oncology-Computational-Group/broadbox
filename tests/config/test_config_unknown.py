"""Test H5: an entry or a value the reader does not know is a hard failure with a spelling suggestion."""

import pytest
from config_testdata import NUTRIENT_SIMULATOR, find, nutrient, recorded

from broadbox.config import read_sandbox_text


def only(result, kind):
    found = find(result, kind)
    assert found, [p.to_dict() for p in result.problems]
    assert all(p.severity == "hard_failure" for p in result.problems)
    assert not result.ok
    return found


def test_release_is_an_unknown_entry(write_sandbox):
    """`release.public_review` was removed on 2026-11-30 (src/broadbox/AGENTS.md, deliberate differences)."""
    data = recorded()
    data["release"] = {"public_review": True}
    [p] = only(write_sandbox(data), "unknown_entry")
    assert p.path == "release"


def test_unknown_top_level_entry_suggests_the_spelling(write_sandbox):
    data = recorded()
    data["budjet"] = data.pop("budget")
    result = write_sandbox(data)
    [p] = only(result, "unknown_entry")
    assert p.path == "budjet" and p.suggestion == "budget" and p.test == "H5"
    assert "Did you mean `budget`?" in p.message
    assert find(result, "missing_entry", "budget")


def test_entry_written_at_the_wrong_level_points_to_its_place(write_sandbox):
    data = nutrient()
    data["max_seconds"] = 30
    [p] = only(write_sandbox(data), "unknown_entry")
    assert p.suggestion == "experiment.max_seconds"
    assert "move it there" in p.message


@pytest.mark.parametrize("mutate, path, suggestion", [
    (lambda d: d["oracle"]["replay"].update(tabel=d["oracle"]["replay"].pop("table")),
     "oracle.replay.tabel", "table"),
    (lambda d: d["held_out"]["held_out_compounds"].update(same_cases=["compound"]),
     "held_out.held_out_compounds.same_cases", "same_case"),
    (lambda d: d["results"][0].update(diretcion="higher"), "results[0].diretcion", "direction"),
    (lambda d: d["final_submission"]["fields"]["claims"].update(max_char=10),
     "final_submission.fields.claims.max_char", "max_chars"),
    (lambda d: d.update(final_evaluation={"seed": 3}), "final_evaluation.seed", "seeds"),
])
def test_unknown_nested_entries(write_sandbox, mutate, path, suggestion):
    data = recorded()
    mutate(data)
    problems = only(write_sandbox(data), "unknown_entry")
    assert [(p.path, p.suggestion) for p in problems] == [(path, suggestion)]


@pytest.mark.parametrize("mutate, path, suggestion", [
    (lambda d: d["oracle"].update(kind="replya"), "oracle.kind", "replay"),
    (lambda d: d.update(repeats="fersh"), "repeats", "fresh"),
    (lambda d: d["results"][1].update(direction="lowr"), "results[1].direction", "lower"),
    (lambda d: d["results"][0].update(measure="rank_corelation"), "results[0].measure", "rank_correlation"),
    (lambda d: d["held_out"]["held_out_compounds"].update(kind="new_entitiy"),
     "held_out.held_out_compounds.kind", "new_entity"),
    (lambda d: d["held_out"]["held_out_compounds"].update(cases="instance"),
     "held_out.held_out_compounds.cases", "instances"),
    (lambda d: d["final_submission"]["fields"]["claims"].update(role="reviwed"),
     "final_submission.fields.claims.role", "reviewed"),
    (lambda d: d["final_submission"]["fields"]["predictions"].update(type="valuse"),
     "final_submission.fields.predictions.type", "values"),
    (lambda d: d.update(elsewhere={"reports": "publshed"}), "elsewhere.reports", "published"),
])
def test_unknown_values(write_sandbox, mutate, path, suggestion):
    data = recorded()
    mutate(data)
    problems = only(write_sandbox(data), "unknown_value")
    assert [(p.path, p.suggestion) for p in problems] == [(path, suggestion)]
    assert f"Did you mean `{suggestion}`?" in problems[0].message


def test_setting_of_another_field_type_is_unknown_for_this_type(write_sandbox):
    data = recorded()
    data["final_submission"]["fields"]["claims"]["keys"] = ["public:dose"]
    [p] = only(write_sandbox(data), "unknown_entry")
    assert p.path == "final_submission.fields.claims.keys"
    assert "not a setting of a `text` field" in p.message


def test_unknown_entry_in_a_variant(write_sandbox):
    data = recorded()
    data["variants"] = [{"name": "a", "budegt": 5}]
    [p] = only(write_sandbox(data), "unknown_entry")
    assert p.path == "variants[0].budegt" and p.suggestion == "budget"


def test_misspelled_variant_placeholder_in_a_private_path(write_sandbox):
    data = recorded()
    data["oracle"]["replay"]["table"] = "private:{varaint}/viability.csv"
    [p] = only(write_sandbox(data), "invalid_value")
    assert p.path == "oracle.replay.table" and "{variant}" in p.message


def test_unknown_request_schema_keyword_is_b6_with_suggestion():
    data = NUTRIENT_SIMULATOR.replace('"uniqueItems": true', '"uniqueItem": true')
    result = read_sandbox_text(data)
    [p] = only(result, "schema_keyword")
    assert p.test == "B6"
    assert p.path == "experiment.request_schema.properties.nutrients.uniqueItem"
    assert p.suggestion == "uniqueItems"


def test_pattern_without_description_is_b6():
    data = nutrient()
    data["experiment"]["request_schema"]["properties"]["tag"] = {"type": "string", "pattern": "^[A-Z]+$"}
    result = read_sandbox_text(__import__("json").dumps(data))
    [p] = only(result, "schema_keyword")
    assert p.path.endswith("properties.tag.pattern")


def test_duplicate_key_is_reported(write_sandbox):
    text = NUTRIENT_SIMULATOR.replace('"budget": 8,', '"budget": 8, "budget": 9,')
    result = write_sandbox(text)
    [p] = only(result, "duplicate_entry")
    assert p.path == "budget"


def test_public_pointer_required_where_the_contract_says_so(write_sandbox):
    data = recorded()
    data["final_submission"]["fields"]["predictions"]["keys"] = ["held_out_compounds", "public:dose"]
    [p] = only(write_sandbox(data), "invalid_value")
    assert p.path == "final_submission.fields.predictions.keys[0]"
    assert "public:held_out_compounds" in p.message
