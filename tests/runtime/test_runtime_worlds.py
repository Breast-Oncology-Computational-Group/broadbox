import json

import pytest
from runtime_paths import NAMES, NUTRIENT, NUTRIENT_FIXED

from broadbox.config import canonical_json
from broadbox.runtime import Call, Report, WorldError, WorldStore, open_runtime


@pytest.mark.parametrize("folder,seed", [(NUTRIENT, 11), (NUTRIENT_FIXED, None)])
def test_both_nutrient_fixtures_answer_oracle_and_score_documented_values(folder, seed):
    rt = open_runtime(folder)
    assert rt.problems == []
    world = rt.build_world(seed)
    out = rt.oracle(world, {"nutrients": ["A", "C"]})
    assert isinstance(out, Report) and isinstance(out.report["growth"], int)
    reference = rt.reference(world)
    assert rt.evaluate(world, reference.answer).results["effect_error"].value == 0.0
    zeros = {"effects": {n: 0 for n in NAMES}}
    assert rt.evaluate(world, zeros).results["effect_error"].value == pytest.approx(0.7)


def test_fixed_world_reads_public_json_and_reserved_parts_from_private_upload():
    rt = open_runtime(NUTRIENT_FIXED)
    world = rt.build_world()
    assert world.public == {"nutrients": NAMES}
    assert world.record["seed"] is None
    assert world.hidden == {"reference": json.loads((NUTRIENT_FIXED / "private" / "reference.json").read_text())}
    assert rt.oracle(world, {"nutrients": ["A", "D", "G", "J"]}).report == {"growth": 7}


def test_fixed_world_without_public_json_has_empty_description(make_sandbox):
    folder = make_sandbox()
    (folder / "public.json").unlink()
    world = open_runtime(folder).build_world()
    assert world.public == {}


def test_instances_gives_the_same_world_for_the_same_seed():
    a, b = open_runtime(NUTRIENT), open_runtime(NUTRIENT)
    wa, wb = a.build_world(5), b.build_world(5)
    assert wa.record["hidden_digest"] == wb.record["hidden_digest"]
    assert wa.hidden == wb.hidden


def test_instances_gives_different_worlds_for_different_seeds():
    rt = open_runtime(NUTRIENT)
    digests = {rt.build_world(seed).record["hidden_digest"] for seed in range(6)}
    assert len(digests) == 6


def test_a_world_is_built_once_and_never_rebuilt(tmp_path):
    store = tmp_path / "worlds"
    first = open_runtime(NUTRIENT, store=store)
    world = first.build_world(3)
    assert first.build_world(3) is world
    second = open_runtime(NUTRIENT, store=store)
    again = second.build_world(3)
    assert again.world_id == world.world_id
    assert second.load_world(world.world_id).hidden == world.hidden


def test_instances_that_ignore_the_seed_are_refused(make_sandbox):
    folder = make_sandbox("""
        import random
        def instances(seed, variant):
            return {"public": {}, "hidden": {"x": random.random()}}
        def oracle(request, hidden, context):
            return {"growth": 1}
        def evaluate(hidden, submission, context):
            return {"effect_error": 0.0}
    """)
    with pytest.raises(WorldError, match="two different worlds"):
        open_runtime(folder).build_world(1)


def test_world_record_holds_fingerprints_and_keeps_the_seed_out_of_shareable_parts():
    rt = open_runtime(NUTRIENT)
    world = rt.build_world(123456789)
    record = world.record
    for key in ("world_id", "hidden_digest", "public_digest", "fingerprint", "fingerprint_random", "committed_at",
                "noise_key", "private_upload_digest", "code_digest"):
        assert record[key]
    assert record["seed"] == 123456789
    assert record["fingerprint"].startswith("fp:") and record["hidden_digest"].startswith("sha256:")
    shared = canonical_json(world.shareable())
    assert "123456789" not in shared and "noise_key" not in shared and "random" not in shared
    assert "123456789" not in repr(world)


def test_stored_world_whose_hidden_state_changed_fails_the_run_start_lookup(tmp_path):
    rt = open_runtime(NUTRIENT, store=tmp_path)
    world = rt.build_world(1)
    path = tmp_path / world.world_id / "hidden.json"
    data = json.loads(path.read_text())
    data["effects"]["A"] = 5
    path.write_text(json.dumps(data))
    with pytest.raises(WorldError, match="digest"):
        open_runtime(NUTRIENT, store=tmp_path).load_world(world.world_id)


def test_experiment_view_of_hidden_has_no_reserved_parts(make_sandbox):
    folder = make_sandbox("""
        def instances(seed, variant):
            return {"public": {"nutrients": list("ABCDEFGHIJ")},
                    "hidden": {"effects": {}, "reference": {"effects": {}}, "judge_questions": ["q"],
                               "held_out": {}}}
        def oracle(request, hidden, context):
            return {"growth": len(hidden), "keys": sorted(hidden)}
        def evaluate(hidden, submission, context):
            return {"effect_error": float(len(hidden))}
    """)
    rt = open_runtime(folder)
    world = rt.build_world(1)
    assert rt.oracle(world, {"nutrients": []}).report["keys"] == ["effects"]
    final = rt.oracle(world, {"nutrients": []}, Call(mode="final")).report["keys"]
    assert final == ["effects", "held_out"]
    assert rt.evaluate(world, {"effects": {}}).results["effect_error"].value == 4.0


def test_a_new_hidden_state_from_result_keeps_reserved_parts_out(make_sandbox):
    folder = make_sandbox("""
        from broadbox import Result
        def oracle(request, hidden, context):
            n = hidden.get("n", 0) + 1
            return Result({"growth": n}, cost=0.5, hidden={"n": n, "reference": "x"})
        def evaluate(hidden, submission, context):
            return {"effect_error": 0.0}
    """)
    rt = open_runtime(folder)
    world = rt.build_world()
    first = rt.oracle(world, {"nutrients": []})
    assert first.hidden == {"n": 1} and str(first.cost) == "0.5"
    assert rt.oracle(world, {"nutrients": []}, state=first.hidden).report == {"growth": 2}


def test_store_in_memory_is_the_default():
    rt = open_runtime(NUTRIENT_FIXED)
    assert isinstance(rt.store, WorldStore) and rt.store.folder is None


@pytest.mark.parametrize("backend", ["inline", "worker"])
def test_context_log_hides_rationale_and_notes_from_oracle_and_evaluate(make_sandbox, backend):
    # The agent's reasoning is reviewed by people and never judged by code, so no creator function sees it, in
    # experiment mode or in final mode (change 1 of 2026-11-18).
    folder = make_sandbox("""
        def oracle(request, hidden, context):
            return {"growth": 1, "keys": sorted(context.log[0])}
        def evaluate(hidden, submission, context):
            kept = ["cost", "experiment", "report", "request"]
            return {"effect_error": 1.0 if sorted(context.log[0]) == kept else 0.0}
    """)
    with open_runtime(folder, backend=backend) as rt:
        world = rt.build_world()
        item = {"experiment": 1, "request": {"nutrients": []}, "rationale": "why", "notes": {"p": 1},
                "report": {"growth": 3}, "cost": 1}
        kept = ["cost", "experiment", "report", "request"]
        assert rt.oracle(world, {"nutrients": []}, Call(log=[item])).report["keys"] == kept
        assert rt.oracle(world, {"nutrients": []}, Call(mode="final", log=[item])).report["keys"] == kept
        out = rt.evaluate(world, {"effects": {}}, Call(mode="final", log=[item]))
        assert out.results["effect_error"].value == 1.0
        assert item["rationale"] == "why" and item["notes"] == {"p": 1}    # the caller's log is left whole
