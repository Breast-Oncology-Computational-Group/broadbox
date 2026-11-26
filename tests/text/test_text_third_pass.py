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


def test_a_field_declared_as_a_file_is_written_under_submission():
    assert af.FILE_ANSWERS_BUILT is True
    v = file_declared_variant()
    text = answer_format_text(v)
    assert "Write this field as the file `submission/predictions.csv`, not inside `answer`." in text
    assert "the header held_out_compounds,dose,predictions" in text
    assert "the call carries no file content" in text
    assert '"predictions"' not in text.split("The form of an answer, with empty values:")[-1]
    assert "Answers declared as files go in submission/, beside lab/" in describe_sections(v, section="limits")["limits"]
    assert "submission/" not in describe_sections(recorded_variant(recorded_raw()), section="limits")["limits"]


def test_tables_files_arrays_and_gzip_are_described_from_the_declaration():
    raw = recorded_raw()
    fields = raw["final_submission"]["fields"]
    fields["predictions"].update({"as": "file", "file": "predictions.npy.gz"})
    fields["rows"] = {"type": "table", "max_rows": 50, "role": "recorded", "description": "Rows.",
                      "columns": {"compound": {"type": "choice", "from": "public:held_out_compounds"},
                                  "level": {"type": "number", "min": 0, "max": 1},
                                  "kind": {"type": "choice", "from": ["up", "down"]},
                                  "why": {"type": "text", "max_chars": 80}}}
    fields["structure"] = {"type": "file", "suffix": ".pdb", "max_mib": 5, "role": "recorded",
                           "description": "A structure."}
    text = answer_format_text(recorded_variant(raw), {"held_out_compounds": ["Compound 03"] * 10,
                                                     "dose": [0.01] * 8})
    assert "`submission/predictions.npy.gz`" in text and "of shape (10, 8)" in text and "Compress it with gzip." in text
    assert "At most 20 MiB, and 64 MiB once decompressed." in text
    assert ("a table of rows with the columns `compound` (one item of the list `held_out_compounds`), `level` "
            "(a number from 0 to 1), `kind` (one of up and down) and `why` (text of at most 80 characters)") in text
    assert "as many rows as you decide, at most 50" in text
    assert "A CSV file whose first line is the header compound,level,kind,why" in text
    assert "`submission/structure.pdb`" in text and "a file ending in .pdb." in text and "At most 5 MiB." in text
