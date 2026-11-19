"""Slow experiments (contract decision D24 of 2026-11-19) are a build-step-6 extension. Version 0.1 builds none
of it and only has to recognise it: the code `experiment_running` is in the closed list with its words, and an
agent that sends `status` with `wait_seconds` gets a plain free refusal, never a fault.
"""

import pytest
from server_helpers import experiment, is_free_refusal

from broadbox.text import results as words


def test_the_words_of_experiment_running_follow_7_4():
    # 7.4: "The running experiment's number, and that `status` with `wait_seconds` returns when it finishes".
    message = words.experiment_running_message(3)
    assert message.startswith(words.REFUSED + " Experiment 3 of this run is still running")
    assert "status with wait_seconds" in message and "returns when that experiment finishes" in message
    problem = words.experiment_running_problem(3)
    assert set(problem) == {"field", "rule", "got", "about"} and problem["got"] == "experiment 3 is running"


def test_nothing_produces_experiment_running_in_this_version():
    import pathlib

    import broadbox.server as server

    sources = "".join(p.read_text(encoding="utf-8") for p in pathlib.Path(server.__file__).parent.glob("*.py"))
    assert "experiment_running" not in sources


@pytest.mark.parametrize("arguments", [{"wait_seconds": 30}, {"wait_seconds": 0}, {"wait_seconds": 240},
                                       {"wait_seconds": "long"}, {"experiment": 1, "wait_seconds": 30}])
def test_status_with_wait_seconds_is_a_plain_free_refusal_that_names_the_argument(recorded_box, arguments):
    box = recorded_box()
    box.run_experiment(experiment())
    before = box.status({}).content["budget"]
    result = box.status(arguments)
    content = is_free_refusal(result, "invalid_request")
    assert [p["field"] for p in content["problems"]] == ["wait_seconds"]
    assert content["problems"][0]["rule"] == ("not a field of the arguments of status; status takes experiments, "
                                              "notebook, experiment and offset")
    assert "fault_id" not in content and content["code"] != "server_fault"
    # Nothing was charged, nothing waited, and the run goes on.
    assert box.state == "open" and box.status({}).content["budget"] == before


def test_any_unknown_argument_of_status_is_refused_the_same_way(recorded_box):
    content = is_free_refusal(recorded_box().status({"verbose": True}), "invalid_request")
    assert [p["field"] for p in content["problems"]] == ["verbose"]
