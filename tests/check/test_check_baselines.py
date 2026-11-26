"""Uninformed answers, the floor, "above uninformed" and the scaled score (contract 13.5, 10.11; since 2026-11-21
kept only for D5's measured values), the
human-designed baselines of `baselines/` (an addition to contract v3), and the example files of one variant."""

from __future__ import annotations

import json

import numpy as np
import pytest
from check_helpers import by_id, check, copy_sandbox, edit, small_policy

from broadbox.check import run_check
from broadbox.check.generate import count_values, generate_valid
from broadbox.check.scoring import Family, above_uninformed, better, floor_of, percentile_toward_better, scaled
from broadbox.check.uninformed import Sampler
from broadbox.runtime import open_runtime
from broadbox.runtime.examples import example_path

# --- the numbers ----------------------------------------------------------------------------------------------

def test_the_floor_is_the_best_fixed_answer_or_random_median_in_the_declared_direction():
    random = Family("random", "random", [0.1, 0.2, 0.3, 0.4, 0.9])
    assert floor_of([0.0, 0.25], [random], "higher") == 0.3          # the random family's median
    assert floor_of([0.0, 0.5], [random], "higher") == 0.5           # a fixed answer
    errors = Family("random", "random", [0.9, 0.8, 0.7])
    assert floor_of([0.6, 1.2], [errors], "lower") == 0.6            # on an error, the lowest is the best
    assert floor_of([], [], "higher") is None


def test_above_uninformed_means_above_the_95th_percentile_of_every_family_and_every_fixed_answer():
    one = Family("a", "a", [i / 100 for i in range(101)])            # 95th percentile 0.95
    two = Family("b", "b", [0.5] * 10)
    assert percentile_toward_better(one.scores, 95, "higher") == pytest.approx(0.95)
    assert above_uninformed(0.96, [0.2], [one, two], "higher", 95) is True
    assert above_uninformed(0.95, [0.2], [one, two], "higher", 95) is False      # at the percentile is not above
    assert above_uninformed(0.96, [0.97], [one, two], "higher", 95) is False     # a fixed answer is better
    # A lower-is-better result: 5 of 100 random answers have an error of 0.05 or less.
    assert percentile_toward_better(one.scores, 95, "lower") == pytest.approx(0.05)
    assert above_uninformed(0.04, [0.2], [one], "lower", 95) is True
    assert above_uninformed(0.06, [0.2], [one], "lower", 95) is False
    assert above_uninformed(None, [0.2], [one], "higher", 95) is None
    assert better(0.2, 0.3, "lower") and not better(0.3, 0.3, "higher")


def test_the_scaled_score_runs_from_the_floor_to_the_reference_in_either_direction():
    assert scaled(0.71, 0.01, 1.0) == pytest.approx(0.7071, abs=1e-4)      # the worked example of 13.8
    assert scaled(0.10, 0.22, 0.0) == pytest.approx(0.5454, abs=1e-4)      # lower is better
    assert scaled(0.40, 0.22, 0.0) < 0                                     # worse than uninformed answers
    assert scaled(0.5, 0.5, 0.5) is None and scaled(0.5, None, 1.0) is None
    assert scaled(0.5, 0.49, 0.5, tie_width=0.05) is None                  # closer than the tie width


# --- the samplers ---------------------------------------------------------------------------------------------

def sampler_for(folder, variant="default", seed=None) -> tuple:
    rt = open_runtime(folder, variant=variant)
    world = rt.build_world(seed)
    ref = rt.reference(world)
    example = json.loads((example_path(folder, variant, "submission.json")).read_text())
    requests = rt.example_requests()
    return rt, world, Sampler(rt.variant, world.public, example_submission=example,
                              example_request=requests[0] if requests else None,
                              request_schema=rt.request_schema(), reference=ref.answer if ref else None)


def test_a_values_field_gets_the_fixed_shapes_and_two_random_families(sandbox):
    rt, world, sampler = sampler_for(sandbox("recorded-measurements"))
    try:
        fixed = {a.name: a for a in sampler.fixed() + sampler.prior()}
        assert list(fixed) == ["all_zeros", "middle_of_range", "all_maximum", "format_example", "prior_mean",
                               "prior_median"]
        zeros = fixed["all_zeros"].answer
        assert set(zeros) == {"predictions", "claims"} and zeros["claims"] == ""     # a reviewed field: smallest
        assert set(zeros["predictions"]) == set(world.public["held_out_compounds"])
        assert set(zeros["predictions"]["Compound 03"].values()) == {0}
        assert set(fixed["middle_of_range"].answer["predictions"]["Compound 03"].values()) == {0.75}
        families = sampler.random_families()
        assert list(families) == ["random_within_bounds", "reference_permuted"]
        rng = np.random.default_rng(0)
        drawn = families["random_within_bounds"][1](rng)["predictions"]
        values = [v for doses in drawn.values() for v in doses.values()]
        assert len(values) == 80 and min(values) >= 0 and max(values) <= 1.5
        permuted = families["reference_permuted"][1](rng)["predictions"]
        truth = rt.reference(world).answer["predictions"]
        flat = lambda d: sorted(v for doses in d.values() for v in doses.values())  # noqa: E731
        assert flat(permuted) == flat(truth) and permuted != truth
    finally:
        rt.close()


def test_a_request_field_takes_the_example_request_and_random_valid_designs(sandbox):
    rt, world, sampler = sampler_for(sandbox("small-model"), "one_shot")
    try:
        fixed = sampler.fixed()
        assert [a.name for a in fixed] == ["example_request", "format_example"]
        assert fixed[0].answer["design"] == rt.example_requests()[0]
        assert sampler.prior() == []
        (name, (words, draw)), = sampler.random_families().items()
        assert name == "random_valid_designs" and words == "random valid designs"
        design = draw(np.random.default_rng(1))["design"]
        assert len(design["recipes"]) == 8 and len({json.dumps(r, sort_keys=True) for r in design["recipes"]}) == 8
    finally:
        rt.close()


def test_a_selection_and_a_number_combine_one_answer_per_field(sandbox):
    rt, world, sampler = sampler_for(sandbox("wet-design"))
    try:
        fixed = sampler.fixed()
        names = [a.name for a in fixed]
        assert "first_k+all_zeros" in names and "last_k+all_maximum" in names
        first = next(a for a in fixed if a.name == "first_k+all_zeros").answer
        assert first["design"] == ["Drug A", "Drug B", "Drug C"] and first["predicted_outcome"] == 0
        assert first["rationale"] == ""
        (name, (_, draw)), = sampler.random_families().items()
        assert name == "random"
        answer = draw(np.random.default_rng(2))
        assert len(set(answer["design"])) == 3 and 0 <= answer["predicted_outcome"] <= 1.5
        assert sampler.prior() == []       # the mean of one number is the number itself
    finally:
        rt.close()


def test_a_field_without_a_finite_range_has_no_random_answers_and_the_report_says_why(sandbox):
    folder = sandbox("nutrient-effects")
    text = (folder / "sandbox.json").read_text().replace('"min": -1, "max": 1,', "")
    (folder / "sandbox.json").write_text(text)
    result = check(folder)
    assert by_id(result)["C4"]["status"] == "unchecked" and "finite range" in by_id(result)["C4"]["reason"]
    assert result.report["variants"][0]["gates"]["gate_2"]["status"] == "unchecked"
    assert any("declares no finite range" in line for line in result.report["variants"][0]["not_tested"])
    assert result.exit_code == 0


def test_generated_requests_are_valid_and_the_request_space_is_counted(sandbox):
    rt = open_runtime(sandbox("gene-network"), variant="small")
    try:
        schema = rt.request_schema()
        requests = generate_valid(schema, np.random.default_rng(3), 15)
        assert len(requests) == 15 and len({json.dumps(r, sort_keys=True) for r in requests}) == 15
        assert all(set(r) == {"pinned", "level"} and len(r["pinned"]) <= 2 for r in requests)
        assert count_values(schema) == 3 * (1 + 6 + 15)       # three levels; no, one or two of six genes
    finally:
        rt.close()
    assert count_values({"type": "object", "properties": {"x": {"type": "number"}}, "required": ["x"],
                         "additionalProperties": False}) is None


def test_fewer_draws_are_stated_with_the_smallest_share_they_resolve(sandbox):
    result = check(sandbox("nutrient-effects-fixed"), policy=small_policy(uninformed_draws=7))
    world = result.report["variants"][0]["baselines"]["effect_error"]["worlds"][0]
    assert world["draws"] == 7 and all(u["draws"] == 7 for u in world["uninformed"])
    assert "7 random answers were drawn per family" in " ".join(result.text.split())
    assert "The smallest share this can resolve is 1 in 8." in " ".join(result.text.split())


def test_another_instances_reference_answer_and_a_strategys_answer_are_scored_as_controls(sandbox):
    result = run_check(sandbox("nutrient-effects"))
    found = by_id(result)
    assert found["C5"]["status"] == "pass" and found["C5"]["measured"]["pairs"] == 3
    assert found["D3"]["status"] == "pass" and found["D3"]["measured"]["answers_crossed"] == 3
    world = result.report["variants"][0]["baselines"]["effect_error"]["worlds"][0]
    assert world["other_world_reference"][0]["from"] == "seed 2"
    fixed = by_id(check(sandbox("nutrient-effects-fixed")))
    assert fixed["C5"]["status"] == fixed["D3"]["status"] == "skipped"
    assert fixed["C5"]["reason"] == "the sandbox has one fixed world"


# --- human-designed baselines ---------------------------------------------------------------------------------

def test_a_human_designed_baseline_is_scored_and_shown_and_changes_no_test(sandbox):
    folder = sandbox("nutrient-effects-fixed")
    before = {t: e["status"] for t, e in by_id(check(folder, write=False)).items()}
    (folder / "baselines").mkdir()
    answer = {"effects": dict.fromkeys("ABCDEFGHIJ", 0) | {"A": 1, "B": -1, "D": 1}}
    (folder / "baselines" / "bench.json").write_text(json.dumps({
        "name": "three by hand", "made_by": "A. Scientist", "variant": "default",
        "description": "Three nutrients tested at the bench, the rest left at zero.", "answer": answer}))
    (folder / "baselines" / "broken.json").write_text(json.dumps({
        "name": "too short", "made_by": "B. Colleague", "description": "An answer for two nutrients only.",
        "answer": {"effects": {"A": 1, "B": -1}}}))
    result = check(folder)
    assert {t: e["status"] for t, e in by_id(result).items()} == before
    world = result.report["variants"][0]["baselines"]["effect_error"]["worlds"][0]
    rows = {h["name"]: h for h in world["human_designed"]}
    assert rows["three by hand"]["score"] == pytest.approx(0.4) and rows["three by hand"]["made_by"] == "A. Scientist"
    assert rows["three by hand"]["above_uninformed"] is True and "scaled" not in rows["three by hand"]
    assert rows["too short"]["score"] is None and "invalid_submission" in rows["too short"]["problem"]
    text = " ".join(result.text.split())
    assert "human-designed baseline three by hand 0.40" in text
    assert "The human-designed baseline three by hand was made by A. Scientist" in text
    assert "`baselines/broken.json` was not scored" in text
    assert "three by hand, an answer a person designed: 0.40." in result.report["review_sheet"]


def test_human_designed_baselines_are_other_evidence_where_no_reference_strategy_is_written(sandbox):
    # Change 7 of 2026-11-18: a missing reference strategy is a flag, never a hard failure, and other evidence
    # is accepted as its note.
    folder = sandbox("nutrient-effects-fixed")
    (folder / "strategies" / "one_at_a_time.py").unlink()
    (folder / "baselines").mkdir()
    (folder / "baselines" / "bench.json").write_text(json.dumps({
        "name": "bench", "made_by": "A. Scientist", "description": "Measured at the bench.",
        "answer": {"effects": dict.fromkeys("ABCDEFGHIJ", 0) | {"A": 1}}}))
    result = check(folder)
    d6 = by_id(result)["D6"]
    assert d6["status"] == "flag" and d6["severity"] == "flag" and result.exit_code == 0
    assert d6["advisory"] is True and result.readiness["advisory_flags_without_note"] >= 1
    assert result.readiness["flags_without_note"] == 1      # E10 only: the fixture's give-away list is empty
    assert d6["measured"] == {"reference_strategies": 0, "human_designed_baselines": ["bench"]}
    assert "encouraged, never required" in d6["fix"] and "an answer worked out by a person" in d6["question"]
    gate = result.report["variants"][0]["gates"]["gate_1"]
    assert gate["status"] == "unchecked" and "reachability not demonstrated" in gate["words"]
    assert by_id(result)["D2"]["status"] == "unchecked"


# --- the example files of one variant ------------------------------------------------------------------------

def test_a_variants_own_example_files_replace_the_shared_ones_for_that_variant_only(sandbox, tmp_path):
    folder = sandbox("gene-network")
    assert example_path(folder, "large", "submission.json") == folder / "examples" / "large" / "submission.json"
    assert example_path(folder, "small", "submission.json") == folder / "examples" / "submission.json"
    assert example_path(folder, "large", "request.json") == folder / "examples" / "request.json"   # shared
    assert example_path(folder, "large", "refused") == folder / "examples" / "refused"
    result = check(folder)
    assert by_id(result, "small")["B1"]["status"] == by_id(result, "large")["B1"]["status"] == "pass"
    # Without its own file the `large` variant is checked against the shared example, whose keys are six genes'.
    (folder / "examples" / "large" / "submission.json").unlink()
    result = check(folder)
    assert by_id(result, "small")["B1"]["status"] == "pass"
    b1 = by_id(result, "large")["B1"]
    assert b1["status"] == "hard_failure" and "examples/large/submission.json" in b1["fix"]
    # A variant's own refused examples replace the shared folder for that variant.
    other = copy_sandbox("gene-network", tmp_path)
    (other / "examples" / "large" / "refused").mkdir()
    (other / "examples" / "large" / "refused" / "tenth_gene.json").write_text('{"pinned": ["G10"], "level": 1}')
    assert example_path(other, "large", "refused") == other / "examples" / "large" / "refused"
    assert by_id(check(other), "large")["A6"]["measured"] == {"invalid_examples": 1}


def _lucky_one_time_in(folder, n: int) -> None:
    # A planted scoring: one answer in `n`, picked by a hash of the answer, scores as well as the true answer.
    edit(folder / "sandbox.py", "def evaluate(hidden, submission, context):   # one number for each declared result\n",
         "def evaluate(hidden, submission, context):\n"
         "    import hashlib, json\n"
         "    if int(hashlib.sha256(json.dumps(submission, sort_keys=True).encode()).hexdigest(), 16) % "
         f"{n} == 0:\n"
         "        return {\"effect_error\": 0.0}\n")


@pytest.mark.parametrize("one_in, flagged", [(50, False), (4, True)])
def test_c4_counts_a_lucky_guess_only_beyond_one_in_twenty(sandbox, one_in, flagged):
    # Kevin, 2026-11-25: C4 used to flag when any single random answer scored as well as the true answer, so a
    # small answer space flagged by luck alone. It now uses 13.5's "above uninformed" (the 95th percentile).
    folder = sandbox("nutrient-effects")
    _lucky_one_time_in(folder, one_in)
    result = check(folder, write=False)
    c4 = by_id(result)["C4"]
    if flagged:
        assert c4["status"] == "flag"
        assert "more than the one in twenty that counts as luck" in c4["message"]
    else:
        assert c4["status"] == "pass" and c4["measured"]["uninformed_at_or_above"] > 0
