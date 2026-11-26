"""The configuration of a program answer (contract 8.7): the `program` field, the `executor` policy, and the secret
held-out set the program predicts."""

import json

import pytest
from config_testdata import find, nutrient

from broadbox.config import read_sandbox_text

PROGRAM = {"type": "program", "entry": "predictor.py:predict", "predicts": "suite", "description": "d"}
SUITE = {"mode": "secret", "kind": "new_condition", "cases": "private:suite.json", "strict": "report_only"}


def read_with(field=None, held=None, **top):
    data = nutrient()
    data["final_submission"]["fields"]["p"] = dict(PROGRAM, **(field or {}))
    data["held_out"] = {"suite": dict(SUITE, **(held or {}))}
    data.update(top)
    return read_sandbox_text(json.dumps(data))


def variant(result):
    return result.sandbox.variants[0]


def hard(result):
    return [p.to_dict() for p in result.hard_failures]


def test_a_program_field_reads_with_the_contracts_defaults():
    result = read_with()
    assert not result.hard_failures, hard(result)
    v = variant(result)
    f = v.final_submission.fields["p"]
    assert f.folder_name == "p" and f.file_name is None
    assert v.final_submission.program_fields == {"p": f} and "p" not in v.final_submission.file_fields
    ex = v.executor
    assert (ex.cpus, ex.memory_gib, ex.cpu_seconds, ex.wall_seconds, ex.artifact_mib, ex.file_mib, ex.output_mib) \
        == (1, 1, 20, 30, 64, 20, 128)
    assert v.effective["executor"]["wall_seconds"] == 30 and v.failed_request == "invalid"


def test_the_policy_is_part_of_the_configuration_digest():
    assert variant(read_with()).config_digest != variant(read_with(executor={"wall_seconds": 60})).config_digest


@pytest.mark.parametrize("field,path", [
    ({"entry": "predictor:predict"}, "final_submission.fields.p.entry"),
    ({"entry": "sub/predictor.py:predict"}, "final_submission.fields.p.entry"),
    ({"folder": "../up"}, "final_submission.fields.p.folder"),
    ({"folder": "a.b"}, "final_submission.fields.p.folder"),
    ({"seed_argument": "the seed"}, "final_submission.fields.p.seed_argument"),
    ({"arguments": {"n samples": 4}}, "final_submission.fields.p.arguments.n samples"),
    ({"arguments": {"seed": 4}, "seed_argument": "seed"}, "final_submission.fields.p.arguments.seed"),
    ({"file": "p.py"}, "final_submission.fields.p.file"),
    ({"as": "inline"}, "final_submission.fields.p.as"),
])
def test_each_program_setting_rule_is_a_hard_failure_at_its_path(field, path):
    result = read_with(field)
    assert any(p.path == path for p in result.hard_failures), hard(result)


def test_entry_and_predicts_are_required():
    data = nutrient()
    data["final_submission"]["fields"]["p"] = {"type": "program", "description": "d"}
    result = read_sandbox_text(json.dumps(data))
    assert find(result, "missing_entry", "final_submission.fields.p.entry")
    assert find(result, "missing_entry", "final_submission.fields.p.predicts")


def test_predicts_must_name_a_declared_secret_set():
    assert find(read_with({"predicts": "nowhere"}), "contradiction", "final_submission.fields.p.predicts")
    listed = read_with(held={"mode": "listed", "strict": None})
    assert any(p.path == "final_submission.fields.p.predicts" for p in listed.hard_failures), hard(listed)


def test_a_secret_set_must_say_report_only_until_the_audit_is_built():
    data = nutrient()
    data["final_submission"]["fields"]["p"] = dict(PROGRAM)
    data["held_out"] = {"suite": {"mode": "secret", "kind": "new_condition", "cases": "private:suite.json"}}
    result = read_sandbox_text(json.dumps(data))
    assert find(result, "not_available", "held_out.suite.strict")


@pytest.mark.parametrize("executor,path", [
    ({"cpus": 5}, "executor.cpus"),
    ({"memory_gib": 9}, "executor.memory_gib"),
    ({"wall_seconds": 601}, "executor.wall_seconds"),
    ({"output_mib": 513}, "executor.output_mib"),
    ({"isolation": "per_batch"}, "executor.isolation"),
    ({"file_mib": 65}, "executor.file_mib"),
])
def test_the_policy_stays_under_the_ceilings(executor, path):
    result = read_with(executor=executor)
    assert any(p.path == path for p in result.hard_failures), hard(result)


def test_an_executor_without_a_program_is_a_contradiction():
    data = nutrient()
    data["executor"] = {"cpus": 1}
    assert find(read_sandbox_text(json.dumps(data)), "contradiction", "executor")


def test_one_program_per_answer_and_one_seed():
    data = nutrient()
    data["final_submission"]["fields"]["p"] = dict(PROGRAM)
    data["final_submission"]["fields"]["q"] = dict(PROGRAM, folder="q")
    data["held_out"] = {"suite": dict(SUITE)}
    assert find(read_sandbox_text(json.dumps(data)), "contradiction", "final_submission.fields")
    seeds = read_with(final_evaluation={"seeds": 3})
    assert any(p.path == "final_evaluation.seeds" for p in seeds.hard_failures), hard(seeds)


def test_an_argument_cannot_take_a_request_fields_name():
    result = read_with({"arguments": {"nutrients": []}})
    assert any(p.path == "final_submission.fields.p.arguments" for p in result.hard_failures), hard(result)


def test_failed_request_uninformed_is_not_built():
    result = read_with(final_evaluation={"failed_request": "uninformed"})
    assert find(result, "not_available", "final_evaluation.failed_request")
