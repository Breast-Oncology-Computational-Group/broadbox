"""Stages (contract 5.10, 8.6; built 2026-12-01): the agent answers in parts inside one run, each part locked
with `submit` before the next is shown. The fixture `tests/fixtures/nutrient-stages` has two stages: `explore`
(a theory, read by reviewers, with experiments open) and `predict` (budget 0: experiments close; the scored
effects)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from server_helpers import ROOT, is_free_refusal, nutrients

from broadbox.config import read_sandbox, read_sandbox_text
from broadbox.server import run_strategy
from broadbox.text import RunLimits, compose_opening_message

STAGED = ROOT / "tests" / "fixtures" / "nutrient-stages"
THEORY = {"theory": "Each nutrient adds or removes a fixed amount of growth."}
EFFECTS = {"effects": {"A": 1, "B": -1, "C": 0, "D": 1, "E": -1, "F": 0, "G": 1, "H": -1, "I": 0, "J": 1}}


@pytest.fixture
def staged(open_box):
    def make(**options):
        box = open_box(STAGED, **options)
        assert box.write_notebook({"entry": "Working theory: each nutrient adds or removes growth."}).content["ok"]
        return box
    return make


def _state(box) -> dict:
    box.publish_state()
    return json.loads(box.state_path.read_text())


def test_the_config_reads_stages_with_fields_named_by_stage():
    [variant] = read_sandbox(STAGED).sandbox.task().variants
    assert [s.name for s in variant.stages] == ["explore", "predict"]
    assert list(variant.final_submission.fields) == ["explore.theory", "predict.effects"]
    assert variant.stages[1].closes_experiments and not variant.stages[0].closes_experiments
    assert list(variant.stages[0].final_submission.fields) == ["theory"]


@pytest.mark.parametrize("change, path, words", [
    (lambda s: s[0].update(name="ex.plore"), "stages[0].name", "letters, digits"),
    (lambda s: s[1].update(name="explore"), "stages[1].name", "Two stages"),
    (lambda s: s[0].update(instructions="x.md"), "stages[0].instructions", "first stage"),
    (lambda s: s[1].update(budget=3), "stages[1].budget", "absent or 0"),
])
def test_stage_rules_that_do_not_load(change, path, words):
    data = json.loads((STAGED / "sandbox.json").read_text())
    change(data["stages"])
    result = read_sandbox_text(json.dumps(data))
    assert any(p.path == path and words in p.message for p in result.problems), \
        [p.to_dict() for p in result.problems]


def test_reads_names_a_field_by_stage():
    data = json.loads((STAGED / "sandbox.json").read_text())
    data["results"][0]["reads"] = ["effects"]
    result = read_sandbox_text(json.dumps(data))
    assert any(p.path.endswith("reads") and "`<stage>.<field>`" in p.message for p in result.problems)


def test_the_run_opens_at_stage_1_with_only_its_answer_format(staged):
    box = staged()
    status = box.status({}).content
    assert (status["stage"], status["stages"]) == (1, 2)
    final = box.describe({"section": "final_submission"}).text
    assert "theory" in final and "effects" not in final
    assert "stage 1 of 2" in box.describe({"section": "task"}).text
    opening = compose_opening_message(box.variant, limits=RunLimits(run_minutes=180)).text
    assert "This is stage 1 of 2" in opening and "effects" not in opening.split("This is stage 1 of 2")[1]
    state = _state(box)
    assert (state["stage"], state["stages"], state["stage_message"]) == (1, 2, None)


def test_locking_stage_1_delivers_stage_2_and_closes_experiments(staged):
    box = staged()
    assert box.run_experiment(nutrients("A")).content["ok"]
    assert box.write_notebook({"entry": "A helps growth."}).content["ok"]
    out = box.submit({"answer": THEORY}).content
    assert out["ok"] and out["locked"] and (out["stage"], out["stages"]) == (1, 2)
    assert "Stage 2 follows" in out["message"] and "Experiments are closed" in out["message"]
    nxt = out["next"]
    assert nxt["stage"] == 2 and "Experiments are now closed" in nxt["instructions"]
    assert "effects" in nxt["answer_format"] and "effect" in nxt["evaluation"]
    for path in nxt["files"]:
        assert (box._lab.folder.parent / path).is_file(), path
    # Experiments are closed from stage 2 on, free.
    is_free_refusal(box.run_experiment(nutrients("B")), "experiments_closed")
    status = box.status({}).content
    assert status["stage"] == 2 and status["stage_locked"] is False
    assert "effects" in box.describe({"section": "final_submission"}).text
    state = _state(box)
    assert state["stage"] == 2 and state["closed"] is False
    assert state["stage_message"].startswith("This task is handed in in 2 stages. This is stage 2 of 2.")
    assert "Experiments are now closed" in state["stage_message"]


def test_the_last_stage_locks_the_run_and_evaluate_receives_the_answer_by_stage(staged):
    box = staged()
    assert box.submit({"answer": THEORY}).content["locked"]
    last = box.submit({"answer": EFFECTS}).content
    assert last["locked"] and (last["stage"], last["stages"]) == (2, 2) and "Your run is complete" in last["message"]
    assert "next" not in last
    assert box.locked_submission() == {"explore.theory": THEORY["theory"], "predict.effects": EFFECTS["effects"]}
    record = box.evaluate()
    assert record["results"]["effect_error"]["status"] == "scored"
    assert record["results"]["effect_error"]["value"] == 0.0
    assert _state(box)["handed_in"] is True
    # The same last answer again is replayed; a different one is refused.
    assert box.submit({"answer": EFFECTS}).content.get("replayed") is True


def test_a_run_that_ends_before_the_last_stage_scores_what_reads_it_as_missing(staged, clock):
    box = staged()
    assert box.submit({"answer": THEORY}).content["locked"]
    box.close("time_limit")
    record = box.evaluate()
    assert record["results"]["effect_error"]["status"] == "missing"
    assert box.locked_submission() == {"explore.theory": THEORY["theory"]}


def test_the_notebook_gate_holds_for_the_first_submit_only(open_box):
    box = open_box(STAGED)
    is_free_refusal(box.submit({"answer": THEORY}), "notebook_required")
    assert box.write_notebook({"entry": "Working theory: each nutrient adds or removes growth."}).content["ok"]
    assert box.submit({"answer": THEORY}).content["locked"]
    assert box.submit({"answer": EFFECTS}).content["locked"]          # no new entry needed at stage 2


def test_a_strategy_hands_in_the_whole_answer_stage_by_stage(tmp_path):
    outcome = run_strategy(STAGED, "one_at_a_time", run_dir=tmp_path / "run")
    assert outcome.submission is not None
    assert set(outcome.submission) == {"explore.theory", "predict.effects"}
    assert outcome.results["effect_error"]["status"] == "scored"


def test_the_run_record_hashes_each_later_stage(staged):
    box = staged()
    record = box.run_record()
    assert set(record["agent_facing"]["stages"]) == {"predict"}
    assert record["agent_facing"]["stages"]["predict"]["stage"] == 2


# --- regressions from the code review of 2026-12-01 ----------------------------------------------------------------

def test_a_retried_stage_lock_returns_its_stored_receipt_and_the_next_stage_again(staged):
    # The lock receipt of stage 1 never reached the agent, so its client sends the same submit again. Before the
    # fix that was checked against stage 2 and refused (`theory` unknown, `effects` missing).
    box = staged()
    assert box.run_experiment(nutrients("A")).content["ok"]
    assert box.write_notebook({"entry": "A helps growth."}).content["ok"]
    first = box.submit({"answer": THEORY}).content
    again = box.submit({"answer": THEORY})
    assert not again.is_error, again.content
    retry = again.content
    assert retry["replayed"] is True and retry["locked"] is True and (retry["stage"], retry["stages"]) == (1, 2)
    assert retry["receipt"] == first["receipt"] and retry["next"]["stage"] == 2
    assert retry["next"]["answer_format"] == first["next"]["answer_format"]
    assert box.status({}).content["stage"] == 2
    # A different answer for stage 1 is still refused against stage 2, and stage 2 then locks the run.
    assert box.submit({"answer": {"theory": "Something else entirely about the nutrients."}}).is_error
    final = box.submit({"answer": EFFECTS}).content
    assert final["ok"] and final["locked"] and final["stage"] == 2
