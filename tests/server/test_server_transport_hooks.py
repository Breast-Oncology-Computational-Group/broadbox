"""What a transport reads from the box server to know when a run is over and what was refused: `state`,
`time_is_up()` and `refused_calls()` (used by `broadbox serve`)."""

from server_helpers import experiment, recorded_answer


def test_state_follows_the_run_from_open_to_locked_to_ended(recorded_box):
    server = recorded_box()
    assert server.state == "open"
    server.run_experiment(experiment())
    server.write_notebook({"entry": "Final account: one compound measured; the rest is unresolved."})
    assert server.submit({"answer": recorded_answer()}).content["locked"] is True
    assert server.state == "locked"


def test_state_is_ended_after_close_and_time_is_up_only_past_the_limit(recorded_box, clock):
    server = recorded_box()
    assert server.time_is_up() is False
    clock.advance(minutes=179)
    assert server.time_is_up() is False
    clock.advance(minutes=1)
    assert server.time_is_up() is True
    server.close("time_limit")
    assert server.state == "ended"


def test_a_run_with_no_time_limit_is_never_up(open_box, clock):
    from broadbox.text import RunLimits

    server = open_box(limits=RunLimits())
    clock.advance(minutes=10_000)
    assert server.time_is_up() is False


def test_refused_calls_counts_every_refusal_by_tool_and_code_and_nothing_else(recorded_box):
    server = recorded_box()
    server.run_experiment(experiment())                                   # charged
    server.run_experiment({"request": {"compound": "Compound 17", "dose": "high"}, "rationale": "x"})
    server.run_experiment({"request": {"compound": "Compound 17"}, "rationale": "x"})
    server.describe({"section": 5})
    server.submit({"answer": recorded_answer()})                          # no entry after the experiment
    server.status({})
    assert server.refused_calls() == [
        {"tool": "run_experiment", "code": "invalid_request", "count": 2},
        {"tool": "describe", "code": "invalid_request", "count": 1},
        {"tool": "submit", "code": "notebook_required", "count": 1},
    ]
