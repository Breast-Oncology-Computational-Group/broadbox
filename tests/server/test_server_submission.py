"""A refused answer never locks; an accepted one locks once (contract 8.2, 8.3, 8.9, 8.10; `check` test B2)."""

import hashlib
import json
from decimal import Decimal

import pytest
from server_helpers import (
    HELD,
    HELD_OUT,
    NAMES,
    ZEROS,
    assert_books_balance,
    experiment,
    is_free_refusal,
    nutrients,
    recorded_answer,
)

from broadbox.config import canonical_json


def test_a_refused_answer_never_locks_and_may_be_sent_again(recorded_box):
    box = recorded_box()
    bad = recorded_answer()
    bad["predictions"][HELD]["1"] = 15
    for _ in range(3):
        content = is_free_refusal(box.submit({"answer": bad}), "invalid_submission")
        assert content["locked"] is False
        assert content["message"].startswith("Refused, not charged. Nothing was locked. This answer has 1 problem.")
    assert box._store.one("SELECT * FROM submission") is None and box._store.run()["state"] == "open"
    status = box.status({}).content
    assert status["refused_submits"] == 3 and status["stage_locked"] is False
    assert box.run_experiment(experiment()).content["ok"]              # experiments are still open
    box.write_notebook({"entry": "One measurement; the rest is a guess."})
    assert box.submit({"answer": recorded_answer()}).content["locked"] is True


def test_an_accepted_answer_locks_once_with_its_digest_and_receipt(recorded_box, clock):
    box = recorded_box()
    box.run_experiment(experiment())
    box.write_notebook({"entry": "Final: no pattern found."})
    clock.advance(minutes=97)
    answer = recorded_answer(0.5, claims="c" * 1912)
    result = box.submit({"answer": answer})
    assert result.is_error is False
    receipt = result.content["receipt"]
    assert result.content == {
        "ok": True, "locked": True, "stage": 1, "stages": 1,
        "message": "Locked. Your final answer is recorded and cannot be changed. Experiments are closed. Your run "
                   "is complete.",
        "receipt": {"digest": receipt["digest"], "fields": {"predictions": "80 values", "claims": "1,912 characters"},
                    "experiments_at_lock": 1},
        "budget": {"experiments_run": 1, "experiments_left": 59}, "time": {"used_min": 97, "left_min": 83}}
    # The digest is the plain SHA-256 of the canonical (RFC 8785) form of the whole submission.
    stored = json.loads((box.run_dir / "submission.json").read_text())
    assert stored["canonical"] == canonical_json(answer)
    assert receipt["digest"] == "sha256:" + hashlib.sha256(stored["canonical"].encode()).hexdigest()
    entry = box.run_record()["outcome"]["submission"]["final"]
    assert entry["source"] == "agent_submitted" and entry["validity"] == "valid" and entry["before_end"] is True
    assert entry["digest"] == receipt["digest"] and entry["locked_at"] == "2026-12-01T16:37:00Z"
    assert (entry["experiments_at_lock"], entry["credits_at_lock"], entry["checks"]) == (1, "1", 0)
    assert "results" not in result.content and "score" not in result.text    # a receipt never carries a score


def test_the_same_content_sent_again_returns_the_same_receipt(recorded_box):
    box = recorded_box()
    answer = recorded_answer()
    first = box.submit({"answer": answer}).content
    reordered = {"claims": answer["claims"], "predictions": dict(reversed(list(answer["predictions"].items())))}
    for again in (answer, reordered, json.dumps(answer)):
        second = box.submit({"answer": again})
        assert second.is_error is False
        assert second.content["receipt"] == first["receipt"] and second.content["replayed"] is True
    assert len(box._store.all("SELECT * FROM submission")) == 1


def test_different_content_after_the_lock_is_run_closed_and_the_lock_stands(recorded_box):
    box = recorded_box()
    first = box.submit({"answer": recorded_answer(0.5)}).content
    for other in (recorded_answer(0.6), {"predictions": {}}, "nonsense", None):
        content = is_free_refusal(box.submit({"answer": other}), "run_closed")
        assert content["locked"] is False and "already locked and cannot be changed" in content["message"]
    assert json.loads((box.run_dir / "submission.json").read_text())["digest"] == first["receipt"]["digest"]


def test_after_the_lock_only_describe_and_status_still_answer(recorded_box):
    box = recorded_box()
    box.run_experiment(experiment())
    box.write_notebook({"entry": "Final."})
    assert box.submit({"answer": recorded_answer()}).content["locked"]
    for call, arguments in ((box.run_experiment, experiment()), (box.run_experiment, experiment(dose=3)),
                            (box.write_notebook, {"entry": "more"}),
                            (box.check_submission, {"answer": recorded_answer()})):
        is_free_refusal(call(arguments), "run_closed")
    assert box.describe({}).content["ok"] and box.describe({"section": "task"}).content["ok"]
    status = box.status({}).content
    assert status["ok"] and status["stage_locked"] is True and status["results"] == "pending"
    assert status["budget"] == {"experiments_run": 1, "experiments_left": 59}
    assert_books_balance(box)


def test_check_submission_never_locks_and_never_scores(recorded_box):
    box = recorded_box()
    for _ in range(4):
        result = box.check_submission({"answer": recorded_answer()})
        assert result.content["message"] == "Valid. Nothing was locked. This answer would be accepted as it stands."
        assert result.content["locked"] is False and result.is_error is False
    assert box._store.run()["state"] == "open" and box.status({}).content["checks"] == 4
    assert not (box.run_dir / "submission.json").exists()


def test_a_constant_answer_is_accepted_and_tagged_a_placeholder(recorded_box):
    box = recorded_box()
    notes = box.check_submission({"answer": recorded_answer(0)}).content["notes"]
    assert notes == ["Every scored field is constant or empty, so this answer would be recorded as a placeholder."]
    assert box.submit({"answer": recorded_answer(0)}).content["locked"] is True
    outcome = box.run_record()["outcome"]
    assert outcome["submission"]["final"]["placeholder"] == "full" and outcome["result_class"] == "placeholder"
    record = box.evaluate()
    assert record["placeholder"] == "full"
    assert record["results"]["mean_abs_error"]["status"] == "scored"      # a placeholder is still scored


def test_only_scored_fields_reach_evaluate(nutrient_box):
    fields = {"effects": {"type": "values", "keys": ["public:nutrients"], "min": -1, "max": 1,
                          "description": "The effect of each nutrient."},
              "claims": {"type": "text", "role": "reviewed", "description": "What you claim."},
              "aside": {"type": "text", "role": "recorded", "required": False, "description": "Anything else."}}
    box = nutrient_box("""
        def oracle(request, hidden, context):
            return {"growth": 1}
        def evaluate(hidden, submission, context):
            assert set(submission) == {"effects"}, sorted(submission)
            return {"effect_error": 0.25}
    """, config={"final_submission": {"fields": fields}})
    answer = {**ZEROS, "claims": "Nothing certain.", "aside": "The medium smelled odd."}
    receipt = box.submit({"answer": answer}).content["receipt"]
    assert receipt["fields"] == {"effects": "10 values", "claims": "16 characters", "aside": "23 characters"}
    assert box.locked_submission() == answer                              # the lock holds every field
    assert box.evaluate()["results"]["effect_error"]["value"] == 0.25


def test_an_answer_over_the_typed_limit_is_refused_free(nutrient_box):
    fields = {"effects": {"type": "values", "keys": ["public:nutrients"], "min": -1, "max": 1,
                          "description": "The effect of each nutrient."},
              "essay": {"type": "text", "role": "reviewed", "description": "An essay."}}
    box = nutrient_box(config={"final_submission": {"fields": fields}})
    content = is_free_refusal(box.submit({"answer": {**ZEROS, "essay": "x" * 8000}}), "invalid_submission")
    assert content["problems"][0]["field"] == "answer"
    assert content["problems"][0]["rule"] == "at most 8000 bytes of compact JSON in one call"
    assert box.submit({"answer": {**ZEROS, "essay": "x" * 7000}}).content["locked"] is True


def test_a_files_argument_is_refused_under_the_runner(nutrient_box):
    content = is_free_refusal(nutrient_box().submit({"answer": ZEROS, "files": {"effects.csv": "A,0"}}),
                              "invalid_submission")
    assert content["problems"] == [{"field": "files", "got": "sent", "about": "",
                                    "rule": "not an argument here: write the file to submission/ instead"}]


def test_tolerant_reading_of_an_answer_is_noted_in_the_record(nutrient_box):
    box = nutrient_box()
    answer = json.dumps({"effects": {n: "0.5" if n < "F" else 0.25 for n in NAMES}})
    check = box.check_submission({"answer": answer}).content
    assert check["ok"] and check["notes"] == [
        "`answer` was sent as text holding the JSON object; it was read as that object.",
        "A number was sent as text where only a number is allowed; it was read as that number."]
    assert box.submit({"answer": answer}).content["locked"] is True
    assert box.locked_submission() == {"effects": {n: Decimal("0.5") if n < "F" else Decimal("0.25") for n in NAMES}}
    assert box.run_record()["outcome"]["submission"]["final"]["notes"] == check["notes"]


FIELDS = {
    "count": {"type": "number", "min": 1, "max": 12, "integer": True, "description": "How many."},
    "best": {"type": "choice", "from": "public:nutrients", "description": "The best nutrient."},
    "order": {"type": "ranking", "of": "public:nutrients", "description": "All nutrients, best first."},
    "top": {"type": "selection", "from": "public:nutrients", "k": 3, "description": "Three nutrients."},
    "ordered_top": {"type": "selection", "from": "public:nutrients", "k": 2, "ordered": True,
                    "description": "Two nutrients, best first."},
    "media": {"type": "set", "count": 2, "unique": True, "item": {"type": "array", "items": {"enum": NAMES}},
              "description": "Two media."},
    "model": {"type": "json", "schema": {"type": "object", "properties": {"slope": {"type": "number"}},
                                         "required": ["slope"], "additionalProperties": False},
              "description": "A model."},
    "summary": {"type": "text", "min_chars": 5, "max_chars": 200, "headings": ["Method", "Doubts"],
                "role": "reviewed", "description": "A summary."},
}
GOOD = {"count": 3, "best": "A", "order": list(reversed(NAMES[1:])) + ["A"], "top": ["C", "A", "B"],
        "ordered_top": ["J", "A"], "media": [["B"], ["A", "C"]], "model": {"slope": 1.5},
        "summary": "# Method\nOne at a time.\n## Doubts\nNoise."}

BAD = {
    "count": [(0, "a whole number from 1 to 12"), (2.5, "a whole number from 1 to 12"), (True, None), ("many", None)],
    "best": [("Z", "one item of the list nutrients, written exactly as listed"), (["A"], None)],
    "order": [(NAMES[:9], "a list holding every item of the list nutrients exactly once"), (NAMES + ["A"], None),
              ("ABC", None)],
    "top": [(["A", "B"], "a list of 3 different items of the list nutrients"), (["A", "A", "B"], None),
            (["A", "B", "Q"], None)],
    "media": [([["A"]], "a list of exactly 2 members"), ([["A"], ["A"]], "a list whose members all differ"),
              ([["A"], ["Z"]], None)],
    "model": [({"slope": "steep"}, "a number"), ({}, None), ({"slope": 1, "extra": 2}, None)],
    "summary": [("tiny", None), ("# Method\n" + "x" * 300, None), ("No headings at all here.", None), (7, None)],
}


@pytest.fixture
def typed_box(nutrient_box):
    return nutrient_box("""
        def oracle(request, hidden, context):
            return {"growth": 1}
        def evaluate(hidden, submission, context):
            return {"effect_error": float(submission["count"])}
    """, config={"final_submission": {"fields": FIELDS}})


def test_every_built_field_type_accepts_a_good_answer_and_stores_it_canonically(typed_box):
    # `media` is a set, always handed in as a file (8.5): `stage_answer` writes it to submission/media.jsonl.
    assert typed_box.check_submission({"answer": typed_box.stage_answer(GOOD)}).content["ok"]
    result = typed_box.submit({"answer": typed_box.stage_answer(GOOD)}).content
    media_bytes = (typed_box.submission_dir / "media.jsonl").stat().st_size
    assert result["receipt"]["fields"] == {
        "count": "3", "best": "A", "order": "10 items", "top": "3 items", "ordered_top": "2 items",
        "media": f"submission/media.jsonl, {media_bytes} bytes, 2 members", "model": "one JSON value",
        "summary": f"{len(GOOD['summary'])} characters"}
    locked = typed_box.locked_submission()
    assert locked["top"] == ["A", "B", "C"]             # an unordered selection is stored in the list's order
    assert locked["ordered_top"] == ["J", "A"]          # an ordered one as sent
    assert locked["media"] == [["A", "C"], ["B"]]       # a set in an order that ignores the order sent
    assert typed_box.evaluate()["results"]["effect_error"]["value"] == 3.0


def test_a_set_and_an_unordered_selection_lock_to_the_same_digest_in_any_order(nutrient_box):
    digests = set()
    for top, media in ((["C", "A", "B"], [["B"], ["A", "C"]]), (["B", "C", "A"], [["A", "C"], ["B"]])):
        box = nutrient_box(config={"final_submission": {"fields": FIELDS}})
        answer = box.stage_answer({**GOOD, "top": top, "media": media})
        digests.add(box.submit({"answer": answer}).content["receipt"]["digest"])
    assert len(digests) == 1


@pytest.mark.parametrize("field", sorted(BAD))
def test_each_field_types_near_misses_are_refused_before_evaluate(typed_box, field):
    for value, rule in BAD[field]:
        result = typed_box.submit({"answer": typed_box.stage_answer({**GOOD, field: value})})
        content = is_free_refusal(result, "invalid_submission")
        assert content["locked"] is False
        assert all(p["field"].startswith(field) for p in content["problems"]), content["problems"]
        if rule:
            assert content["problems"][0]["rule"] == rule
    assert typed_box._store.run()["state"] == "open"


def test_every_problem_of_every_field_is_reported_at_once(typed_box):
    answer = {"count": 99, "best": "Z", "order": [], "top": [], "ordered_top": ["A", "A"], "media": [],
              "model": {}, "surprise": 1}
    content = is_free_refusal(typed_box.submit({"answer": typed_box.stage_answer(answer)}), "invalid_submission")
    assert [p["field"] for p in content["problems"]] == ["surprise", "count", "best", "order", "top", "ordered_top",
                                                         "media", "model.slope", "summary"]
    assert content["message"].startswith("Refused, not charged. Nothing was locked. This answer has 9 problems.")
    assert [p["got"] for p in content["problems"]][2:7] == ["Z", "missing A, B, C and 7 more", "0 items",
                                                            "repeats A", "0 members"]


def test_placeholder_shapes_of_the_list_types_are_tagged(nutrient_box):
    fields = {k: {**v, "role": "scored"} for k, v in FIELDS.items() if k in ("order", "top")}
    box = nutrient_box("""
        def oracle(request, hidden, context):
            return {"growth": 1}
        def evaluate(hidden, submission, context):
            return {"effect_error": 0.0}
    """, config={"final_submission": {"fields": fields}})
    check = box.check_submission({"answer": {"order": NAMES, "top": ["A", "D", "G"]}}).content
    assert check["notes"] == ["order is constant or empty. The answer would be accepted, and that field would be "
                              "listed as a placeholder."]
    assert box.check_submission({"answer": {"order": NAMES[::-1], "top": ["J", "H", "I"]}}).content["notes"][0] \
        .startswith("Every scored field")
    box.submit({"answer": {"order": NAMES, "top": ["A", "D", "G"]}})
    entry = box.run_record()["outcome"]["submission"]["final"]
    assert (entry["placeholder"], entry["placeholder_fields"]) == ("partial", ["order"])
    assert box.run_record()["outcome"]["result_class"] == "answered"


def test_a_validate_submission_rule_refuses_free_from_public_information(nutrient_box):
    box = nutrient_box(public_py="""
        def validate_submission(submission, public, history):
            tested = {n for h in history for n in h["request"]["nutrients"]}
            claimed = {n for n, v in submission["effects"].items() if v != 0}
            if history and not claimed <= tested:
                return [{"field": "effects", "message": "State an effect only for a nutrient this run tested."}]
            return []
    """)
    answer = {"effects": {**ZEROS["effects"], "B": 1}}
    assert box.check_submission({"answer": answer}).content["ok"]          # an empty history accepts anything
    box.run_experiment(nutrients("A"))
    content = is_free_refusal(box.check_submission({"answer": answer}), "invalid_submission")
    assert content["problems"] == [{"field": "effects", "got": "", "about": "",
                                    "rule": "State an effect only for a nutrient this run tested."}]
    box.run_experiment(nutrients("B"))
    box.write_notebook({"entry": "B tested."})
    assert box.submit({"answer": answer}).content["locked"] is True


def test_the_recorded_examples_own_submission_passes(recorded_box):
    from server_helpers import RECORDED

    box = recorded_box()
    answer = json.loads((RECORDED / "examples" / "submission.json").read_text())
    assert sorted(answer["predictions"]) == HELD_OUT
    assert box.check_submission({"answer": answer}).content == {
        "ok": True, "locked": False, "message": "Valid. Nothing was locked. This answer would be accepted as it "
                                                "stands.",
        "notes": [], "budget": {"experiments_run": 0, "experiments_left": 60},
        "time": {"used_min": 0, "left_min": 180}}
