"""Slow and pending experiments (contract 7.5, 7.11, 14.2; decision D24 of 2026-11-19).

An experiment still being measured when the reply limit passes answers `state: "running"` with its number, holds
its quote reserved and its place against the limit, and is charged only when its report is stored. Every later
tool result lists it once under `finished`; `status` with `wait_seconds` waits for it. The lock and the end of the
run stop what is still running, uncharged. `oracle` may return `Pending(reference)`: the experiment then waits for
a report delivered from outside (`BoxServer.deliver`, or `broadbox deliver` through the run's inbox).
"""

import json
import os
import stat
import threading
import time
from decimal import Decimal

import pytest
from server_helpers import ZEROS, is_free_refusal, kill, nutrients, recount

from broadbox import cli
from broadbox.commands.deliver import write_delivery
from broadbox.server import reopen_run
from broadbox.text import results as words

SANDBOX = """
from broadbox import Pending

def oracle(request, hidden, context):
    n = request["nutrients"]
    if n == ["B"]:
        raise RuntimeError("secret-token-731")
    if n == ["J"]:
        return Pending("job-7")
    if n == ["I"]:
        return Pending()
    return {"growth": len(n)}

def evaluate(hidden, submission, context):
    return {"effect_error": 0.0}
"""


def hold(box, *requests):
    """Keep the measurement of each request in `requests` (lists of nutrients) waiting until the returned event is
    set; every other request is measured at once."""
    release = threading.Event()
    real = box.rt.oracle
    held = [sorted(r) for r in requests]

    def oracle(world, request, call, **kw):
        if sorted(request.get("nutrients", [])) in held:
            assert release.wait(30), "the test never released a held measurement"
        return real(world, request, call, **kw)

    box.rt.oracle = oracle
    return release


def running(box, arguments, **kw):
    """Call `run_experiment` with a reply limit of 0: a held measurement answers `running` at once."""
    box._reply_seconds = 0
    try:
        return box.run_experiment(arguments, **kw)
    finally:
        box._reply_seconds = None


def until(condition, timeout=20.0):
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.01)


def statuses(box):
    return recount(box)["statuses"]


@pytest.fixture
def box(nutrient_box):
    """A run that waits for every measurement unless a test asks for a reply limit (`running`)."""
    return nutrient_box(SANDBOX, reply_seconds=None, fault_limit=None)


# --- the words ---------------------------------------------------------------------------------------------------

def test_the_words_of_experiment_running_follow_7_4():
    # 7.4: "The running experiment's number, and that `status` with `wait_seconds` returns when it finishes".
    message = words.experiment_running_message(3)
    assert message.startswith(words.REFUSED + " Experiment 3 of this run is still running")
    assert "status with wait_seconds" in message and "returns when that experiment finishes" in message
    problem = words.experiment_running_problem(3)
    assert set(problem) == {"field", "rule", "got", "about"} and problem["got"] == "experiment 3 is running"


def test_the_wake_message_is_the_fixed_text_of_12_4():
    assert words.wake_message(4, 1) == ("Experiment 4 has finished. Read it with the status tool or in the lab "
                                         "folder. Experiments still running: 1.")


# --- the running reply and the charge -----------------------------------------------------------------------------

def test_an_experiment_still_measured_at_the_reply_limit_answers_running_with_its_number_and_no_charge(box):
    release = hold(box, ["A"])
    result = running(box, nutrients("A"))
    assert result.is_error is False
    content = result.content
    assert content["experiment"] == 1 and content["state"] == "running"
    assert "report" not in content and "cost" not in content
    assert content["message"] == words.running_message(1)
    assert content["budget"] == {"experiments_run": 0, "experiments_left": 7}      # the quote is reserved
    run = box._store.run()
    assert (run["spent"], run["reserved"], run["experiments_run"]) == ("0", "1", 0)
    assert statuses(box) == ["running"]
    release.set()
    done = box.status({"wait_seconds": 30}).content
    assert done["finished"] == [1] and done["budget"] == {"experiments_run": 1, "experiments_left": 7}
    assert "Experiment 1 has finished. Read it with status or in lab/experiments/0001/." in done["message"]
    run = box._store.run()
    assert (run["spent"], run["reserved"], run["experiments_run"]) == ("1", "0", 1)
    row = box._store.one("SELECT * FROM experiments WHERE number = 1")
    assert row["status"] == "charged" and row["slow"] == 1 and row["cost"] == "1"


def test_the_default_reply_limit_is_30_seconds_and_a_quick_experiment_answers_in_full(nutrient_box):
    box = nutrient_box(SANDBOX)
    assert box._reply_seconds == 30
    content = box.run_experiment(nutrients("A")).content
    assert content["experiment"] == 1 and content["report"] == {"growth": 1} and "state" not in content


def test_a_finished_experiment_is_listed_once_on_the_next_result_of_any_tool(box):
    release = hold(box, ["A"])
    running(box, nutrients("A"))
    release.set()
    until(lambda: box._store.value("SELECT status FROM experiments WHERE seq = 1") == "charged")
    first = box.write_notebook({"entry": "Still thinking."}).content
    assert first["finished"] == [1] and list(first).index("finished") == list(first).index("budget") - 1
    assert box.describe({}).content.get("finished") is None
    assert "finished" not in box.status({}).content


def test_the_lab_folder_holds_the_report_when_its_experiment_is_announced(box):
    release = hold(box, ["A"])
    running(box, nutrients("A"))
    release.set()
    assert box.status({"wait_seconds": 30}).content["finished"] == [1]
    lab = box.run_dir / "lab"
    assert json.loads((lab / "experiments" / "0001" / "report.json").read_text()) == {"growth": 1}
    assert [json.loads(line)["experiment"] for line in (lab / "experiments.jsonl").read_text().splitlines()] == [1]


def test_numbers_are_given_in_the_order_of_the_replies_and_the_log_follows_the_order_of_charging(box):
    release = hold(box, ["A"])
    assert running(box, nutrients("A")).content["experiment"] == 1
    fast = box.run_experiment(nutrients("C", "D")).content
    assert fast["experiment"] == 2 and fast["report"] == {"growth": 2}
    release.set()
    assert box.status({"wait_seconds": 30}).content["finished"] == [1]
    lines = (box.run_dir / "lab" / "experiments.jsonl").read_text().splitlines()
    assert [json.loads(line)["experiment"] for line in lines] == [2, 1]
    charged = box._store.all("SELECT number FROM experiments WHERE status = 'charged' ORDER BY number")
    assert [r["number"] for r in charged] == [1, 2] and box._store.run()["experiments_run"] == 2
    timeline = box.reasoning_record()["timeline"]
    kinds = [(item["kind"], item.get("experiment")) for item in timeline if item["kind"] != "notebook"]
    assert ("finished", 1) in kinds and kinds.index(("finished", 1)) > kinds.index(("experiment", 2))


# --- status ---------------------------------------------------------------------------------------------------------

def test_status_lists_each_running_experiment_with_its_request_since_and_quote(box):
    release = hold(box, ["A"], ["C"])
    running(box, nutrients("A"))
    running(box, nutrients("C"))
    content = box.status({}).content
    assert [r["experiment"] for r in content["running"]] == [1, 2]
    first = content["running"][0]
    assert set(first) == {"experiment", "request", "since", "quote"}
    assert first["request"] == {"nutrients": ["A"]} and first["quote"] == 1
    one = box.status({"experiment": 2}).content["experiment"]
    assert one["state"] == "running" and one["experiment"] == 2
    release.set()
    until(lambda: box.status({}).content["running"] == [])


def test_status_wait_seconds_returns_as_soon_as_a_running_experiment_finishes(box):
    release = hold(box, ["A"])
    running(box, nutrients("A"))
    threading.Timer(0.3, release.set).start()
    started = time.monotonic()
    content = box.status({"wait_seconds": 60}).content
    assert time.monotonic() - started < 20
    assert content["finished"] == [1] and content["running"] == []


def test_status_wait_seconds_returns_at_once_when_nothing_is_running(box):
    started = time.monotonic()
    content = box.status({"wait_seconds": 240}).content
    assert time.monotonic() - started < 2 and content["running"] == []


def test_status_wait_seconds_returns_when_its_time_is_up_with_the_experiment_still_running(box):
    release = hold(box, ["A"])
    running(box, nutrients("A"))
    started = time.monotonic()
    content = box.status({"wait_seconds": 0.3}).content
    assert 0.25 <= time.monotonic() - started < 10
    assert [r["experiment"] for r in content["running"]] == [1] and "finished" not in content
    release.set()


def test_a_waiting_status_holds_no_queue_and_the_agents_other_calls_go_on(box):
    release = hold(box, ["A"])
    running(box, nutrients("A"))
    out = {}
    waiter = threading.Thread(target=lambda: out.setdefault("status", box.status({"wait_seconds": 30}).content))
    waiter.start()
    time.sleep(0.2)
    assert waiter.is_alive()
    assert box.run_experiment(nutrients("C")).content["experiment"] == 2     # not blocked by the waiting status
    release.set()
    waiter.join(30)
    assert out["status"]["finished"] == [1]


@pytest.mark.parametrize("value", [-1, 241, "long", True])
def test_wait_seconds_outside_0_to_240_is_a_free_refusal_that_names_it(box, value):
    content = is_free_refusal(box.status({"wait_seconds": value}), "invalid_request")
    assert [p["field"] for p in content["problems"]] == ["wait_seconds"]


def test_any_unknown_argument_of_status_is_refused_the_same_way(recorded_box):
    content = is_free_refusal(recorded_box().status({"verbose": True}), "invalid_request")
    assert [p["field"] for p in content["problems"]] == ["verbose"]


# --- gates while experiments run ----------------------------------------------------------------------------------

def test_a_running_experiment_holds_its_place_against_the_experiment_limit(nutrient_box):
    box = nutrient_box(SANDBOX, reply_seconds=None, config={"experiment": {"limit": 2}})
    release = hold(box, ["A"])
    running(box, nutrients("A"))
    assert box.run_experiment(nutrients("C")).content["experiment"] == 2
    content = is_free_refusal(box.run_experiment(nutrients("D")), "limit_reached")
    assert content["budget"]["experiments_left"] == 0
    release.set()
    box.status({"wait_seconds": 30})
    assert box._store.run()["experiments_run"] == 2


def test_one_at_a_time_refuses_a_second_experiment_with_experiment_running_and_its_number(nutrient_box):
    box = nutrient_box(SANDBOX, reply_seconds=None, config={"experiment": {"one_at_a_time": True}})
    release = hold(box, ["A"])
    running(box, nutrients("A"))
    content = is_free_refusal(box.run_experiment(nutrients("C")), "experiment_running")
    assert content["message"] == words.experiment_running_message(1)
    assert content["problems"] == [words.experiment_running_problem(1)]
    release.set()
    box.status({"wait_seconds": 30})
    assert box.run_experiment(nutrients("C")).content["experiment"] == 2


def test_the_budget_counts_what_running_experiments_have_reserved(box):
    release = hold(box, *[[n] for n in "ACDEFGH"])
    for n in "ACDEFGH":
        running(box, nutrients(n))
    assert box.run_experiment(nutrients("C", "D")).content["experiment"] == 8   # the eighth and last credit
    content = is_free_refusal(box.run_experiment(nutrients("E", "F")), "over_budget")
    assert content["budget"]["experiments_left"] == 0
    release.set()
    until(lambda: box._store.run()["experiments_run"] == 8)
    assert box._store.run()["reserved"] == "0"


# --- repeats --------------------------------------------------------------------------------------------------------

def test_an_identical_request_to_one_still_running_waits_for_it_free_under_repeats_same(box):
    release = hold(box, ["A"])
    running(box, nutrients("A"))
    again = running(box, nutrients("A")).content
    assert again["experiment"] == 1 and again["state"] == "running" and again["repeat_of"] == 1
    assert again["cost"] == 0 and again["message"] == words.running_message(1, waiting_for_same=True)
    assert box._store.run()["reserved"] == "1"
    release.set()
    box.status({"wait_seconds": 30})
    assert box._store.run()["experiments_run"] == 1


def test_under_repeats_fresh_experiments_are_measured_one_at_a_time_in_the_order_they_were_reserved(nutrient_box):
    noisy = """
        def oracle(request, hidden, context):
            return {"growth": int(context.rng().integers(0, 10**9)), "k": context.repeat_index}
        def evaluate(hidden, submission, context):
            return {"effect_error": 0.0}
    """
    schema = {"type": "object", "properties": {"growth": {"type": "integer"}, "k": {"type": "integer"}},
              "required": ["growth", "k"], "additionalProperties": False}
    box = nutrient_box(noisy, reply_seconds=None, config={"repeats": "fresh", "experiment": {"report_schema": schema}})
    release = hold(box, ["A"])
    assert [running(box, nutrients("A")).content["experiment"] for _ in range(3)] == [1, 2, 3]
    release.set()
    until(lambda: box._store.run()["experiments_run"] == 3)
    reports = [box.status({"experiment": n}).content["experiment"]["report"] for n in (1, 2, 3)]
    assert [r["k"] for r in reports] == [0, 1, 2]
    assert len({r["growth"] for r in reports}) == 3


def test_a_running_reply_the_client_never_received_is_replayed_to_its_retry_free(box):
    release = hold(box, ["A"])
    first = running(box, nutrients("A"), client_gone=lambda: True).content
    assert first["experiment"] == 1
    again = running(box, nutrients("A")).content
    assert again["experiment"] == 1 and again["state"] == "running" and again["replayed"] is True
    assert "repeat_of" not in again and box._store.run()["reserved"] == "1"
    release.set()
    box.status({"wait_seconds": 30})
    assert box._store.run()["experiments_run"] == 1


def test_a_request_id_of_a_running_experiment_replays_its_running_reply(box):
    release = hold(box, ["A"])
    running(box, {**nutrients("A"), "request_id": "first-try"})
    again = running(box, {**nutrients("A"), "request_id": "first-try"}).content
    assert again["experiment"] == 1 and again["state"] == "running" and again["replayed"] is True
    release.set()


# --- endings that charge nothing --------------------------------------------------------------------------------

def test_a_slow_experiment_that_faults_is_announced_once_and_listed_as_not_charged(box):
    release = hold(box, ["B"])
    assert running(box, nutrients("B")).content["experiment"] == 1
    release.set()
    content = box.status({"wait_seconds": 30}).content
    assert content["finished"] == [1]
    assert "Experiment 1 ended in a sandbox fault, not your mistake, and was not charged." in content["message"]
    assert "secret-token-731" not in json.dumps(content)
    listed = content["not_charged"]
    assert len(listed) == 1 and listed[0]["experiment"] == 1 and listed[0]["code"] == "server_fault"
    assert listed[0]["fault_id"].startswith("f_")
    assert box._store.run()["spent"] == "0" and box._store.run()["reserved"] == "0"
    one = box.status({"experiment": 1}).content["experiment"]
    assert one["state"] == "faulted"
    # A faulted slow experiment keeps its number; the next one gets the next.
    assert box.run_experiment(nutrients("C")).content["experiment"] == 2


def test_the_lock_stops_running_experiments_uncharged_says_so_and_keeps_a_late_report(box):
    release = hold(box, ["A"])
    running(box, nutrients("A"))
    locked = box.submit({"answer": ZEROS}).content
    assert locked["locked"] is True and locked["receipt"]["stopped_running"] == 1
    assert words.stopped_running_note(1) in locked["message"]
    assert statuses(box) == ["abandoned"]
    assert box._store.run()["reserved"] == "0" and box._store.run()["spent"] == "0"
    release.set()
    until(lambda: box._store.value("SELECT late_report FROM experiments WHERE seq = 1") is not None)
    assert statuses(box) == ["abandoned"] and box._store.run()["experiments_run"] == 0
    record = box.run_record()["experiments"]
    assert record["slow"] == 1 and record["stopped_running"] == 1 and record["late_reports"] == 1
    item = [i for i in box.reasoning_record()["timeline"] if i["kind"] == "abandoned"]
    assert item and item[0]["late_report"] == {"growth": 1}
    one = box.status({"experiment": 1}).content["experiment"]
    assert one["state"] == "stopped"


def test_an_experiment_running_when_the_time_runs_out_ends_with_the_run_uncharged(box, clock):
    release = hold(box, ["A"])
    running(box, nutrients("A"))
    clock.advance(minutes=181)
    release.set()
    until(lambda: box._store.value("SELECT status FROM experiments WHERE seq = 1") == "abandoned")
    assert box._store.run()["spent"] == "0" and box._store.run()["experiments_run"] == 0
    assert box._store.value("SELECT late_report FROM experiments WHERE seq = 1") is not None


def test_closing_the_run_stops_running_experiments(box):
    release = hold(box, ["A"])
    running(box, nutrients("A"))
    box.close("time_limit")
    assert statuses(box) == ["abandoned"] and box._store.run()["reserved"] == "0"
    release.set()


# --- a restart --------------------------------------------------------------------------------------------------

def test_a_reopened_run_faults_answered_slow_rows_and_keeps_pending_ones_running(box, clock):
    rt, run_dir = box.rt, box.run_dir
    hold(box, ["A"])
    assert running(box, nutrients("A")).content["experiment"] == 1
    assert box.run_experiment(nutrients("J")).content["experiment"] == 2
    kill(box)

    again = reopen_run(run_dir, rt, clock=clock)
    try:
        assert recount(again)["statuses"] == ["faulted", "running"]
        content = again.status({}).content
        assert content["finished"] == [1] and [r["experiment"] for r in content["running"]] == [2]
        assert content["not_charged"][0]["experiment"] == 1
        assert again._store.run()["reserved"] == "1"
        out = again.deliver("job-7", {"growth": 9})
        assert out == {"ok": True, "experiment": 2, "status": "charged", "detail": "stored and charged"}
        assert again.status({}).content["finished"] == [2]
    finally:
        kill(again)


# --- pending experiments (14.2) -----------------------------------------------------------------------------

def test_a_pending_experiment_answers_running_at_once_and_is_charged_only_when_its_report_arrives(box):
    content = box.run_experiment(nutrients("J")).content
    assert content["experiment"] == 1 and content["state"] == "running"
    row = box._store.one("SELECT * FROM experiments WHERE seq = 1")
    assert row["reference"] == "job-7" and row["status"] == "running"
    assert box._store.run()["reserved"] == "1" and box._store.run()["spent"] == "0"
    out = box.deliver("job-7", {"growth": 9}, cost="0.5")
    assert out["ok"] is True and out["experiment"] == 1
    done = box.status({}).content
    assert done["finished"] == [1] and done["budget"]["experiments_run"] == 1
    run = box._store.run()
    assert (run["spent"], run["reserved"]) == ("0.5", "0")
    assert box.status({"experiment": 1}).content["experiment"]["report"] == {"growth": 9}
    # Delivered twice: stored and charged once.
    twice = box.deliver("job-7", {"growth": 9})
    assert twice["ok"] is False and box._store.run()["spent"] == "0.5"


def test_a_pending_experiment_without_a_reference_gets_one(box):
    box.run_experiment(nutrients("I"))
    reference = box._store.value("SELECT reference FROM experiments WHERE seq = 1")
    assert reference.startswith("p_")
    assert box.deliver(reference, {"growth": 1})["ok"] is True


@pytest.mark.parametrize("delivery", [
    {"fault": "the cluster job died"},
    {"report": [1, 2]},
    {"report": {"growth": "high"}},
    {"report": {"growth": 1}, "cost": 5},
    {"report": {"growth": 1}, "cost": "NaN"},
])
def test_a_delivered_fault_or_unusable_report_ends_the_pending_experiment_uncharged(box, delivery):
    box.run_experiment(nutrients("J"))
    out = box.deliver("job-7", delivery.get("report"), cost=delivery.get("cost"), fault=delivery.get("fault"))
    assert out["ok"] is False and out["status"] == "faulted"
    content = box.status({}).content
    assert content["finished"] == [1] and content["not_charged"][0]["code"] == "server_fault"
    run = box._store.run()
    assert (run["spent"], run["reserved"], run["experiments_run"]) == ("0", "0", 0)


def test_a_delivery_for_an_unknown_reference_changes_nothing(box):
    out = box.deliver("nobody", {"growth": 1})
    assert out["ok"] is False and out["experiment"] is None and "nobody" in out["detail"]


def test_the_inbox_written_by_broadbox_deliver_is_stored_and_moved_aside_with_its_outcome(box):
    box.run_experiment(nutrients("J"))
    path = write_delivery(box.run_dir, "job-7", report={"growth": 9})
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    until(lambda: not path.exists())                     # the watcher picks it up within a second
    done = json.loads((path.parent / "done" / path.name).read_text())
    assert done["outcome"]["ok"] is True and done["outcome"]["experiment"] == 1
    assert box._store.run()["spent"] == "1"


def test_the_deliver_command_writes_one_delivery_and_refuses_a_folder_without_a_run(box, tmp_path, capsys):
    box.run_experiment(nutrients("J"))
    report = tmp_path / "report.json"
    report.write_text(json.dumps({"growth": 3}))
    assert cli.main(["deliver", str(box.run_dir), "--reference", "job-7", "--report", str(report)]) == 0
    assert len(list((box.run_dir / "host" / "inbox").glob("*.json"))) <= 1
    assert cli.main(["deliver", str(tmp_path), "--reference", "job-7", "--fault", "lost"]) == 1
    assert "holds no run" in capsys.readouterr().out
    report.write_text("[1, 2]")
    assert cli.main(["deliver", str(box.run_dir), "--reference", "job-7", "--report", str(report)]) == 1


# --- the host's state file ----------------------------------------------------------------------------------------

def test_the_state_file_tells_a_runner_what_runs_what_finished_and_when_the_run_ends(box):
    path = box.run_dir / "host" / "state.json"
    state = json.loads(path.read_text())
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    assert state["state"] == "open" and state["running"] == [] and state["closed"] is False
    assert state["ends_at"] is not None and state["wake_message"] is None
    release = hold(box, ["A"])
    running(box, nutrients("A"))
    box.run_experiment(nutrients("J"))
    state = json.loads(path.read_text())
    assert state["running"] == [1, 2] and [p["experiment"] for p in state["pending"]] == [2]
    assert state["state_version"] == 2 and state["pending"][0]["reference"]
    release.set()
    until(lambda: json.loads(path.read_text())["running"] == [2])
    state = json.loads(path.read_text())
    assert state["finished"][0]["experiment"] == 1 and state["finished"][0]["outcome"] == "charged"
    assert state["wake_message"] == words.wake_message(1, 1)
    box.write_notebook({"entry": "Experiment 1 says A adds one."})
    assert box.submit({"answer": ZEROS}).content["locked"] is True
    state = json.loads(path.read_text())
    assert state["handed_in"] is True and state["closed"] is True and state["running"] == []
    assert not (box.run_dir / "lab" / "state.json").exists()
    assert "secret" not in path.read_text()


def test_the_state_file_is_never_in_the_agents_folder(box):
    names = {p.name for p in (box.run_dir / "lab").rglob("*")}
    assert "state.json" not in names and "inbox" not in names


# --- the configuration --------------------------------------------------------------------------------------

def test_max_seconds_above_an_hour_is_accepted_when_the_run_is_long_enough(nutrient_box):
    box = nutrient_box(SANDBOX, config={"experiment": {"max_seconds": 7200}})
    assert box.variant.experiment.max_seconds == Decimal(7200) or box.variant.experiment.max_seconds == 7200


def test_a_kit_strategy_waits_for_a_slow_experiment_and_gets_its_report(box):
    from broadbox.server.strategy_box import StrategyBox

    release = hold(box, ["A"])
    box._reply_seconds = 0
    threading.Timer(0.3, release.set).start()
    out = StrategyBox(box).run_experiment({"nutrients": ["A"]})
    assert out["ok"] is True and out["experiment"] == 1 and out["report"] == {"growth": 1} and out["cost"] == 1
    faulted = StrategyBox(box).run_experiment({"nutrients": ["B"]})
    assert faulted["ok"] is False and faulted["code"] == "server_fault" and faulted["charged"] is False


# --- regressions from the code review of 2026-12-01 ----------------------------------------------------------------

REUSING = """
from broadbox import Pending, Result

def oracle(request, hidden, context):
    n = request["nutrients"]
    if n == ["J"]:
        return Pending("job-J")
    if n == ["H"]:
        return Pending("job-J")          # the creator's queue handed out J's reference again
    if n == ["I"]:
        return Pending()
    return {"growth": len(n)}

def evaluate(hidden, submission, context):
    return {"effect_error": 0.0}
"""


def test_a_pending_reference_another_experiment_already_has_is_a_free_fault(nutrient_box):
    # Before the fix the second experiment silently got a new reference that nothing showed, and a delivery under
    # the creator's reference went to the first experiment.
    box = nutrient_box(REUSING, reply_seconds=None, fault_limit=None)
    assert box.run_experiment(nutrients("J")).content["state"] == "running"
    second = box.run_experiment(nutrients("H")).content
    assert second["ok"] is False and second["code"] == "server_fault"
    rows = box._store.all("SELECT number, status, reference FROM experiments ORDER BY seq")
    assert [(r["status"], r["reference"]) for r in rows][:2] == [("running", "job-J"), ("faulted", None)]
    run = box._store.run()
    assert (run["spent"], run["reserved"]) == ("0", "1")
    state = json.loads(box.state_path.read_text())
    assert state["pending"] == [{"experiment": 1, "reference": "job-J"}]
    assert box.deliver("job-J", {"growth": 5})["experiment"] == 1


def test_the_state_file_lists_each_pending_experiment_with_the_reference_to_deliver_under(nutrient_box):
    box = nutrient_box(REUSING, reply_seconds=None, fault_limit=None)
    box.run_experiment(nutrients("I"))
    state = json.loads(box.state_path.read_text())
    [entry] = state["pending"]
    assert entry["experiment"] == 1 and entry["reference"].startswith("p_")
    assert box.deliver(entry["reference"], {"growth": 1})["ok"] is True


def test_a_delivery_that_arrives_before_its_experiment_waits_in_the_inbox(nutrient_box):
    # An outside job may finish before `oracle` has returned its Pending: the delivery stays in the inbox and is
    # tried again, instead of being filed under done/ as "no experiment has the reference".
    box = nutrient_box(REUSING, reply_seconds=None, fault_limit=None)
    early = write_delivery(box.run_dir, "job-J", report={"growth": 9})
    assert box.process_inbox() == 0 and early.exists()
    box.run_experiment(nutrients("J"))
    until(lambda: not early.exists())                    # the watcher started with the pending experiment
    done = json.loads((early.parent / "done" / early.name).read_text())
    assert done["outcome"]["ok"] is True and done["outcome"]["experiment"] == 1
    assert box._store.value("SELECT status FROM experiments WHERE seq = 1") == "charged"


def test_the_deliver_command_refuses_a_cost_that_is_not_a_number(box, tmp_path, capsys):
    box.run_experiment(nutrients("J"))
    report = tmp_path / "report.json"
    report.write_text(json.dumps({"growth": 3}))
    for cost in ("abc", "NaN", "-1"):
        assert cli.main(["deliver", str(box.run_dir), "--reference", "job-7", "--report", str(report),
                         "--cost", cost]) == 1
        assert "cost" in capsys.readouterr().out
    assert list((box.run_dir / "host" / "inbox").glob("*.json")) == []


CHANGING = """
from broadbox import Result

def oracle(request, hidden, context):
    seen = list(hidden.get("seen", []))
    seen.append(request["nutrients"][0])
    return Result({"growth": len(seen)}, hidden={**hidden, "seen": seen})

def evaluate(hidden, submission, context):
    return {"effect_error": 0.0}
"""


def test_two_slow_first_changes_to_the_world_both_count(nutrient_box):
    # Before the world's first change, experiments are measured side by side. B passed the "did the world change"
    # check, then A changed the world and was charged before B: before the fix B was charged on the old state and
    # A's change was lost. The check now runs under the books lock, so B is measured again on A's state.
    box = nutrient_box(CHANGING, reply_seconds=None, fault_limit=None)
    gates = {"A": threading.Event(), "B": threading.Event()}
    real_oracle = box.rt.oracle

    def oracle(world, request, call, **kw):
        assert gates[request["nutrients"][0]].wait(20)
        return real_oracle(world, request, call, **kw)

    box.rt.oracle = oracle
    real_conclude = box._conclude

    def conclude(job, out, version):
        if job.request["nutrients"] == ["B"] and not gates["A"].is_set():
            gates["A"].set()
            until(lambda: box._store.value("SELECT status FROM experiments WHERE seq = ?", (job.seq - 1,))
                  == "charged")
        return real_conclude(job, out, version)

    box._conclude = conclude
    running(box, nutrients("A"))
    running(box, nutrients("B"))
    gates["B"].set()
    until(lambda: box._store.value("SELECT COUNT(*) FROM experiments WHERE status = 'charged'") == 2)
    assert box._hidden_state["seen"] == ["A", "B"]
    reports = [json.loads(r["report"]) for r in
               box._store.all("SELECT report FROM experiments WHERE status = 'charged' ORDER BY finish_ord")]
    assert reports == [{"growth": 1}, {"growth": 2}]
