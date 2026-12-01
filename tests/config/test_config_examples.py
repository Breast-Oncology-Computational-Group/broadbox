"""The two whole files of contract sections 5.2 and 5.3 read clean, with the documented defaults."""

from decimal import Decimal

from config_testdata import NUTRIENT_SIMULATOR, RECORDED_MEASUREMENTS

from broadbox.config import function_problems, read_sandbox, required_functions


def test_recorded_measurements_file_reads_clean(write_sandbox):
    result = write_sandbox(RECORDED_MEASUREMENTS)
    assert result.problems == ()
    assert result.ok
    sandbox = result.sandbox
    assert sandbox.name == "drug-response-replay"
    assert sandbox.authors == ("A. Scientist", "B. Colleague")
    assert [t.name for t in sandbox.tasks] == ["default"]
    variant = sandbox.task("default").variant("default")
    assert variant.task == "default"
    assert variant.budget == Decimal(60)
    assert variant.oracle.kind == "replay"
    assert variant.oracle.replay.key_columns == ("compound", "dose")
    assert variant.oracle.replay.table == "private:viability.csv"
    assert variant.oracle.gap_rule == "refuse"
    assert variant.experiment.request_schema is None  # the replay kit derives it later
    assert variant.experiment.price == Decimal(1)
    assert variant.repeats == "same"
    assert variant.web_access is False
    assert variant.results_to_agent == "after_lock"
    assert variant.framing.origin == "real_physical"
    # Contract 5.2's file writes no framing; real names are the default for replay since 2026-12-01 (package
    # AGENTS.md), where the contract's default was coded names.
    assert variant.framing.context == "real_names"
    fields = variant.final_submission.fields
    assert list(fields) == ["predictions", "claims"]
    assert fields["predictions"].max == Decimal("1.5")
    assert fields["predictions"].keys == ("public:held_out_compounds", "public:dose")
    assert list(variant.final_submission.scored_fields) == ["predictions"]
    first, second = variant.results
    assert (first.role, second.role) == ("primary", "supporting")
    assert first.truth == second.truth == "measured"
    assert first.per == ("compound",)
    assert first.over == "held_out_compounds"
    assert first.reads == ("predictions",)
    assert variant.headline == "potency_rank_correlation"
    assert variant.held_out["held_out_compounds"].cases == {"pick": 10}
    assert variant.held_out["held_out_compounds"].same_case == ("compound",)
    assert variant.final_evaluation.reference_kind == "true_answer"
    eff = variant.effective
    assert eff["notebook"] == {"entry_before_first_experiment": True, "entry_before_submit": "after_last_experiment"}
    assert "release" not in eff
    assert variant.config_digest.startswith("sha256:") and len(variant.config_digest) == 71


def test_nutrient_simulator_file_reads_clean(write_sandbox):
    result = write_sandbox(NUTRIENT_SIMULATOR)
    assert result.problems == ()
    variant = result.sandbox.task().variant("default")
    assert variant.oracle.kind == "dry"
    assert variant.framing.origin == "invented"
    assert variant.framing.context == "abstract"
    assert variant.results[0].truth == "invented"
    assert variant.results[0].over == "mechanism"
    assert variant.experiment.request_schema["required"] == ["nutrients"]
    assert variant.experiment.report_schema["properties"]["growth"] == {"type": "integer"}
    assert variant.final_submission.fields["effects"].min == Decimal(-1)
    assert variant.final_evaluation.reference_kind == "true_answer"


def test_unpacks_into_sandbox_and_problems(write_sandbox):
    sandbox, problems = write_sandbox(NUTRIENT_SIMULATOR)
    assert sandbox.name == "nutrient-effects"
    assert problems == []


def test_required_functions_for_the_two_examples(write_sandbox):
    replay = write_sandbox(RECORDED_MEASUREMENTS).sandbox
    assert required_functions(replay) == {}
    nutrient = write_sandbox(NUTRIENT_SIMULATOR).sandbox
    needed = required_functions(nutrient)
    assert set(needed) == {"oracle", "evaluate"}
    assert "budget is above 0" in needed["oracle"]
    assert function_problems(nutrient, {"oracle", "evaluate", "instances"}) == []
    missing = function_problems(nutrient, {"oracle"})
    assert len(missing) == 1 and "`evaluate`" in missing[0].message and missing[0].test == "H5"


def test_missing_folder_is_a_problem_not_an_exception(tmp_path):
    result = read_sandbox(tmp_path / "nowhere")
    assert result.sandbox is None
    assert result.problems[0].kind == "unreadable"
