"""The configuration of answers handed in as files (contract 8.5): which types are files, file names, `table`
columns and `file` caps."""

import json

import pytest
from config_testdata import find, nutrient

from broadbox.config import read_sandbox_text


def read_with(fields):
    data = nutrient()
    data["final_submission"]["fields"].update(fields)
    return read_sandbox_text(json.dumps(data))


def field(result, name):
    return result.sandbox.variants[0].final_submission.fields[name]


def test_files_get_a_default_name_from_their_type():
    result = read_with({
        "v": {"type": "values", "keys": ["public:nutrients"], "as": "file", "description": "d"},
        "s": {"type": "set", "description": "d"},
        "t": {"type": "table", "columns": {"a": {"type": "text"}}, "description": "d"},
        "x": {"type": "text", "as": "file", "description": "d"},
        "r": {"type": "request", "as": "file", "role": "recorded", "description": "d"},
        "f": {"type": "file", "suffix": ".pdb", "description": "d"},
        "g": {"type": "file", "description": "d"},
    })
    assert not result.hard_failures, [p.to_dict() for p in result.problems]
    names = {n: field(result, n).file_name for n in "vstxrfg"}
    assert names == {"v": "v.csv", "s": "s.jsonl", "t": "t.csv", "x": "x.md", "r": "r.json", "f": "f.pdb", "g": "g"}
    assert field(result, "effects").file_name is None


@pytest.mark.parametrize("decl,path", [
    ({"type": "number", "as": "file", "description": "d"}, "final_submission.fields.t.as"),
    ({"type": "set", "as": "inline", "description": "d"}, "final_submission.fields.t.as"),
    ({"type": "text", "file": "t.md", "description": "d"}, "final_submission.fields.t.file"),
    ({"type": "text", "as": "file", "file": "../t.md", "description": "d"}, "final_submission.fields.t.file"),
    ({"type": "text", "as": "file", "file": "a/t.md", "description": "d"}, "final_submission.fields.t.file"),
    ({"type": "text", "as": "file", "file": ".hidden.md", "description": "d"}, "final_submission.fields.t.file"),
    ({"type": "values", "keys": ["public:nutrients"], "as": "file", "file": "t.xlsx", "description": "d"},
     "final_submission.fields.t.file"),
    ({"type": "file", "max_mib": 300, "description": "d"}, "final_submission.fields.t.max_mib"),
    ({"type": "file", "suffix": "pdb", "description": "d"}, "final_submission.fields.t.suffix"),
    ({"type": "file", "suffix": ".pdb", "file": "t.cif", "description": "d"}, "final_submission.fields.t.file"),
])
def test_each_file_rule_is_a_hard_failure_at_its_path(decl, path):
    result = read_with({"t": decl})
    assert any(p.path == path for p in result.hard_failures), [p.to_dict() for p in result.problems]


def test_two_fields_cannot_share_one_file():
    result = read_with({
        "a": {"type": "set", "file": "m.json", "description": "d"},
        "b": {"type": "set", "file": "M.json", "description": "d"},
    })
    assert find(result, path="final_submission.fields.b")


@pytest.mark.parametrize("columns,path", [
    ({}, "final_submission.fields.t.columns"),
    ({"a": {"type": "choice"}}, "final_submission.fields.t.columns.a.from"),
    ({"a": {"type": "text", "min": 1}}, "final_submission.fields.t.columns.a.min"),
    ({"a": {"type": "number", "min": 2, "max": 1}}, "final_submission.fields.t.columns.a"),
    ({"a b": {"type": "text"}}, "final_submission.fields.t.columns.a b"),
    ({"a": {"type": "colour"}}, "final_submission.fields.t.columns.a.type"),
])
def test_table_columns_are_checked(columns, path):
    result = read_with({"t": {"type": "table", "columns": columns, "description": "d"}})
    assert any(p.path == path for p in result.problems), [p.to_dict() for p in result.problems]


def test_a_table_needs_its_columns():
    result = read_with({"t": {"type": "table", "description": "d"}})
    assert find(result, "missing_entry", "final_submission.fields.t.columns")
