"""The derived parts of the records (contract 10.4, 10.5, 11.6): one status per result, never a number for a
status; the rolled-up evaluation status; the result class.
"""

import json

import pytest

from broadbox import records


def entry(source="agent_submitted", validity="valid", placeholder="none"):
    return {"source": source, "validity": validity, "placeholder": placeholder}


def outcome(reason="agent_finished", **submission):
    return records.outcome(end_entry=records.end_entry(reason, "2026-12-01T15:00:00Z", {}),
                           submission=entry(**submission), evaluation={"status": "scored", "records": []})


@pytest.mark.parametrize("reason, submission, expected", [
    ("agent_finished", {}, "answered"),
    ("time_limit", {}, "answered"),                                     # locked first: the class follows the answer
    ("provider_error", {}, "answered"),
    ("agent_finished", {"placeholder": "full"}, "placeholder"),
    ("agent_finished", {"placeholder": "partial"}, "answered"),
    ("time_limit", {"source": "platform_collected"}, "collected"),
    ("time_limit", {"source": "platform_collected", "placeholder": "full"}, "placeholder"),
    ("time_limit", {"source": "platform_collected", "validity": "invalid"}, "no_answer"),
    ("time_limit", {"source": "none", "validity": None}, "no_answer"),
    ("model_refusal", {"source": "none", "validity": None}, "no_answer"),
    ("sandbox_error", {"source": "platform_collected"}, "void"),
    ("provider_error", {"source": "none", "validity": None}, "void"),
    ("cancelled", {"source": "platform_collected"}, "void"),
])
def test_the_result_class_follows_the_first_matching_row_of_11_6(reason, submission, expected):
    assert outcome(reason, **submission)["result_class"] == expected


def test_no_credit_outranks_every_other_class():
    out = outcome()
    out["standing"] = "no_credit"
    assert records.result_class(out) == "no_credit"


def test_the_end_reasons_and_who_is_responsible_are_the_contracts():
    assert records.END_REASONS == {
        "agent_finished": "none", "time_limit": "agent", "spend_limit": "agent", "agent_limit": "agent",
        "model_refusal": "agent", "agent_program_error": "agent", "sandbox_error": "sandbox",
        "provider_error": "provider", "platform_error": "platform", "cancelled": "operator"}
    with pytest.raises(ValueError):
        records.end_entry("refused_calls_limit", "2026-12-01T15:00:00Z", {})


@pytest.mark.parametrize("statuses, submission, expected", [
    (["scored", "scored"], entry(), {"status": "scored"}),
    (["scored", "missing", "invalid", "abstained", "not_comparable"], entry(), {"status": "scored"}),
    (["scored", "pending"], entry(), {"status": "pending"}),
    (["pending", "evaluation_error"], entry(), {"status": "error"}),
    (None, entry(), {"status": "pending"}),                              # locked, not evaluated yet
    (["missing"], entry(source="none", validity=None), {"status": "not_scored", "reason": "no_submission"}),
    (None, entry(source="none", validity=None), {"status": "not_scored", "reason": "no_submission"}),
    (["invalid"], entry(source="platform_collected", validity="invalid"),
     {"status": "not_scored", "reason": "invalid_submission"}),
])
def test_the_rolled_up_evaluation_status(statuses, submission, expected):
    results = None if statuses is None else {f"r{i}": {"status": s} for i, s in enumerate(statuses)}
    assert records.evaluation_status(results, submission) == expected


def test_seeds_combine_to_a_mean_with_every_value_kept():
    out = records.combine([{"status": "scored", "value": v, "n": 10, "of": 10} for v in (0.5, 0.75, 1.0)])
    assert out == {"status": "scored", "value": 0.75, "per_seed": [0.5, 0.75, 1.0], "sd": 0.25, "n": 10, "of": 10}
    one = records.combine([{"status": "scored", "value": 0.0}])
    assert one == {"status": "scored", "value": 0.0, "per_seed": [0.0], "sd": 0.0}     # a real 0 stays a number


@pytest.mark.parametrize("status", ["missing", "invalid", "abstained", "not_comparable", "evaluation_error"])
def test_a_result_without_a_number_has_a_status_and_no_value_at_all(status):
    out = records.combine([{"status": status, "reason": "why", "value": 0.0}])
    assert out == {"status": status, "reason": "why"}
    assert "value" not in out and "per_seed" not in out and "0" not in json.dumps(out)


def test_different_statuses_under_different_seeds_are_an_evaluation_error():
    out = records.combine([{"status": "scored", "value": 1.0}, {"status": "missing"}])
    assert out["status"] == "evaluation_error" and "value" not in out


def test_the_evaluation_key_moves_with_everything_that_could_change_a_result():
    base = dict(submission_digest="sha256:a", log_digest="sha256:b", world_fingerprint="fp:c", scoring_version=1,
                hardware="cpu")
    key = records.evaluation_key(**base)
    assert key == records.evaluation_key(**base)
    for change in ({"submission_digest": "sha256:x"}, {"log_digest": "sha256:x"}, {"world_fingerprint": "fp:x"},
                   {"scoring_version": 2}, {"hardware": "gpu"}, {"result_set_digest": "sha256:x"}, {"sample": True}):
        assert records.evaluation_key(**{**base, **change}) != key


def test_the_identity_keeps_the_box_servers_groups_and_adds_the_runners():
    record = records.identity(run_id="r_1", purpose="standard", sandbox={"id": "s"}, agent_facing={}, world={},
                              environment={}, extra={"agent": {"program": "codex"}, "sandbox": {"id": "forged"},
                                                     "outcome": {"result_class": "answered"}})
    assert record["sandbox"] == {"id": "s"} and record["agent"] == {"program": "codex"} and "outcome" not in record


def test_the_world_part_carries_fingerprints_and_never_a_seed_or_a_plain_digest_of_hidden_content():
    shareable = {"world_id": "w_1", "task": "default", "variant": "default", "world_set": "ws_local", "slot": 0,
                 "source": "local", "fingerprint": "fp:1", "public_digest": "sha256:p",
                 "held_out": {"h": {"mode": "listed", "version": 1, "count": 10, "fingerprint": "fp:2",
                                    "digest": "sha256:plain", "random": "00"}},
                 "status": "active", "disclosure": "private"}
    part = records.world_part(shareable, purpose="creator_local")
    assert part["entrant_view"] == "creator" and part["held_out"]["h"] == {"mode": "listed", "version": 1,
                                                                             "count": 10, "fingerprint": "fp:2"}
    assert "sha256:plain" not in json.dumps(part) and "seed" not in part
    assert records.world_part(shareable, purpose="standard")["entrant_view"] == "unknown_to_entrant"
