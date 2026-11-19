"""F2 against the real gene-network example, and file answers delivered inline in version 0.1."""

from broadbox.config import read_sandbox
from broadbox.text import answer_format_text, configured_number_flags, describe_sections
from broadbox.text import answer_format as af
from text_testdata import ROOT, recorded_raw, recorded_variant

GENE = ROOT / "examples" / "gene-network"


def gene_variants():
    return read_sandbox(GENE).sandbox.variants


def test_gene_network_instructions_raise_no_f2_flag():
    text = (GENE / "instructions.md").read_text(encoding="utf-8")
    assert configured_number_flags(text, gene_variants(), where="instructions.md") == []


def test_unwritten_defaults_are_never_compared():
    flags = configured_number_flags("Pin 0, 1 or 2 genes at level 0.5; you have 8 experiments.", gene_variants())
    by_value = {f.value: f.paths for f in flags}
    assert "0" not in by_value
    assert all("experiment.price" not in p and "final_evaluation.seeds" not in p for p in by_value.get("1", ()))
    assert any(p.startswith("final_submission.fields.wiring.max") for p in by_value["1"])
    assert any(p.startswith("experiment.request_schema.properties.pinned.maxItems") for p in by_value["2"])
    assert "0.5" not in by_value
    assert by_value["8"] == ("budget (small)",)


def test_stated_limits_are_compared_even_at_their_default():
    flags = configured_number_flags("Reports stop at 5000000 bytes and the run lasts 180 minutes.",
                                    gene_variants(), run_minutes=180)
    paths = {p for f in flags for p in f.paths}
    assert any(p.startswith("limits.report_bytes") for p in paths)
    assert any(p.startswith("limits.run_minutes") for p in paths)


def file_declared_variant():
    raw = recorded_raw()
    raw["final_submission"]["fields"]["predictions"]["as"] = "file"
    raw["final_submission"]["fields"]["predictions"]["file"] = "predictions.csv"
    return recorded_variant(raw)


def test_file_answers_are_inline_in_version_0_1():
    assert af.FILE_ANSWERS_BUILT is False
    v = file_declared_variant()
    text = answer_format_text(v)
    assert "submission/" not in text and "CSV" not in text
    limits = describe_sections(v, section="limits")["limits"]
    assert "submission/" not in limits


def test_the_switch_restores_file_text(monkeypatch):
    monkeypatch.setattr(af, "FILE_ANSWERS_BUILT", True)
    v = file_declared_variant()
    assert "Write this field as the file `submission/predictions.csv`" in answer_format_text(v)
    assert "Answers declared as files go in submission/." in describe_sections(v, section="limits")["limits"]
