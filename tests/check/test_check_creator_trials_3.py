"""Findings of the third round of creator trials (2026-11-20), at the level of `check`: a yeast growth table with
two answer tables and a key to real names that had to stay on the scientist's computer (trial 8), and an invented
enzyme drawn from written rules, copied from the `gene-network` example (trial 10). The review sheet's own
sentences are tested in `tests/spec/test_spec_creator_trials.py`, and `pack` in `tests/pack/test_pack_archives.py`.
"""

from __future__ import annotations

import ast
import json
import re
import shutil
from pathlib import Path

import pytest
from check_helpers import REPO, by_id, check, copy_sandbox, edit, findings

from broadbox.check import run_check


def flat(text: str) -> str:
    return " ".join(text.split())


def part(text: str, start: str, end: str | None = None) -> str:
    body = text[text.index(start):]
    return body[:body.index(end)] if end and end in body else body


@pytest.fixture(scope="module")
def enzyme(tmp_path_factory):
    folder = copy_sandbox("enzyme-inhibitor", tmp_path_factory.mktemp("enzyme"))
    return folder, run_check(folder)


# --- 1. `local/`: files that never leave the scientist's computer -----------------------------------------------

def test_a_file_in_local_cannot_cause_a_leak_finding(sandbox):
    # Trial 8: the key from coded names to real names and the raw lab export had nowhere to go but `private/`,
    # which `pack` ships. In `local/` they are neither public text nor private material.
    folder = sandbox("yeast-growth")
    local = folder / "local"
    local.mkdir()
    shutil.move(str(folder / "private" / "carbon_source_key.csv"), local / "carbon_source_key.csv")
    shutil.copy(folder / "private" / "growth.csv", local / "growth_copy.csv")           # a whole private file
    shutil.copy(folder / "private" / "held_out_cases.json", local / "held_out_cases.json")
    cases = json.loads((folder / "private" / "held_out_cases.json").read_text())
    truths = ", ".join(str(x) for c in cases[:4] for x in c["truth"]["growth_rate"])
    (local / "notes.md").write_text(f"Held-out wells at 37 C: {truths}\n")              # hidden values as text
    result = check(folder)
    assert by_id(result)["E3"]["status"] == "pass", by_id(result)["E3"]
    assert "local/" not in json.dumps(result.report["variants"][0]["tests"])
    assert result.counts["hard_failure"] == 0
    # The same text outside `local/` is a leak, so the scan itself still sees it.
    shutil.copy(local / "notes.md", folder / "notes.md")
    leaked = check(folder)
    assert any(f["status"] == "hard_failure" and "notes.md" in f["message"] for f in findings(leaked, "E3"))


def test_local_is_never_required_and_never_changes_the_code_digest(sandbox):
    folder = sandbox("yeast-growth")
    before = check(folder).report["variants"][0]["worlds"]
    (folder / "local").mkdir()
    (folder / "local" / "export.csv").write_text("well,value\nA1,0.123\n")
    after = check(folder)
    assert after.report["variants"][0]["worlds"] == before
    assert after.counts["hard_failure"] == 0
    from broadbox.runtime import open_runtime

    with open_runtime(folder, backend="inline") as rt:
        with_local = rt.build_world().record["code_digest"]
    shutil.rmtree(folder / "local")
    with open_runtime(folder, backend="inline") as rt:
        assert rt.build_world().record["code_digest"] == with_local


def test_code_that_runs_in_the_sandbox_may_not_read_local(sandbox):
    folder = sandbox("yeast-growth")
    (folder / "local").mkdir()
    (folder / "local" / "key.json").write_text("{}")
    sandbox_py = folder / "sandbox.py"
    sandbox_py.write_text(sandbox_py.read_text() + '\n\nfrom pathlib import Path\n'
                          'KEY = Path(__file__).parent / "local" / "key.json"\n')
    result = check(folder)
    h5 = next(f for f in findings(result, "H5") if f.get("part") == "local_folder")
    assert h5["status"] == "hard_failure"
    assert h5["message"].startswith("Code that runs when BroadBox runs the sandbox reads the folder `local/`: "
                                    "sandbox.py, line ")
    assert "prepare_table.py" in h5["fix"] and "`private/`" in h5["fix"]
    # `prepare_table.py` runs while the scientist prepares the table, so it may read `local/`; and a comment or a
    # docstring that names the folder is no code.
    edit(sandbox_py, 'KEY = Path(__file__).parent / "local" / "key.json"\n',
         '# The key to real names is in local/key.json, which only prepare_table.py reads.\n')
    prepare = folder / "prepare_table.py"
    prepare.write_text('"""Reads local/export.csv."""\nSOURCE = "local/export.csv"\n' + prepare.read_text())
    assert not [f for f in findings(check(folder), "H5") if f.get("part") == "local_folder"]


def test_a_strategy_that_reads_local_is_found_too(sandbox):
    folder = sandbox("yeast-growth")
    strategy = folder / "strategies" / "salt_response.py"
    strategy.write_text(strategy.read_text() + '\nimport os\nKEY = os.path.join("local", "key.json")\n')
    h5 = next(f for f in findings(check(folder), "H5") if f.get("part") == "local_folder")
    assert "strategies/salt_response.py, line" in h5["message"]


def test_the_instruction_file_may_not_be_in_local(sandbox):
    folder = sandbox("gene-network")
    data = json.loads((folder / "sandbox.json").read_text())
    data["instructions"] = "local/instructions.md"
    (folder / "sandbox.json").write_text(json.dumps(data, indent=2))
    result = check(folder)
    h5 = [f for f in findings(result, "H5") if f["status"] == "hard_failure"]
    assert any("`instructions` names a file in `local/`" in f["message"] for f in h5), h5


# --- 2. the gene-network example keeps its draw ranges and noise out of public code -----------------------------

def test_the_gene_network_example_keeps_draw_ranges_and_noise_in_private_variants():
    # Trial 10 copied the example and found `NOISE = 0.05` and `LOW, HIGH = 3.0, 7.0` in public `sandbox.py`.
    # Contract 9.1 lists noise settings among what is never shown; they belong in `private/variants.json`.
    folder = REPO / "examples" / "gene-network"
    settings = json.loads((folder / "private" / "variants.json").read_text())
    for variant in ("small", "large"):
        assert settings[variant] == {"noise": 0.05, "strength": [3.0, 7.0]}
    tree = ast.parse((folder / "sandbox.py").read_text())
    numbers = {node.value for node in ast.walk(tree) if isinstance(node, ast.Constant)
               and isinstance(node.value, float)}
    assert not numbers & {0.05, 3.0, 7.0}
    names = {t.id for node in ast.walk(tree) if isinstance(node, ast.Assign) for t in node.targets
             if isinstance(t, ast.Name)} | {e.id for node in ast.walk(tree) if isinstance(node, ast.Assign)
                                           for t in node.targets if isinstance(t, ast.Tuple) for e in t.elts}
    assert not names & {"NOISE", "LOW", "HIGH"}


# --- 4. scores a scientist can read --------------------------------------------------------------------------------

def test_a_yes_or_no_result_shows_the_average_of_random_answers_beside_the_floor(enzyme):
    # Trial 10: "Floor 0.00" and a random row of 0.00 read as "random guessing scores zero", while one random
    # answer in four is right. The floor counts random answers by their median, so the average stands beside it.
    _, result = enzyme
    table = part(result.text, 'Result "mechanism_correct"', 'Result "constants_error"')
    head = flat(table.split("score")[0])
    assert re.match(r'Result "mechanism_correct" \(primary, higher is better\)\. Floor 0\.00; random answers '
                    r"average 0\.\d\d\. ", head), head
    average = float(re.search(r"random answers average (0\.\d\d)", head).group(1))
    assert 0.1 < average < 0.4
    row = next(line for line in table.splitlines() if line.strip().startswith("uninformed, random"))
    assert "the floor; 100 draws, median shown, average" in row
    legend = flat(part(result.text, "How to read the tables:", "Variant easy"))
    assert ("The floor is the best score among the answers made with no knowledge: each fixed answer, and the middle "
            "score (the median) of each kind of random answer. On a yes-or-no result most random answers score 0, "
            "so their median is 0 although some are right; each table gives their average beside it.") in legend
    assert "scaled" not in legend          # raw scores only since 2026-11-21


def test_quick_modes_few_worlds_are_said_in_one_sentence_with_the_true_chance(enzyme):
    # Trial 10: a strategy right on 2 of 3 enzymes drew a flag, and nothing had said that 3 of 3 was needed.
    # The report used to say the 95th percentile is reached "one time in twenty"; on 3 worlds with one random
    # answer in four right, 2 of 3 happens about one time in 6.
    _, result = enzyme
    pooled = result.report["variants"][0]["baselines"]["mechanism_correct"]["pooled"]
    assert pooled["yes_no"] is True and pooled["needed"] == 3
    chance = pooled["chance_at_p95"]["random"]
    assert 0.08 < chance < 0.3                       # far more often than one time in twenty
    text = flat(result.text)
    sentence = re.search(r"With only 3 check worlds, this yes-or-no result is coarse: a random answer is right on 2 "
                         r"or more of the 3 about one time in (\d+), and on all 3 about one time in (\d+)\. So an "
                         r"answer counts as better than guessing only when it is right on all 3\. Full mode, which "
                         r"BroadBox runs after you submit, uses 5\.", text)
    assert sentence and int(sentence.group(1)) == round(1 / chance)
    assert int(sentence.group(2)) > 20
    gates_and_table = part(part(result.text, "3. The two gates"), "Variant easy", 'Result "constants_error"')
    assert "about one time in" in gates_and_table and "one time in twenty" not in gates_and_table
    sheet = flat(part(result.text, "Your sandbox as BroadBox understood it", "1. Hard failures"))
    assert "With only 3 check worlds (hidden systems that `check` draws from public seeds to test the sandbox), " \
           "this yes-or-no result is coarse:" in sheet
    # One bar on the sheet (2026-11-22): on a coarse result it is over averages, as D2's comparison is.
    assert pooled["bar"] == pytest.approx(2 / 3, abs=1e-6)
    assert "Better than guessing means scoring above 0.67: the most an answer made with no knowledge of the " \
           "system reaches, even with luck." in sheet
    assert "Random answers" not in sheet and "on average;" not in sheet
    paragraph = flat(part(result.text, "This result is coarse", "With only 3 check worlds"))
    assert ("The review sheet's bar for better than guessing is 0.67, set by the 95th percentile of a random "
            "answer's average (uninformed, random valid answers).") in paragraph


def test_e18_says_what_the_few_cases_are_in_a_sandbox_that_draws_a_new_system_for_each_run(enzyme):
    # Trial 10: "kept back because they rest on fewer than 10 cases: mechanism_correct (4 cases)" made no sense
    # in a sandbox with no held-out set. The 4 are the values the answer gives about the run's one enzyme.
    _, result = enzyme
    e18 = by_id(result)["E18"]
    assert e18["measured"]["held"] == {"mechanism_correct": 4, "constants_error": 4}
    assert e18["message"] == (
        "Kept back from the agent after it hands in, because each rests on fewer than 10 cases or compared values, "
        "and a score over so few can give the hidden answers away: `mechanism_correct` and `constants_error` (each 4 "
        "compared values: the agent's answers for `mechanism`, `vmax`, `km` and `ki` on the run's one hidden "
        "system). This sandbox draws its hidden system from a seed, and everyone who enters one submission round "
        "plays the same hidden systems, so these results are shown once that round ends.")
    sheet = flat(part(result.text, "Your sandbox as BroadBox understood it", "1. Hard failures"))
    assert ("because mechanism correct and constants error rest on fewer than 10 compared values and are kept back "
            "until the submission round ends, since everyone who enters a round plays the same hidden systems") \
        in sheet


def test_e18_names_the_held_out_set_of_a_fixed_table(sandbox):
    folder = sandbox("yeast-growth")
    path = folder / "private" / "held_out_cases.json"
    path.write_text(json.dumps(json.loads(path.read_text())[:6], indent=1))
    edit(folder / "SPECIFICATION.md", "(35 cases;", "(6 cases;")
    e18 = by_id(check(folder))["E18"]
    assert ("`within_class_rank_correlation_at_37C` and `mean_abs_error` (each 6 cases of the held-out set "
            "`held_out_37C`). They are shown once BroadBox stops using these hidden answers for scoring.") \
        in e18["message"]


def test_the_ranking_sentence_replaces_the_ties_paragraph(enzyme):
    _, result = enzyme
    text = flat(result.text)
    assert ("7. This task ranks final submissions by mechanism_correct alone: two final submissions with the same "
            "mechanism_correct rank equal, and constants_error is shown beside it without changing the order.") in text
    assert "how they treat ties is set by that code" not in text
    assert "computed tie width" not in text


# --- 5 and 6. two answer tables: the built-in strategies, and the reference answer --------------------------------

def two_tables(folder: Path) -> None:
    """Trial 8's design on the yeast fixture: a second scored `values` field, scored by the sandbox's own
    `evaluate`, so that the replay kit can neither form the reference answer nor fill an answer."""
    data = json.loads((folder / "sandbox.json").read_text())
    fields = data["final_submission"]["fields"]
    fields["predictions_again"] = dict(fields["predictions"], description="The same predictions, a second time.")
    (folder / "sandbox.json").write_text(json.dumps(data, indent=2))


def test_with_its_own_evaluate_the_sandbox_is_told_to_write_private_reference_json(sandbox):
    # Fix 6: "The replay kit cannot form the reference answer ... Write `evaluate` in `sandbox.py` instead" was
    # printed to a sandbox that already had `evaluate`.
    folder = sandbox("yeast-growth")
    two_tables(folder)
    result = check(folder)
    a2 = next(f for f in findings(result, "A2") if f["status"] == "hard_failure")
    assert a2["message"] == ("The replay kit cannot form the reference answer: The replay kit compares one scored "
                             "`values` field with the held-out truths; this configuration has 2.")
    assert a2["fix"].startswith("`sandbox.py` already defines `evaluate`, so write the reference answer yourself in "
                                "`private/reference.json`")
    assert a2["where"] == "private/reference.json"
    assert "Write `evaluate` in `sandbox.py` instead" not in result.text


def test_without_its_own_evaluate_the_kit_still_says_to_write_evaluate(sandbox):
    folder = sandbox("recorded-measurements")
    data = json.loads((folder / "sandbox.json").read_text())
    fields = data["final_submission"]["fields"]
    name = next(n for n, f in fields.items() if f["type"] == "values")
    fields[name + "_again"] = dict(fields[name])
    (folder / "sandbox.json").write_text(json.dumps(data, indent=2))
    from broadbox.runtime import open_runtime

    with open_runtime(folder, backend="inline") as rt:
        messages = [p.message for p in rt.problems]
    assert any(m.endswith("this configuration has 2. Write `evaluate` in `sandbox.py` instead.") for m in messages)


def test_built_in_strategies_left_out_of_the_tables_are_named_beside_them_with_the_reason(sandbox):
    # Fix 5 (trial 8): with two answer tables `group_mean` and `global_mean` vanished from the score tables and
    # nothing beside the tables said so.
    folder = sandbox("yeast-growth")
    from broadbox.runtime import open_runtime

    with open_runtime(folder, backend="inline") as rt:          # one answer table: the kit forms the reference
        reference = rt.build_world().hidden["reference"]["predictions"]
    shutil.rmtree(folder / ".broadbox", ignore_errors=True)
    two_tables(folder)
    (folder / "private" / "reference.json").write_text(json.dumps(
        {"predictions": reference, "predictions_again": reference}))
    result = check(folder)
    assert not [f for f in findings(result, "A2") if f["status"] == "hard_failure"], findings(result, "A2")
    tables = part(result.text, "3. The two gates", "4. Not tested")
    assert ("BroadBox's built-in strategies `global_mean` (a shortcut) and `group_mean` (a reference strategy) were "
            "left out of the tables above, because they fill exactly one scored table of numbers (a `values` "
            "field), and this answer has 2 (`predictions` and `predictions_again`). This is a limit of the built-in "
            "strategies and no fault of the sandbox.") in flat(tables)
    assert "strategy  group_mean" not in tables and "strategy  global_mean" not in tables
    assert result.report["variants"][0]["facts"]["builtin_not_played"].keys() == {"global_mean", "group_mean"}
