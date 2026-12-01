"""What three usability trials found in `check` (2026-11-18), one group of tests per finding.

In each trial a fresh coding assistant and a simulated scientist built a sandbox from the starter repository
alone. Two of the sandboxes are kept as fixtures (`fixtures/README.md`): a yeast growth table with a listed
held-out set of conditions, and an invented enzyme whose primary result is a choice among four.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys

import pytest
from check_helpers import REPO, by_id, check, copy_sandbox, edit, findings, small_policy, statuses

from broadbox.check import load_policy, run_check
from broadbox.check.policy import Policy
from broadbox.spec.ready import ONCE_FULL

READY = ONCE_FULL


def flat(text: str) -> str:
    return " ".join(text.split())


def part(text: str, start: str, end: str | None = None) -> str:
    text = text[text.index(start):]
    return text[:text.index(end)] if end else text


def policy_with(**sampling) -> Policy:
    """The shipped policy with other sample sizes (and its full number of random draws)."""
    base = load_policy()
    raw = json.loads(json.dumps(base.raw))
    raw["sampling"].update(sampling)
    return Policy(version=base.version, profile=base.profile, sampling=raw["sampling"], thresholds=base.thresholds,
                  probes=base.probes, release=base.release, creator_bounds=base.creator_bounds, tests=base.tests,
                  raw=raw)


@pytest.fixture(scope="module")
def yeast(tmp_path_factory):
    folder = copy_sandbox("yeast-growth", tmp_path_factory.mktemp("yeast"))
    return folder, run_check(folder)


@pytest.fixture(scope="module")
def enzyme(tmp_path_factory):
    folder = copy_sandbox("enzyme-inhibitor", tmp_path_factory.mktemp("enzyme"))
    return folder, run_check(folder)


def pointers(text: str) -> list[str]:
    """Every test id that a line of the report points at with "see"."""
    named = []
    for m in re.finditer(r"\bsee ((?:[A-H]\d{1,2})(?:(?:, | and | or )[A-H]\d{1,2})*)", flat(text)):
        named += re.findall(r"[A-H]\d{1,2}", m.group(1))
    return sorted(set(named))


def printed(text: str, test: str) -> bool:
    """The test has a line of its own: a block in part 1, 2 or 3, or a line of part 4."""
    return bool(re.search(rf"^\s+{test}\s", text, re.M) or re.search(rf"^\s+(?:[A-H]\d+, )*{test}(?:, [A-H]\d+)*: ",
                                                                      text, re.M))


# --- 1. a built-in strategy that does not apply ---------------------------------------------------------------

NEEDS = "the kit's strategies need held-out entities named by one key column"


def test_a_built_in_strategy_that_stops_is_left_out_with_its_reason_and_is_never_an_error(sandbox, monkeypatch):
    # The trial: the replay kit's two strategies stopped with a ValueError on a design they were not written
    # for, D1 became an `error` (exit 2), and Gate 1 pointed at a D2 that was never printed.
    def stops(kit, *, by_group):
        def play(box, rng):
            raise ValueError(NEEDS)
        return play

    monkeypatch.setattr("broadbox.replay.strategies._make", stops)
    result = check(sandbox("recorded-measurements"))
    found = statuses(result)
    assert "error" not in found.values() and result.exit_code == 0 and result.counts["error"] == 0
    assert found["D1"] == "pass"                       # no strategy of the creator failed
    d2 = by_id(result)["D2"]
    assert d2["status"] == "unchecked"
    assert d2["reason"] == ("BroadBox's built-in reference strategy `group_mean` does not apply to this sandbox "
                            f"({NEEDS}), and the sandbox declares no reference strategy of its own (see D6)")
    assert found["D6"] == "flag" and "Write one in `strategies/`" in by_id(result)["D6"]["fix"]
    text = flat(result.text)
    # One line beside the tables names both and why (creator trials of 2026-11-20; it used to be in part 4).
    assert ("BroadBox's built-in strategies `global_mean` (a shortcut) and `group_mean` (a reference strategy) were "
            f"left out of the tables above, because {NEEDS}. This is a limit of the built-in strategies and no fault "
            "of the sandbox.") in flat(part(result.text, "3. The two gates", "4. Not tested"))
    assert "Problems in BroadBox itself" not in result.text
    assert "Gate 1, a sensible approach gets somewhere: reachability not demonstrated: no scripted reference " \
           "strategy is declared (see D6)" in text
    rows = part(result.text, "3. The two gates", "4. Not tested")
    assert "strategy  group_mean" not in rows and "strategy  global_mean" not in rows     # no row in the table
    # The ValueError's traceback stays in the host-side log.
    assert "ValueError" in (result.folder / ".broadbox" / "check-faults.log").read_text()


def test_a_built_in_strategy_that_the_runtime_says_does_not_apply_is_not_played(sandbox, monkeypatch):
    why = "the answer's keys do not name `compound`, the column `target_class` groups"
    monkeypatch.setattr("broadbox.replay.strategies.strategy_availability",
                        lambda kit: {"global_mean": None, "group_mean": why})
    result = check(sandbox("recorded-measurements"))
    assert result.exit_code == 0 and "error" not in statuses(result).values()
    assert f"`group_mean` does not apply to this sandbox ({why})" in by_id(result)["D2"]["reason"]
    rows = part(result.text, "3. The two gates", "4. Not tested")
    assert (f"BroadBox's built-in strategy `group_mean` (a reference strategy) was left out of the tables above, "
            f"because {why}. This is a limit of the built-in strategy and no fault of the sandbox.") in flat(rows)
    assert "global_mean" in rows and "scripted reference strategy  group_mean" not in rows


def test_the_creators_own_reference_strategy_decides_gate_1_where_the_built_in_one_falls_short(yeast):
    # Now that the kit's strategies can play this design, the generic `group_mean` scores 0.00 on the ranking
    # while the scientist's own `salt_response` scores 0.67. That is information, never a flag.
    _, result = yeast
    assert result.exit_code == 0 and "error" not in statuses(result).values()
    d2 = by_id(result)["D2"]
    assert d2["status"] == "pass" and d2["measured"]["strategy"] == "salt_response"
    assert d2["measured"]["above_uninformed"] is True
    text = flat(result.text)
    assert "Gate 1, a sensible approach gets somewhere: shown (the scripted reference strategy salt_response " \
           "scores 0.67" in text
    assert ("D2 BroadBox's built-in reference strategy `group_mean` is not above uninformed answers on "
            "`within_class_rank_correlation_at_37C`. It is a generic strategy that knows nothing of this sandbox. "
            "Gate 1 rests on the sandbox's own reference strategy `salt_response`, so this is no finding.") in text


def crash(folder):
    (folder / "strategies" / "one_at_a_time.py").write_text(
        "from broadbox.strategy import strategy\n\n\n"
        "@strategy(role=\"reference\", knows=\"nothing\")\ndef play(box, rng):\n    return box.describe()[\"nope\"]\n")


@pytest.mark.parametrize("name,plant", [("nutrient-effects-fixed", crash), ("nutrient-effects", crash),
                                        ("nutrient-effects", None), ("wet-design", None), ("small-model", None),
                                        ("yeast-growth", None)])
def test_every_test_that_a_line_points_at_is_printed(name, plant, sandbox):
    folder = sandbox(name)
    if plant is not None:
        plant(folder)
    result = check(folder)
    named = pointers(result.text)
    assert all(printed(result.text, test) for test in named), [t for t in named if not printed(result.text, t)]
    if plant is not None:
        # The gate gives its own reason, and the test it names has a block in part 1.
        assert "Gate 1, a sensible approach gets somewhere: not checked: a strategy did not run (see D1)" \
            in flat(result.text)
        assert by_id(result)["D2"]["status"] == "skipped" and by_id(result)["D1"]["status"] == "hard_failure"


def test_a_skipped_test_that_a_line_points_at_gets_a_line_with_its_reason(sandbox):
    from broadbox.check.report import _pointed_at

    folder = sandbox("nutrient-effects-fixed")
    (folder / "examples" / "submission.json").unlink()
    result = check(folder, write=False)             # B5 is skipped with "there is no example ... (see B1)"
    assert by_id(result)["B5"]["status"] == "skipped" and "(see B1)" in by_id(result)["B5"]["reason"]
    assert printed(result.text, "B1")
    # A line that points at a skipped test makes that test's reason appear in part 4.
    lines = result.text.splitlines() + ["  Something was not measured (see B5)."]
    from broadbox.check.context import Run  # noqa: F401 - the function reads the run's findings

    class _Run:
        pass

    run = _Run()
    run.policy = load_policy()
    from broadbox.check.outcome import Recorder

    run.rec = Recorder(run.policy)
    run.rec.skipped("B5", "there is no example final submission (see B1)", variant="default")
    run.several_variants = False
    run.variants = []
    assert _pointed_at(run, lines) == ["  B5: did not run: there is no example final submission (see B1)."]


# --- 2. E3: what is public beside a hidden value, the same report every time, and where each finding is -------

def test_the_inputs_of_a_listed_held_out_set_are_public_whatever_file_holds_them(sandbox):
    # The trial: a hard failure "A never-shown value appears in `describe`, section `final_submission`" came
    # from the salt levels 0, 0.4 and 0.8 in the inputs of a listed held-out set kept in a private file.
    folder = sandbox("yeast-growth")
    cases = json.loads((folder / "private" / "held_out_cases.json").read_text())
    inputs = sorted((c["input"] for c in cases), key=lambda i: (i["NaCl_M"], i["carbon_source"]))
    (folder / "private" / "held_out_cases.json").write_text(json.dumps(inputs, indent=1))     # no truths at all
    result = check(folder)
    e3 = findings(result, "E3")
    assert [f["status"] for f in e3] == ["pass"], e3
    assert result.exit_code == 0


def test_e3_passes_on_the_trial_sandbox_and_never_matches_key_values_and_replicate_numbers(yeast):
    # A table row is "source, class, temperature, salt, replicate, growth". The run 0.8, 1, 0, 37 is in the
    # table's held-out rows and in the public description (a salt level, an id, a salt level, a temperature).
    # Only the growth column is hidden, so that run shows nothing.
    _, result = yeast
    assert [f["status"] for f in findings(result, "E3")] == ["pass"]


def test_a_run_of_numbers_counts_only_when_it_holds_two_hidden_values():
    from broadbox.check.leak import Runs

    rows = [37, 0.8, 1, 0.0, 37, 0.8, 2, 0.0, 37, 0.8, 3, 0.023, 34, 0.4, 1, 0.211, 34, 0.4, 2, 0.223]
    hidden = [i % 4 == 3 for i in range(len(rows))]          # every fourth number is a measurement
    marked, unmarked = Runs(4, 8), Runs(4, 8)
    marked.add(rows, "the private table", hidden=hidden)
    unmarked.add(rows, "the private table")
    public = [0, 0.4, 0.8, 1, 0, 37, 2, 0, 37]               # salt levels, an id, a salt level, a temperature
    assert unmarked.found_in(public) == (0.8, 1.0, 0, 37)    # what the first version of this scan flagged
    assert marked.found_in(public) is None
    # Two measurements with their keys between them are a copy of the rows.
    start, run, source = marked.find([9, 9] + rows[8:16] + [9])
    assert (start, len(run), source) == (2, 8, "the private table")
    assert marked.find(rows[12:16]) is None                  # one measurement beside three public numbers
    plain = Runs(4, 8)
    plain.add([0.211, 0.223, 0.219, 0.231, 0.207], "a column")
    assert plain.find([1, 0.223, 0.219, 0.231, 0.207, 5])[2] == "a column"


TIMINGS = ("seconds", "slowest_experiment_s", "timings", "call_seconds")   # what may differ between two runs (13.1 rule 1)


def without_timings(value):
    if isinstance(value, dict):
        return {k: without_timings(v) for k, v in value.items() if k not in TIMINGS}
    if isinstance(value, list):
        return [without_timings(v) for v in value]
    return value


def differences(a, b, path="") -> list[str]:
    """The paths at which two reports differ, so that a failure says where."""
    if type(a) is not type(b):
        return [path]
    if isinstance(a, dict):
        return [p for k in sorted(set(a) | set(b))
                for p in (differences(a[k], b[k], f"{path}/{k}") if k in a and k in b else [f"{path}/{k}"])]
    if isinstance(a, list):
        if len(a) != len(b):
            return [path]
        return [p for i, (x, y) in enumerate(zip(a, b)) for p in differences(x, y, f"{path}[{i}]")]
    return [] if a == b else [path]


def test_two_runs_of_check_with_other_hash_seeds_give_the_same_report(tmp_path):
    # A flag "appeared and disappeared between reruns with nothing related changed". Python orders its sets
    # by a hash that changes from one process to the next, so two processes are the test.
    folder = copy_sandbox("yeast-growth", tmp_path)
    run_check(folder)                                         # writes the drafts once
    code = ("import sys\nfrom broadbox import cli\n"
            f"raise SystemExit(cli.main(['check', {str(folder)!r}, '--no-write', '--json']))\n")
    reports = []
    for seed in ("1", "2", "3"):
        out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=300,
                             env={**os.environ, "PYTHONHASHSEED": seed}, cwd=REPO)
        assert out.returncode == 0, out.stderr[-600:]
        reports.append(without_timings(json.loads(out.stdout)))
    assert differences(reports[0], reports[1]) == [] and differences(reports[0], reports[2]) == []
    assert [t["status"] for t in reports[0]["variants"][0]["tests"] if t["id"] == "E3"] == ["pass"]


def test_an_e3_finding_names_the_place_and_the_source_and_prints_no_hidden_value(sandbox):
    folder = sandbox("recorded-measurements")
    rows = [r.split(",") for r in (folder / "private" / "viability.csv").read_text().splitlines()[1:]]
    wells = [r[3] for r in rows if r[0] == "Compound 03" and r[1] == "0.3"]
    edit(folder / "SPECIFICATION.md", "| Compound 17, 1 uM | 0.40, 0.45, 0.43 |",
         f"| Compound 17, 1 uM | {', '.join(wells)} |")
    open_wells = [float(r[3]) for r in rows if r[0] == "Compound 17" and r[1] == "1"]
    (folder / "examples" / "report.json").write_text(json.dumps({"viability": open_wells}) + "\n")
    result = check(folder)
    never, bought = sorted(findings(result, "E3"), key=lambda f: f["part"], reverse=True)
    assert never["part"] == "never_shown" and never["status"] == "hard_failure"
    assert never["where"] == "SPECIFICATION.md, line 28" and never["measured"]["places"] == [never["where"]]
    assert ("SPECIFICATION.md, line 28: 3 numbers in a row are those of `private/viability.csv`, column "
            "`viability`, the rows of the held-out cases (the repeated measurements of one condition).") \
        in never["message"]
    assert (folder / "SPECIFICATION.md").read_text().splitlines()[27].count(wells[0]) == 1    # line 28 it is
    assert bought["part"] == "bought" and bought["status"] == "flag"
    assert ("examples/report.json, line 1: 3 numbers in a row are those of `private/viability.csv`, column "
            "`viability`, the rows an agent pays for (the repeated measurements of one condition).") \
        in bought["message"]
    for value in wells + [str(x) for x in open_wells]:
        assert value not in never["message"] + bought["message"]
    # A surface item is named by its tool and section, a lab file by its path.
    assert "lab/experiments" not in bought["message"]        # a report is where bought values belong


def test_a_hidden_value_in_a_tool_result_is_located_by_tool_and_names_its_part_of_the_hidden_state(sandbox):
    # The true effects, returned in every report: where they were found is a tool's result, and where they come
    # from is the reference answer.
    folder = sandbox("nutrient-effects")
    edit(folder / "sandbox.py", 'return {"growth": 3 + sum(hidden["effects"][n] for n in request["nutrients"])}',
         'return {"growth": 3 + sum(hidden["effects"][n] for n in request["nutrients"]),\n'
         '            "also": [hidden["effects"][n] for n in NAMES]}')
    data = json.loads((folder / "sandbox.json").read_text())
    schema = data["experiment"]["report_schema"]
    schema["properties"]["also"] = {"type": "array", "items": {"type": "integer"}}
    schema["required"].append("also")
    (folder / "sandbox.json").write_text(json.dumps(data, indent=2) + "\n")
    (folder / "examples" / "report.json").write_text('{"growth": 4, "also": [0, 0, 0, 0, 0, 0, 0, 0, 0, 0]}\n')
    result = check(folder)
    e3 = next(f for f in findings(result, "E3") if f["status"] == "hard_failure")
    assert "the result of an experiment" in e3["measured"]["places"]
    assert any(place.startswith("lab/experiments/0001/report.json, line 1") for place in e3["measured"]["places"])
    assert re.search(r"lab/experiments/\d+/report\.json, line 1: 8 numbers in a row are those of the reference "
                     r"answer\.", e3["message"])
    assert re.search(r"The same holds in \d+ more place\(s\)\.$", e3["message"])


# --- 3. a result with few possible values ------------------------------------------------------------------------

def test_a_coarse_primary_result_is_compared_over_the_check_worlds_together(enzyme):
    # The trial: a choice among four, scored 0 or 1. One random answer in four is right, so on one check world
    # the 95th percentile of random answers is 1.00. D2 said the reference strategy "is not above uninformed
    # answers on 3 of 3 check worlds" although it was right on all three, and C4 flagged 21 of 100 answers.
    _, result = enzyme
    assert result.exit_code == 0 and result.counts["flag"] == 0 and result.counts["unchecked"] == 0
    for variant in ("easy", "hard"):
        tests = by_id(result, variant)
        d2, c4 = tests["D2"], tests["C4"]
        assert d2["status"] == c4["status"] == tests["D5"]["status"] == "pass"
        m = d2["measured"]
        assert m["coarse"] is True and m["distinct_values"] == 2 and m["worlds"] == 3
        assert m["strategy"] == "grid_and_fit" and m["mean"] == 1.0 and m["above_uninformed"] is True
        # A random answer is right on all three worlds one time in 64, on two of three about one time in seven.
        assert m["p95"] == {"random": pytest.approx(2 / 3, abs=1e-6)}
        assert c4["measured"]["reference"] == 1.0 and c4["measured"]["p95"] == m["p95"]
        pooled = next(v for v in result.report["variants"] if v["variant"] == variant)["baselines"][
            "mechanism_correct"]["pooled"]
        assert pooled["separable"] is True and pooled["worlds"] == 3 and pooled["distinct_values"] == 2
        by_name = {s["name"]: s for s in pooled["strategies"]}
        assert by_name["grid_and_fit"]["above_uninformed"] is True
        assert by_name["always_competitive"]["above_uninformed"] is False
    text = flat(result.text)
    # A random answer's average reaches 0.67 far more often than one time in twenty: the report says how often
    # (creator trials of 2026-11-20).
    assert re.search(r"Gate 1, a sensible approach gets somewhere: shown \(the scripted reference strategy "
                     r"grid_and_fit scores 1\.00 on average over the 3 check worlds; a random answer's average reaches "
                     r"0\.67 about one time in [4-9]\. The result takes only 2 different values, so the check worlds "
                     r"are compared together\)", text)
    assert "Gate 2, an uninformed answer does not: shown (the reference answer, the true answer, scores 1.00 on " \
           "average over the 3 check worlds" in text
    # The report says that the result is coarse, how many values it takes and how many worlds were pooled.
    assert re.search(r"This result is coarse: it took 2 different values over \d+ scored answers\. On one check "
                     r"world a random answer ties the best score too often to compare with, so the tests compare "
                     r"averages over the 3 check worlds: reference answer 1\.00; ", text)
    assert "grid_and_fit 1.00 (above uninformed)" in text
    assert re.search(r"a random answer's average reaches 0\.67 about one time in [4-9];", text)
    # The per-world rows of a coarse result carry no verdict, which would only repeat the misreading.
    table = part(result.text, 'Result "mechanism_correct"', 'Result "constants_error"')
    assert "not above uninformed; 16 experiments" not in table and "16 experiments" in table
    # The supporting result is fine-grained and keeps its per-world verdicts.
    assert "above uninformed; 16 experiments" in part(result.text, 'Result "constants_error"')
    # The scientist's notes on the two flags that are gone are reported as unused, never silently dropped.
    assert "The note on C4 matches no flag or hard failure of this run." in result.text
    assert "The note on D2 matches no flag or hard failure of this run." in result.text


def test_too_few_check_worlds_for_a_coarse_result_are_unchecked_with_a_suggestion_never_a_flag(sandbox):
    # With one check world nothing can separate: a random answer is right one time in four.
    folder = sandbox("enzyme-inhibitor")
    result = run_check(folder, policy=policy_with(check_worlds_quick=1))
    assert result.exit_code == 0
    for variant in ("easy", "hard"):
        tests = by_id(result, variant)
        for test in ("C4", "D2", "D5"):
            entry = tests[test]
            assert entry["status"] == "unchecked", (test, entry)
            assert "`mechanism_correct` is a coarse result: it took 2 different values over" in entry["reason"]
            assert entry["reason"].endswith("so 1 check world is too few to tell a good answer from a lucky one")
            assert "Even the reference answer's average (1.00) is not above what an uninformed answer's average " \
                   "reaches (1.00)" in entry["reason"]
            assert entry["fix"].startswith("Nothing is wrong with the sandbox,")
            assert "nothing in it should change for this" in entry["fix"]
            assert "`broadbox check --full` uses 5" in entry["fix"]
    assert result.counts["flag"] == 0 and statuses(result)["C4"] == "unchecked"
    text = flat(result.text)
    assert re.search(r"C4, D2, D5: not checked \(every variant\): `mechanism_correct` is a coarse result", text)
    assert "What to do: Nothing is wrong with the sandbox, and nothing in it should change for this: the result " \
           "takes too few different values for `check` to compare answers over this few check worlds" in text
    assert "Gate 1, a sensible approach gets somewhere: not checked: `mechanism_correct` is a coarse result" in text
    assert pointers(result.text) == [] or all(printed(result.text, t) for t in pointers(result.text))


def test_a_reference_strategy_that_guesses_is_still_flagged_on_a_coarse_result(sandbox):
    folder = sandbox("enzyme-inhibitor")
    edit(folder / "strategies" / "grid_and_fit.py", 'return {"mechanism": mech,', 'return {"mechanism": "competitive",')
    result = run_check(folder)
    d2 = by_id(result, "easy")["D2"]
    assert d2["status"] == "flag" and d2["note_state"] == "changed"       # the old note was about other numbers
    assert d2["measured"]["coarse"] is True and d2["measured"]["above_uninformed"] is False
    assert "The reference strategy `grid_and_fit` is not above uninformed answers on `mechanism_correct`." \
        in d2["message"]
    assert "compared each answer's average over the 3 check worlds with the average of random answers" in d2["message"]
    assert "an uninformed answer's average reaches 0.667" in d2["message"]
    assert "(fixed)" not in d2["message"] and " 3 of 3 " not in d2["message"]


def test_the_mean_of_a_random_answer_over_the_check_worlds_is_computed_exactly():
    from broadbox.check.semantic import _mean_distribution, _percentile_of

    quarter = [1.0] * 25 + [0.0] * 75
    dist = _mean_distribution([quarter, quarter, quarter])
    assert {round(k, 6): round(v, 6) for k, v in dist.items()} == {
        0.0: round(27 / 64, 6), round(1 / 3, 6): round(27 / 64, 6), round(2 / 3, 6): round(9 / 64, 6),
        1.0: round(1 / 64, 6)}
    assert _percentile_of(dist, 95, "higher") == pytest.approx(2 / 3)
    assert _percentile_of(dist, 50, "higher") == pytest.approx(1 / 3)
    assert _percentile_of(_mean_distribution([quarter]), 95, "higher") == 1.0     # one world cannot separate
    assert _percentile_of(_mean_distribution([quarter, quarter]), 95, "higher") == 1.0    # nor can two
    half = [1.0] * 50 + [0.0] * 50
    assert _percentile_of(_mean_distribution([half] * 3), 95, "higher") == 1.0    # a choice between two: 1 in 8
    assert _percentile_of(_mean_distribution([half] * 5), 95, "higher") == pytest.approx(0.8)
    errors = [0.0] * 25 + [1.0] * 75                                              # lower is better
    assert _percentile_of(_mean_distribution([errors] * 3), 95, "lower") == pytest.approx(1 / 3)


def test_a_fine_grained_result_is_still_compared_on_each_check_world(sandbox):
    result = run_check(sandbox("nutrient-effects"))
    d2 = by_id(result)["D2"]
    assert d2["status"] == "pass" and "coarse" not in d2["measured"] and "p95" in d2["measured"]
    assert "pooled" not in result.report["variants"][0]["baselines"]["effect_error"]
    assert "This result is coarse" not in result.text


# --- 4 and 5. the ready status beside an error; the closing line ---------------------------------------------------

def test_an_error_inside_broadbox_is_never_printed_beside_ready(sandbox, monkeypatch, capsys):
    def broken(run, vr):
        raise RuntimeError("a fault of check itself")

    monkeypatch.setattr("broadbox.check.functional.repeats", broken)
    folder = sandbox("recorded-measurements")
    result = check(folder)
    assert result.exit_code == 2 and result.counts["error"] == 1 and by_id(result)["A5"]["status"] == "error"
    status = result.readiness["status"]
    assert status == ("Not ready for review: 1 test failed inside BroadBox itself (A5). That is BroadBox's to fix, "
                      "and nothing in the sandbox causes it. Send `.broadbox/check-report.json` to BroadBox.")
    plain = ("In plain words: a test broke inside BroadBox itself. Your sandbox did not cause it, and your "
             "assistant sends the report to BroadBox. Do not submit yet.")
    assert "Ready for review once" not in result.text and "nothing found blocks submission" not in result.text
    assert result.readiness["plain"] == plain and flat(result.text).endswith(status + " " + plain)
    assert "Problems in BroadBox itself (not yours to fix)" in result.text
    # `pack` prints the same status with the archives, and exits 2.
    from broadbox import cli

    monkeypatch.setattr("broadbox.check.docker_available", lambda: False)
    code = cli.main(["pack", str(folder), "--out", str(folder.parent / "out")])
    out = capsys.readouterr().out
    assert code == 2 and "  Status: Not ready for review: 1 test failed inside BroadBox itself (A5)." in out
    assert "Ready for review once" not in out


def test_a_hard_failure_and_an_error_are_both_in_the_status(sandbox, monkeypatch):
    def broken(run, vr):
        raise RuntimeError("a fault of check itself")

    monkeypatch.setattr("broadbox.check.functional.repeats", broken)
    folder = sandbox("nutrient-effects-fixed")
    crash(folder)
    result = check(folder)
    assert result.exit_code == 1
    assert result.readiness["status"].startswith(
        "Not ready for review: 1 hard failure; 1 flag without a note; 1 test failed inside BroadBox itself (A5). ")


def test_the_closing_line_is_followed_by_one_plain_line_for_every_status(sandbox):
    # The rehearsals of 2026-11-20: only the ready status had a plain line, and scientists who heard the others
    # read out understood none of their terms.
    ready = check(sandbox("recorded-measurements"))
    assert ready.readiness["status"] == READY
    assert flat(ready.text).endswith(
        READY + " In plain words: nothing found blocks submission, and the checks raised no question for you. After "
        "you submit, BroadBox repeats these checks itself, which needs nothing from you.")
    waiting = check(sandbox("nutrient-effects"))                    # its flag has no note
    assert waiting.readiness["plain"] == (
        "In plain words: 1 question from the checks still needs an answer you confirm. An answer is enough; nothing "
        "has to be fixed. Do not submit yet.")
    assert flat(waiting.text).endswith("Not ready for review: 1 flag without a note. " + waiting.readiness["plain"])


# --- 6. F2: literal numbers ---------------------------------------------------------------------------------------

def f2(result) -> dict:
    return by_id(result)["F2"]


def test_the_literals_0_and_1_are_never_flagged(sandbox):
    # The trial: "day 0" was flagged four times, because a budget of 0 and a lowest allowed prediction of 0
    # are configured values.
    folder = sandbox("wet-design")
    text = (folder / "instructions.md").read_text()
    (folder / "instructions.md").write_text(text.rstrip() + "\n\nGrowth is the fold change over day 0, in 1 plate.\n")
    data = json.loads((folder / "sandbox.json").read_text())
    data["results"][0]["meaning"] = data["results"][0]["meaning"].rstrip(".") + ", relative to day 0."
    (folder / "sandbox.json").write_text(json.dumps(data, indent=2) + "\n")
    result = check(folder)
    assert f2(result)["status"] == "pass", f2(result)
    assert load_policy().test("F2").severity_for("literal_number") == "flag"


def test_a_number_in_text_that_check_drafted_and_nobody_edited_is_never_flagged(sandbox):
    import hashlib

    folder = sandbox("nutrient-effects")
    check(folder)                                                   # drafts instructions.md
    drafted = (folder / "instructions.md").read_text().rstrip() + "\n\nYou have 8 tries.\n"
    (folder / "instructions.md").write_text(drafted)
    assert f2(check(folder))["status"] == "flag"                    # an edited file is the creator's text
    record = folder / ".broadbox" / "drafts.json"
    data = json.loads(record.read_text())
    data["instructions.md"] = "sha256:" + hashlib.sha256(drafted.encode()).hexdigest()
    record.write_text(json.dumps(data))
    # The specification is unchanged, so the same text as `check`'s own record of it is left as it is and its
    # numbers are no finding.
    edit(folder / "SPECIFICATION.md", "Which of ten nutrients help", "Which of ten nutrients help")
    unedited = check(folder, write=False)
    assert f2(unedited)["status"] == "pass", f2(unedited)


def test_a_number_inside_the_scientists_quoted_question_is_never_flagged(sandbox):
    folder = sandbox("nutrient-effects")
    edit(folder / "SPECIFICATION.md", "Which of ten nutrients help the growth",
         "With 8 experiments, which of ten nutrients help the growth")
    question = re.search(r"^Question: (.*(?:\n(?!\S+.*:).*)*)", (folder / "SPECIFICATION.md").read_text(), re.M)
    quoted = " ".join(question.group(1).split())
    (folder / "instructions.md").write_text(f"The question, in the scientist's words: {quoted}\n\nUse them well.\n")
    result = check(folder)
    assert f2(result)["status"] == "pass", f2(result)
    # The same number outside the Question is the creator's own text.
    (folder / "instructions.md").write_text(f"The question, in the scientist's words: {quoted}\n\nYou have 8.\n")
    flagged = f2(check(folder))
    assert flagged["status"] == "flag" and [n["number"] for n in flagged["measured"]["numbers"]] == ["8"]


# --- 7. F1: units and ordinary slashes ---------------------------------------------------------------------------

def test_a_unit_or_an_ordinary_slash_is_no_file_or_tool_name(sandbox):
    from broadbox.check.static import names_a_path

    folder = sandbox("nutrient-effects")
    (folder / "instructions.md").write_text(
        "Rates are in uM/s and `uM/s`, concentrations in mg/mL, and/or `mol/L`. Read lab/notebook.md and call "
        "`run_experiment`.\n")
    result = check(folder)
    assert by_id(result)["F1"]["status"] == "pass", by_id(result)["F1"]
    # A file or a folder that does not exist in the run is still found.
    (folder / "instructions.md").write_text(
        "Rates are in uM/s. Read data/table.csv, the folder `results/` and lab/extra/notes.txt.\n")
    f1 = by_id(check(folder))["F1"]
    assert f1["status"] == "flag" and f1["measured"]["names_not_found"] == ["results/", "data/table.csv",
                                                                           "lab/extra/notes.txt"]
    assert not names_a_path("uM/s") and not names_a_path("and/or") and not names_a_path("km/h.")
    assert names_a_path("data/table.csv") and names_a_path("results/") and names_a_path("lab/public")


# --- 9 and 10. one budget number everywhere; H3 in two neutral halves -------------------------------------------

def test_a_not_sure_budget_gives_one_number_in_the_review_sheet_h1_and_h3(sandbox, yeast):
    from broadbox.spec import not_sure_budget

    _, result = yeast
    assert not_sure_budget(106) == 27
    h3 = by_id(result)["H3"]
    assert h3["status"] == "flag" and h3["part"] == "not_sure" and by_id(result)["H1"]["status"] == "pass"
    assert h3["message"] == ("The scientist answered `not sure` for the budget, so BroadBox uses a quarter of "
                             "everything the agent could ask for (27 of 106 experiments).")
    # The report tells the assistant to write the number into the specification once the scientist accepts it.
    assert "Once the scientist accepts 27, write `Budget: 27` on this line of the specification and keep " \
           "`budget` at 27 in `sandbox.json`; the flag then goes away." in h3["fix"]
    assert h3["question"] == ("You answered \"not sure\" for the budget (how many experiments the agent may run), "
                              "so BroadBox used a quarter of everything the agent could ask for (27 of 106 "
                              "experiments). Is that what you want?")
    sheet = part(result.text, "Your sandbox as BroadBox understood it", "1. Hard failures")
    assert "27 experiments" in sheet and "26" not in sheet
    # A budget that is not the rule's number: H1 and H3 name the same one.
    folder = sandbox("yeast-growth")
    edit(folder / "sandbox.json", '"budget": 27,', '"budget": 26,')
    off = check(folder)
    h1 = by_id(off)["H1"]
    assert h1["status"] == "hard_failure" and h1["fix"] == "Set `budget` to 27."
    assert "(27 of 106 experiments)" in by_id(off)["H3"]["message"]
    # Once the number is written on the line, the flag is gone.
    edit(folder / "sandbox.json", '"budget": 26,', '"budget": 27,')
    edit(folder / "SPECIFICATION.md", "Budget: not sure", "Budget: 27")
    written = check(folder)
    assert by_id(written)["H3"]["status"] == "pass" and by_id(written)["H1"]["status"] == "pass"
    assert "The note on H3 matches no flag or hard failure of this run." in written.text


def test_h3_words_a_named_shortcut_and_a_not_sure_choice_each_on_its_own(sandbox):
    folder = sandbox("nutrient-effects")
    edit(folder / "SPECIFICATION.md", "Shortcuts: none that I know (default)",
         "Shortcuts: guessing that every nutrient helps should score badly.")
    edit(folder / "SPECIFICATION.md", "The agent is told it is: an abstract description (default)",
         "The agent is told it is: not sure")
    edit(folder / "SPECIFICATION.md", "Results before the final answer: yes, after each experiment (default)",
         "Results before the final answer: not sure")
    result = check(folder)
    shortcut, results, not_sure = sorted(findings(result, "H3"), key=lambda f: (f["part"], f["where"]),
                                         reverse=True)
    assert shortcut["part"] == "shortcut" and not_sure["part"] == results["part"] == "not_sure"
    assert results["message"] == ("The scientist answered `not sure` for `Results before the final answer`, so "
                                  "BroadBox uses the default, \"yes, after each experiment\".")
    assert shortcut["message"] == ("The specification's Shortcuts answer names a way to score well without "
                                   "learning the system. No scripted strategy tries it yet, so what it scores is "
                                   "not measured.")
    assert shortcut["question"].startswith("You named a shortcut: a way to score well without learning the system.")
    assert not_sure["message"] == ("The scientist answered `not sure` for `The agent is told it is`, so BroadBox "
                                   "uses the default, \"an abstract description\".")
    assert not_sure["question"] == ("You answered \"not sure\" for \"The agent is told it is\", so BroadBox used "
                                    "the default, \"an abstract description\". Is that what you want?")
    for f in (shortcut, not_sure):
        assert "or a choice was left" not in f["question"] and "{" not in f["question"]


# --- 11. every question stands on its own ---------------------------------------------------------------------------

@pytest.mark.parametrize("name", ["gene-network", "wet-design", "nutrient-effects", "yeast-growth"])
def test_every_question_in_a_report_is_filled_in_and_uses_no_undefined_term(name, sandbox):
    result = check(sandbox(name))
    flags = [f for v in result.report["variants"] for t in v["tests"] for f in (t.get("findings") or [t])
             if f["status"] == "flag"]
    assert flags
    for f in flags:
        q = f["question"]
        assert q and q.endswith("?") and "{" not in q and "this this" not in q, (f["id"], q)
        for term in ("reference answer", "scripted reference strategy", "answer key", "held-out", "framing label"):
            assert term not in q, (f["id"], term)


# --- 12. small wording ------------------------------------------------------------------------------------------------

def test_a_sentence_about_the_one_fixed_instance_never_ends_with_fixed_in_brackets(sandbox):
    folder = sandbox("nutrient-effects-fixed")
    crash(folder)
    result = check(folder)
    d1 = by_id(result)["D1"]
    assert d1["status"] == "hard_failure" and d1["world"] == "fixed"
    assert d1["message"].endswith("at strategies/one_at_a_time.py line 6.")
    assert "(fixed)" not in flat(result.text).replace("1 hidden instance (fixed)", "")
    # With several check worlds the sentence still says which one.
    seeded = sandbox("nutrient-effects")
    crash(seeded)
    assert by_id(check(seeded))["D1"]["message"].endswith("line 6 (seed 1).")
    from broadbox.check.outcome import name_world

    assert name_world("It stopped at line 8 (fixed).") == "It stopped at line 8."
    assert name_world("scores 0.5 (fixed; 3 answers tried)") == "scores 0.5 (3 answers tried)"
    assert name_world("It stopped (seed 2).") == "It stopped (seed 2)."


def test_the_report_says_how_many_check_worlds_the_tables_rest_on(enzyme, yeast):
    _, seeded = enzyme
    assert ("Measured on 3 check worlds (hidden instances that `check` builds from public seeds). Quick mode uses "
            "3 by design, to stay fast; full mode uses 5. Each table shows the check world of seed 1; the lines "
            "under a primary result give the others.") in flat(seeded.text)
    _, fixed = yeast
    assert "The sandbox has one fixed hidden instance, so every number below comes from that one check world." \
        in flat(fixed.text)
    assert "Measured on" not in fixed.text


# --- 13. what the agent will read -----------------------------------------------------------------------------------

def test_check_writes_what_the_agent_will_read_for_each_variant(enzyme):
    folder, result = enzyme
    view = folder / ".broadbox" / "agent-view"
    assert sorted(p.name for p in view.iterdir()) == ["easy", "hard"]
    for variant in ("easy", "hard"):
        opening = (view / variant / "opening-message.txt").read_text()
        describe = (view / variant / "describe.txt").read_text()
        assert opening.splitlines()[1].startswith("The opening message: what the agent reads when a run starts.")
        assert f"Variant `{variant}` of the sandbox `enzyme-inhibition-detective`." in flat(opening)
        # The runner's limits are clearly marked placeholders, and no raw variable is left.
        assert "[set by the runner: run_minutes] minutes of wall-clock time" in opening
        assert "{{" not in opening and "{{" not in describe
        assert "Experiment budget: 20 experiments." in opening
        assert "The question this task asks: Which kind of inhibition the hidden enzyme has" in opening
        for section in ("task", "experiments", "final_submission", "limits", "public"):
            assert f"=== {section} ===" in describe
        assert '"competitive"' in part(describe, "=== public ===")
        assert max(len(line) for line in opening.splitlines()[:6]) <= 100
    # Nothing hidden is in the files: no constant of the hidden enzyme, and no reference answer.
    hidden = json.dumps(result.report["variants"][0]["worlds"])
    assert "reference" not in (view / "hard" / "describe.txt").read_text() and "hidden_state_digest" in hidden
    line = flat(result.text)
    assert ("Written by check: What the agent will read, for each variant: "
            "`.broadbox/agent-view/easy/opening-message.txt`, `.broadbox/agent-view/easy/describe.txt`, "
            "`.broadbox/agent-view/hard/opening-message.txt`, `.broadbox/agent-view/hard/describe.txt`.") in line
    assert "Show them to the scientist, who approves the text the agent receives; no server is needed" in line
    assert result.report["agent_view"] and "agent-view" not in " ".join(result.report["written_by_check"])
    # A second run writes the same files and reports no draft.
    before = {p: p.read_text() for p in view.rglob("*.txt")}
    again = run_check(folder)
    assert {p: p.read_text() for p in view.rglob("*.txt")} == before and again.report["written_by_check"] == []


def test_no_write_writes_no_agent_view_and_pack_leaves_it_out(sandbox):
    from broadbox.pack import collect

    folder = sandbox("recorded-measurements")
    dry = check(folder, write=False)
    assert not (folder / ".broadbox").exists() and dry.report["agent_view"] == []
    check(folder)
    assert (folder / ".broadbox" / "agent-view" / "default" / "describe.txt").is_file()
    public, private = collect(folder)
    assert not [rel for rel, _ in public + private if "agent-view" in rel or ".broadbox" in rel]


# --- 14. placeholder text -----------------------------------------------------------------------------------------------

def test_placeholder_values_in_the_public_lists_and_the_specification_are_flagged_with_their_place(sandbox):
    # The trial: a public list said "to be supplied by Dr. Nwosu" for every item, and nothing was raised.
    folder = sandbox("wet-design")
    public = json.loads((folder / "public.json").read_text())
    name = next(k for k, v in public.items() if isinstance(v, list) and v and isinstance(v[0], dict))
    key = next(k for k, v in public[name][0].items() if isinstance(v, str))
    for item in public[name][:3]:
        item["family"] = "to be supplied by Dr. Nwosu"
    public[name][3]["family"] = "TBD"
    public[name][4]["family"] = "?"
    (folder / "public.json").write_text(json.dumps(public, indent=2) + "\n")
    result = check(folder)
    flag = next(f for f in findings(result, "H1") if f.get("part") == "placeholder")
    assert flag["status"] == "flag" and flag["severity"] == "flag" and result.exit_code == 0
    assert flag["where"] == f"public.json: {name}[0].family"
    assert flag["measured"]["places"] == [f"public.json: {name}[{i}].family" for i in range(5)]
    assert flag["message"] == (
        f"5 values look like a placeholder: \"to be supplied by Dr. Nwosu\" in public.json: {name}[0].family, "
        f"public.json: {name}[1].family, public.json: {name}[2].family; \"TBD\" in public.json: "
        f"{name}[3].family; \"?\" in public.json: {name}[4].family.")
    assert flag["question"] == ("Some text that the agent or a reviewer will read still looks like a placeholder, "
                                "such as \"to be supplied\". What should it say?")
    assert key  # the list's own names are untouched
    # An answer of the specification that is a placeholder is named by its line.
    spec = sandbox("nutrient-effects")
    edit(spec / "SPECIFICATION.md", "Shortcuts: none that I know (default)", "Shortcuts: TODO, ask the PI")
    found = [f for f in findings(check(spec), "H1") if f.get("part") == "placeholder"]
    assert len(found) == 1 and found[0]["where"] == "SPECIFICATION.md, line 38 (`Shortcuts`)"
    assert found[0]["message"] == ("1 value looks like a placeholder: \"TODO\" in SPECIFICATION.md, line 38 "
                                   "(`Shortcuts`).")


def test_ordinary_words_are_no_placeholders():
    from broadbox.check.static import placeholder_in

    for text in ("to be supplied by Dr. Nwosu", "TBD", "tbd.", "TODO: names", "placeholder", "xxx", "?", "??",
                 "to be determined", "Lorem ipsum dolor", "to be confirmed with the lab", "Family: TBC"):
        assert placeholder_in(text), text
    # A mark such as TODO counts anywhere; the softer words count only as a short value of their own.
    long = ("Four different supplements from the list, to be added together (measured by the lab); the day-21 "
            "fold change over day 0 it predicts the lab will measure.")
    assert placeholder_in(long) is None and placeholder_in(long + " TODO: check with the PI") == "TODO"
    assert placeholder_in("The standard medium is to be supplied with glucose before the wells are plated, and "
                          "a constant answer is reported as a placeholder.") is None
    for text in ("Which of ten nutrients help?", "a placebo arm", "xx", "Compound 03", "the supplied medium",
                 "four supplements, to be added together", "none that I know", "n/a"):
        assert placeholder_in(text) is None, text


# --- 15. a scored number with no range ----------------------------------------------------------------------------------

def test_a_scored_field_with_no_finite_range_is_a_flag_with_a_plain_question(sandbox):
    folder = sandbox("nutrient-effects")
    data = json.loads((folder / "sandbox.json").read_text())
    del data["final_submission"]["fields"]["effects"]["min"], data["final_submission"]["fields"]["effects"]["max"]
    (folder / "sandbox.json").write_text(json.dumps(data, indent=2) + "\n")
    result = check(folder)
    c2 = by_id(result)["C2"]
    assert c2["status"] == "flag" and c2["part"] == "no_range" and result.exit_code == 0
    assert c2["where"] == "sandbox.json: final_submission.fields.effects"
    assert c2["message"].startswith("The scored field `effects` has no `min` and no `max`.")
    assert "nothing shows what an answer made with no knowledge scores" in c2["message"]
    assert c2["question"] == ("The answer part \"effects\" is a number with no lowest or highest allowed value, so "
                              "BroadBox cannot make random answers to compare a good answer with. What is the "
                              "lowest and the highest value an answer could sensibly have?")
    assert c2["measured"] == {"field": "effects", "missing": ["min", "max"]}
    assert "Random uninformed answers: the field `effects` declares no finite range (`min` and `max`), so no " \
           "random answer can be drawn for it (see C2)." in flat(result.text)
    # With only one bound missing, the finding names that one.
    data["final_submission"]["fields"]["effects"]["min"] = -1
    (folder / "sandbox.json").write_text(json.dumps(data, indent=2) + "\n")
    one = by_id(check(folder))["C2"]
    assert one["status"] == "flag" and one["message"].startswith("The scored field `effects` has no `max`.")


# --- 16. E10: an empty list of give-away words -----------------------------------------------------------------------------

def test_an_empty_list_of_give_away_words_is_flagged_only_where_something_is_concealed(enzyme, sandbox):
    # The trial: an invented enzyme study whose agent is told plainly what the system is, with real names, was
    # flagged for an empty `giveaway_words`. Nothing is concealed there.
    _, told_plainly = enzyme
    for variant in ("easy", "hard"):
        assert by_id(told_plainly, variant)["E10"]["status"] == "pass"
    assert "The note on E10 matches no flag or hard failure of this run." in told_plainly.text
    abstract = by_id(check(sandbox("gene-network")), "small")["E10"]       # told an abstract description
    assert abstract["status"] == "flag" and abstract["part"] == "empty_list"
    assert abstract["message"] == ("The agent is told an abstract description, which is something other than what "
                                   "the system really is, and `giveaway_words` is empty.")
    assert abstract["note_state"] == "answered"                            # the example's note still answers it
    coded = by_id(check(sandbox("recorded-measurements")))["E10"]          # the real thing, with coded names
    assert coded["status"] == "pass"


# === Two confirmation trials on the fixed tree (2026-11-19): what was still wrong ===============================

def without_budget(folder):
    text = (folder / "sandbox.json").read_text()
    new = re.sub(r'\n\s*"budget": \d+,', "", text, count=1)
    assert new != text
    (folder / "sandbox.json").write_text(new)
    return new


# --- 1. `Budget: not sure` with no `budget` in sandbox.json ---------------------------------------------------------

def test_a_not_sure_budget_that_is_not_written_yet_gets_one_finding_with_the_number_to_write(sandbox):
    # The trial: the helper tells assistants to write `Budget: not sure` and leave `budget` out. `check` then
    # said "BroadBox cannot count that here" and "`budget` is required", and named the number only after the
    # assistant had guessed one.
    folder = sandbox("yeast-growth")
    settings = without_budget(folder)
    result = check(folder)
    hard = [f for v in (result.report.get("tests") or result.report["variants"][0]["tests"])
            for f in (v.get("findings") or [v]) if f["status"] == "hard_failure"]
    assert len(hard) == 1 and result.exit_code == 1
    one = hard[0]
    assert one["id"] == "H5" and one["part"] == "budget_not_sure"
    assert one["message"] == ("The specification says `Budget: not sure`, and `sandbox.json` has no `budget` yet. "
                              "`not sure` gives a quarter of everything the agent could ask for: 27 of the 106 "
                              "possible requests.")
    assert one["fix"] == ("Write `\"budget\": 27` in sandbox.json and run `check` again. Once the scientist accepts "
                          "the number, write `Budget: 27` on the Budget line of the specification too.")
    assert one["where"] == "sandbox.json: budget; SPECIFICATION.md, line 39 (`Budget`)"
    assert one["measured"] == {"possible_requests": 106, "budget": 27}
    text = flat(result.text)
    assert "cannot count that here" not in text and "`budget` is required" not in text
    assert by_id(result)["H1"]["status"] != "hard_failure" and by_id(result)["H3"]["status"] != "flag"
    # The provisional budget lived in a scratch copy: the sandbox's own file is as it was.
    assert (folder / "sandbox.json").read_text() == settings
    assert not [p for p in folder.rglob("*") if "provisional" in p.name]
    # Doing what the finding says is enough.
    edit(folder / "sandbox.json", '"held_out": {', '"budget": 27,\n  "held_out": {')
    after = check(folder)
    assert after.exit_code == 0 and by_id(after)["H5"]["status"] == "pass"
    assert by_id(after)["H3"]["status"] == "flag"          # now the scientist is asked whether 27 is wanted


def test_a_not_sure_budget_that_cannot_be_counted_asks_the_scientist_for_a_number(sandbox):
    folder = sandbox("enzyme-inhibitor")
    without_budget(folder)
    edit(folder / "SPECIFICATION.md", "\nBudget: 20", "\nBudget: not sure")
    result = check(folder)
    hard = [t for t in result.report["tests"] if t["status"] == "hard_failure"] if "tests" in result.report \
        else [t for t in result.report["variants"][0]["tests"] if t["status"] == "hard_failure"]
    assert [t["id"] for t in hard] == ["H5"]
    assert hard[0]["message"] == (
        "The specification says `Budget: not sure`, and `sandbox.json` has no `budget` yet. `not sure` gives a "
        "quarter of everything the agent could ask for, and that cannot be counted for this sandbox: a request "
        "holds the numbers `substrate_um` and `inhibitor_um`, which may take any value in a range, so there is no "
        "end to the requests an agent could send.")
    assert hard[0]["fix"] == ("Ask the scientist how many experiments the agent may run. Write that number as "
                              "`\"budget\"` in sandbox.json and on the Budget line of the specification.")
    assert "cannot count that here" not in result.text


def test_a_missing_budget_with_a_number_in_the_specification_is_still_the_readers_finding(sandbox):
    folder = sandbox("nutrient-effects")                    # its specification says `Budget: 8`
    without_budget(folder)
    result = check(folder)
    h5 = by_id(result)["H5"]
    assert h5["status"] == "hard_failure" and h5.get("part") != "budget_not_sure"
    assert "`budget` is required" in h5["message"]


def test_other_problems_of_the_settings_are_corrected_before_the_requests_are_counted(sandbox):
    folder = sandbox("yeast-growth")
    without_budget(folder)
    edit(folder / "sandbox.json", '"results": [', '"resultz": [')
    result = check(folder)
    budget = next(f for f in findings(result, "H5") if f.get("part") == "budget_not_sure")
    assert "BroadBox could not count that yet: `sandbox.json` has other problems, which are listed here." \
        in budget["message"]
    assert budget["fix"].startswith("Correct that first and run `check` again.")
    assert any("resultz" in f["message"] for f in findings(result, "H5"))


# --- 2. the agent-view files hold the whole text ------------------------------------------------------------------

def test_the_agent_view_holds_every_section_in_full_and_cuts_no_line(yeast):
    # The trial: `describe.txt` ended sentences with " ...", because one call of `describe` shortens long
    # sections to fit a tool result. The scientist approves the whole text.
    from broadbox.server import open_run

    folder, _ = yeast
    view = folder / ".broadbox" / "agent-view" / "default"
    described = (view / "describe.txt").read_text()
    opening = (view / "opening-message.txt").read_text()
    box = open_run(folder, run_dir=folder.parent / "full-text-run", backend="inline")
    try:
        full = box.description()
        one_call = box.describe({}).content
    finally:
        box.shutdown()
    cut = [k for k in ("task", "experiments", "final_submission", "limits") if one_call[k].endswith(" ...")]
    assert cut, "the fixture's description no longer overflows one tool result; use a longer one"
    marked = re.sub(r"\{\{\s*([\w.]+)\s*\}\}", lambda m: f"[set by the runner: {m.group(1)}]", "{}")
    assert marked == "{}"
    sections = dict(re.findall(r"^=== (\w+) ===\n(.*?)(?=^=== \w+ ===\n|\Z)", described, re.M | re.S))
    for name in ("task", "experiments", "final_submission", "limits"):
        text = re.sub(r"\{\{\s*([\w.]+)\s*\}\}", lambda m: f"[set by the runner: {m.group(1)}]", full[name])
        assert sections[name].rstrip() == text.rstrip(), name
        assert len(sections[name]) >= len(one_call[name]) - 4
    assert json.loads(sections["public"]) == json.loads(json.dumps(full["public"], default=str))
    # No line of either file ends in an ellipsis that the box server's own full text does not hold.
    own = "\n".join(str(v) for v in full.values() if isinstance(v, str))
    for name, text in (("describe.txt", described), ("opening-message.txt", opening)):
        for line in text.splitlines():
            if line.rstrip().endswith(("...", "\u2026")):
                assert line.rstrip() in own, (name, line[-80:])
    assert "A request that names one is refused at no cost." in described
    assert "BroadBox checks that answer: if it passes, it is locked" in described
    assert "BroadBox checks that answer: if it passes, it is locked" in opening


# --- 3. a value the sandbox declares public is public whatever private file also holds it ---------------------------

def export_rows(folder):
    import csv
    import io

    raw = (folder / "private" / "growth_screen_isolate_Y7_Nov2026.csv").read_text()
    return list(csv.DictReader(io.StringIO(raw)))


def test_the_original_export_in_private_never_makes_its_key_columns_hidden(sandbox):
    # The trial: the helper tells the assistant to keep the lab's original export in `private/` beside the
    # reshaped table. `check` then failed with "4 numbers in a row are those of `private/...csv`, column
    # `NaCl_M`", although the salt levels are a key column of the replay table. Here the design grid of the
    # screen, temperatures and salt levels in the export's own row order, is a public file.
    folder = sandbox("yeast-growth")
    rows = export_rows(folder)
    assert {"temp_C", "NaCl_M", "rep1_mu_per_h"} <= set(rows[0])
    (folder / "notes").mkdir()
    (folder / "notes" / "design.csv").write_text(
        "temp_C,NaCl_M\n" + "".join(f"{r['temp_C']},{r['NaCl_M']}\n" for r in rows))
    result = check(folder)
    assert [f["status"] for f in findings(result, "E3")] == ["pass"], findings(result, "E3")
    assert result.exit_code == 0


def test_a_value_column_of_the_original_export_in_a_public_file_still_fails(sandbox):
    folder = sandbox("yeast-growth")
    rows = export_rows(folder)
    (folder / "notes").mkdir()
    (folder / "notes" / "first_replicate.csv").write_text(
        "well,mu\n" + "".join(f"{r['well']},{r['rep1_mu_per_h']}\n" for r in rows))
    result = check(folder)
    e3 = next(f for f in findings(result, "E3") if f["status"] == "hard_failure")
    assert e3["where"] == "notes/first_replicate.csv, line 2"
    assert ("notes/first_replicate.csv, line 2: 4 numbers in a row are those of "
            "`private/growth_screen_isolate_Y7_Nov2026.csv`, column `rep1_mu_per_h`.") in e3["message"]


def test_a_private_column_is_set_aside_only_when_one_declared_list_holds_all_its_values(sandbox):
    from broadbox.check import leak
    from broadbox.check.context import CheckWorld, Run, VariantRun
    from broadbox.check.outcome import Recorder
    from broadbox.config import read_sandbox
    from broadbox.runtime import open_runtime

    folder = sandbox("yeast-growth")
    (folder / "private" / "mixed.csv").write_text("level,reading\n0.4,0.4\n37,0.8\n0.8,0.4\n25,0.0\n")
    (folder / "private" / "notes.json").write_text(json.dumps({"salts": [0.0, 0.4, 0.8, 0.4, 0.0, 0.8, 0.4, 0.0],
                                                               "yields": [0.311, 0.4, 0.207, 0.8, 0.118]}))
    sandbox_read = read_sandbox(folder).sandbox
    rt = open_runtime(folder, sandbox_read.tasks[0].name, sandbox_read.variants[0].name, backend="inline")
    try:
        vr = VariantRun(task="default", name="default", variant=rt.variant, rt=rt)
        vr.worlds = [CheckWorld("fixed", None, rt.build_world(None))]
        run = Run(folder=folder, policy=load_policy(), mode="quick", backend="inline",
                  rec=Recorder(load_policy()))
        declared = leak.declared_public(vr, 4)
        assert {0.0, 0.4, 0.8} in declared and {25.0, 30.0, 34.0, 37.0} in declared
        values, _, _ = leak._private_material(run, vr, declared, 4)
        sources = [source for source, _, _ in values]
        export = "`private/growth_screen_isolate_Y7_Nov2026.csv`, column "
        assert export + "`NaCl_M`" not in sources and export + "`temp_C`" not in sources
        assert export + "`rep1_mu_per_h`" in sources
        # Salt levels and temperatures in one column are no key column of the sandbox: the column is kept.
        assert "`private/mixed.csv`, column `level`" in sources
        assert "`private/mixed.csv`, column `reading`" not in sources          # every value is a salt level
        # In a JSON file the declared numbers are marked as public; a run needs two numbers that are hidden.
        mask = next(m for source, _, m in values if source == "`private/notes.json`")
        assert mask == [False] * 8 + [True, False, True, False, True]          # keys sorted: salts, then yields
        runs = leak.Runs(4, 8)
        runs.add([0.0, 0.4, 0.8, 0.4, 0.0, 0.8, 0.4, 0.0], "notes", hidden=[False] * 8)
        assert runs.find([0.0, 0.4, 0.8, 0.4, 0.0, 0.8, 0.4, 0.0]) is None
    finally:
        rt.close()


# --- 4. a Python package that is not installed -------------------------------------------------------------------------

SKLEARN = "`sandbox.py` could not be loaded: ModuleNotFoundError: No module named 'sklearn'"
COMMAND = "`uv run --with-requirements requirements.txt broadbox check`"


def test_a_missing_package_says_to_list_it_and_how_to_run_check_with_it(tmp_path):
    from broadbox.check.static import missing_package, required_packages

    # No requirements.txt: write it, then run with it.
    found, fix = missing_package(tmp_path, SKLEARN)
    assert found == ("The Python package `scikit-learn` (imported as `sklearn`) is not installed where `check` "
                     "ran, and `requirements.txt` in the sandbox's folder does not exist.")
    assert fix.startswith("Write `requirements.txt` in the sandbox's folder with the line `scikit-learn`. Then, "
                          f"from the sandbox's folder, run {COMMAND}.")
    assert "the code need not be rewritten without it" in fix
    # A requirements.txt without the package: add the line.
    (tmp_path / "requirements.txt").write_text("# what the oracle needs\nnumpy>=1.26\n")
    assert required_packages(tmp_path) == {"numpy"}
    found, fix = missing_package(tmp_path, SKLEARN)
    assert "`requirements.txt` in the sandbox's folder does not list it" in found
    assert fix.startswith("Add the line `scikit-learn` to `requirements.txt` in the sandbox's folder. Then, ")
    # A requirements.txt that names it: the command was run without the file.
    (tmp_path / "requirements.txt").write_text("numpy\nScikit_Learn==1.5.2  # the model\n")
    found, fix = missing_package(tmp_path, SKLEARN)
    assert found == ("The Python package `scikit-learn` (imported as `sklearn`) is not installed where `check` "
                     "ran. `requirements.txt` in the sandbox's folder lists it, so the command was run without "
                     "that file.")
    assert fix == (f"Nothing in the sandbox needs to change: from the sandbox's folder, run {COMMAND}. "
                   "`broadbox check` on its own does not install what `requirements.txt` lists.")
    # A module that is a file of the sandbox is no package, and another error is no missing module.
    (tmp_path / "helpers.py").write_text("")
    assert missing_package(tmp_path, "ModuleNotFoundError: No module named 'helpers'") is None
    assert missing_package(tmp_path, "NameError: name 'np' is not defined") is None
    assert missing_package(tmp_path, "ImportError: No module named 'umap.plot'")[0].startswith(
        "The Python package `umap-learn` (imported as `umap`)")


def test_check_reports_a_missing_package_with_what_to_do(sandbox):
    folder = sandbox("nutrient-effects")
    edit(folder / "sandbox.py", "import random", "import random\nimport a_package_nobody_installed")
    result = check(folder)
    a3 = next(f for f in findings(result, "A3") if f["status"] == "hard_failure")
    assert a3["where"] == "sandbox.py; requirements.txt"
    assert a3["message"] == ("`sandbox.py` could not be loaded. The Python package `a_package_nobody_installed` is "
                             "not installed where `check` ran, and `requirements.txt` in the sandbox's folder does "
                             "not exist.")
    assert f"from the sandbox's folder, run {COMMAND}" in a3["fix"]
    assert "Correct the Python error" not in a3["fix"]
    # With the package listed, the report says the command was run without the file.
    (folder / "requirements.txt").write_text("a-package-nobody-installed\n")
    listed = next(f for f in findings(check(folder), "A3") if f["status"] == "hard_failure")
    assert "lists it, so the command was run without that file" in listed["message"]
    assert listed["fix"].startswith("Nothing in the sandbox needs to change: ")
    # A strategy that needs a package is told the same.
    folder = sandbox("nutrient-effects")
    edit(folder / "strategies" / "one_at_a_time.py", "from broadbox.strategy import strategy",
         "import another_package_nobody_installed\nfrom broadbox.strategy import strategy")
    d1 = next(f for f in findings(check(folder), "D1") if f["status"] == "hard_failure")
    assert "The Python package `another_package_nobody_installed` is not installed where `check` ran" in d1["message"]
    assert COMMAND in d1["fix"]


# --- 6. the built-in strategies under a sandbox's own `evaluate` ------------------------------------------------------

def test_the_report_says_which_code_scored_the_tables_and_why_a_built_in_strategy_ran_fewer_experiments(
        yeast, sandbox):
    _, result = yeast
    text = flat(result.text)
    assert ("C1 Scoring: every row of the tables above, the rows of the built-in strategies `global_mean` and "
            "`group_mean` too, was scored by the sandbox's own `evaluate` in `sandbox.py`. The replay kit's own "
            "measures were not used, because `sandbox.py` defines `evaluate`.") in text
    assert ("D1 Of the 27 experiments allowed, the built-in strategies `global_mean` ran 24, `group_mean` ran 24. "
            "A built-in strategy measures every item that is not held out equally often: the budget divided by "
            "the number of those items, rounded down") in text
    assert "The count therefore changes with the budget and with the number of items." in text
    d1 = [f for f in result.report["variants"][0]["tests"] if f["id"] == "D1"][0]
    assert d1["status"] == "pass" and d1["measured"]["strategies"]          # the verdict stays the test's entry
    # A recorded table scored by the replay kit's own measures says that instead.
    kit = check(sandbox("recorded-measurements"))
    assert ("C1 Scoring: every row of the tables above, the rows of the built-in strategies `global_mean` and "
            "`group_mean` too, was scored by the replay kit's measures, as `results` in `sandbox.json` declares "
            "them. The sandbox has no `evaluate` of its own.") in flat(kit.text)
    # A sandbox with rules of its own and no built-in strategy names its own `evaluate`.
    own = check(sandbox("nutrient-effects"))
    assert "C1 Scoring: every row of the tables above was scored by the sandbox's own `evaluate` in `sandbox.py`." \
        in flat(own.text)
    assert "built-in strateg" not in part(own.text, "3. The two gates", "4. Not tested")
    for report in (result, kit, own):
        assert by_id(report)["C1"]["status"] == "pass" and by_id(report)["D1"]["status"] == "pass"
