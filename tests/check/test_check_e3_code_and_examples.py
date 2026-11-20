"""Two flags of E3 added on 2026-11-20: hidden values in the sandbox's Python code (part `in_code`), and numbers of
the example that equal the real report of the example request (part `example_values`). Both are flags, never hard
failures: each can match by chance, so it asks the scientist and never blocks submission.
"""

from __future__ import annotations

import json

from check_helpers import check, edit, findings, statuses

from broadbox.check import load_policy
from broadbox.runtime import Call, open_runtime
from broadbox.server.envelope import plain


def e3_parts(result, variant=None) -> dict:
    return {f.get("part"): f for f in findings(result, "E3", variant)}


def wells(folder, compound: str, dose: str | None = None) -> list[str]:
    rows = [r.split(",") for r in (folder / "private" / "viability.csv").read_text().splitlines()[1:]]
    return [r[3] for r in rows if r[0] == compound and (dose is None or r[1] == dose)]


# --- part `in_code`: public code counts as visible to the agent -------------------------------------------------

def test_a_hidden_value_in_the_sandbox_code_is_a_flag_and_never_a_hard_failure(sandbox):
    folder = sandbox("nutrient-effects-fixed")
    (folder / "helpers.py").write_text("# the effects found earlier\nEFFECTS = [1, -1, 0, 1, -1, 0, 1, -1, 0, 1]\n")
    result = check(folder)
    found = e3_parts(result)
    assert set(found) == {"in_code"}
    f = found["in_code"]
    assert f["status"] == "flag" and f["where"] == "helpers.py, line 2"
    assert "helpers.py, line 2: 8 numbers in a row are those of the reference answer." in f["message"]
    assert "private_file" in f["fix"] and "note" in f["fix"]
    assert f["question"] == load_policy().test("E3").question_for("in_code")
    assert f["measured"] == {"places": ["helpers.py, line 2"]}
    assert result.exit_code == 0 and "hard_failure" not in statuses(result).values()


def test_held_out_values_fail_in_a_public_data_file_and_only_flag_in_code(sandbox):
    folder = sandbox("recorded-measurements")
    held = wells(folder, "Compound 03")[:6]
    (folder / "prepare_table.py").write_text(f"CHECKED = [{', '.join(held)}]\n")
    found = e3_parts(check(folder))
    assert set(found) == {"in_code"} and found["in_code"]["status"] == "flag"
    assert ("prepare_table.py, line 1: 4 numbers in a row are those of the truths of the held-out set "
            "`held_out_compounds`.") in found["in_code"]["message"]
    for value in held:
        assert value not in found["in_code"]["message"]
    # The same values in a public data file stay a hard failure, as before.
    (folder / "prepare_table.py").unlink()
    (folder / "checked.json").write_text(json.dumps({"checked": [float(x) for x in held]}) + "\n")
    found = e3_parts(check(folder))
    assert set(found) == {"never_shown"} and found["never_shown"]["status"] == "hard_failure"


def test_a_sentence_of_the_hidden_notes_in_a_docstring_is_a_flag(sandbox):
    folder = sandbox("nutrient-effects-fixed")
    edit(folder / "sandbox.py", "import json\n",
         '"""In the one fixed world, A, D, G and J help, B, E and H hinder, and C, F and I do nothing."""\n'
         "import json\n")
    found = e3_parts(check(folder))
    assert set(found) == {"in_code"} and found["in_code"]["status"] == "flag"
    assert "sandbox.py: a sentence of `private/HIDDEN.md`." in found["in_code"]["message"]


def test_code_that_names_a_category_of_the_private_data_is_no_finding(sandbox):
    # Code names the values the private data holds in order to read or filter it, as prose names them to describe
    # it. `wet-design` shows the lab's format with a combination that is also a cell of its sample results, and
    # the yeast trial's preparation script drops the rows whose notes say "blank control".
    folder = sandbox("wet-design")
    assert '"Drug F + Drug A + Drug C"' in (folder / "sandbox.py").read_text()
    assert ",Drug F + Drug A + Drug C," in (folder / "private" / "sample_results.csv").read_text()
    assert [f["status"] for f in findings(check(folder), "E3")] == ["pass"]
    folder = sandbox("yeast-growth")
    assert '"blank control"' in (folder / "prepare_table.py").read_text()
    assert [f["status"] for f in findings(check(folder), "E3")] == ["pass"]


# --- part `example_values`: the example holds invented numbers ----------------------------------------------------

def test_a_real_measurement_in_the_example_report_and_the_example_line_is_a_flag(sandbox):
    folder = sandbox("recorded-measurements")
    real = wells(folder, "Compound 17", "1")           # the example request is Compound 17 at 1 uM
    (folder / "examples" / "report.json").write_text(f'{{"viability": [0.40, {real[1]}, 0.43]}}\n')
    edit(folder / "SPECIFICATION.md", "| Compound 17, 1 uM | 0.40, 0.45, 0.43 |",
         f"| Compound 17, 1 uM | {real[2]}, 0.45, 0.43 |")
    result = check(folder)
    found = e3_parts(result)
    assert set(found) == {"example_values"}           # one real number is no run, so `bought` does not see it
    f = found["example_values"]
    assert f["status"] == "flag" and f["where"] == "examples/report.json, line 1"
    assert "examples/report.json, line 1: 1 of its 3 numbers." in f["message"]
    assert "SPECIFICATION.md, line 29 (the Example line): 1 of its 3 numbers." in f["message"]
    assert f["measured"] == {"places": ["examples/report.json, line 1", "SPECIFICATION.md, line 29 (the Example line)"],
                             "same_numbers": 2}
    for value in real:
        assert value not in f["message"] + f["fix"]
    assert f["question"] == load_policy().test("E3").question_for("example_values")
    assert "invented numbers" in f["question"] and "real measurements?" in f["question"]
    assert result.exit_code == 0


def test_every_replicate_of_the_condition_counts_when_a_run_reads_one_at_a_time(sandbox):
    # With `repeats: fresh` a report holds one replicate well, and which one comes first depends on the world. A
    # real well in the example is found whichever it is.
    for well in wells(sandbox("recorded-measurements"), "Compound 17", "1"):
        folder = sandbox("recorded-measurements")
        edit(folder / "sandbox.json", '"budget": 60,', '"budget": 60,\n  "repeats": "fresh",')
        (folder / "examples" / "report.json").write_text(f'{{"viability": {well}}}\n')
        found = e3_parts(check(folder))
        assert "example_values" in found and found["example_values"]["status"] == "flag", well


def test_a_model_prediction_without_noise_in_the_example_is_found_in_every_variant(sandbox):
    # `small-model` adds noise to a report during a run and reports the prediction itself after the lock. Both
    # variants compare the example with the report of the lock too, since the evaluation is that report.
    folder = sandbox("small-model")
    rt = open_runtime(folder, "default", "one_shot")
    try:
        out = rt.oracle(rt.build_world(None), json.loads((folder / "examples" / "request.json").read_text()),
                        Call(mode="final"))
    finally:
        rt.close()
    (folder / "examples" / "report.json").write_text(json.dumps(plain(out.report), indent=2) + "\n")
    result = check(folder)
    for variant in ("one_shot", "with_feedback"):
        f = e3_parts(result, variant)["example_values"]
        assert f["status"] == "flag" and "all 10 of its numbers" in f["message"], variant


def test_the_request_public_lists_0_and_1_are_never_compared(sandbox):
    # The clean `small-model` example echoes its request (pH 7.0, 100 mM, 10 percent), as the real report does.
    assert [f["status"] for f in findings(check(sandbox("small-model")), "E3")] == ["pass"]
    # Nutrients B and E each hinder: the real growth is 1, and an example that says 1 shows nothing.
    folder = sandbox("nutrient-effects-fixed")
    (folder / "examples" / "request.json").write_text('{"nutrients": ["B", "E"]}\n')
    (folder / "examples" / "report.json").write_text('{"growth": 1}\n')
    assert [f["status"] for f in findings(check(folder), "E3")] == ["pass"]


def test_a_sandbox_drawn_per_run_is_not_compared(sandbox):
    # `gene-network` draws its hidden network per run (`instances`): no example can show one fixed system.
    folder = sandbox("gene-network")
    rt = open_runtime(folder, "default", "small")
    try:
        out = rt.oracle(rt.build_world(1), json.loads((folder / "examples" / "request.json").read_text()), Call())
    finally:
        rt.close()
    (folder / "examples" / "report.json").write_text(json.dumps(plain(out.report)) + "\n")
    result = check(folder)
    for variant in ("small", "large"):
        assert "example_values" not in e3_parts(result, variant)


def test_a_file_that_e3_already_names_is_not_named_again(sandbox):
    # The whole real report as the example: the three wells are a run that `bought` reports, so `example_values`
    # leaves the file out.
    folder = sandbox("recorded-measurements")
    real = [float(x) for x in wells(folder, "Compound 17", "1")]
    (folder / "examples" / "report.json").write_text(json.dumps({"viability": real}) + "\n")
    found = e3_parts(check(folder))
    assert set(found) == {"bought"} and "examples/report.json, line 1" in found["bought"]["measured"]["places"]
