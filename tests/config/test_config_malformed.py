"""The reader never raises: a malformed file, a non-object root and wrong types all become problems."""

import json
import random

import pytest
from config_testdata import NUTRIENT_SIMULATOR, RECORDED_MEASUREMENTS, find, recorded

from broadbox.config import read_sandbox, read_sandbox_data, read_sandbox_text


@pytest.mark.parametrize("text, kind", [
    ("", "malformed_json"),
    ("{", "malformed_json"),
    ('{"name": "x",}', "malformed_json"),
    ('{"budget": NaN}', "malformed_json"),
    ('{"budget": Infinity}', "malformed_json"),
    ("﻿{}", "malformed_json"),
    ("[]", "wrong_type"),
    ("[1, 2]", "wrong_type"),
    ('"text"', "wrong_type"),
    ("42", "wrong_type"),
    ("null", "wrong_type"),
    ("[" * 100000 + "]" * 100000, "malformed_json"),
])
def test_unreadable_files_give_one_problem(text, kind):
    result = read_sandbox_text(text)
    assert result.sandbox is None
    [p] = result.problems
    assert p.kind == kind and p.path == "$" and p.severity == "hard_failure"
    assert not result.ok


def test_not_utf8(tmp_path):
    (tmp_path / "sandbox.json").write_bytes(b'{"name": "\xff"}')
    result = read_sandbox(tmp_path)
    assert result.problems[0].kind == "unreadable" and "UTF-8" in result.problems[0].message


def test_empty_object_lists_every_missing_required_entry():
    result = read_sandbox_text("{}")
    missing = {p.path for p in find(result, "missing_entry")}
    assert {"name", "authors", "oracle.kind", "budget", "results", "final_submission.fields"} <= missing
    assert result.sandbox is not None


@pytest.mark.parametrize("mutate, path", [
    (lambda d: d.update(name=5), "name"),
    (lambda d: d.update(authors="A. Scientist"), "authors"),
    (lambda d: d.update(authors=[]), "authors"),
    (lambda d: d.update(budget="60"), "budget"),
    (lambda d: d.update(budget=-1), "budget"),
    (lambda d: d.update(budget=True), "budget"),
    (lambda d: d.update(oracle="replay"), "oracle"),
    (lambda d: d["oracle"].update(kind=1), "oracle.kind"),
    (lambda d: d.update(results={}), "results"),
    (lambda d: d.update(results=[]), "results"),
    (lambda d: d["results"].append("r"), "results[2]"),
    (lambda d: d.update(held_out=[]), "held_out"),
    (lambda d: d["held_out"]["held_out_compounds"].update(cases={"pick": 0}), "held_out.held_out_compounds.cases.pick"),
    (lambda d: d["held_out"]["held_out_compounds"].update(cases={"pick": 2.5}), "held_out.held_out_compounds.cases.pick"),
    (lambda d: d.update(final_submission={"fields": []}), "final_submission.fields"),
    (lambda d: d["final_submission"]["fields"].update(x=3), "final_submission.fields.x"),
    (lambda d: d.update(experiment={"limit": 0}), "experiment.limit"),
    (lambda d: d.update(experiment={"max_seconds": 0}), "experiment.max_seconds"),
    (lambda d: d.update(experiment={"max_seconds": "long"}), "experiment.max_seconds"),
    (lambda d: d.update(web_access=True), "web_access"),
    (lambda d: d.update(variants={}), "variants"),
    (lambda d: d.update(variants=["a"]), "variants[0]"),
    (lambda d: d.update(variants=[{"name": "a", "settings": [1]}]), "variants[0].settings"),
    (lambda d: d.update(tasks="t"), "tasks"),
    (lambda d: d["oracle"]["replay"].update(table="viability.csv"), "oracle.replay.table"),
    (lambda d: d["oracle"]["replay"].update(table="private:../secret.csv"), "oracle.replay.table"),
    (lambda d: d["oracle"]["replay"].update(table="private:/etc/passwd"), "oracle.replay.table"),
    (lambda d: d["final_submission"]["fields"]["predictions"].update(min=2), "final_submission.fields.predictions"),
    (lambda d: d.update(check_notes=[{"note": "n"}]), "check_notes[0].test"),
    (lambda d: d.update(check_notes=[{"test": "C10", "note": "n", "by": "scientist"}]), "check_notes[0].by"),
    (lambda d: d.update(check_notes=[{"test": "C10", "note": "n", "by": True}]), "check_notes[0].by"),
])
def test_wrong_types_and_values_are_problems(mutate, path):
    data = recorded()
    mutate(data)
    result = read_sandbox_text(json.dumps(data))
    paths = {p.path for p in result.problems}
    assert path in paths, [p.to_dict() for p in result.problems]
    assert all(p.severity == "hard_failure" and p.message for p in result.problems)


def test_random_mutations_never_raise():
    rng = random.Random(1)
    junk = [None, True, 0, -1, "x", "public:", "private:", [], {}, [None], {"": 1}, 10**400, "\u0000"]
    for base in (json.loads(RECORDED_MEASUREMENTS), json.loads(NUTRIENT_SIMULATOR)):
        paths = []

        def collect(node, trail):
            paths.append(trail)
            if isinstance(node, dict):
                for k, v in node.items():
                    collect(v, trail + (k,))
            elif isinstance(node, list):
                for i, v in enumerate(node):
                    collect(v, trail + (i,))

        collect(base, ())
        for _ in range(400):
            data = json.loads(json.dumps(base))
            trail = rng.choice(paths[1:])
            node = data
            for step in trail[:-1]:
                node = node[step]
            node[trail[-1]] = rng.choice(junk)
            text = json.dumps(data)
            result = read_sandbox_text(text)
            assert result.sandbox is not None
            for p in result.problems:
                assert p.message and p.path


def test_read_sandbox_data_accepts_any_python_value():
    for value in (None, 3, "x", [], object()):
        result = read_sandbox_data(value)
        assert result.sandbox is None and result.problems


def test_extreme_numbers_do_not_raise():
    data = recorded()
    data["experiment"] = {"minimum": 3, "price": "PRICE"}
    text = json.dumps(data).replace('"PRICE"', "1e-999999").replace('"budget": 60', '"budget": 1e999999')
    result = read_sandbox_text(text)
    assert result.sandbox is not None
    assert result.sandbox.task().variant("default").config_digest.startswith("sha256:")


def test_a_note_may_say_the_assistant_answered_it_and_nothing_else():
    # 2026-11-21: `"by": "assistant"` marks a note the coding assistant wrote for a technical flag, which the
    # scientist never saw. Without `by` the scientist confirmed the note; any other value is a problem.
    data = recorded()
    data["check_notes"] = [{"test": "C10", "variant": None, "by": "assistant", "note": "The scores stay back."},
                           {"test": "E10", "variant": None, "note": "Confirmed by the scientist."}]
    result = read_sandbox_text(json.dumps(data))
    assert list(result.problems) == []
    assert result.sandbox.check_notes[0]["by"] == "assistant" and "by" not in result.sandbox.check_notes[1]
    data["check_notes"][1]["by"] = "scientist"
    [problem] = read_sandbox_text(json.dumps(data)).problems
    assert problem.path == "check_notes[1].by" and problem.test == "H5"
    assert "can only be `assistant`" in problem.message and "leave `by` out" in problem.message
