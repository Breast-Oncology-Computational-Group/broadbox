"""Side runs of `broadbox check` (2026-11-25) for the assistant to rerun while it fixes things: `--only` (some
tests, with the stages they need) and `--depth light` (every test, with fewer requests, random answers and
repeats). Neither gives the ready status or writes over the complete report."""

from __future__ import annotations

import json
import re
import subprocess
import sys

from check_helpers import by_id, check, copy_sandbox, statuses

from broadbox.check import load_policy
from broadbox.check.engine import LIGHT_STATUS, PARTIAL_STATUS, _wanted_stages, resolve_only


def test_only_names_tests_or_levels_and_reports_unknown_names():
    policy = load_policy()
    ids, unknown = resolve_only(policy, ["e3", "F2", "leak", "Z9", ""])
    assert {"E3", "F2", "E1", "E10"} <= ids and unknown == ["Z9"]
    assert all(policy.tests[t].level == "leak" or t in ("F2",) for t in ids)


def test_a_test_brings_the_stages_it_reads():
    stages = [("oracle", ("A3",), None, (), ()), ("repeatability", ("A4",), None, (), ("oracle",)),
              ("crash_paths", ("E2",), None, (), ()), ("surface", ("E1",), None, (), ("crash_paths",)),
              ("never_shown", ("E3",), None, (), ("surface",)), ("programs", ("B11",), None, (), ())]
    assert _wanted_stages(stages, frozenset({"E3"})) == {"never_shown", "surface", "crash_paths"}
    assert _wanted_stages(stages, frozenset({"A4"})) == {"repeatability", "oracle"}
    assert _wanted_stages(stages, None) == {s[0] for s in stages}


def test_a_partial_run_reports_only_its_tests_and_catches_what_they_catch(sandbox):
    folder = sandbox("nutrient-effects-fixed")
    complete = check(folder)
    assert (folder / ".broadbox" / "check-report.json").is_file()
    before = (folder / ".broadbox" / "check-report.json").read_text()
    # A hidden value copied into an example file, which E3 reports (planted case of contract 13.9).
    truth = (folder / "private" / "reference.json").read_text()
    (folder / "examples" / "submission.json").write_text(truth)
    result = check(folder, only=frozenset({"E3", "F2"}))
    tests = by_id(result)
    assert set(tests) == {"E3", "F2"}
    assert tests["E3"]["status"] == "hard_failure" and result.exit_code == 1
    assert result.report["partial"] == ["E3", "F2"]
    assert result.readiness["status"] == PARTIAL_STATUS
    assert "Partial run (`--only`): E3, F2." in result.text
    # The complete report stays as it was; the partial one is written beside it.
    assert (folder / ".broadbox" / "check-report.json").read_text() == before
    assert json.loads((folder / ".broadbox" / "check-partial.json").read_text())["partial"] == ["E3", "F2"]
    assert complete.readiness["status"] != PARTIAL_STATUS


def test_the_command_refuses_a_name_it_does_not_know(sandbox):
    folder = sandbox("nutrient-effects-fixed")
    out = subprocess.run([sys.executable, "-m", "broadbox", "check", str(folder), "--only", "E3,Q7"],
                         capture_output=True, text=True)
    assert out.returncode == 3 and "Q7" in out.stderr


def test_a_light_run_gives_the_same_verdicts_with_fewer_requests_and_writes_apart(sandbox):
    folder = sandbox("nutrient-effects")
    standard = check(folder)
    before = (folder / ".broadbox" / "check-report.json").read_text()
    light = check(folder, depth="light")
    assert statuses(light) == statuses(standard)
    assert by_id(light)["A10"]["measured"]["requests"] < by_id(standard)["A10"]["measured"]["requests"]
    assert light.report["depth"] == "light" and light.readiness["status"] == LIGHT_STATUS
    assert "Light run (`--depth light`)" in light.text
    assert (folder / ".broadbox" / "check-report.json").read_text() == before
    assert json.loads((folder / ".broadbox" / "check-light.json").read_text())["depth"] == "light"


def test_a_light_run_simulates_the_first_and_the_last_hidden_case_of_each_set(tmp_path):
    import slow_boxes

    folder = copy_sandbox("program-predictor", tmp_path)
    slow_boxes.many_hidden_cases(folder, 40)
    lines = check(folder, depth="light", write=False).report["variants"][0]["not_tested"]
    assert any(re.match(r"E8 sent all 40 hidden cases through the box server, and simulated 2 of them \(in each "
                        r"set the first and the last\)", line) for line in lines)
