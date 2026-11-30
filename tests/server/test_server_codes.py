"""Every refusal is free and explained (contract 7.2, 7.4): for every code that can occur, `charged` is false,
`isError` is true, the message opens with the fixed words, every problem is listed at once, and the whole object
stays under 4,000 characters.
"""

import json
import threading

import pytest
from server_helpers import HELD, OPEN, experiment, is_free_refusal, nutrients, recorded_answer

CODES = ("invalid_request", "held_out", "over_budget", "limit_reached", "experiment_running", "experiments_closed",
         "notebook_required", "minimum_not_met", "invalid_submission", "run_check_failed", "run_closed", "busy",
         "server_fault")
NOT_BUILT = {"minimum_not_met": "`experiment.minimum` is not available in this version",
             "run_check_failed": "`program` answers are not available in this version",
             # Decision D24 of 2026-11-19: part of build step 6.
             "experiment_running": "`experiment.one_at_a_time` is not available in this version"}
FIXED_WORDS = {"busy": "Not processed, not charged.",
               "server_fault": "Sandbox fault, not charged. This was not your mistake."}


def every_code(recorded_box, nutrient_box, open_box, make_sandbox) -> dict:
    """One real result for each code the box server can return."""
    seen = {}
    box = recorded_box()
    seen["invalid_request"] = box.run_experiment({"request": {"compound": OPEN, "dose": "high", "replicates": 3},
                                                  "rationale": "why"})
    seen["held_out"] = box.run_experiment(experiment(HELD))
    seen["invalid_submission"] = box.submit({"answer": {"predictions": {HELD: {"1": 15}}, "extra": 1}})

    fresh = open_box()
    seen["notebook_required"] = fresh.run_experiment(experiment())

    small = nutrient_box(config={"experiment": {"limit": 1}})
    small.run_experiment(nutrients("A"))
    seen["limit_reached"] = small.run_experiment(nutrients("B"))

    spent = nutrient_box()
    for name in "ABCDEFGH":
        spent.run_experiment(nutrients(name))
    seen["over_budget"] = spent.run_experiment(nutrients("I"))
    spent.close("cancelled")
    seen["run_closed"] = spent.write_notebook({"entry": "too late"})

    seen["experiments_closed"] = open_box(make_sandbox(config={"budget": 0})).run_experiment(nutrients("A"))

    faulty = nutrient_box("def oracle(request, hidden, context):\n    raise ValueError('x' * 5000)\n"
                          "def evaluate(hidden, submission, context):\n    return {'effect_error': 0.0}\n")
    seen["server_fault"] = faulty.run_experiment(nutrients("A"))

    slow = nutrient_box("import time\ndef oracle(request, hidden, context):\n    time.sleep(0.3)\n"
                        "    return {'growth': 1}\n"
                        "def evaluate(hidden, submission, context):\n    return {'effect_error': 0.0}\n")
    results = []
    first = threading.Thread(target=lambda: results.append(slow.run_experiment(nutrients("A"))))
    first.start()
    while slow._store.value("SELECT COUNT(*) FROM experiments WHERE status = 'running'") == 0:
        pass
    rest = [threading.Thread(target=lambda: results.append(slow.write_notebook({"entry": "x"}))) for _ in range(34)]
    for t in rest:
        t.start()
    for t in [first, *rest]:
        t.join()
    seen["busy"] = next(r for r in results if r.content.get("code") == "busy")
    return seen


def test_every_code_is_free_says_so_and_stays_small(recorded_box, nutrient_box, open_box, make_sandbox):
    seen = every_code(recorded_box, nutrient_box, open_box, make_sandbox)
    assert set(seen) | set(NOT_BUILT) == set(CODES), "the closed list of 7.4 is complete"
    for code, result in seen.items():
        content = is_free_refusal(result, code, opens=FIXED_WORDS.get(code, "Refused, not charged."))
        assert list(content)[:2] == ["ok", "charged"] and list(content)[-1] == "budget"      # no time (D36)
        for problem in content["problems"]:
            assert set(problem) == {"field", "rule", "got", "about"}
            assert len(problem["got"]) <= 80
    assert seen["server_fault"].content["fault_id"].startswith("f_")
    assert seen["server_fault"].content["fault_id"] in seen["server_fault"].content["message"]
    assert "xxxx" not in seen["server_fault"].text


def test_a_refusal_lists_every_problem_at_once(recorded_box):
    box = recorded_box()
    result = box.run_experiment({"request": {"compound": "Aspirin", "dose": "high", "replicates": 3, "plate": "P1"}})
    content = is_free_refusal(result, "invalid_request")
    assert content["message"] == ("Refused, not charged. This request has 5 problems. Fix them and send it again.")
    assert [p["field"] for p in content["problems"]] == ["request.compound", "request.dose", "request.replicates",
                                                         "request.plate", "rationale"]
    assert content["problems"][1] == {"field": "request.dose", "rule": "one of 0.01, 0.03, 0.1, 0.3, 1, 3, 10, 30",
                                      "got": "high", "about": "Dose in micromolar."}
    assert content["problems"][2] == {"field": "request.replicates",
                                      "rule": "not a field of a request; a request holds compound and dose",
                                      "got": "3", "about": ""}


def test_at_most_ten_problems_are_shown_and_the_full_count_is_given(recorded_box):
    box = recorded_box()
    request = {"compound": OPEN, "dose": 1, **{f"extra_{i}": "v" * 300 for i in range(25)}}
    result = box.run_experiment({"request": request, "rationale": "why"})
    content = is_free_refusal(result, "invalid_request")
    assert content["problems_total"] == 25 and len(content["problems"]) <= 10
    assert all(len(p["got"]) == 80 for p in content["problems"])


def test_a_huge_refusal_still_stays_under_4000_characters(nutrient_box):
    names = [f"Nutrient with a very long name number {i:04d}" for i in range(400)]
    schema = {"type": "object",
              "properties": {f"field_{i}": {"enum": names, "description": "d" * 900} for i in range(12)},
              "required": [f"field_{i}" for i in range(12)], "additionalProperties": False}
    box = nutrient_box(config={"experiment": {"request_schema": schema}})
    result = box.run_experiment({"request": {f"field_{i}": "nope" for i in range(12)}, "rationale": "why"})
    content = is_free_refusal(result, "invalid_request")
    assert content["problems_total"] == 12 and 1 <= len(content["problems"]) <= 10
    assert len(result.text) < 4000


def test_a_bad_argument_of_any_tool_is_a_tool_result_never_an_exception(recorded_box):
    box = recorded_box()
    malformed = [None, [], "text", 7, {"unknown": 1}, {"answer": 7}, {"entry": 5}, {"section": "everything"},
                 {"experiments": {"from": "a"}}, {"request": None, "rationale": None}, {"answer": "{not json"},
                 {"entry": ""}, {"entry": "x" * 20001}, {"experiment": -1}, {"offset": 3}]
    for tool in ("describe", "run_experiment", "status", "write_notebook", "check_submission", "submit"):
        for arguments in malformed:
            result = getattr(box, tool)(arguments)
            json.loads(result.text)
            assert len(result.text) <= 12000
            if result.is_error:
                assert result.content["charged"] is False and len(result.text) < 4000
    assert box.status({}).content["budget"] == {"experiments_run": 0, "experiments_left": 60}
    assert box._store.run()["state"] == "open"


@pytest.mark.parametrize("arguments, field", [
    ({"section": "everything"}, "section"), ({"sections": "task"}, "sections"), ("task", "arguments")])
def test_describe_refuses_a_bad_argument_free_and_names_it(recorded_box, arguments, field):
    content = is_free_refusal(recorded_box().describe(arguments), "invalid_request")
    assert content["problems"][0]["field"] == field


def test_an_empty_or_overlong_notebook_entry_is_refused_free(recorded_box):
    box = recorded_box()
    for entry in ("", "   \n", "x" * 20001):
        content = is_free_refusal(box.write_notebook({"entry": entry}), "invalid_request")
        assert content["problems"] == [{"field": "entry", "rule": "text of 1 to 20000 characters",
                                        "got": entry[:80], "about": "The entry to add to your notebook. It cannot "
                                                                    "be changed later."}]
    assert box.status({}).content["notebook_entries"] == 1


def test_an_answer_that_names_everything_wrong_is_explained_in_one_refusal(recorded_box):
    box = recorded_box()
    answer = recorded_answer()
    del answer["predictions"]["Compound 38"]
    answer["predictions"]["Compound 99"] = {"1": 0.5}
    answer["predictions"][HELD]["10"] = 15
    answer["predictions"][HELD]["30"] = "about half"
    answer["claims"] = "x" * 4001
    answer["confidence"] = "high"
    result = box.check_submission({"answer": answer})
    content = is_free_refusal(result, "invalid_submission")
    assert content["locked"] is False
    assert content["message"] == ("Refused, not charged. Nothing was locked. This answer has 6 problems. Fix them "
                                  "and send it again.")
    by_field = {p["field"]: p for p in content["problems"]}
    assert by_field["confidence"]["rule"] == "not a field of the answer; the answer holds predictions and claims"
    assert by_field[f"predictions[{HELD}][10]"] == {
        "field": f"predictions[{HELD}][10]", "rule": "a number from 0 to 1.5", "got": "15",
        "about": "Predicted viability (fraction of cells alive) for each held-out compound at each dose."}
    assert by_field[f"predictions[{HELD}][30]"]["got"] == "about half"
    missing, unknown = [p for p in content["problems"] if p["field"] == "predictions"]
    assert missing["rule"] == "one value for every item of held_out_compounds at every item of dose"
    assert missing["got"] == "no value for Compound 38, and 7 more missing"
    assert unknown["got"] == "unknown key Compound 99"
    assert by_field["claims"]["got"] == "4,001 characters".replace(",", "")
