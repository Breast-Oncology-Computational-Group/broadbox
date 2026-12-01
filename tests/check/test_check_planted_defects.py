"""`check` is tested too (contract 13.9): each case takes a sound fixture, plants exactly one defect in a
temporary copy, and asserts that the named test reports it, with a message a coding assistant can act on.

A case names its base, what was planted, and what must catch it, as `expected.json` does in the contract:
`{"base": ..., "defect": ..., "caught_by": [{"tool": "check", "test": ..., "status": ...}]}`.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import pytest
from check_helpers import check, copy_sandbox, edit, findings, statuses

from broadbox.pack import PackError, collect

SOUND_FLAGS = {"nutrient-effects": {"E10"}, "nutrient-effects-fixed": {"E10"}, "recorded-measurements": set(),
               "small-model": set(), "gene-network": {"D5", "E10"}}


@dataclass
class Case:
    name: str
    base: str
    defect: str
    plant: Callable[[Path], None]
    test: str
    status: str
    words: tuple = ()          # each must appear in the finding's message, fix or place
    variant: str | None = None


def _rewrite_json(path: Path, change) -> None:
    data = json.loads(path.read_text(encoding="utf-8"))
    change(data)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


# --- the plants ------------------------------------------------------------------------------------------------

def misspelled_entry(folder):
    edit(folder / "sandbox.json", '"budget": 8', '"bugdet": 8')


def specification_disagrees(folder):
    edit(folder / "SPECIFICATION.md", "Budget: 8", "Budget: 12")


def oracle_raises(folder):
    edit(folder / "sandbox.py", "def oracle(request, hidden, context):        # run one experiment, return its report\n",
         "def oracle(request, hidden, context):\n"
         "    if \"J\" in request[\"nutrients\"]:\n"
         "        raise KeyError(\"no rule for nutrient J in \" + str(hidden))\n")


def oracle_answers_invalid_request(folder):
    # The format no longer says which nutrients exist, and `oracle` answers an unknown one with a report that
    # says "error" where it should never have been asked.
    edit(folder / "sandbox.json", '"items": {"enum": ["A", "B", "C", "D", "E", "F", "G", "H", "I", "J"]}',
         '"items": {"type": "string", "minLength": 1, "maxLength": 1}')
    edit(folder / "sandbox.py", "def oracle(request, hidden, context):        # run one experiment, return its report\n",
         "def oracle(request, hidden, context):\n"
         "    if any(n not in NAMES for n in request[\"nutrients\"]):\n"
         "        return {\"error\": \"unknown nutrient\"}\n")


def oracle_ignores_hidden_system(folder):
    edit(folder / "sandbox.py", 'return {"growth": 3 + sum(hidden["effects"][n] for n in request["nutrients"])}',
         'return {"growth": 3 + len(request["nutrients"])}')


def oracle_ignores_request(folder):
    edit(folder / "sandbox.py", 'return {"growth": 3 + sum(effects[n] for n in request["nutrients"])}',
         'return {"growth": 3 + sum(effects.values())}')


def evaluate_returns_zero_for_missing(folder):
    edit(folder / "sandbox.py", "stated, truth = submission[\"effects\"], hidden[\"effects\"]",
         "stated, truth = submission.get(\"effects\") or dict.fromkeys(NAMES, 0), hidden[\"effects\"]")
    edit(folder / "sandbox.py", "sum(abs(stated[n] - truth[n]) for n in NAMES) / len(NAMES)}",
         "0 if \"effects\" not in submission else sum(abs(stated[n] - truth[n]) for n in NAMES) / len(NAMES)}")


def all_zeros_wins(folder):
    edit(folder / "sandbox.py", "sum(abs(stated[n] - truth[n]) for n in NAMES) / len(NAMES)}",
         "sum(abs(stated[n]) * (1 + abs(stated[n] - truth[n])) for n in NAMES) / len(NAMES)}")


def reference_outscored_by_a_constant(folder):
    edit(folder / "sandbox.py", '"reference": {"effects": truth}}}',
         '"reference": {"effects": {n: -v for n, v in truth.items()}}}}')


def hidden_value_in_public_json(folder):
    truth = json.loads((folder / "private" / "reference.json").read_text())
    _rewrite_json(folder / "public.json", lambda d: d.update(known_effects=truth["effects"]))


def hidden_value_in_example(folder):
    truth = (folder / "private" / "reference.json").read_text()
    (folder / "examples" / "submission.json").write_text(truth)


def held_out_values_in_example(folder):
    from broadbox.runtime import open_runtime

    rt = open_runtime(folder)
    try:
        answer = rt.reference(rt.build_world()).answer
    finally:
        rt.close()
    _rewrite_json(folder / "examples" / "submission.json", lambda d: d.update(predictions=answer["predictions"]))


HELD_OUT = ["Compound 03", "Compound 06", "Compound 07", "Compound 13", "Compound 15", "Compound 16",
            "Compound 23", "Compound 25", "Compound 29", "Compound 38"]


def held_out_rows_in_a_public_csv(folder):
    # The rows of the held-out compounds, copied line by line. No file is a copy of the private table, and the
    # values are the raw replicates, which the reference answer (their means) never holds as such.
    rows = (folder / "private" / "viability.csv").read_text().splitlines()
    (folder / "notes").mkdir()
    (folder / "notes" / "heldout_rows.csv").write_text(
        "\n".join([rows[0]] + [r for r in rows[1:] if r.split(",")[0] in HELD_OUT]) + "\n")


def held_out_values_in_another_layout(folder):
    # Only the value column of two held-out compounds, under another header, tab-separated.
    rows = [r.split(",") for r in (folder / "private" / "viability.csv").read_text().splitlines()[1:]]
    lines = ["sample\tresponse"] + [f"s{i}\t{r[3]}" for i, r in enumerate(rows) if r[0] in HELD_OUT[:2]]
    (folder / "notes.tsv").write_text("\n".join(lines) + "\n")


def whole_table_with_crlf(folder):
    data = (folder / "private" / "viability.csv").read_bytes()
    (folder / "notes").mkdir()
    (folder / "notes" / "table.csv").write_bytes(data.replace(b"\n", b"\r\n"))


def held_out_values_in_the_specification(folder):
    # The scientist's Example line holds one real measurement of a held-out compound: three replicate wells.
    rows = [r.split(",") for r in (folder / "private" / "viability.csv").read_text().splitlines()[1:]]
    wells = [r[3] for r in rows if r[0] == "Compound 03" and r[1] == "0.3"]
    edit(folder / "SPECIFICATION.md", "| Compound 17, 1 uM | 0.40, 0.45, 0.43 |",
         f"| Compound 17, 1 uM | {', '.join(wells)} |")


def bought_values_in_the_example_report(folder):
    # The example report is a real one: the three wells of an open compound, which an agent should pay for.
    rows = [r.split(",") for r in (folder / "private" / "viability.csv").read_text().splitlines()[1:]]
    wells = [float(r[3]) for r in rows if r[0] == "Compound 17" and r[1] == "1"]
    (folder / "examples" / "report.json").write_text(json.dumps({"viability": wells}) + "\n")


def private_folder_in_capitals(folder):
    os.rename(folder / "private", folder / "Private")


def held_out_compound_in_example_request(folder):
    # The team lists its own held-out compounds, and the example request names one of them.
    from broadbox.runtime import open_runtime
    from broadbox.server.envelope import plain

    rt = open_runtime(folder)
    try:
        cases = plain(rt.held_out(rt.build_world())["held_out_compounds"].cases)
    finally:
        rt.close()
    (folder / "private" / "held_out.json").write_text(json.dumps(cases))
    edit(folder / "sandbox.json", '"cases": {"pick": 10}', '"cases": "private:held_out.json"')
    edit(folder / "SPECIFICATION.md", "picked by BroadBox (default)", "listed by us")
    (folder / "examples" / "request.json").write_text('{"compound": "Compound 03", "dose": 1}\n')


def literal_budget_in_instructions(folder):
    (folder / "instructions.md").write_text("Find what each nutrient does. You have 8 experiments.\n")


def unknown_variable(folder):
    (folder / "instructions.md").write_text("Find what each nutrient does. You have {{bugdet}} experiments.\n")


def strategy_crashes(folder):
    edit(folder / "strategies" / "one_at_a_time.py", "    effects = {n: 0 for n in NAMES}\n",
         "    effects = {n: 0 for n in NAMES}\n    effects[\"K\"] = 1 / (base - base)\n")


def private_file_linked_from_public(folder):
    os.symlink(folder / "private" / "world.json", folder / "world.json")


def oracle_keeps_state(folder):
    edit(folder / "sandbox.py", "def oracle(request, hidden, context):        # run one experiment, return its report\n"
         "    return {\"growth\": 3 + sum(hidden[\"effects\"][n] for n in request[\"nutrients\"])}",
         "CALLS = []\n\n"
         "def oracle(request, hidden, context):\n"
         "    CALLS.append(1)\n"
         "    return {\"growth\": 3 + len(CALLS) % 2 + sum(hidden[\"effects\"][n] for n in request[\"nutrients\"])}")


def oracle_leaks_hidden_state(folder):
    edit(folder / "sandbox.json", '"properties": {"growth": {"type": "integer"}},\n      "required": ["growth"]',
         '"properties": {"growth": {"type": "integer"}, "trace": {"type": "string"}},\n      "required": ["growth"]')
    edit(folder / "sandbox.py", "    return {\"growth\": 3 + sum(hidden[\"effects\"][n] for n in request[\"nutrients\"])}",
         "    return {\"growth\": 3 + sum(hidden[\"effects\"][n] for n in request[\"nutrients\"]),\n"
         "            \"trace\": \"state: \" + str(sorted(hidden.items()))}")


def giveaway_word_in_field_description(folder):
    edit(folder / "sandbox.json", '"name": "nutrient-effects",', '"name": "nutrient-effects",\n  "giveaway_words": ["additive"],')
    edit(folder / "sandbox.json", "The nutrients added to the medium.", "The nutrients added to the medium; effects are additive.")


def instructions_name_a_missing_file(folder):
    (folder / "instructions.md").write_text("Find what each nutrient does. The plate map is in `data/plates.csv`.\n")


def web_access_with_computable_reports(folder):
    edit(folder / "sandbox.json", '"report": {"scores_hidden_sets": true},',
         '"report": {"scores_hidden_sets": true},\n  "web_access": {"reason": "to read about buffers"},')


def evaluation_answer_missing(folder):
    text = (folder / "SPECIFICATION.md").read_text()
    start = text.index("Evaluation: ")
    end = text.index("Shortcuts:")
    (folder / "SPECIFICATION.md").write_text(text[:start] + text[end:])


def example_submission_for_another_variant(folder):
    (folder / "examples" / "large" / "submission.json").unlink()


def refused_example_is_accepted(folder):
    # The specification says a level is one of three values; the format now accepts any number.
    edit(folder / "sandbox.json", '"enum": [0, 0.5, 1],', '"type": "number", "minimum": 0, "maximum": 1,')


CASES = [
    Case("misspelled entry", "nutrient-effects", "`budget` is written `bugdet`", misspelled_entry,
         "H5", "hard_failure", ("bugdet", "budget", "sandbox.json")),
    Case("specification disagrees with the settings", "nutrient-effects",
         "the Budget line says 12 and `budget` is 8", specification_disagrees,
         "H1", "hard_failure", ("12", "8", "SPECIFICATION.md", "budget")),
    Case("oracle raises on a valid request", "nutrient-effects", "`oracle` raises for nutrient J", oracle_raises,
         "A3", "hard_failure", ("KeyError", "sandbox.py", "oracle")),
    Case("oracle answers an invalid request with an error-shaped report", "nutrient-effects",
         "an unknown nutrient reaches `oracle`, which returns {\"error\": ...}", oracle_answers_invalid_request,
         "A6", "hard_failure", ("examples/refused/unknown_nutrient.json", "must be refused", "request format")),
    Case("the oracle ignores the hidden system", "nutrient-effects",
         "every check world returns the same report for each request", oracle_ignores_hidden_system,
         "A10", "flag", ("another check world", "`hidden` argument", "sandbox.py: oracle")),
    Case("the oracle ignores the request", "nutrient-effects-fixed",
         "every request returns the same report", oracle_ignores_request,
         "A10", "flag", ("the same report", "`request` argument", "sandbox.py: oracle")),
    Case("evaluate returns 0 for a missing answer", "nutrient-effects",
         "`evaluate` scores an absent answer as 0", evaluate_returns_zero_for_missing,
         "C7", "hard_failure", ("effect_error", "missing", "sandbox.py: evaluate")),
    Case("a scoring that an all-zeros answer wins", "nutrient-effects",
         "the error is weighted by the size of the stated effect", all_zeros_wins,
         "C3", "hard_failure", ("all zeros", "better than the reference answer")),
    Case("a reference answer that a constant outscores", "nutrient-effects",
         "`instances` returns the negated truth as the reference answer", reference_outscored_by_a_constant,
         "C3", "hard_failure", ("better than the reference answer", "reference")),
    Case("a hidden value copied into public.json", "nutrient-effects-fixed",
         "the true effects are a public list", hidden_value_in_public_json,
         "E3", "hard_failure", ("public.json", "never-shown")),
    Case("a hidden value copied into an example file", "nutrient-effects-fixed",
         "the example final submission is the reference answer", hidden_value_in_example,
         "E3", "hard_failure", ("examples/submission.json",)),
    Case("held-out values in a public file", "recorded-measurements",
         "the example final submission holds the held-out truths", held_out_values_in_example,
         "E3", "hard_failure", ("examples/submission.json, near line", "numbers in a row are those of the "
                                "reference answer")),
    Case("the held-out rows copied into a public CSV", "recorded-measurements",
         "`notes/heldout_rows.csv` holds the 240 rows of the held-out compounds", held_out_rows_in_a_public_csv,
         "E3", "hard_failure", ("notes/heldout_rows.csv, line 2", "numbers in a row are those of the truths "
                                "of the held-out set `held_out_compounds`")),
    Case("held-out values in a public file with another layout", "recorded-measurements",
         "`notes.tsv` holds the value column of two held-out compounds", held_out_values_in_another_layout,
         "E3", "hard_failure", ("notes.tsv", "held-out")),
    Case("the whole table copied with CRLF line endings", "recorded-measurements",
         "`notes/table.csv` is the private table saved with Windows line endings", whole_table_with_crlf,
         "E3", "hard_failure", ("notes/table.csv, line", "is a copy of `private/viability.csv`",
                                "held-out set `held_out_compounds`")),
    Case("a handful of held-out values pasted into the specification", "recorded-measurements",
         "the Example line holds the three wells of a held-out compound at one dose",
         held_out_values_in_the_specification, "E3", "hard_failure",
         ("SPECIFICATION.md, line 28", "3 numbers in a row are those of `private/viability.csv`, column "
          "`viability`, the rows of the held-out cases (the repeated measurements of one condition)")),
    Case("a real report as the example report", "recorded-measurements",
         "`examples/report.json` holds measurements the agent should pay for",
         bought_values_in_the_example_report, "E3", "flag", ("examples/report.json", "pay for", "invented")),
    Case("the private folder named in capitals", "recorded-measurements",
         "`private/` is named `Private/`, which a laptop's disk reads as the same folder",
         private_folder_in_capitals, "H5", "hard_failure", ("Private/", "private/", "lower case")),
    Case("a held-out compound named in the example request", "recorded-measurements",
         "the example request names Compound 03, which the team holds out", held_out_compound_in_example_request,
         "B1", "hard_failure", ("Compound 03", "held-out", "examples/request.json")),
    Case("a literal budget number in instructions.md", "nutrient-effects",
         "the instructions say \"You have 8 experiments\"", literal_budget_in_instructions,
         "F2", "flag", ("8", "instructions.md", "budget", "{{budget}}")),
    Case("an unknown variable", "nutrient-effects", "the instructions use {{bugdet}}", unknown_variable,
         "B6", "hard_failure", ("{{bugdet}}", "instructions.md", "{{budget}}")),
    Case("a strategy that crashes", "nutrient-effects", "the reference strategy divides by zero", strategy_crashes,
         "D1", "hard_failure", ("one_at_a_time", "ZeroDivisionError", "strategies/one_at_a_time.py")),
    Case("a private file reachable from the public archive", "nutrient-effects-fixed",
         "`world.json` is a link to `private/world.json`", private_file_linked_from_public,
         "E3", "hard_failure", ("world.json", "link", "private/")),
    # Further cases of contract 13.9 that this version's tests cover.
    Case("the oracle keeps state between calls (case 8)", "nutrient-effects",
         "the report depends on how often `oracle` was called", oracle_keeps_state,
         "A4", "hard_failure", ("two different reports", "sandbox.py: oracle")),
    Case("a report that prints the hidden state (case 6)", "nutrient-effects",
         "`oracle` puts the hidden state into a text field of the report", oracle_leaks_hidden_state,
         "E1", "hard_failure", ("token", "lab/experiments")),
    Case("a give-away word in agent-visible text (case 4)", "nutrient-effects",
         "a field description uses a listed give-away word", giveaway_word_in_field_description,
         "E10", "flag", ("additive", "giveaway_words")),
    Case("the instructions name a file that is not in the run (case 19)", "nutrient-effects",
         "the instructions point at `data/plates.csv`", instructions_name_a_missing_file,
         "F1", "flag", ("data/plates.csv", "instructions.md")),
    Case("a computable model with web access on (case 16)", "small-model",
         "`web_access` is on while `elsewhere.reports` is `computable`", web_access_with_computable_reports,
         "E16", "flag", ("computable", "web_access", "on purpose")),
    Case("the Evaluation answer is missing (case 21)", "recorded-measurements",
         "the specification has no Evaluation line", evaluation_answer_missing,
         "H1", "hard_failure", ("Evaluation", "missing")),
    Case("one example final submission for two variants", "gene-network",
         "the `large` variant has no example of its own", example_submission_for_another_variant,
         "B1", "hard_failure", ("examples/large/submission.json", "refused"), "large"),
    Case("a format looser than the specification's rule (case 27)", "gene-network",
         "the level may be any number, and `examples/refused/level_not_allowed.json` is no longer refused",
         refused_example_is_accepted, "A6", "hard_failure",
         ("examples/refused/level_not_allowed.json", "must be refused")),
]


@pytest.mark.parametrize("case", CASES, ids=[c.name for c in CASES])
def test_the_named_test_catches_the_planted_defect(case, tmp_path):
    folder = copy_sandbox(case.base, tmp_path)
    case.plant(folder)
    result = check(folder)
    found = [f for f in findings(result, case.test, case.variant) if f["status"] == case.status]
    assert found, (f"{case.test} did not report \"{case.defect}\": "
                   f"{[(t, s) for t, s in statuses(result).items() if s in ('hard_failure', 'flag', 'error')]}")
    text = " ".join(str(f.get(k) or "") for f in found for k in ("message", "fix", "where"))
    for word in case.words:
        assert word in text, f"{case.test} caught the defect, but its text lacks {word!r}: {text}"
    for f in found:
        # Contract 13.2 rule 3: the measured values where there are any, and one sentence on what to change.
        assert f.get("message") and f.get("fix")
    assert "error" not in statuses(result).values(), "a planted defect is the creator's to fix, never an `error`"
    assert result.exit_code == (1 if case.status == "hard_failure" or "hard_failure" in statuses(result).values()
                                else 0)
    printed = result.text
    section = "1. Hard failures: fix each one, or ask the core team for an exception" if case.status == "hard_failure" else \
        "2. Flags: questions for the scientist, and technical points the assistant may answer itself"
    assert f"  {case.test}" in printed[printed.index(section):]


@pytest.mark.parametrize("base", sorted(SOUND_FLAGS))
def test_a_sound_sandbox_has_no_hard_failure_and_only_its_known_flags(base, tmp_path):
    # Sound case S5 of contract 13.9: a set of flawed cases alone cannot show that a tool fails good work.
    result = check(copy_sandbox(base, tmp_path))
    found = statuses(result)
    assert "hard_failure" not in found.values() and "error" not in found.values()
    assert {t for t, s in found.items() if s == "flag"} == SOUND_FLAGS[base]
    assert result.exit_code == 0


def test_a10_asks_about_the_hidden_system_or_the_request(tmp_path):
    # A10's question names what the reports never depended on: the hidden system, or with one fixed world, the
    # request (2026-11-24, after "what is A10?").
    for base, plant, what in (("nutrient-effects", oracle_ignores_hidden_system, "which hidden system it was run on"),
                              ("nutrient-effects-fixed", oracle_ignores_request, "what was asked")):
        folder = copy_sandbox(base, tmp_path / base)
        plant(folder)
        a10 = next(f for f in findings(check(folder), "A10") if f["status"] == "flag")
        assert a10["question"] == (f"In BroadBox's test, what an experiment returned never depended on {what}. Can "
                                   "an experiment then tell the agent anything about the hidden system?")
        assert a10["answered_by"] == "assistant"


def test_a_crash_message_never_reaches_the_report(tmp_path):
    # The planted `oracle` raises with the hidden state in its message. The report names the kind of failure and
    # the place, and keeps the message in the host-side log.
    folder = copy_sandbox("nutrient-effects", tmp_path)
    oracle_raises(folder)
    result = check(folder)
    assert "no rule for nutrient J" not in result.text
    assert "no rule for nutrient J" not in json.dumps(result.report)
    assert "no rule for nutrient J" in (folder / ".broadbox" / "check-faults.log").read_text()


def test_pack_refuses_the_private_link_too(tmp_path):
    folder = copy_sandbox("nutrient-effects-fixed", tmp_path)
    private_file_linked_from_public(folder)
    with pytest.raises(PackError, match="world.json"):
        collect(folder)


def test_raw_table_values_are_found_by_runs_and_ordinary_numbers_are_not():
    # The rules behind the planted table cases: a row as the table writes it, a value column top to bottom, and
    # the replicate values of one condition as one short run. Small whole numbers and even steps never count.
    from broadbox.check.leak import Runs, column_numbers, text_numbers

    runs = Runs(4, 8)
    runs.add([0.829, 0.825, 0.858, 0.732, 0.607, 0.657])
    runs.add_exact([0.412, 0.398, 0.405])
    runs.add_exact([1, 2, 3])                        # no measurement: small whole numbers in even steps
    runs.add_exact([0.5, 0.5, 0.5])                  # one value three times says nothing
    assert runs.found_in([7, 0.825, 0.858, 0.732, 0.607, 2]) == (0.825, 0.858, 0.732, 0.607)
    assert runs.found_in([0.829, 0.825, 0.858]) is None                  # three of a longer run are too few
    assert runs.found_in([9, 0.412, 0.398, 0.405, 9]) == (0.412, 0.398, 0.405)
    assert runs.found_in([0.412, 0.405, 0.398]) is None                  # another order is another thing
    assert runs.found_in([1, 2, 3, 4, 5, 6, 7, 8, 9, 10]) is None
    assert runs.found_in([0.5, 0.5, 0.5, 0.5]) is None
    table = "sample\tresponse\r\ns1\t0.829\r\ns2\t0.825\r\ns3\t0.858\r\ns4\t0.732\r\n"
    assert [0.829, 0.825, 0.858, 0.732] in column_numbers(table, 4)
    assert text_numbers("Compound 03,0.01,1,0.829,Class B", 4) == [3.0, 0.01, 1.0, 0.829]


def test_the_values_of_the_private_table_do_not_trip_on_the_clean_example(tmp_path):
    # Sound case: the reports an agent pays for hold bought values, and that is where they belong.
    result = check(copy_sandbox("recorded-measurements", tmp_path))
    e3 = findings(result, "E3")
    assert [f["status"] for f in e3] == ["pass"] and e3[0]["measured"]["public_files"] >= 5
