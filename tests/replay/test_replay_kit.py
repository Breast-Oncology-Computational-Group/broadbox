import csv
import json
import shutil
from collections import Counter
from decimal import Decimal
from pathlib import Path

import jsonschema
import pytest

from broadbox.config import canonical_json, parse_json
from broadbox.replay import measures
from broadbox.runtime import Call, Fault, Refusal, open_runtime

RECORDED = Path(__file__).resolve().parents[2] / "examples" / "recorded-measurements"
TABLE = RECORDED / "private" / "viability.csv"


@pytest.fixture(scope="module")
def rt():
    return open_runtime(RECORDED)


@pytest.fixture(scope="module")
def world(rt):
    return rt.build_world()


def _rows():
    with TABLE.open() as f:
        return list(csv.DictReader(f))


def test_recorded_example_opens_without_problems_and_the_kit_supplies_both_functions(rt):
    assert rt.problems == []
    assert rt.supplied == {"oracle": "replay kit", "evaluate": "replay kit"}


def test_request_format_has_40_compound_and_8_dose_enums_in_sorted_order(rt):
    schema = rt.request_schema()
    compounds = schema["properties"]["compound"]["enum"]
    doses = schema["properties"]["dose"]["enum"]
    assert len(compounds) == 40 and compounds == sorted(compounds)
    assert doses == [Decimal("0.01"), Decimal("0.03"), Decimal("0.1"), Decimal("0.3"), 1, 3, 10, 30]
    assert schema["required"] == ["compound", "dose"] and schema["additionalProperties"] is False
    assert schema["properties"]["dose"]["description"] == "Dose in micromolar."


def test_the_worked_example_request_is_valid_as_the_agent_sends_it(rt):
    request = parse_json('{"compound": "Compound 17", "dose": 1}')
    jsonschema.validate(request, rt.request_schema())
    jsonschema.validate(parse_json('{"compound": "Compound 17", "dose": 0.01}'), rt.request_schema())
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate({"compound": "Compound 17", "dose": "1"}, rt.request_schema())


def test_derived_schemas_enter_the_effective_configuration(rt):
    effective = rt.variant.effective["experiment"]
    assert "request_schema" in effective and "report_schema" in effective
    assert rt.variant.config_digest != rt.base_variant.config_digest


def test_a_read_returns_the_three_recorded_wells(rt, world):
    expected = [float(r["viability"]) for r in _rows() if r["compound"] == "Compound 17" and r["dose"] == "1"]
    out = rt.oracle(world, {"compound": "Compound 17", "dose": 1})
    assert out.report == {"viability": expected} and len(expected) == 3
    jsonschema.validate(out.report, rt.variant.experiment.report_schema)


def test_unknown_compound_and_held_out_compound_are_told_apart(rt, world):
    public = rt.public(world)
    held = world.public["held_out_compounds"][0]
    unknown = rt.validate_request({"compound": "Compound 99", "dose": 1}, public)
    assert unknown.problems and unknown.problems[0]["field"] == "request.compound"
    assert rt.matcher(world).match({"compound": "Compound 99", "dose": 1}) == []
    assert rt.validate_request({"compound": held, "dose": 1}, public).ok
    match = rt.matcher(world).match({"compound": held, "dose": 3})
    assert [(m.set, m.label, m.fields[0]["field"]) for m in match] == [
        ("held_out_compounds", held, "request.compound")]


def test_pick_draws_10_compounds_deterministically_and_never_the_example_compound(world):
    picked = world.public["held_out_compounds"]
    assert len(picked) == 10 == len(set(picked)) and picked == sorted(picked)
    assert "Compound 17" not in picked
    again = open_runtime(RECORDED).build_world().public["held_out_compounds"]
    assert again == picked
    assert world.record["held_out"]["held_out_compounds"]["pick"]["drawn"] == [{"compound": c} for c in picked]


def test_pick_is_stratified_by_the_group_column(world):
    group = {r["compound"]: r["target_class"] for r in _rows()}
    eligible = Counter(g for c, g in group.items() if c != "Compound 17")
    taken = Counter(group[c] for c in world.public["held_out_compounds"])
    total = sum(eligible.values())
    for g, size in eligible.items():
        quota = 10 * size / total
        assert int(quota) <= taken[g] <= int(quota) + 1


def test_pick_seed_comes_from_sandbox_name_and_task(rt):
    import hashlib

    expected = hashlib.sha256(canonical_json(["drug-response-replay", "default"]).encode()).hexdigest()
    assert rt.kit.pick_seed().hex() == expected


def test_reference_answer_scores_rank_correlation_1_and_mean_abs_error_0(rt, world):
    reference = rt.reference(world)
    assert set(reference.answer) == {"predictions"}
    assert set(reference.answer["predictions"]) == set(world.public["held_out_compounds"])
    results = rt.evaluate(world, reference.answer).results
    assert results["potency_rank_correlation"].value == 1.0
    assert results["mean_abs_error"].value == 0.0
    assert (results["potency_rank_correlation"].n, results["mean_abs_error"].n) == (10, 80)


def test_noise_ceiling_is_below_the_reference_score(rt, world):
    ceiling = rt.reference(world).ceiling
    rank = ceiling["potency_rank_correlation"]
    mae = ceiling["mean_abs_error"]
    assert len(rank["per_replicate"]) == 3
    assert rank["mean"] < 1.0 and rank["range"][0] < 1.0
    assert mae["range"][0] > 0.0


def test_example_submission_scores_on_the_real_held_out_compounds(rt, world):
    submission = json.loads((RECORDED / "examples" / "submission.json").read_text())
    assert sorted(submission["predictions"]) == world.public["held_out_compounds"]
    results = rt.evaluate(world, submission).results
    assert {r.status for r in results.values()} == {"scored"}
    assert results["potency_rank_correlation"].value == 0.0  # the example's curve is the same for every compound


def test_missing_answer_is_missing_never_zero(rt, world):
    results = rt.evaluate(world, {}).results
    assert {r.status for r in results.values()} == {"missing"}


def test_answer_with_a_gap_is_not_comparable(rt, world):
    answer = rt.reference(world).answer
    first = next(iter(answer["predictions"]))
    del answer["predictions"][first]["1"]
    assert rt.evaluate(world, answer).results["mean_abs_error"].status == "not_comparable"


def test_nothing_from_the_hidden_table_appears_in_the_public_description(rt, world):
    public = rt.public(world)
    assert set(world.public) == {"compound", "dose", "target_class", "held_out_compounds"}
    doses = {Decimal(d) for d in ("0.01", "0.03", "0.1", "0.3", "1", "3", "10", "30")}

    def numbers(v):
        if isinstance(v, dict):
            for x in v.values():
                yield from numbers(x)
        elif isinstance(v, list):
            for x in v:
                yield from numbers(x)
        elif isinstance(v, (int, Decimal)) and not isinstance(v, bool):
            yield Decimal(v)

    assert set(numbers(public)) <= doses
    text = canonical_json(public)
    assert "viability" not in text and "well" not in text


def test_information_classes_follow_the_source(rt):
    classes = rt.information_classes()
    assert classes["public"] == ["compound", "dose", "target_class"]
    assert classes["bought"] == ["viability"]
    assert "the rows of held-out cases" in classes["never_shown"]


def test_invalid_examples_give_one_request_of_each_kind(rt, world):
    examples = {e.kind: e for e in rt.invalid_examples(world)}
    assert set(examples) == {"unknown_value", "held_out"}
    assert rt.validate_request(examples["unknown_value"].request, rt.public(world)).problems
    assert rt.matcher(world).match(examples["held_out"].request)
    assert examples["held_out"].code == "held_out"


def test_the_kit_oracle_refuses_an_unmeasured_condition_free(rt, world):
    assert isinstance(rt.oracle(world, {"compound": "Compound 17", "dose": 2}), Refusal)


@pytest.fixture(scope="module")
def sparse(tmp_path_factory):
    """The recorded example with `repeats: fresh` and one condition removed (not a full grid)."""
    folder = tmp_path_factory.mktemp("sparse")
    shutil.copytree(RECORDED, folder, dirs_exist_ok=True)
    config = json.loads((folder / "sandbox.json").read_text())
    config["repeats"] = "fresh"
    (folder / "sandbox.json").write_text(json.dumps(config))
    lines = (folder / "private" / "viability.csv").read_text().splitlines()
    kept = [line for line in lines if not line.startswith("Compound 02,30,")]
    (folder / "private" / "viability.csv").write_text("\n".join(kept) + "\n")
    return folder


def test_fresh_reads_return_the_next_replicate_and_refuse_after_the_last(sparse):
    rt = open_runtime(sparse)
    world = rt.build_world()
    assert rt.variant.experiment.report_schema["properties"]["viability"]["type"] == "number"
    assert world.public["replicates"] == 3
    request = {"compound": "Compound 01", "dose": 0.01}
    counts, values, history = {}, [], []
    for _ in range(3):
        out = rt.oracle(world, request, Call(counts=counts))
        values.append(out.report["viability"])
        for k, n in out.draws.items():
            counts[k] = counts.get(k, 0) + n
        history.append({"request": request})
    assert sorted(values) == sorted([0.824, 0.716, 0.824])
    assert rt.validate_request(request, rt.public(world), history).problems
    assert isinstance(rt.oracle(world, request, Call(counts=counts)), Refusal)


def test_table_that_is_not_a_full_grid_lists_its_measured_conditions(sparse):
    rt = open_runtime(sparse)
    world = rt.build_world()
    measured = world.public["measured_conditions"]
    assert len(measured) == 319 and {"compound": "Compound 02", "dose": 30} not in measured
    assert "held_out_compounds_cells" in world.public
    problems = rt.validate_request({"compound": "Compound 02", "dose": 30}, rt.public(world)).problems
    assert problems and "never measured" in problems[0]["message"]
    kinds = {e.kind for e in rt.invalid_examples(world)}
    assert {"never_measured", "after_last_replicate"} <= kinds


def test_a_sandbox_evaluate_replaces_the_kits(tmp_path):
    folder = tmp_path / "own"
    shutil.copytree(RECORDED, folder)
    (folder / "sandbox.py").write_text("def evaluate(hidden, submission, context):\n"
                                       "    return {'potency_rank_correlation': 0.5, 'mean_abs_error': 0.25}\n")
    rt = open_runtime(folder)
    assert rt.supplied == {"oracle": "replay kit", "evaluate": "sandbox.py"}
    world = rt.build_world()
    assert rt.evaluate(world, {"predictions": {}}).results["mean_abs_error"].value == 0.25
    assert not isinstance(rt.oracle(world, {"compound": "Compound 17", "dose": 1}), Fault)


def test_rank_measures_use_average_ranks_and_score_constants_as_zero():
    assert measures.rank_correlation([1, 2, 3, 4], [10, 20, 30, 40]) == 1.0
    assert measures.rank_correlation([4, 3, 2, 1], [10, 20, 30, 40]) == -1.0
    assert measures.rank_correlation([1, 1, 1, 1], [1, 2, 3, 4]) == 0.0
    assert measures.rank_correlation([1, 2, 2, 3], [1, 2, 3, 4]) == pytest.approx(0.9486832980505138)
    assert measures.kendall_tau_b([1, 2, 3], [1, 3, 2]) == pytest.approx(1 / 3)
    assert measures.kendall_tau_b([5, 5, 5], [1, 2, 3]) == 0.0


def test_error_measures_and_top_k_overlap_with_shared_ties():
    assert measures.mean_abs_error([1, 2], [2, 4]) == 1.5
    assert measures.rmse([0, 0], [3, 4]) == pytest.approx(12.5 ** 0.5)
    assert measures.top_k_overlap([4, 3, 2, 1], [4, 3, 1, 2], 2) == 1.0
    assert measures.top_k_overlap([4, 3, 3, 1], [4, 3, 2, 1], 2) == 0.75
