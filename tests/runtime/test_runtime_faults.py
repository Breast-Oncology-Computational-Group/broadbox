import json
import textwrap

import pytest
from runtime_paths import NUTRIENT_FIXED

from broadbox.runtime import Evaluation, Fault, Problems, Quote, Refusal, open_runtime

EVALUATE = """
def evaluate(hidden, submission, context):
    return {"effect_error": 0.0}
"""

BAD_ORACLES = {
    "exception": "def oracle(request, hidden, context):\n    raise KeyError('secret-token-731')\n",
    "invalid_input": "from broadbox import InvalidInput\n"
                     "def oracle(request, hidden, context):\n    raise InvalidInput('secret-token-731')\n",
    "timeout": "import time\ndef oracle(request, hidden, context):\n    time.sleep(30)  # secret-token-731\n",
    "bad_return": "def oracle(request, hidden, context):\n    return {'growth': {1, 2}, 'note': 'secret-token-731'}\n",
}


@pytest.mark.parametrize("backend", ["inline", "worker"])
@pytest.mark.parametrize("reason", sorted(BAD_ORACLES))
def test_oracle_failure_ends_as_fault_whose_detail_stays_out_of_agent_view(make_sandbox, backend, reason):
    experiment = json.loads((NUTRIENT_FIXED / "sandbox.json").read_text())["experiment"]
    folder = make_sandbox(BAD_ORACLES[reason] + EVALUATE, config={"experiment": {**experiment, "max_seconds": 1}})
    rt = open_runtime(folder, backend=backend)
    try:
        out = rt.oracle(rt.build_world(), {"nutrients": ["A"]})
    finally:
        rt.close()
    assert isinstance(out, Fault) and out.reason == reason
    view = json.dumps(out.agent_view())
    assert out.agent_view()["code"] == "server_fault" and out.fault_id in view
    assert "secret-token-731" not in view
    if reason in ("exception", "invalid_input"):
        assert "secret-token-731" in out.detail


def test_oracle_returning_nan_is_a_fault(make_sandbox):
    folder = make_sandbox("def oracle(request, hidden, context):\n    return {'growth': float('nan')}\n" + EVALUATE)
    rt = open_runtime(folder)
    out = rt.oracle(rt.build_world(), {"nutrients": []})
    assert isinstance(out, Fault) and out.reason == "bad_return" and "finite" in out.detail


def test_oracle_returning_a_list_is_a_fault(make_sandbox):
    folder = make_sandbox("def oracle(request, hidden, context):\n    return [1]\n" + EVALUATE)
    rt = open_runtime(folder)
    assert rt.oracle(rt.build_world(), {"nutrients": []}).reason == "bad_return"


def test_refused_comes_back_as_a_refusal(make_sandbox):
    folder = make_sandbox(textwrap.dedent("""
        from broadbox import Refused
        def oracle(request, hidden, context):
            return Refused([{"field": "request.nutrients", "message": "A cannot be added in this world."}])
    """) + EVALUATE)
    rt = open_runtime(folder)
    out = rt.oracle(rt.build_world(), {"nutrients": ["A"]})
    assert isinstance(out, Refusal)
    assert out.problems == [{"field": "request.nutrients", "message": "A cannot be added in this world."}]


def test_pending_comes_back_as_pending(make_sandbox):
    folder = make_sandbox("from broadbox import Pending\n"
                          "def oracle(request, hidden, context):\n    return Pending('job-1')\n" + EVALUATE)
    rt = open_runtime(folder)
    out = rt.oracle(rt.build_world(), {"nutrients": []})
    assert out.kind == "pending" and out.reference == "job-1"


def test_file_inside_a_report_reaches_the_box_server(make_sandbox):
    folder = make_sandbox("from broadbox import File\n"
                          "def oracle(request, hidden, context):\n"
                          "    return {'growth': 1, 'trace': File('trace.csv', 't,v\\n0,1\\n', 'text/csv')}\n"
                          + EVALUATE)
    rt = open_runtime(folder, backend="worker")
    try:
        out = rt.oracle(rt.build_world(), {"nutrients": []})
    finally:
        rt.close()
    assert out.files[0].name == "trace.csv" and out.files[0].content == b"t,v\n0,1\n"


def test_evaluate_errors_become_evaluation_error_never_a_number(make_sandbox):
    folder = make_sandbox("def oracle(request, hidden, context):\n    return {'growth': 1}\n"
                          "def evaluate(hidden, submission, context):\n    return {'effect_error': float('inf')}\n")
    rt = open_runtime(folder)
    result = rt.evaluate(rt.build_world(), {"effects": {}}).results["effect_error"]
    assert result.status == "evaluation_error" and result.value is None


def test_evaluate_leaving_out_or_adding_names_is_evaluation_error(make_sandbox):
    for body, reason in (("return {}", "left it out"), ("return {'effect_error': 1, 'other': 2}", "undeclared")):
        folder = make_sandbox("def oracle(request, hidden, context):\n    return {'growth': 1}\n"
                              f"def evaluate(hidden, submission, context):\n    {body}\n")
        rt = open_runtime(folder)
        result = rt.evaluate(rt.build_world(), {"effects": {}}).results["effect_error"]
        assert result.status == "evaluation_error" and reason in result.reason


def test_evaluate_raising_is_a_fault(make_sandbox):
    folder = make_sandbox("def oracle(request, hidden, context):\n    return {'growth': 1}\n"
                          "def evaluate(hidden, submission, context):\n    raise ValueError('x')\n")
    rt = open_runtime(folder)
    assert isinstance(rt.evaluate(rt.build_world(), {"effects": {}}), Fault)


def test_evaluate_helpers_carry_their_statuses(make_sandbox):
    folder = make_sandbox("""
        from broadbox import scored, missing, invalid, not_comparable, abstained
        def oracle(request, hidden, context):
            return {"growth": 1}
        def evaluate(hidden, submission, context):
            kind = submission["effects"]["A"]
            return {"effect_error": [scored(0.5, n=3, of=4), missing("none"), invalid("bad"),
                                     not_comparable("size"), abstained()][kind]}
    """)
    rt = open_runtime(folder)
    world = rt.build_world()
    statuses = [rt.evaluate(world, {"effects": {"A": i}}).results["effect_error"] for i in range(5)]
    assert [s.status for s in statuses] == ["scored", "missing", "invalid", "not_comparable", "abstained"]
    assert (statuses[0].value, statuses[0].n, statuses[0].of) == (0.5, 3, 4)


def test_evaluate_receives_scored_fields_only(make_sandbox):
    folder = make_sandbox("def oracle(request, hidden, context):\n    return {'growth': 1}\n"
                          "def evaluate(hidden, submission, context):\n"
                          "    return {'effect_error': float(len(submission))}\n")
    rt = open_runtime(folder)
    assert rt.evaluate(rt.build_world(), {"effects": {}, "extra": 1}).results["effect_error"].value == 1.0


def test_task_whose_every_result_is_judged_calls_nothing(make_sandbox):
    folder = make_sandbox("def oracle(request, hidden, context):\n    return {'growth': 1}\n")
    rt = open_runtime(folder)
    rt.variant = _judged(rt.variant)
    assert rt.evaluate(rt.build_world(), {"effects": {}}) == Evaluation({})


def _judged(variant):
    from dataclasses import replace

    return replace(variant, results=tuple(replace(r, method="judged") for r in variant.results))


PUBLIC = """
from broadbox import InvalidInput
def cost(request, public):
    if request.get("nutrients") == ["J"]:
        return "free"
    return len(request["nutrients"]) * 0.5
def validate_request(request, public, history, notes=None):
    if "A" in request["nutrients"] and "B" in request["nutrients"]:
        raise InvalidInput("A and B cannot be mixed.")
    if request["nutrients"] == ["C"]:
        raise RuntimeError("crash")
    return [{"field": "request.nutrients", "message": "Too many."}] if len(request["nutrients"]) > 3 else []
def validate_submission(submission, public, history):
    return [] if public.get("task") == "default" else ["no task"]
"""


@pytest.mark.parametrize("backend", ["inline", "worker"])
def test_public_only_functions_quote_and_list_problems(make_sandbox, backend):
    folder = make_sandbox(public_py=PUBLIC)
    data = json.loads((folder / "sandbox.json").read_text())
    data["experiment"].pop("price", None)
    (folder / "sandbox.json").write_text(json.dumps(data))
    rt = open_runtime(folder, backend=backend)
    try:
        world = rt.build_world()
        public = rt.public(world)
        quote = rt.cost({"nutrients": ["A", "B", "C"]}, public)
        assert isinstance(quote, Quote) and str(quote.price) == "1.5" and quote.source == "cost"
        assert isinstance(rt.cost({"nutrients": ["J"]}, public), Fault)
        assert rt.validate_request({"nutrients": ["A", "B"]}, public).problems == ["A and B cannot be mixed."]
        assert rt.validate_request({"nutrients": list("DEFG")}, public).problems[0]["field"] == "request.nutrients"
        assert rt.validate_request({"nutrients": ["D"]}, public) == Problems([])
        assert isinstance(rt.validate_request({"nutrients": ["C"]}, public), Fault)
        assert rt.validate_submission({"effects": {}}, public).ok
    finally:
        rt.close()


def test_without_cost_the_quote_is_the_configured_price():
    rt = open_runtime(NUTRIENT_FIXED)
    quote = rt.cost({"nutrients": []}, {})
    assert quote.source == "price" and str(quote.price) == "1"
    assert rt.validate_request({"nutrients": []}, {}).ok


def test_missing_called_for_function_is_reported_by_name(make_sandbox):
    folder = make_sandbox("def oracle(request, hidden, context):\n    return {'growth': 1}\n")
    problems = open_runtime(folder).problems
    assert any("`evaluate`" in p.message for p in problems)


def test_sandbox_py_that_fails_to_import_is_reported(make_sandbox):
    folder = make_sandbox("raise ImportError('no such model')\n")
    rt = open_runtime(folder)
    assert any("no such model" in p.message for p in rt.problems)
    assert rt.oracle(rt.build_world(), {"nutrients": []}).reason == "not_defined"
