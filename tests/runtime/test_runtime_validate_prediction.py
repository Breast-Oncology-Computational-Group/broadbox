"""`validate_prediction(request, prediction, public)` (contract 8.7): a public-only function in `public.py`, run like
`validate_request` on the `public` channel."""

import json

import numpy as np
import pytest

from broadbox.config import function_problems, read_sandbox
from broadbox.runtime import Fault, Problems, facade, open_runtime

PUBLIC = """
import time
from broadbox import InvalidInput, private_file

def validate_prediction(request, prediction, public):
    kind = prediction.get("kind")
    if kind == "invalid":
        raise InvalidInput("The prediction has no trajectory.")
    if kind == "crash":
        raise RuntimeError("secret-token-417")
    if kind == "peek":
        private_file("world.json")
    if kind == "slow":
        time.sleep(3)
    if kind == "not a list":
        return "fine"
    trajectory = prediction["trajectory"]
    problems = []
    if trajectory["shape"] != [request["steps"], 3]:
        problems.append({"field": "prediction.trajectory",
                         "message": f"The trajectory has {request['steps']} rows of 3 coordinates."})
    if trajectory["dtype"] != "float64":
        problems.append("The trajectory is float64.")
    if public.get("task") != "default":
        problems.append("The public description has no task.")
    return problems
"""

BACKENDS = ["inline", "worker"]


def _trajectory(shape, dtype="float64"):
    return {"trajectory": {"shape": list(shape), "dtype": dtype}}


@pytest.fixture
def runtime(make_sandbox):
    opened = []

    def open_(backend, public_py=PUBLIC):
        rt = open_runtime(make_sandbox(public_py=public_py), backend=backend)
        opened.append(rt)
        return rt, rt.public(rt.build_world())

    yield open_
    for rt in opened:
        rt.close()


@pytest.mark.parametrize("backend", BACKENDS)
def test_validate_prediction_returns_the_problems_of_a_prediction(runtime, backend):
    rt, public = runtime(backend)
    assert "validate_prediction" in rt.functions and rt.supplied["validate_prediction"] == "public.py"
    assert rt.validate_prediction({"steps": 4}, _trajectory([4, 3]), public) == Problems([])
    out = rt.validate_prediction({"steps": 4}, _trajectory([5, 3], "float32"), public)
    assert isinstance(out, Problems) and not out.ok
    assert out.problems == [
        {"field": "prediction.trajectory", "message": "The trajectory has 4 rows of 3 coordinates."},
        "The trajectory is float64."]


@pytest.mark.parametrize("backend", BACKENDS)
def test_invalid_input_raised_by_validate_prediction_is_one_problem(runtime, backend):
    rt, public = runtime(backend)
    assert rt.validate_prediction({"steps": 4}, {"kind": "invalid"}, public) == \
        Problems(["The prediction has no trajectory."])


@pytest.mark.parametrize("backend", BACKENDS)
def test_validate_prediction_that_crashes_is_a_fault_whose_detail_stays_out_of_agent_view(runtime, backend):
    rt, public = runtime(backend)
    out = rt.validate_prediction({"steps": 4}, {"kind": "crash"}, public)
    assert isinstance(out, Fault) and out.reason == "exception" and out.function == "validate_prediction"
    assert "secret-token-417" in out.detail and "secret-token-417" not in json.dumps(out.agent_view())
    bad = rt.validate_prediction({"steps": 4}, {"kind": "not a list"}, public)
    assert isinstance(bad, Fault) and bad.reason == "bad_return"


@pytest.mark.parametrize("backend", BACKENDS)
def test_validate_prediction_runs_without_the_private_upload(runtime, backend):
    rt, public = runtime(backend)
    out = rt.validate_prediction({"steps": 4}, {"kind": "peek"}, public)
    assert isinstance(out, Fault) and out.reason == "exception" and "public-only functions" in out.detail


@pytest.mark.parametrize("backend", BACKENDS)
def test_validate_prediction_has_the_time_limit_of_validate_request(runtime, backend, monkeypatch):
    rt, public = runtime(backend)
    monkeypatch.setattr(facade, "PUBLIC_LIMIT_SECONDS", 0.5)
    out = rt.validate_prediction({"steps": 4}, {"kind": "slow"}, public)
    assert isinstance(out, Fault) and out.reason == "timeout"


@pytest.mark.parametrize("backend", BACKENDS)
def test_without_validate_prediction_every_prediction_has_no_problems(runtime, backend):
    rt, public = runtime(backend, public_py="")
    assert "validate_prediction" not in rt.functions
    assert rt.validate_prediction({"steps": 4}, {"kind": "crash"}, public) == Problems([])


def test_a_prediction_still_holding_an_array_is_a_fault_not_an_exception(runtime):
    rt, public = runtime("inline")
    out = rt.validate_prediction({"steps": 4}, {"trajectory": np.zeros((4, 3))}, public)
    assert isinstance(out, Fault) and out.reason == "bad_return" and "ndarray" in out.detail


def test_validate_prediction_in_a_sandbox_without_an_oracle_is_a_contradiction(tmp_path):
    (tmp_path / "sandbox.json").write_text(json.dumps({
        "name": "proposal", "authors": ["a"], "oracle": {"kind": "none"}, "budget": 0,
        "final_submission": {"fields": {"proposal": {"type": "text", "description": "Your research proposal."}}},
        "results": [{"name": "proposal_quality", "method": "judged", "direction": "higher",
                     "meaning": "How strong the proposal is.", "rubric": "private:proposal-rubric.json"}]}))
    [problem] = function_problems(read_sandbox(tmp_path).sandbox, {"validate_prediction"})
    assert problem.kind == "contradiction" and "`validate_prediction`" in problem.message
