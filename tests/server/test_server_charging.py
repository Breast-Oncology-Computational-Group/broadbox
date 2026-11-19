"""Only a stored, valid report is charged (contract 7.3, decision D1; `check` test A6).

For every way a `run_experiment` call can end, the budget before and after, and a recount of the experiment log
that must equal the box server's own numbers.
"""

import threading
from decimal import Decimal

import pytest
from server_helpers import (
    HELD,
    assert_books_balance,
    experiment,
    is_free_refusal,
    kill,
    nutrients,
    recount,
)

from broadbox.server import reopen_run

ORACLE = """
import time
from broadbox import InvalidInput, Pending, Refused, Result

def oracle(request, hidden, context):
    n = request["nutrients"]
    if n == ["A"]:
        raise KeyError("secret-token-731")
    if n == ["B"]:
        raise InvalidInput("secret-token-731")
    if n == ["C"]:
        time.sleep(30)
    if n == ["D"]:
        return [1, 2]
    if n == ["E"]:
        return {"error": "secret-token-731"}
    if n == ["F"]:
        return {"growth": float("nan")}
    if n == ["G"]:
        return Refused([{"field": "request.nutrients", "message": "G cannot be added in this world."}])
    if n == ["H"]:
        return Result({"growth": 1}, cost=5)
    if n == ["I"]:
        return {"growth": 1, "trace": "x" * 5_000_001}
    if n == ["J"]:
        return Pending("job-1")
    if n == ["A", "B"]:
        return Result({"growth": 2}, cost=0.25)
    return {"growth": len(n)}

def evaluate(hidden, submission, context):
    return {"effect_error": 0.0}
"""

PUBLIC = """
def validate_request(request, public, history):
    if len(request["nutrients"]) > 3:
        return [{"field": "request.nutrients", "message": "At most three nutrients go into one medium."}]
    return []
"""

REPORT_SCHEMA = {"type": "object", "properties": {"growth": {"type": "integer"}, "trace": {"type": "string"}},
                 "required": ["growth"], "additionalProperties": False}
CONFIG = {"experiment": {"max_seconds": 1, "report_schema": REPORT_SCHEMA}}

FREE_ENDINGS = {
    # Refused before any measurement
    "no arguments at all": (None, "invalid_request"),
    "arguments that are not an object": ("nutrients A and B", "invalid_request"),
    "a missing request": ({"rationale": "why"}, "invalid_request"),
    "a request of the wrong type": ({"request": 7, "rationale": "why"}, "invalid_request"),
    "a request that is not JSON text": ({"request": "{nutrients: A", "rationale": "why"}, "invalid_request"),
    "a value outside its list": (nutrients("Z"), "invalid_request"),
    "a repeated item": (nutrients("A", "A"), "invalid_request"),
    "an unknown field": ({"request": {"nutrients": [], "replicates": 3}, "rationale": "why"}, "invalid_request"),
    "notes, which this sandbox does not declare": ({**nutrients("D", "E"), "notes": {"guess": 1}}, "invalid_request"),
    "a request file, which this sandbox does not declare": ({**nutrients("D", "E"), "request_file": "r.json"},
                                                            "invalid_request"),
    "a request id that is too long": ({**nutrients("D", "E"), "request_id": "x" * 65}, "invalid_request"),
    "a missing rationale": ({"request": {"nutrients": []}}, "invalid_request"),
    "an empty rationale": ({"request": {"nutrients": []}, "rationale": "   "}, "invalid_request"),
    "a rationale that is too long": ({"request": {"nutrients": []}, "rationale": "x" * 4001}, "invalid_request"),
    "a broken validate_request rule": (nutrients("A", "B", "C", "D"), "invalid_request"),
    "oracle returned Refused": (nutrients("G"), "invalid_request"),
    # Faults
    "oracle raised an exception": (nutrients("A"), "server_fault"),
    "oracle raised InvalidInput": (nutrients("B"), "server_fault"),
    "oracle ran out of time": (nutrients("C"), "server_fault"),
    "oracle returned something that is not an object": (nutrients("D"), "server_fault"),
    "oracle returned an error-shaped object": (nutrients("E"), "server_fault"),
    "oracle returned a number that is not finite": (nutrients("F"), "server_fault"),
    "oracle returned a cost above the quote": (nutrients("H"), "server_fault"),
    "oracle returned a report over the size cap": (nutrients("I"), "server_fault"),
    "oracle returned Pending, which is not built": (nutrients("J"), "server_fault"),
}


@pytest.fixture
def box(nutrient_box):
    return nutrient_box(ORACLE, public_py=PUBLIC, config=CONFIG, fault_limit=None)


@pytest.mark.parametrize("ending", sorted(FREE_ENDINGS))
def test_only_a_stored_valid_report_is_charged(box, ending):
    arguments, code = FREE_ENDINGS[ending]
    assert box.run_experiment(nutrients()).content["experiment"] == 1    # one charged experiment first
    before = box.status({}).content["budget"]
    result = box.run_experiment(arguments)
    opens = "Sandbox fault, not charged. This was not your mistake." if code == "server_fault" else "Refused, not charged."
    content = is_free_refusal(result, code, opens=opens)
    assert "experiment" not in content and "report" not in content and "cost" not in content
    assert content["budget"] == before == box.status({}).content["budget"] == {"experiments_run": 1,
                                                                               "experiments_left": 7}
    counted = assert_books_balance(box)
    assert counted["experiments_run"] == 1 and counted["spent"] == 1
    assert counted["statuses"][-1] in ("refused", "faulted")
    # A free call gets no number: the next charged experiment is number 2.
    assert box.run_experiment(nutrients("D", "E")).content["experiment"] == 2


def test_a_valid_report_is_charged_its_cost_at_the_moment_it_is_stored(box):
    first = box.run_experiment(nutrients())
    assert first.is_error is False
    assert first.content == {"ok": True, "experiment": 1, "cost": 1, "report": {"growth": 0},
                             "files": ["lab/experiments/0001/report.json"],
                             "budget": {"experiments_run": 1, "experiments_left": 7},
                             "time": {"used_min": 0, "left_min": 180}}
    row = box._store.one("SELECT * FROM experiments WHERE number = 1")
    assert (row["status"], row["quote"], row["cost"], row["spent_before"], row["spent_after"]) == \
        ("charged", "1", "1", "0", "1")
    assert_books_balance(box)


def test_an_actual_cost_below_the_quote_is_what_is_charged_as_an_exact_decimal(box):
    result = box.run_experiment(nutrients("A", "B")).content
    assert result["cost"] == 0.25
    assert result["budget"] == {"spent": 0.25, "left": 7.75, "experiments_run": 1, "experiments_left": 7}
    for _ in range(3):
        box.run_experiment(nutrients("A", "B"))                  # free repeats
    assert box._store.run()["spent"] == "0.25" and recount(box)["spent"] == Decimal("0.25")
    assert_books_balance(box)


def test_a_listed_held_out_case_is_refused_free_with_the_code_held_out(recorded_box):
    box = recorded_box()
    result = box.run_experiment(experiment(HELD, 1))
    content = is_free_refusal(result, "held_out")
    assert content["message"] == f"Refused, not charged. {HELD} is held out for evaluation and cannot be measured."
    assert content["problems"] == [{"field": "request.compound",
                                    "rule": "not one of the 10 compounds in held_out_compounds", "got": HELD,
                                    "about": "Compound to measure."}]
    assert content["budget"] == {"experiments_run": 0, "experiments_left": 60}
    assert_books_balance(box)


def test_a_quote_above_the_credits_left_is_refused_free_with_over_budget(box):
    for names in ("", "DE", "DF", "DG", "DH", "DI", "DJ", "EF"):
        assert box.run_experiment(nutrients(*names)).content["ok"]
    assert box.status({}).content["budget"] == {"experiments_run": 8, "experiments_left": 0}
    result = box.run_experiment(nutrients("E", "G"))
    content = is_free_refusal(result, "over_budget")
    assert "costs 1 credit and 0 credits are left" in content["message"]
    assert content["budget"] == {"experiments_run": 8, "experiments_left": 0}
    counted = assert_books_balance(box)
    assert counted["spent"] == 8 == counted["experiments_run"]


def test_a_repeat_is_answered_free_even_when_no_credits_are_left(nutrient_box):
    box = nutrient_box()
    for name in "ABCDEFGH":
        assert box.run_experiment(nutrients(name)).content["ok"]
    repeat = box.run_experiment(nutrients("A")).content
    assert repeat["ok"] and repeat["repeat_of"] == 1 and repeat["cost"] == 0
    assert repeat["budget"] == {"experiments_run": 8, "experiments_left": 0}
    assert_books_balance(box)


def test_the_experiment_limit_refuses_free_with_limit_reached(nutrient_box):
    box = nutrient_box(config={"experiment": {"limit": 2}})
    assert box.run_experiment(nutrients("A")).content["budget"] == {"experiments_run": 1, "experiments_left": 1}
    assert box.run_experiment(nutrients("B")).content["budget"] == {"experiments_run": 2, "experiments_left": 0}
    content = is_free_refusal(box.run_experiment(nutrients("C")), "limit_reached")
    assert content["message"] == "Refused, not charged. This run has made all 2 experiments it may make."
    # Step 3 refuses before step 7, so a repeat is not answered either; its report stays readable in `status`.
    is_free_refusal(box.run_experiment(nutrients("A")), "limit_reached")
    assert box.status({"experiment": 1}).content["experiment"]["report"] == {"growth": 4}
    assert_books_balance(box)


def test_a_run_without_experiments_refuses_run_experiment_free(open_box, make_sandbox):
    box = open_box(make_sandbox(config={"budget": 0}))
    assert "run_experiment" not in box.tools and len(box.tools) == 5
    content = is_free_refusal(box.run_experiment(nutrients("A")), "experiments_closed")
    assert content["budget"] == {"experiments_run": 0, "experiments_left": 0}
    assert_books_balance(box)


def test_the_same_request_under_repeats_same_returns_the_stored_report_free(box):
    first = box.run_experiment(nutrients("D", "E")).content
    again = box.run_experiment({"request": {"nutrients": ["D", "E"]}, "rationale": "A second look."})
    assert again.is_error is False
    assert again.content == {"ok": True, "experiment": 1, "cost": 0, "report": first["report"],
                             "files": first["files"], "repeat_of": 1, "budget": first["budget"],
                             "time": first["time"]}
    counted = assert_books_balance(box)
    assert counted["statuses"] == ["charged", "repeat"] and counted["experiments_run"] == 1
    row = box._store.one("SELECT * FROM experiments WHERE status = 'repeat'")
    assert row["repeat_of"] == 1 and row["replayed"] == 0 and row["rationale"] == "A second look."


def test_a_repeated_request_id_replays_the_stored_result_and_never_charges_twice(box):
    first = box.run_experiment({**nutrients("D", "E"), "request_id": "call-1"}).content
    again = box.run_experiment({**nutrients("D", "E"), "request_id": "call-1"}).content
    assert again["replayed"] is True and again["experiment"] == 1 and again["cost"] == 1
    assert again["budget"] == first["budget"] == {"experiments_run": 1, "experiments_left": 7}
    other = box.run_experiment({**nutrients("D", "F"), "request_id": "call-1"})
    content = is_free_refusal(other, "invalid_request")
    assert content["problems"][0]["field"] == "request_id"
    assert_books_balance(box)


def test_a_request_whose_reply_was_not_delivered_is_replayed_free(nutrient_box):
    box = nutrient_box(config={"repeats": "fresh"})
    first = box.run_experiment(nutrients("A")).content
    box.mark_undelivered(first["experiment"])
    assert box.run_record()["experiments"]["undelivered"] == 1
    again = box.run_experiment(nutrients("A")).content
    assert again["replayed"] is True and again["experiment"] == 1 and again["report"] == first["report"]
    assert again["budget"] == {"experiments_run": 1, "experiments_left": 7}
    assert box.run_record()["experiments"]["undelivered"] == 0
    # The reply has now been delivered, so under `fresh` the next identical request is a new measurement.
    assert box.run_experiment(nutrients("A")).content["experiment"] == 2
    assert_books_balance(box)


def test_an_identical_request_under_repeats_fresh_is_a_new_measurement_and_is_charged(nutrient_box):
    noisy = """
        def oracle(request, hidden, context):
            return {"growth": int(context.rng().integers(0, 10**9)), "k": context.repeat_index}
        def evaluate(hidden, submission, context):
            return {"effect_error": 0.0}
    """
    schema = {"type": "object", "properties": {"growth": {"type": "integer"}, "k": {"type": "integer"}},
              "required": ["growth", "k"], "additionalProperties": False}
    box = nutrient_box(noisy, config={"repeats": "fresh", "experiment": {"report_schema": schema}})
    reports = [box.run_experiment(nutrients("A")).content for _ in range(3)]
    assert [r["experiment"] for r in reports] == [1, 2, 3] and all(r["cost"] == 1 for r in reports)
    assert [r["report"]["k"] for r in reports] == [0, 1, 2]              # the noise count advances per charge
    assert len({r["report"]["growth"] for r in reports}) == 3
    assert "repeat_of" not in reports[1]
    assert_books_balance(box)


def test_a_refused_or_faulted_call_moves_no_noise_count(nutrient_box):
    noisy = """
        def oracle(request, hidden, context):
            draw = int(context.rng().integers(0, 10**9))
            if request["nutrients"] == ["B"]:
                raise RuntimeError("after the draw")
            return {"growth": draw}
        def evaluate(hidden, submission, context):
            return {"effect_error": 0.0}
    """
    box = nutrient_box(noisy, config={"repeats": "fresh"}, fault_limit=None)
    first = box.run_experiment(nutrients("A")).content["report"]["growth"]
    counts = dict(box._counts)
    for _ in range(3):
        assert box.run_experiment(nutrients("B")).content["code"] == "server_fault"
        assert box.run_experiment(nutrients("Z")).content["code"] == "invalid_request"
    assert box._counts == counts and len(counts) == 1
    assert box._store.all("SELECT COUNT(*) AS n FROM noise_counts")[0]["n"] == 1
    assert box.run_experiment(nutrients("A")).content["report"]["growth"] != first
    assert_books_balance(box)


def test_a_platform_failure_before_the_store_and_charge_write_is_a_free_fault(box, monkeypatch):
    def broken(*a, **k):
        raise OSError("disk is gone: secret-token-731")

    monkeypatch.setattr(box.rt, "oracle", broken)
    result = box.run_experiment(nutrients("D"))
    content = is_free_refusal(result, "server_fault", opens="Sandbox fault, not charged. This was not your mistake.")
    assert content["fault_id"] and "secret-token-731" not in result.text and "disk" not in result.text
    assert content["budget"] == {"experiments_run": 0, "experiments_left": 8}
    counted = assert_books_balance(box)
    assert counted["statuses"] == ["abandoned"]
    assert "secret-token-731" in (box.run_dir / "host" / "operator.log").read_text()


def test_a_closed_run_refuses_experiments_free(box):
    box.run_experiment(nutrients())
    box.close("cancelled")
    content = is_free_refusal(box.run_experiment(nutrients("D")), "run_closed")
    assert content["budget"] == {"experiments_run": 1, "experiments_left": 7}
    assert_books_balance(box)


def test_more_than_32_waiting_calls_are_turned_away_as_busy_and_free(nutrient_box):
    slow = """
        import time
        def oracle(request, hidden, context):
            time.sleep(0.4)
            return {"growth": 1}
        def evaluate(hidden, submission, context):
            return {"effect_error": 0.0}
    """
    box = nutrient_box(slow)
    results = []

    def call(i):
        results.append(box.run_experiment(nutrients("A")))

    first = threading.Thread(target=call, args=(0,))
    first.start()
    while box._store.value("SELECT COUNT(*) FROM experiments WHERE status = 'running'") == 0:
        pass
    waiting = [threading.Thread(target=call, args=(i,)) for i in range(1, 41)]
    for t in waiting:
        t.start()
    for t in [first, *waiting]:
        t.join()
    busy = [r for r in results if r.content.get("code") == "busy"]
    assert len(busy) == 8 and len(results) == 41
    for r in busy:
        c = is_free_refusal(r, "busy", opens="Not processed, not charged.")
        assert "More than 32 calls" in c["message"]
    done = [r.content for r in results if r.content["ok"]]
    assert len(done) == 33 and sum(1 for r in done if "repeat_of" not in r) == 1
    counted = assert_books_balance(box)
    assert counted["experiments_run"] == 1


def test_many_threads_at_once_can_never_overspend_the_budget(nutrient_box):
    slow = """
        import time
        def oracle(request, hidden, context):
            time.sleep(0.01)
            return {"growth": len(request["nutrients"])}
        def evaluate(hidden, submission, context):
            return {"effect_error": 0.0}
    """
    box = nutrient_box(slow, config={"repeats": "fresh"})
    results, start = [], threading.Barrier(30)

    def call(i):
        start.wait()
        results.append(box.run_experiment(nutrients(*"ABCDEFGHIJ"[: i % 10])).content)

    threads = [threading.Thread(target=call, args=(i,)) for i in range(30)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    charged = [r for r in results if r["ok"]]
    refused = [r for r in results if not r["ok"]]
    assert len(charged) == 8 and sorted(r["experiment"] for r in charged) == list(range(1, 9))
    assert {r["code"] for r in refused} == {"over_budget"} and len(refused) == 22
    assert all(r["budget"]["experiments_left"] >= 0 for r in results)
    # Results come back in the order of the log, each showing the budget after it.
    assert sorted(r["budget"]["experiments_run"] for r in charged) == list(range(1, 9))
    counted = assert_books_balance(box)
    assert counted["spent"] == 8 and box._store.run()["spent"] == "8"


def test_a_crash_between_the_two_writes_loses_nothing_and_charges_nothing(nutrient_box, clock):
    """Kill the box server after the reserve write and before the store-and-charge write (7.5)."""
    class Killed(BaseException):
        pass

    box = nutrient_box()
    rt, run_dir = box.rt, box.run_dir
    assert box.run_experiment(nutrients("A")).content["experiment"] == 1
    real = rt.oracle

    def dies(*a, **k):
        raise Killed()

    rt.oracle = dies
    with pytest.raises(Killed):
        box.run_experiment(nutrients("B"))
    rt.oracle = real
    run = box._store.run()
    assert (run["spent"], run["reserved"]) == ("1", "1")           # the reservation is still held
    assert recount(box)["statuses"] == ["charged", "running"]
    kill(box)                                                      # the process is gone; nothing was cleaned up

    again = reopen_run(run_dir, rt, clock=clock)
    try:
        assert recount(again)["statuses"] == ["charged", "abandoned"]
        run = again._store.run()
        assert (run["spent"], run["reserved"], run["experiments_run"]) == ("1", "0", 1)
        status = again.status({}).content
        assert status["budget"] == {"experiments_run": 1, "experiments_left": 7} and status["running"] == []
        assert status["recent"][0]["report"] == {"growth": 4}      # the charged experiment was not lost
        # The agent's next call is a fresh call, and it gets the number the lost call would have had.
        fresh = again.run_experiment(nutrients("B")).content
        assert fresh["experiment"] == 2 and fresh["cost"] == 1 and "repeat_of" not in fresh
        assert_books_balance(again)
    finally:
        kill(again)


def test_a_killed_process_leaves_a_run_that_reopens_with_nothing_charged(tmp_path, make_sandbox):
    """The same, with a real process that dies inside `oracle`."""
    import subprocess
    import sys
    import textwrap

    folder = make_sandbox("""
        import os
        def oracle(request, hidden, context):
            if request["nutrients"] == ["B"]:
                os._exit(9)
            return {"growth": 4}
        def evaluate(hidden, submission, context):
            return {"effect_error": 0.0}
    """)
    run_dir = tmp_path / "killed-run"
    script = textwrap.dedent(f"""
        from broadbox.server import open_run
        box = open_run({str(folder)!r}, run_dir={str(run_dir)!r}, backend="inline")
        box.write_notebook({{"entry": "A theory."}})
        print(box.run_experiment({{"request": {{"nutrients": ["A"]}}, "rationale": "first"}}).text, flush=True)
        box.run_experiment({{"request": {{"nutrients": ["B"]}}, "rationale": "this one kills the process"}})
        print("not reached", flush=True)
    """)
    done = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=120)
    assert done.returncode == 9 and "not reached" not in done.stdout and '"experiment":1' in done.stdout

    box = reopen_run(run_dir, backend="inline")
    try:
        assert recount(box)["statuses"] == ["charged", "abandoned"]
        assert box.status({}).content["budget"] == {"experiments_run": 1, "experiments_left": 7}
        assert box.run_experiment(nutrients("C")).content["experiment"] == 2
        assert_books_balance(box)
        lines = (run_dir / "lab" / "experiments.jsonl").read_text().splitlines()
        assert len(lines) == 2 and (run_dir / "lab" / "experiments" / "0001" / "report.json").is_file()
    finally:
        box.shutdown()
