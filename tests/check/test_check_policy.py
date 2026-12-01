"""The policy file (contract 13.3): one entry for every test of 13.7, and the change of 2026-11-18 to D6."""

from __future__ import annotations

import json

from broadbox.check import POLICY_FILE, load_policy

# Every test id of contract 13.7. C6 is retired and has no entry. A15 (`sandbox_network`, 2026-12-01) is the
# starter's own addition (the policy's `additions`).
ALL_TESTS = (
    [f"A{i}" for i in (*range(1, 12), 13, 14, 15)] + [f"B{i}" for i in range(1, 12)]
    + [f"C{i}" for i in (1, 2, 3, 4, 5, 7, 8, 9, 10, 11, 12)] + [f"D{i}" for i in range(1, 8)]
    + [f"E{i}" for i in range(1, 20)] + [f"F{i}" for i in range(1, 6)] + [f"G{i}" for i in range(1, 7)]
    + [f"H{i}" for i in range(1, 6)])
# The first workflow of contract 18.1, piece 1i.
FIRST_WORKFLOW = ("A1 A2 A3 A4 A5 A6 A7 A8 A11 B1 B2 B4 B5 B6 C1 C2 C3 C4 C7 D1 D2 D5 D7 E1 E2 E3 E6 E15 F4 H1 H2 "
                  "H5").split()
# D4 since 2026-11-21: its `reach` part was removed (raw scores are the record) and `unreached_part` is not built.
# B11 and E8 (its part `runs_like_any_other`) since 2026-11-24, with program answers.
NOT_BUILT = "A9 B3 B7 B9 D4 E4 E9 E11 E13 E14 E19 F5 G1 G2 G5 G6".split()


def test_the_policy_file_has_one_entry_for_every_test_of_13_7():
    raw = json.loads(POLICY_FILE.read_text(encoding="utf-8"))
    assert sorted(raw["checks"]) == sorted(ALL_TESTS) and len(ALL_TESTS) == 78
    assert raw["policy"] == "check-policy" and raw["version"] == "1.0" and raw["profile"] == "hackathon"
    levels = {"static", "functional", "semantic", "leak", "statistical"}
    for test_id, entry in raw["checks"].items():
        assert entry["name"] and entry["level"] in levels, test_id
        assert entry["mode"] and set(entry["mode"]) <= {"quick", "full", "extended"}, test_id
        assert isinstance(entry["built"], bool), test_id
        severities = entry["severity"].values() if isinstance(entry["severity"], dict) else [entry["severity"]]
        assert set(severities) <= {"hard_failure", "flag", "info", "unchecked"}, test_id


def test_the_fixed_keys_and_pilot_values_of_13_3_are_kept():
    policy = load_policy()
    assert policy.sampling["check_seeds"] == [1, 2, 3, 4, 5]
    assert policy.check_seeds("quick") == [1, 2, 3] and policy.check_seeds("full") == [1, 2, 3, 4, 5]
    assert policy.sampling["uninformed_draws"] == 100 and policy.sampling["repeat_scorings"] == 3
    assert policy.threshold("floor.band_percentile") == 95
    assert policy.threshold("shortcut.max_scaled_share") == 0.5 and policy.threshold("reach.top_scaled") == 0.9
    assert policy.threshold("scan.min_string_chars") == 8 and policy.threshold("scan.min_number_run") == 4
    assert policy.probes == {"cases_per_world": 20, "reproduce_correlation": 0.95, "uninformed_overlap_max": 0.01}
    assert policy.release["small_space_answers"] == 1000000
    assert policy.creator_bounds["evaluation.min_seeds"] == 3


def test_the_first_workflow_is_built_and_every_other_test_says_whether_this_version_runs_it():
    policy = load_policy()
    assert all(policy.test(t).built for t in FIRST_WORKFLOW)
    assert sorted(t for t, e in policy.tests.items() if not e.built) == sorted(NOT_BUILT)


def test_a_missing_reference_strategy_is_a_flag_in_every_profile_and_never_a_hard_failure():
    # Change 7 of 2026-11-18 overrides contract 13.3, whose `public` profile made D6 a hard failure.
    raw = json.loads(POLICY_FILE.read_text(encoding="utf-8"))
    d6 = load_policy().test("D6")
    assert d6.severity_for(reference_kind="true_answer") == "flag"
    assert d6.severity_for(reference_kind="best_known") == "flag"
    assert d6.severity_for(reference_kind="sample") == "info"
    for profile, overrides in raw["profiles"].items():
        assert "hard_failure" not in json.dumps(overrides.get("D6", {})), profile


def test_severity_follows_the_part_or_the_kind_of_reference_answer():
    policy = load_policy()
    assert policy.test("C3").severity_for(reference_kind="true_answer") == "hard_failure"
    assert policy.test("C3").severity_for(reference_kind="best_known") == "flag"
    assert policy.test("C3").severity_for(reference_kind="sample") == "unchecked"
    assert policy.test("A5").severity_for("repeats") == "hard_failure"
    assert policy.test("A5").severity_for("permuted_list") == "flag"
    # E3: a hidden value in code and a real number in the example can match by chance, so they only ask.
    assert policy.test("E3").severity_for("never_shown") == "hard_failure"
    assert {policy.test("E3").severity_for(p) for p in ("bought", "in_code", "example_values")} == {"flag"}
    assert policy.test("E2").is_by_construction() and policy.test("A6").is_by_construction("charging")
    assert not policy.test("A6").is_by_construction("invalid_examples")


def test_every_test_that_can_flag_has_a_fixed_question_for_the_scientist():
    policy = load_policy()
    for test_id, entry in policy.tests.items():
        severities = entry.severity.values() if isinstance(entry.severity, dict) else [entry.severity]
        if entry.built and "flag" in severities:
            parts = [p for p, s in entry.severity.items() if s == "flag"] if isinstance(entry.severity, dict) \
                else [None]
            for part in parts:
                question = entry.question_for(part)
                assert question and question.endswith("?"), (test_id, part)


# Words a scientist in the usability trials did not know. A question explains what it means in the same sentence
# or does without the word.
UNDEFINED = ("reference answer", "reference strategy", "scripted", "answer key", "held-out", "held out",
             "framing", "oracle", "uninformed", "`", "sandbox.json", "check world", "hidden instance",
             "public file", "validator", "evaluate")


def test_every_question_for_the_scientist_stands_on_its_own_in_plain_words():
    raw = json.loads(POLICY_FILE.read_text(encoding="utf-8"))["checks"]
    seen = 0
    for test_id, entry in raw.items():
        questions = entry.get("question")
        for question in (questions.values() if isinstance(questions, dict) else [questions] if questions else []):
            seen += 1
            low = question.lower()
            for word in UNDEFINED:
                if word == "scripted":
                    assert "scripted" not in low or "simple scripted approach" in low, (test_id, question)
                    continue
                assert word not in low, (test_id, word, question)
            assert "\u2014" not in question and question.rstrip().endswith("?"), test_id
    assert seen >= 28


def test_a_question_is_filled_in_with_the_words_of_its_finding():
    from broadbox.check.outcome import Recorder

    rec = Recorder(load_policy())
    assert "scores as well as the true answer." in rec.question("C4")
    assert "scores as well as the best answer known so far." in rec.question("C4", reference_kind="best_known")
    asked = rec.question("H3", "not_sure", label="the budget (how many experiments the agent may run)",
                         took="a quarter of everything the agent could ask for (27 of 106 experiments)")
    assert asked == ("You answered \"not sure\" for the budget (how many experiments the agent may run), so "
                     "BroadBox used a quarter of everything the agent could ask for (27 of 106 experiments). Is "
                     "that what you want?")
    assert "You named a shortcut: a way to score well without learning the system." in rec.question("H3", "shortcut")
    assert rec.question("C12", "slow") != rec.question("C12", "repeats_report") != rec.question("C12", "cannot_separate")


def test_a14_is_held_as_13_7_gives_it_and_runs_in_full_mode():
    # Decision D24 of 2026-11-19 (slow experiments) added test A14; built 2026-12-01.
    raw = json.loads(POLICY_FILE.read_text(encoding="utf-8"))["checks"]
    assert list(raw)[list(raw).index("A13") + 1] == "A14"          # in the order of the contract's table
    assert raw["A14"] == {
        "name": "With `experiment.one_at_a_time`, a second example request sent while a slow first one runs is "
                "refused, free, with `experiment_running`, and accepted once the first is stored",
        "level": "functional", "mode": ["full"], "severity": "hard_failure", "built": True}
    a14 = load_policy().test("A14")
    assert a14.built and a14.modes == ("full",) and a14.severity_for() == "hard_failure"
    assert len(load_policy().tests) == 78


def test_e7_runs_its_spelling_half_as_a_hard_failure_and_says_its_numeric_half_is_not_built():
    raw = json.loads(POLICY_FILE.read_text(encoding="utf-8"))["checks"]["E7"]
    e7 = load_policy().test("E7")
    assert e7.built and e7.severity_for("spelling_variant") == "hard_failure"
    # The numeric half, part `near_copy`, is built since 2026-12-01 (resolutions).
    assert e7.severity_for("near_copy") == "flag" and "parts_not_built" not in raw


# --- who answers a flag (2026-11-21) ---------------------------------------------------------------------------

# The routing of 2026-11-21: these parts turn on the science; every other flag is technical.
FOR_THE_SCIENTIST = {("C3", "best_known"), ("C4", None), ("C12", "cannot_separate"), ("D2", None),
                     ("D4", "unreached_part"), ("D5", "shortcut"), ("D5", "model_prior"), ("D6", "true_answer"),
                     ("D6", "best_known"), ("E10", "empty_list"), ("E16", None), ("E17", None), ("H3", "not_sure"),
                     # A15 (2026-12-01): letting the sandbox's code reach the network is a design choice, as web
                     # access is for E16 and E17.
                     ("A15", None)}


def test_every_flag_says_who_answers_it_as_the_routing_table_gives():
    raw = json.loads(POLICY_FILE.read_text(encoding="utf-8"))["checks"]
    policy = load_policy()
    routed_parts = set()
    for test_id, entry in raw.items():
        severity = entry["severity"]
        flags = [p for p, s in severity.items() if s == "flag"] if isinstance(severity, dict) else \
            ([None] if severity == "flag" else [])
        if not flags:
            assert "answered_by" not in entry, test_id
            continue
        routed = entry["answered_by"]
        parts = list(routed) if isinstance(routed, dict) else [None]
        if isinstance(severity, dict):
            assert set(parts) == set(flags), test_id          # every flag part, and only those, is routed
        t = policy.test(test_id)
        for part in parts:
            by_kind = t.severity_by == "reference_kind"
            who = t.answered_by_for(None if by_kind else part, reference_kind=part if by_kind else None)
            assert who in ("scientist", "assistant"), (test_id, part)
            wanted = "scientist" if (test_id, part) in FOR_THE_SCIENTIST else "assistant"
            assert who == wanted, (test_id, part, who)
            routed_parts.add((test_id, part))
    assert FOR_THE_SCIENTIST <= routed_parts
    # D5's shortcut findings carry no part name (so older notes still match) and go to the scientist.
    assert policy.test("D5").answered_by_for(None) == "scientist"
    for test_id in ("A5", "A10", "A13", "B5", "B8", "B10", "C2", "C5", "C10", "D3", "E3", "F1", "F2", "F3", "H1"):
        assert "scientist" not in json.dumps(raw[test_id]["answered_by"]), test_id


# What only the assistant reads: the technical parts of the report. A question for the scientist names none of it.
TECHNICAL = ("shuffled", "permuted", "random famil", "random answer", "percentile", "floor", "tie width", "scaled",
             "scale", "uninformed", "check world", "seed")


def test_a_question_for_the_scientist_names_only_what_a_scientist_knows():
    policy = load_policy()
    for test_id, part in FOR_THE_SCIENTIST:
        question = policy.test(test_id).question_for(None if part in ("true_answer", "best_known") else part)
        low = question.lower()
        assert not [w for w in TECHNICAL if w in low], (test_id, part, question)


def test_d5_has_a_part_for_a_models_answer_without_experiments_with_its_own_question():
    from broadbox.check.outcome import Recorder

    d5 = load_policy().test("D5")
    assert d5.severity_for("shortcut") == d5.severity_for("model_prior") == d5.severity_for(None) == "flag"
    rec = Recorder(load_policy())
    assert rec.question("D5", "model_prior", model_score="0.70", compare_score="0.83",
                        compare="a short program that runs the experiments") == (
        "A model that answered from what it already knows, with no experiments, scores 0.70, against 0.83 for a "
        "short program that runs the experiments. What does the model already know, and what would additional "
        "experiments establish?")
    assert rec.question("D5") == rec.question("D5", "shortcut")      # the shortcut part's findings have no part
    assert "gains over a guess" in rec.question("D5")


def test_d4_is_not_run_and_no_name_or_question_mentions_a_scaled_score():
    raw = json.loads(POLICY_FILE.read_text(encoding="utf-8"))
    assert raw["checks"]["D4"]["built"] is False
    for test_id, entry in raw["checks"].items():
        assert "scaled" not in entry["name"], test_id
        questions = entry.get("question")
        for q in (questions.values() if isinstance(questions, dict) else [questions] if questions else []):
            assert "scale" not in q, test_id


def test_scientific_advisories_do_not_change_technical_or_leakage_severity():
    from broadbox.check.outcome import Recorder

    policy = load_policy()
    rec = Recorder(policy)
    for test, part, kind in (("C3", None, "best_known"), ("C4", None, None),
                             ("C12", "cannot_separate", "best_known"), ("D5", "model_prior", None),
                             ("D5", None, None), ("D6", None, "true_answer"), ("H3", "shortcut", None)):
        f = rec.fail(test, "finding", "consider", part=part, reference_kind=kind)
        assert f.status == "flag" and f.to_dict()["advisory"] is True
    # Kevin, 2026-11-24: A10 catches an oracle that ignores its input, and C12 `cannot_separate` against the true
    # answer catches broken scoring; both stay required. Against a best-known answer C12 is an advisory.
    for test, part, kind in (("A3", None, None), ("A10", None, None), ("C3", None, "true_answer"),
                             ("C12", "cannot_separate", "true_answer"), ("C12", "cannot_separate", None),
                             ("E3", "never_shown", None), ("E3", "in_code", None), ("E10", "empty_list", None),
                             ("H3", "not_sure", None), ("C12", "slow", None)):
        f = rec.fail(test, "finding", "fix", part=part, reference_kind=kind)
        assert f.status in ("flag", "hard_failure") and not f.advisory, (test, part, kind)


def test_a_flag_about_the_science_is_worked_through_with_the_scientist():
    # Kevin, 2026-11-24: when a flag shows a real problem the assistant suggests changes and makes the one the
    # scientist chooses; it never changes the science on its own, or only to clear the flag. The old fixes of C4,
    # C5, C12, D2 and D5 told it to change the science outright.
    from pathlib import Path

    import broadbox.check as package
    from broadbox.check.semantic import COARSE_FIX, MODEL_FIX, WITH_THE_SCIENTIST

    source = "\n".join(p.read_text(encoding="utf-8") for p in Path(package.__file__).parent.glob("*.py"))
    for old in ("or change the measure so that it separates them", "make `instances` vary it; otherwise",
                "Improve the strategy, raise the budget", "If the shortcut should score low, change the measure",
                "take away what lets a model answer", "Choose a main result on which", "use a finer primary result"):
        assert old not in source, old
    assert source.count("+ WITH_THE_SCIENTIST") == 6
    assert "make the one they choose" in MODEL_FIX and WITH_THE_SCIENTIST in MODEL_FIX
    assert "nothing in it should change" in COARSE_FIX
