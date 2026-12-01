"""The spelling half of test E7: a listed held-out case must be refused however it is spelled.

The sandbox is `gene_levels.py`: a request names a gene by free text, and two genes are held out. The runtime's
same-case rule folds case, whitespace and Unicode compatibility forms. `check` probes spellings beyond that as
well, because a sandbox may tidy names further than the rule does.
"""

from __future__ import annotations

import json
import re
import unicodedata

import gene_levels
from check_helpers import by_id, check

from broadbox.check.functional import reproduces, spellings


def tidy(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9]", "", unicodedata.normalize("NFKC", name)).upper()


def test_a_held_out_case_that_another_spelling_reaches_is_a_hard_failure_with_the_spelling_shown(tmp_path):
    folder = gene_levels.make(tmp_path / "gene-levels")
    gene_levels.normalise(folder)          # the planted defect: validator and oracle tidy the name first
    result = check(folder)
    e7 = by_id(result)["E7"]
    assert e7["status"] == "hard_failure" and e7["severity"] == "hard_failure" and e7["part"] == "spelling_variant"
    assert result.exit_code == 1
    measured = e7["measured"]
    assert measured["field"] == "gene" and measured["case"] in gene_levels.HELD
    assert measured["spelling"] != measured["case"] and tidy(measured["spelling"]) == measured["case"]
    assert 0 < measured["spellings_that_ran"] <= measured["spellings_tried"]
    # The message shows the request as sent, so that a space or a newline in it can be seen.
    assert json.dumps({"gene": measured["spelling"]}, ensure_ascii=False) in e7["message"]
    assert "was run, charged and answered with the case's own report" in e7["message"]
    assert "Make `gene` an `enum` of its allowed values" in e7["fix"] and "`pattern`" in e7["fix"]
    assert "`validate_request`" in e7["fix"]
    assert e7["where"] == "sandbox.json: experiment.request_schema.properties.gene; held_out.held_genes"
    assert "  E7 " in result.text[result.text.index("1. Hard failures"):result.text.index("2. Flags")]
    # The exact held-out name is still refused, so E6 alone would not have seen this.
    assert by_id(result)["E6"]["status"] == "pass"
    # Nothing hidden is printed: the held-out levels stay out of the report.
    assert "42.5" not in result.text and "17.25" not in result.text


def test_a_sandbox_that_refuses_every_other_spelling_passes(tmp_path):
    folder = gene_levels.make(tmp_path / "gene-levels")
    result = check(folder)
    e7 = by_id(result)["E7"]
    assert e7["status"] == "pass" and e7["measured"]["reached_a_held_out_case"] == 0
    assert e7["measured"]["spellings_tried"] >= 20            # two held-out genes, more than ten spellings each
    assert result.exit_code == 0
    # The numeric half of E7 (`near_copy`) is built since 2026-12-01; the report no longer lists it as not run.
    assert not any("numeric setting" in line and "not probed in this version" in line
                   for line in result.report["variants"][0]["not_tested"])


def test_the_probe_is_skipped_with_the_reason_printed_when_every_text_key_is_an_enum(tmp_path, sandbox):
    folder = gene_levels.make(tmp_path / "gene-levels")
    gene_levels.as_enum(folder)            # the fix the report recommends
    result = check(folder)
    e7 = by_id(result)["E7"]
    assert e7["status"] == "skipped" and "is an `enum`" in e7["reason"]
    assert "Other spellings of a held-out case (E7) were not tried: every text key" in " ".join(result.text.split())
    assert result.exit_code == 0
    # The recorded example names its compounds from a list, so it is skipped for the same reason.
    recorded = by_id(check(sandbox("recorded-measurements")))["E7"]
    assert recorded["status"] == "skipped" and "is an `enum`" in recorded["reason"]
    # A sandbox with no listed held-out set has nothing to probe.
    assert by_id(check(sandbox("nutrient-effects-fixed")))["E7"]["reason"].startswith("no held-out set")


def test_a_pattern_that_admits_one_spelling_stops_the_other_spellings_at_the_request_format(tmp_path):
    folder = gene_levels.make(tmp_path / "gene-levels")
    gene_levels.normalise(folder)
    data = json.loads((folder / "sandbox.json").read_text())
    data["experiment"]["request_schema"]["properties"]["gene"].update(
        {"pattern": "^[A-Z0-9]+$", "description": "The symbol of the gene to measure, in capital letters and digits."})
    (folder / "sandbox.json").write_text(json.dumps(data, indent=2) + "\n")
    result = check(folder)
    assert by_id(result)["E7"]["status"] in ("pass", "skipped") and "E7" not in [
        t for t, e in by_id(result).items() if e["status"] == "hard_failure"]


def test_the_spellings_cover_case_whitespace_unicode_forms_and_tidied_separators():
    made = dict(spellings("Gene a1"))
    values = set(made.values())
    assert {"gene a1", "GENE A1", " Gene a1", "Gene a1 ", "Gene a1\n", "Gene  a1"} <= values
    assert "Gene a1" in values and "﻿Gene a1" in values and "G​ene a1" in values
    assert "Gene a-1" in values and "Genea1" in values and "Gene a1." in values and '"Gene a1"' in values
    assert "Ｇｅｎｅ　ａ１" in values                           # full-width: NFKC reads it as the same text
    assert unicodedata.normalize("NFKC", "Ｇｅｎｅ　ａ１") == "Gene a1"
    assert "Gene a1" not in values and len(values) == len(made)    # never the original, never one twice
    assert "é" in dict(spellings("é"))["with accents written apart (Unicode NFD)"]


def test_a_probe_reproduces_a_case_when_its_report_is_the_cases_own():
    assert reproduces({"level": 42.5}, {"level": 42.5}, False, 0.95)
    assert not reproduces({"level": 63.0}, {"level": 42.5}, False, 0.95)       # another specimen, not a leak
    curve, shifted = [0.9, 0.7, 0.4, 0.1, 0.05], [1.8, 1.4, 0.8, 0.2, 0.1]
    assert reproduces({"v": shifted}, {"v": curve}, False, 0.95)               # a copy at another scale
    assert not reproduces({"v": curve[::-1]}, {"v": curve}, False, 0.95)
    assert reproduces({"level": 42.9}, {"level": 42.5}, True, 0.95)            # a noisy repeat of one number
    assert not reproduces({"level": 42.9}, {"level": 42.5}, False, 0.95)
