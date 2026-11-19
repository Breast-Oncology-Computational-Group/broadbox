"""Regressions from the adversarial review: held-out names spelled differently, and closed private files named
differently (probes p14 and p15)."""

import json
import os
import textwrap

import pytest

from broadbox.runtime import open_runtime
from broadbox.runtime.docker import stage_experiment_private
from broadbox.runtime.heldout import HeldOutMatcher

GENE_CONFIG = {
    "name": "gene-levels", "authors": ["A. Careless"], "oracle": {"kind": "dry"}, "budget": 5,
    "experiment": {
        "request_schema": {"type": "object", "properties": {"gene": {"type": "string", "description": "Gene."}},
                           "required": ["gene"], "additionalProperties": False},
        "report_schema": {"type": "object", "properties": {"level": {"type": "number"}}, "required": ["level"],
                          "additionalProperties": False}},
    "held_out": {"held_genes": {"mode": "listed", "kind": "new_entity", "cases": "private:held.json",
                                "same_case": ["gene"]}},
    "final_submission": {"fields": {"levels": {"type": "values", "keys": ["public:held_genes"], "min": 0,
                                               "max": 100, "description": "Level of each held-out gene."}}},
    "results": [{"name": "level_error", "direction": "lower", "meaning": "Mean absolute error of the levels."}],
}
HELD = [{"input": {"gene": "BRCA1"}, "truth": 42.5}, {"input": {"gene": "TP53"}, "truth": 7.25}]


def _gene_box(folder, sandbox_py):
    folder.mkdir()
    (folder / "sandbox.json").write_text(json.dumps(GENE_CONFIG))
    (folder / "private").mkdir()
    (folder / "private" / "held.json").write_text(json.dumps(HELD))
    (folder / "private" / "levels.json").write_text(json.dumps({"BRCA1": 42.5, "TP53": 7.25, "MYC": 3.0}))
    (folder / "sandbox.py").write_text(textwrap.dedent(sandbox_py))
    return folder


GENE_SANDBOX = """
    import json
    from broadbox import private_file
    LEVELS = json.load(open(private_file("levels.json")))
    def oracle(request, hidden, context):
        return {"level": LEVELS[request["gene"].strip().upper()]}
    def evaluate(hidden, submission, context):
        return {"level_error": 0.0}
"""


@pytest.mark.parametrize("spelling", ["BRCA1", "brca1", " BRCA1", "BRCA1 ", "BRCA1\n", "Brca1", "ＢＲＣＡ１"])
def test_listed_case_is_refused_whatever_its_case_whitespace_or_unicode_form(tmp_path, spelling):
    rt = open_runtime(_gene_box(tmp_path / "genes", GENE_SANDBOX))
    world = rt.build_world()
    matches = rt.matcher(world).match({"gene": spelling})
    assert [(m.set, m.label, m.fields[0]["got"]) for m in matches] == [("held_genes", "BRCA1", spelling)]


@pytest.mark.parametrize("other", ["BRCA2", "BRCA 1", "BRCA", "MYC", ""])
def test_same_case_rule_still_tells_different_names_apart(tmp_path, other):
    rt = open_runtime(_gene_box(tmp_path / "genes", GENE_SANDBOX))
    assert rt.matcher(rt.build_world()).match({"gene": other}) == []


def test_same_case_rule_folds_text_inside_lists_and_keeps_numbers_by_value():
    class Decl:
        mode, kind, unit, declaration = "listed", "new_condition", None, {}

        def __init__(self, same_case):
            self.same_case = same_case

    class Variant:
        held_out = {"pairs": Decl(["genes", "dose"])}

    public = {"pairs": [{"id": "pairs-1", "input": {"genes": ["BRCA1", "TP53"], "dose": 1}}]}
    m = HeldOutMatcher(Variant(), public, {})
    assert m.match({"genes": [" brca1", "tp53"], "dose": 1.0})
    assert not m.match({"genes": ["brca1", "tp53"], "dose": 2})
    assert not m.match({"genes": ["TP53", "BRCA1"], "dose": 1})  # order matters unless marked unordered


def test_two_cases_that_differ_only_in_spelling_share_a_case_key(tmp_path):
    folder = _gene_box(tmp_path / "genes", GENE_SANDBOX)
    (folder / "private" / "held.json").write_text(json.dumps(
        [{"input": {"gene": "BRCA1"}, "truth": 1}, {"input": {"gene": "brca1 "}, "truth": 2}]))
    assert any("same case key" in p.message for p in open_runtime(folder).problems)


READ_ANY = """
    import json
    from broadbox import private_file
    def oracle(request, hidden, context):
        try:
            with open(private_file(request["gene"])) as f:
                return {"level": 0, "content": f.read()}
        except Exception as e:
            return {"level": 0, "refused": type(e).__name__}
    def evaluate(hidden, submission, context):
        return {"level_error": 0.0}
"""


@pytest.mark.parametrize("backend", ["inline", "worker"])
def test_closed_private_file_is_never_returned_in_experiment_mode_under_another_name(tmp_path, backend):
    folder = _gene_box(tmp_path / "genes", READ_ANY)
    private = folder / "private"
    os.link(private / "held.json", private / "hardlink.json")
    os.symlink("held.json", private / "symlink.json")
    held_text = (private / "held.json").read_text()
    names = ["held.json", "HELD.json", "Held.JSON", "./held.json", "hardlink.json", "symlink.json"]
    rt = open_runtime(folder, backend=backend)
    try:
        world = rt.build_world()
        reports = {n: rt.oracle(world, {"gene": n}).report for n in names}
        open_name = rt.oracle(world, {"gene": "levels.json"}).report
    finally:
        rt.close()
    for name, report in reports.items():
        assert report.get("content") != held_text, name
        assert report.get("refused") in ("PrivateFileError", "FileNotFoundError"), (name, report)
    assert reports["held.json"]["refused"] == "PrivateFileError"
    assert "BRCA1" in open_name["content"]  # an open file is still open


def test_docker_staging_leaves_out_a_closed_file_under_another_name(tmp_path):
    folder = _gene_box(tmp_path / "genes", READ_ANY)
    os.link(folder / "private" / "held.json", folder / "private" / "hardlink.json")
    variant = open_runtime(folder).variant
    staged = stage_experiment_private(folder, variant, tmp_path / "staged")
    assert sorted(p.name for p in staged.iterdir()) == ["levels.json"]


def test_image_context_leaves_out_the_private_upload_under_any_spelling(tmp_path):
    from broadbox.runtime.docker import prepare_context

    folder = _gene_box(tmp_path / "genes", READ_ANY)
    case_insensitive = (folder / "PRIVATE").exists()
    if case_insensitive:  # macOS: `Private/` is the private upload too
        (folder / "private").rename(folder / "Private")
    os.symlink("Private" if case_insensitive else "private", folder / "data")
    wheel = tmp_path / "broadbox-0.1.0-py3-none-any.whl"
    wheel.write_bytes(b"wheel")
    out = prepare_context(folder, wheel, tmp_path / "ctx")
    copied = {p.name for p in (out / "sandbox").iterdir()}
    assert copied == {"sandbox.json", "sandbox.py"}
