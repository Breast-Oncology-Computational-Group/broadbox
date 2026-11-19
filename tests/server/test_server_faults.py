"""A failure of the sandbox's own code costs the agent nothing and tells it nothing (contract 6.10, 7.3, 7.6;
`check` tests A6 and E2): a `server_fault`, free, with nothing of the exception in the agent's view.
"""

import json
import textwrap

import pytest
from server_helpers import EVALUATE, ZEROS, assert_books_balance, is_free_refusal, nutrients

TOKEN = "secret-token-731"
FAULT_WORDS = "Sandbox fault, not charged. This was not your mistake."

BAD_ORACLES = {
    "raises": f"def oracle(request, hidden, context):\n    raise KeyError('{TOKEN}')\n",
    "raises InvalidInput": "from broadbox import InvalidInput\n"
                           f"def oracle(request, hidden, context):\n    raise InvalidInput('{TOKEN}')\n",
    "times out": f"import time\ndef oracle(request, hidden, context):\n    time.sleep(30)\n    return '{TOKEN}'\n",
    "returns a non-object": f"def oracle(request, hidden, context):\n    return ['{TOKEN}', 1]\n",
    "returns an error-shaped object": f"def oracle(request, hidden, context):\n    return {{'error': '{TOKEN}'}}\n",
    "returns a non-finite number": "def oracle(request, hidden, context):\n"
                                   f"    return {{'growth': float('inf'), 'note': '{TOKEN}'}}\n",
}


@pytest.mark.parametrize("backend", ["inline", "worker"])
@pytest.mark.parametrize("how", sorted(BAD_ORACLES))
def test_a_failing_oracle_is_a_free_server_fault_that_shows_nothing_of_the_exception(nutrient_box, how, backend):
    box = nutrient_box(BAD_ORACLES[how] + EVALUATE, config={"experiment": {"max_seconds": 1}}, backend=backend)
    result = box.run_experiment(nutrients("A"))
    content = is_free_refusal(result, "server_fault", opens=FAULT_WORDS)
    assert set(content) == {"ok", "charged", "code", "message", "problems", "fault_id", "budget", "time"}
    assert content["problems"] == [] and content["budget"] == {"experiments_run": 0, "experiments_left": 8}
    assert content["message"] == (f"{FAULT_WORDS} The fault is the sandbox's. Nothing was charged. You may send "
                                  f"the call again. Fault id: {content['fault_id']}.")
    for word in (TOKEN, "Traceback", "KeyError", "InvalidInput", "sandbox.py", str(box.rt.folder), "oracle"):
        assert word not in result.text
    # Every other agent-visible surface is as clean: `status`, the lab folder and the reasoning record.
    visible = box.status({}).text + json.dumps(box.reasoning_record())
    visible += "".join(p.read_text() for p in (box.run_dir / "lab").rglob("*") if p.is_file())
    assert TOKEN not in visible and "Traceback" not in visible
    # The details are in the operator's log, found by the fault id.
    log = [json.loads(line) for line in (box.run_dir / "host" / "operator.log").read_text().splitlines()]
    assert log[-1]["fault_id"] == content["fault_id"] and log[-1]["function"] == "oracle"
    row = box._store.one("SELECT * FROM experiments ORDER BY seq DESC LIMIT 1")
    assert (row["status"], row["code"], row["fault_id"]) == ("faulted", "server_fault", content["fault_id"])
    if how in ("raises", "raises InvalidInput", "returns an error-shaped object"):
        assert TOKEN in log[-1]["detail"] and TOKEN in row["fault_detail"]     # host only
    assert_books_balance(box)


def test_refused_from_oracle_is_an_invalid_request_and_free(nutrient_box):
    box = nutrient_box(textwrap.dedent("""
        from broadbox import Refused
        def oracle(request, hidden, context):
            if "A" in request["nutrients"]:
                return Refused([{"field": "request.nutrients", "message": "A cannot be added in this world."},
                                "The medium would not set."])
            return {"growth": 1}
    """) + EVALUATE)
    result = box.run_experiment(nutrients("A", "B"))
    content = is_free_refusal(result, "invalid_request")
    assert content["message"] == "Refused, not charged. This request has 2 problems. Fix them and send it again."
    assert content["problems"] == [
        {"field": "request.nutrients", "rule": "A cannot be added in this world.", "got": '["A","B"]',
         "about": "The nutrients added to the medium. An empty list is the plain medium."},
        {"field": "request", "rule": "The medium would not set.", "got": "", "about": ""}]
    row = box._store.one("SELECT * FROM experiments")
    assert (row["status"], row["code"], row["number"], row["cost"]) == ("refused", "invalid_request", None, None)
    assert box.run_experiment(nutrients("B")).content["experiment"] == 1
    assert_books_balance(box)


def test_a_crashing_validator_is_a_free_server_fault(nutrient_box):
    box = nutrient_box(public_py=f"def validate_request(request, public, history):\n    raise RuntimeError('{TOKEN}')\n")
    result = box.run_experiment(nutrients("A"))
    is_free_refusal(result, "server_fault", opens=FAULT_WORDS)
    assert TOKEN not in result.text
    assert_books_balance(box)


def test_invalid_input_from_a_validator_is_one_problem_not_a_fault(nutrient_box):
    box = nutrient_box(public_py="from broadbox import InvalidInput\n"
                                 "def validate_request(request, public, history):\n"
                                 "    if len(request['nutrients']) > len(history) + 1:\n"
                                 "        raise InvalidInput('Add at most one nutrient more than you have run "
                                 "experiments.')\n    return []\n")
    content = is_free_refusal(box.run_experiment(nutrients("A", "B")), "invalid_request")
    assert content["problems"][0]["rule"] == "Add at most one nutrient more than you have run experiments."
    assert box.run_experiment(nutrients("A")).content["ok"]
    assert box.run_experiment(nutrients("A", "B")).content["ok"]          # the history now holds one experiment


def test_a_sandbox_that_keeps_failing_ends_the_run_with_sandbox_error(nutrient_box):
    box = nutrient_box(BAD_ORACLES["raises"] + EVALUATE, fault_limit=3)
    box.check_submission({"answer": ZEROS})
    for i in range(3):
        assert box._store.run()["state"] == "open"
        is_free_refusal(box.run_experiment(nutrients("ABC"[i])), "server_fault", opens=FAULT_WORDS)
    assert box._store.run()["state"] == "ended"
    is_free_refusal(box.run_experiment(nutrients("D")), "run_closed")
    outcome = box.run_record()["outcome"]
    assert outcome["end"]["reason"] == "sandbox_error" and outcome["end"]["responsible"] == "sandbox"
    assert outcome["result_class"] == "void"                              # never the agent's result
    assert box.run_record()["experiments"]["faults"] == {"server_fault": 3}
    assert_books_balance(box)


def test_a_charged_experiment_between_faults_keeps_the_run_open(nutrient_box):
    box = nutrient_box("def oracle(request, hidden, context):\n    if request['nutrients']:\n"
                       "        raise RuntimeError('x')\n    return {'growth': 3}\n" + EVALUATE, fault_limit=2,
                       config={"repeats": "fresh"})
    for _ in range(4):
        box.run_experiment(nutrients("A"))
        assert box.run_experiment(nutrients()).content["ok"]
    assert box._store.run()["state"] == "open"


def test_a_crashing_validate_submission_locks_nothing(nutrient_box):
    box = nutrient_box(public_py=f"def validate_submission(submission, public, history):\n    raise RuntimeError('{TOKEN}')\n")
    result = box.submit({"answer": ZEROS})
    content = is_free_refusal(result, "server_fault", opens=FAULT_WORDS)
    assert content["locked"] is False and "Nothing was charged or locked" in content["message"]
    assert TOKEN not in result.text and box._store.run()["state"] == "open"
    assert box._store.one("SELECT * FROM submission") is None
