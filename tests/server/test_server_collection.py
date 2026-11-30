"""A run that ends without `submit` (contract 8.12, 10.6, 11.6; `check` test C7): the last checked candidate is
collected and labelled; a run with no candidate has every result `missing` and no number, never 0.
"""

import json

import pytest
from server_helpers import (
    HELD,
    assert_books_balance,
    experiment,
    is_free_refusal,
    nutrients,
    recorded_answer,
)

from broadbox.server import RunStateError


def numbers_in(record) -> list:
    return [r["value"] for r in record["results"].values() if "value" in r]


def test_the_last_checked_candidate_is_collected_locked_and_labelled(recorded_box, clock):
    box = recorded_box()
    box.run_experiment(experiment())
    box.check_submission({"answer": recorded_answer(claims="The earlier candidate.")})
    assert box.check_submission({"answer": recorded_answer(claims="The later candidate.")}).content["ok"]
    clock.advance(minutes=200)                                           # past the limit of 180 minutes
    status = box.status({}).content
    assert status["time"] == {"used_min": 200, "left_min": 0} and status["stage_locked"] is True
    outcome = box.run_record()["outcome"]
    assert outcome["end"] == {"reason": "time_limit", "responsible": "agent", "at": "2026-12-01T18:20:00Z",
                              "detail": {"experiments_charged": 1, "credits_left": "59"}}
    entry = outcome["submission"]["final"]
    assert (entry["source"], entry["collected_by"], entry["before_end"]) == \
        ("platform_collected", "last_checked_candidate", False)
    assert entry["validity"] == "valid" and entry["digest"].startswith("sha256:") and entry["checks"] == 2
    assert entry["locked_at"] == "2026-12-01T18:20:00Z"
    assert entry["notes"] == ["unmet at collection: notebook_required (an entry written after the last charged "
                              "experiment)"]
    assert outcome["result_class"] == "collected"                        # never ranked with answers handed in
    assert box.locked_submission()["claims"] == "The later candidate."
    record = box.evaluate()
    assert record["submission_source"] == "platform_collected"
    assert record["results"]["mean_abs_error"]["status"] == "scored"
    assert box.run_record()["outcome"]["evaluation"] == {"status": "scored", "records": [record["id"]]}
    assert_books_balance(box)


def test_a_refused_submit_also_leaves_a_candidate_to_collect(recorded_box):
    box = recorded_box()
    box.run_experiment(experiment())
    is_free_refusal(box.submit({"answer": recorded_answer()}), "notebook_required")   # the gate, not the answer
    box.close("agent_limit")
    entry = box.run_record()["outcome"]["submission"]["final"]
    assert (entry["source"], entry["validity"], entry["refused_attempts"]) == ("platform_collected", "valid", 1)
    assert box.run_record()["outcome"]["result_class"] == "collected"


def test_a_collected_candidate_that_fails_the_checks_is_invalid_and_never_scored(recorded_box):
    box = recorded_box()
    bad = recorded_answer()
    bad["predictions"][HELD]["1"] = 15
    is_free_refusal(box.check_submission({"answer": bad}), "invalid_submission")
    box.close("agent_finished")
    outcome = box.run_record()["outcome"]
    entry = outcome["submission"]["final"]
    assert (entry["source"], entry["validity"], entry["digest"], entry["locked_at"]) == \
        ("platform_collected", "invalid", None, None)
    assert entry["problems"][0]["field"] == f"predictions[{HELD}][1]"
    assert outcome["result_class"] == "no_answer" and box.locked_submission() is None
    record = box.evaluate()
    assert {r["status"] for r in record["results"].values()} == {"invalid"} and numbers_in(record) == []
    assert box.run_record()["outcome"]["evaluation"] == {"status": "not_scored", "reason": "invalid_submission",
                                                         "records": [record["id"]]}


@pytest.mark.parametrize("reason, responsible, result_class", [
    ("time_limit", "agent", "no_answer"), ("model_refusal", "agent", "no_answer"),
    ("provider_error", "provider", "void"), ("platform_error", "platform", "void"), ("cancelled", "operator", "void")])
def test_a_run_with_no_candidate_has_every_result_missing_and_no_number(recorded_box, reason, responsible,
                                                                       result_class):
    box = recorded_box()
    box.run_experiment(experiment())
    box.close(reason)
    outcome = box.run_record()["outcome"]
    assert outcome["end"]["reason"] == reason and outcome["end"]["responsible"] == responsible
    assert outcome["submission"]["final"]["source"] == "none"
    assert outcome["submission"]["final"]["reason"] == reason
    assert outcome["result_class"] == result_class
    assert not (box.run_dir / "submission.json").exists()
    record = box.evaluate()
    assert set(record["results"]) == {"potency_rank_correlation", "mean_abs_error"}
    for result in record["results"].values():
        assert result["status"] == "missing" and "value" not in result and "per_seed" not in result
        assert reason in result["reason"]
    assert numbers_in(record) == [] and record["stage_submissions"] == {}
    text = json.dumps(record)
    assert '"value"' not in text and ": 0," not in text.replace('"judges_answered": 0', "")
    assert box.run_record()["outcome"]["evaluation"] == {"status": "not_scored", "reason": "no_submission",
                                                         "records": [record["id"]]}
    # The agent sees statuses, never a number and never a reason.
    shown = box.status({}).content["results"]
    assert shown == {"potency_rank_correlation": {"status": "missing"}, "mean_abs_error": {"status": "missing"}}


def test_creator_code_is_not_called_when_there_is_no_submission(nutrient_box):
    box = nutrient_box("""
        def oracle(request, hidden, context):
            return {"growth": 1}
        def evaluate(hidden, submission, context):
            raise AssertionError("evaluate must not be called without a submission")
    """)
    box.run_experiment(nutrients("A"))
    box.close("time_limit")
    record = box.evaluate()
    assert record["results"]["effect_error"]["status"] == "missing"
    assert not (box.run_dir / "host" / "operator.log").exists()


def test_when_missing_worst_records_the_worst_end_as_imputed_beside_a_missing_status(nutrient_box, make_sandbox):
    # Built 2026-11-26 (contract 10.6 item 4): the status stays `missing` with no value; `imputed` is labelled.
    import json as _json

    from server_helpers import NUTRIENT_FIXED as _FIXED

    results = _json.loads((_FIXED / "sandbox.json").read_text())["results"]
    results[0].update(range=[0, 2], when_missing="worst")
    box = nutrient_box(config={"results": results})
    box.close("time_limit")
    result = box.evaluate()["results"]["effect_error"]
    assert result["status"] == "missing" and "value" not in result
    assert result["imputed"] == 2 and result["imputed_as"] == "worst"
    described = _json.dumps(box.describe({}).content)
    assert "a missing or invalid answer counts as 2, its worst value, labelled imputed" in described


def test_the_evaluation_is_its_own_step_and_never_runs_while_the_run_is_open(recorded_box):
    box = recorded_box()
    with pytest.raises(RunStateError):
        box.evaluate()
    assert "results" not in box.status({}).content
    result = box.submit({"answer": recorded_answer()})
    assert "results" not in result.content                              # submit never waits for the evaluation
    assert box._store.all("SELECT * FROM evaluations") == []
    assert box.status({}).content["results"] == "pending"
    first = box.evaluate()
    assert box.evaluate() == first                                       # one official evaluation: found by its key
    assert len(box._store.all("SELECT * FROM evaluations")) == 1


def test_a_closed_run_ends_once_and_the_first_reason_stands(recorded_box):
    box = recorded_box()
    assert box.submit({"answer": recorded_answer()}).content["locked"]
    for reason in ("time_limit", "cancelled"):
        assert box.close(reason)["outcome"]["end"]["reason"] == "agent_finished"
    with pytest.raises(ValueError):
        box.close("refused_calls_limit")                                 # 11.6: no such end reason exists
    assert box.run_record()["outcome"]["result_class"] == "answered"


def test_running_out_of_budget_does_not_end_a_run(nutrient_box):
    box = nutrient_box()
    for name in "ABCDEFGH":
        box.run_experiment(nutrients(name))
    is_free_refusal(box.run_experiment(nutrients("I")), "over_budget")
    assert box._store.run()["state"] == "open" and "outcome" not in box.run_record()
    assert box.write_notebook({"entry": "The budget is spent; I can still think."}).content["ok"]
