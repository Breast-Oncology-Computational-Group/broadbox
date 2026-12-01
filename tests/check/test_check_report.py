"""The report of `broadbox check` (contract 13.8) on the starter examples: the readable report in its fixed
order, the JSON report with its fixed fields, the two gates, the exit status, and that nothing hidden is
printed."""

from __future__ import annotations

import hashlib
import json

import pytest
from check_helpers import by_id, check, edit, findings, statuses

from broadbox.check import engine, load_policy, run_check
from broadbox.spec.ready import ONCE_FULL

FIXED_FIELDS = ("report", "report_version", "check_version", "policy", "mode", "sandbox", "counts",
                "review_sheet", "variants", "readiness")
VARIANT_FIELDS = ("variant", "stage", "digests", "worlds", "tests", "baselines", "gates", "facts", "not_tested")
SECTIONS = ("Your sandbox as BroadBox understood it", "1. Hard failures: fix each one, or ask the core team for an exception",
            "2. Flags: questions for the scientist, and technical points the assistant may answer itself",
            "3. The two gates and the baselines", "4. Not tested by this run",
            "Not run in this version of BroadBox")


def tree(folder) -> dict:
    return {p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(folder.rglob("*")) if p.is_file() and ".broadbox" not in p.parts
            and "__pycache__" not in p.parts}


@pytest.fixture(scope="module")
def recorded(tmp_path_factory):
    from check_helpers import copy_sandbox

    folder = copy_sandbox("recorded-measurements", tmp_path_factory.mktemp("recorded"))
    return folder, run_check(folder)      # the shipped policy: 100 random draws per family


def test_the_readable_report_opens_with_the_review_sheet_and_keeps_its_order(recorded):
    _, result = recorded
    text = result.text
    lines = text.splitlines()
    assert lines[0].startswith("check ") and "policy 1.0 (hackathon), quick mode" in lines[0]
    assert lines[1].startswith('Sandbox "drug-response-replay"')
    positions = [text.index(s) for s in SECTIONS]
    assert positions == sorted(positions)
    assert "If it describes your sandbox, say \"yes, this is my sandbox\"" in " ".join(text.split())
    assert "How the agent's final answer is scored (the agent reads this text too):" in text and "  10. " in text
    # The counts in plain words, the contract's status sentence, then one plain line on what it means.
    tail = text[text.rindex(f"\n{len(load_policy().tests)} tests: "):]
    status = result.report["readiness"]["status"]
    assert status == ONCE_FULL
    tail = " ".join(tail.split())
    assert tail.index("Problems that block submission (hard failures): 0. Questions for you (flags): 0. Lines you "
                      "answered \"not sure\", left at BroadBox's standard setting: 0.") < tail.index(status) \
        < tail.index("In plain words: ")
    assert tail.endswith("In plain words: nothing found blocks submission, and the checks raised no question for "
                         "you. After you submit, BroadBox repeats these checks itself, which needs nothing from you.")
    assert result.report["readiness"]["plain"].startswith("In plain words: nothing found blocks submission")


def test_the_json_report_has_the_fixed_fields_of_13_8(recorded):
    folder, result = recorded
    report = result.report
    assert all(k in report for k in FIXED_FIELDS)
    assert report["report"] == "broadbox-check" and report["mode"] == "quick"
    assert report["policy"] == {"version": "1.0", "profile": "hackathon"}
    assert report["sandbox"]["name"] == "drug-response-replay" and report["sandbox"]["image_digest"] is None
    variant = report["variants"][0]
    assert all(k in variant for k in VARIANT_FIELDS) and "task" not in variant
    assert [t["id"] for t in variant["tests"]] == list(load_policy().tests)
    assert variant["worlds"] == [{"world": "fixed", "seed": None, "source": "local",
                                  "hidden_state_digest": variant["worlds"][0]["hidden_state_digest"]}]
    assert set(variant["digests"]) == {"effective_config", "instructions", "tools", "public_description"}
    assert all(str(v).startswith("sha256:") for v in variant["digests"].values())
    assert set(report["readiness"]) >= {"full_mode", "hard_failures", "flags", "flags_without_note",
                                        "defaults_without_decision"}
    assert json.loads((folder / ".broadbox" / "check-report.json").read_text()) == report
    assert (folder / ".broadbox" / "check-report.txt").read_text() == result.text + "\n"


def test_counts_are_per_test_and_a_test_this_version_does_not_run_is_never_a_pass(recorded):
    _, result = recorded
    counts = result.report["counts"]
    policy = load_policy()
    assert sum(counts[k] for k in ("pass", "hard_failure", "flag", "skipped", "unchecked", "error", "not_run")) \
        == len(policy.tests) == 78
    assert counts["not_run"] == len([t for t in policy.tests.values() if not t.built]) == 16      # A14 built
    assert counts["hard_failure"] == counts["error"] == 0
    not_run = {t["id"] for t in result.report["not_run_in_this_version"]}
    for test_id, entry in by_id(result).items():
        assert (entry["status"] == "not_run") == (test_id in not_run)
    listed = result.text[result.text.index("Not run in this version of BroadBox"):]
    assert all(f" {t}," in listed or f" {t}." in listed for t in not_run)
    for test_id in ("A1", "A11", "E15"):      # full mode only: skipped in quick mode, with the reason
        assert by_id(result)[test_id]["status"] == "skipped"
        assert "full mode" in by_id(result)[test_id]["reason"]


def test_both_gates_are_shown_on_the_recorded_example_with_no_creator_code(recorded):
    # Contract 18.1, piece 1i: the kit's reference strategy is above uninformed answers within the budget, and
    # the true answer is above every uninformed answer.
    _, result = recorded
    variant = result.report["variants"][0]
    assert variant["gates"]["gate_1"]["status"] == "pass" and variant["gates"]["gate_2"]["status"] == "pass"
    table = variant["baselines"]["potency_rank_correlation"]
    assert table["role"] == "primary" and table["direction"] == "higher"
    world = table["worlds"][0]
    assert world["reference"]["kind"] == "true_answer" and world["reference"]["score"] == 1.0
    strategies = {s["name"]: s for s in world["strategies"]}
    assert strategies["group_mean"]["role"] == "reference" and strategies["group_mean"]["above_uninformed"]
    assert strategies["group_mean"]["experiments"] == 60 and strategies["group_mean"]["score"] > 0.5
    assert strategies["global_mean"]["role"] == "shortcut" and not strategies["global_mean"]["above_uninformed"]
    families = {u["family"]: u for u in world["uninformed"]}
    assert set(families) == {"random_within_bounds", "reference_permuted"}
    assert all(u["draws"] == 100 for u in families.values())
    # A Spearman correlation over ten items has a standard deviation of one third for random orders, so random
    # rankings reach about 0.55 one time in twenty whatever the data (contract 13.8).
    assert 0.4 < families["random_within_bounds"]["p95"] < 0.7
    assert strategies["group_mean"]["score"] > max(u["p95"] for u in families.values())
    c4 = by_id(result)["C4"]["measured"]
    assert c4["uninformed_at_or_above"] == 0 and c4["uninformed_total"] == 200
    assert world["ceilings"]["replicates"][0] > 0.9
    for row in ("reference answer (true answer)", "scripted reference strategy  group_mean",
                "scripted shortcut strategy  global_mean", "uninformed, random within bounds",
                "uninformed, true values permuted", "uninformed, prior mean", "placeholder, all zeros"):
        assert row in result.text


def test_the_review_sheet_holds_what_check_measured(recorded):
    _, result = recorded
    sheet = result.report["review_sheet"]
    assert "a quarter of the 240 the agent could ask for" in sheet
    assert "the 80 requests it could make for them are refused" in sheet
    assert "group_mean, a short program built into BroadBox that runs the experiments sensibly, with no AI: 0." \
        in sheet
    assert "40 compound values, 8 dose values, 3 replicates per condition, every combination measured" in sheet
    # The options it says the sandbox does not use are only ones this version builds (no stages, prices, minimum,
    # undetermined answers), in the readable report and in both JSON copies of the sheet.
    offered = ("Options BroadBox has that your sandbox does not use: stages, versions, judged parts, prices, an experiment limit, "
               "new measurements on a repeat, give-away words, repeated scoring, a program as the answer, "
                   "network for your code.")
    for copy in (sheet, result.report["variants"][0]["review_sheet"], " ".join(result.text.split())):
        assert offered in copy
    facts = result.report["variants"][0]["facts"]
    assert facts["budget_share_of_requests"] == 0.25 and facts["reports_differ"] is True
    assert facts["table_summary"]["key_counts"] == {"compound": 40, "dose": 8}
    assert "Held-out cases in held_out_compounds: Compound 03" in result.text


def test_nothing_hidden_is_printed(recorded):
    folder, result = recorded
    printed = result.text + json.dumps(result.report)
    rows = [line.split(",") for line in (folder / "private" / "viability.csv").read_text().splitlines()[1:]]
    held = [r for r in rows if r[0] == "Compound 03"]
    values = [r[3] for r in held]
    for a, b, c in zip(values, values[1:], values[2:]):
        assert f"{a}, {b}, {c}" not in printed and f"{a},{b},{c}" not in printed
    assert "bbx-token-" not in printed
    assert "Hill dose-response" not in printed          # a phrase of private/HIDDEN.md


def test_the_same_sandbox_and_policy_give_the_same_report(sandbox):
    # Contract 13.1 rule 1. The oracle of this example is noisy, so its noise must follow from the check seed.
    folder = sandbox("gene-network")

    def stable(report):
        report = json.loads(json.dumps(report))
        # How long the machine took, like A8's slowest experiment.
        report.pop("seconds"), report.pop("timings"), report.pop("call_seconds")
        for v in report["variants"]:
            v["facts"].pop("slowest_experiment_s")
            for t in v["tests"]:
                if t["id"] == "A8":
                    t.pop("measured"), t.pop("message")
        return report

    first = stable(check(folder, write=False).report)
    assert first == stable(check(folder, write=False).report)


@pytest.mark.parametrize("name", ["recorded-measurements", "gene-network", "small-model", "wet-design"])
def test_a_starter_example_is_ready_and_a_second_run_changes_no_file(name, sandbox):
    # Each example ships with a clean report (contract 15.2): no hard failure, every flag with its authors'
    # note, the drafts already written and the measured values already beside the notes.
    folder = sandbox(name)
    before = tree(folder)
    result = run_check(folder)
    assert result.exit_code == 0
    assert result.report["readiness"]["hard_failures"] == 0 and result.report["counts"]["error"] == 0
    assert result.report["readiness"]["flags_without_note"] == 0
    assert result.report["readiness"]["status"] == ONCE_FULL
    assert tree(folder) == before
    assert result.report["written_by_check"] == []
    assert result.report["seconds"] < 120


def test_a_sandbox_with_variants_prints_identical_findings_once(sandbox):
    result = run_check(sandbox("gene-network"))     # the shipped policy, which the notes' measured values rest on
    assert [v["variant"] for v in result.report["variants"]] == ["small", "large"]
    assert "2 variants (small, large), no stages, 3 check worlds per variant (public seeds 1, 2, 3)" in result.text
    flags = result.text[result.text.index("2. Flags"):result.text.index("3. The two gates")]
    assert flags.count("  E10 ") == 1 and "(every variant)" in flags
    assert "  Variant small" in result.text and "  Variant large" in result.text
    for variant in ("small", "large"):
        assert len(next(v for v in result.report["variants"] if v["variant"] == variant)["worlds"]) == 3
        d5 = by_id(result, variant)["D5"]
        assert d5["status"] == "flag" and d5["note_state"] == "answered" and d5["question"].endswith("?")
        assert d5["measured"]["shortcut"] == "every_change_is_direct"


def test_a_one_round_design_shows_gate_2_and_has_no_gate_1(sandbox):
    result = check(sandbox("small-model"))
    one_shot = next(v for v in result.report["variants"] if v["variant"] == "one_shot")
    feedback = next(v for v in result.report["variants"] if v["variant"] == "with_feedback")
    assert one_shot["gates"]["gate_1"]["status"] == "skipped" and one_shot["gates"]["gate_2"]["status"] == "pass"
    assert feedback["gates"]["gate_1"]["status"] == "pass" and feedback["gates"]["gate_2"]["status"] == "pass"
    assert by_id(result, "one_shot")["D2"]["status"] == "skipped"
    assert by_id(result, "one_shot")["A5"]["status"] == "skipped"
    assert by_id(result, "with_feedback")["D2"]["status"] == "pass"
    for variant in (one_shot, feedback):
        world = variant["baselines"]["mean_tm"]["worlds"][0]
        assert world["reference"]["kind"] == "best_known"
        assert [u["family"] for u in world["uninformed"]] == ["random_valid_designs"]
        assert variant["facts"]["order_test"] == "pass"          # C8: the recipes are an unordered list
    assert by_id(result, "with_feedback")["C12"]["status"] == "pass"
    assert by_id(result, "with_feedback")["E16"]["measured"] == {"web_access": False,
                                                                   "elsewhere.reports": "computable"}
    assert "reference answer (best known answer)" in result.text


def test_a_wet_design_is_evaluated_on_sample_results_only(sandbox):
    result = check(sandbox("wet-design"))
    variant = result.report["variants"][0]
    assert variant["gates"]["gate_1"]["status"] == "unchecked"
    assert variant["gates"]["gate_2"]["status"] == "unchecked"
    found = by_id(result)
    assert found["G3"]["status"] == "pass" and found["G4"]["status"] == "pass"
    assert found["C3"]["status"] == found["C4"]["status"] == found["D2"]["status"] == "unchecked"
    assert "truth is not measured yet" in found["C4"]["reason"]
    assert found["A3"]["status"] == "skipped" and found["D6"]["status"] == "pass"
    assert found["C10"]["status"] == "flag" and found["C10"]["measured"]["possible_answers"] == {
        "measured_viability": 2024}
    assert all(w["sample_only"] for b in variant["baselines"].values() for w in b["worlds"])
    assert "sample only" in result.text and "not checked: the truth is not measured yet" in result.text
    assert any("judged results" in line for line in variant["not_tested"])


def test_a_folder_with_no_sandbox_json_is_one_hard_failure_that_says_where_to_run(tmp_path):
    result = run_check(tmp_path)
    assert result.exit_code == 1 and result.report["counts"]["hard_failure"] == 1
    flat = " ".join(result.text.split())
    assert "There is no `sandbox.json`" in flat and "`broadbox check sandboxes/<your-sandbox-name>`" in flat
    assert flat.endswith("Not ready for review: 1 hard failure. " + result.readiness["plain"])


def test_missing_example_files_are_named(sandbox):
    folder = sandbox("nutrient-effects")
    (folder / "examples" / "request.json").unlink()
    (folder / "examples" / "submission.json").unlink()
    result = check(folder, write=False)       # with writing on, `check` drafts the example final submission
    where = {f["where"] for f in findings(result, "B1")}
    assert where == {"examples/request.json", "examples/submission.json"}
    assert by_id(result)["H2"]["status"] == "hard_failure"
    assert result.exit_code == 1


def test_a_failure_of_check_itself_is_an_error_with_exit_status_2(sandbox, monkeypatch):
    # Contract 13.1 rule 8 and 13.2: an `error` is BroadBox's problem, and the report says so.
    def broken(run, vr):
        raise RuntimeError("a defect in check")

    monkeypatch.setattr(engine.functional, "repeats", broken)
    folder = sandbox("nutrient-effects-fixed")
    result = check(folder)
    assert by_id(result)["A5"]["status"] == "error" and result.exit_code == 2
    assert "Problems in BroadBox itself (not yours to fix)" in result.text
    assert "send it to BroadBox" in result.text
    assert "1. Hard failures: fix each one, or ask the core team for an exception\n  No hard failures." in result.text
    assert "a defect in check" in (folder / ".broadbox" / "check-faults.log").read_text()


def test_a_hard_failure_gives_exit_status_1_even_beside_an_error(sandbox, monkeypatch):
    monkeypatch.setattr(engine.functional, "repeats", lambda run, vr: 1 / 0)
    folder = sandbox("nutrient-effects-fixed")
    edit(folder / "SPECIFICATION.md", "Budget: 8", "Budget: 9")
    result = check(folder)
    assert set(statuses(result).values()) >= {"hard_failure", "error"} and result.exit_code == 1


def test_no_write_leaves_the_folder_as_it_was(sandbox):
    folder = sandbox("nutrient-effects")          # it has no instruction file, which `check` would draft
    before = tree(folder)
    result = check(folder, write=False)
    assert tree(folder) == before and not (folder / ".broadbox").exists() and result.report_path is None
