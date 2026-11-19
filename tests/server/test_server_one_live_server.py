"""A run has exactly one live box server, so two of them can never charge the same budget (contract 7.3, 7.5).

The run's queue, its caches and its judgement of which `running` row is stale live in one process. A second box
server on the same run folder used to treat the first one's experiment as abandoned, release its reservation and
charge past the budget. Now the run folder is locked for a box server's whole lifetime, a stale reservation is
released only when a run is reopened under that lock, and write 2 refuses any charge that does not fit.
"""

import subprocess
import sys
import textwrap
import threading

import pytest
from server_helpers import NUTRIENT_FIXED, assert_books_balance, is_free_refusal, kill, nutrients, recount

from broadbox.server import RunOpenError, open_run, reopen_run

SLOW = """
import time
def oracle(request, hidden, context):
    time.sleep(0.6)
    return {"growth": len(request["nutrients"])}
def evaluate(hidden, submission, context):
    return {"effect_error": 0.0}
"""


def running(box) -> int:
    return box._store.value("SELECT COUNT(*) FROM experiments WHERE status = 'running'")


def wait_until_running(box) -> None:
    while running(box) == 0:
        pass


def test_a_run_that_is_being_served_cannot_be_reopened_or_opened_again(nutrient_box):
    box = nutrient_box()
    for attempt in (lambda: reopen_run(box.run_dir, box.rt), lambda: reopen_run(box.run_dir, backend="inline"),
                    lambda: open_run(NUTRIENT_FIXED, run_dir=box.run_dir, backend="inline")):
        with pytest.raises(RunOpenError) as refused:
            attempt()
        message = str(refused.value)
        assert message.startswith("Another box server is serving the run in")
        assert "A run has one live box server at a time" in message and "Stop that one first" in message
    assert box.run_experiment(nutrients("A")).content["experiment"] == 1    # the first one is untouched
    assert_books_balance(box)


def test_the_run_can_be_reopened_once_its_box_server_has_shut_down(nutrient_box, clock):
    box = nutrient_box()
    box.run_experiment(nutrients("A"))
    run_dir = box.run_dir
    box.shutdown()
    again = reopen_run(run_dir, backend="inline", clock=clock)
    try:
        assert again.run_experiment(nutrients("B")).content["experiment"] == 2
        with pytest.raises(RunOpenError):
            reopen_run(run_dir, backend="inline")
    finally:
        again.shutdown()


def test_a_second_box_server_cannot_overspend_the_budget_while_an_experiment_is_running(nutrient_box):
    """The reviewer's case: budget 1, one slow experiment in flight, and a second box server opened on the run
    to send another. It used to end with spent 2 of 1."""
    box = nutrient_box(SLOW, config={"budget": 1})
    out = []
    first = threading.Thread(target=lambda: out.append(box.run_experiment(nutrients("A")).content))
    first.start()
    wait_until_running(box)
    with pytest.raises(RunOpenError, match="one live box server"):
        reopen_run(box.run_dir, box.rt)
    first.join()
    assert out[0]["ok"] and out[0]["experiment"] == 1
    run = box._store.run()
    assert (run["budget"], run["spent"], run["reserved"], run["experiments_run"]) == ("1", "1", "0", 1)
    is_free_refusal(box.run_experiment(nutrients("B")), "over_budget")
    assert recount(box)["statuses"] == ["charged", "refused"]
    assert_books_balance(box)


def test_another_process_cannot_reopen_a_run_that_is_being_served(nutrient_box):
    box = nutrient_box()
    script = textwrap.dedent(f"""
        from broadbox.server import RunOpenError, reopen_run
        try:
            reopen_run({str(box.run_dir)!r}, backend="inline")
        except RunOpenError as e:
            print("REFUSED:", e)
            raise SystemExit(3)
        print("OPENED")
    """)
    done = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=120, check=False)
    assert done.returncode == 3 and "OPENED" not in done.stdout
    assert "REFUSED: Another box server is serving the run" in done.stdout
    assert str(__import__("os").getpid()) in done.stdout            # the message says which process holds it


def test_the_operating_system_releases_the_lock_when_the_process_dies(tmp_path, make_sandbox):
    folder = make_sandbox()
    run_dir = tmp_path / "died"
    script = textwrap.dedent(f"""
        import os
        from broadbox.server import open_run
        box = open_run({str(folder)!r}, run_dir={str(run_dir)!r}, backend="inline")
        box.write_notebook({{"entry": "A theory."}})
        print(box.run_experiment({{"request": {{"nutrients": ["A"]}}, "rationale": "first"}}).text, flush=True)
        os._exit(7)        # no shutdown: the lock is left to the operating system
    """)
    done = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=120, check=False)
    assert done.returncode == 7 and '"experiment":1' in done.stdout
    box = reopen_run(run_dir, backend="inline")
    try:
        assert box.run_experiment(nutrients("B")).content["experiment"] == 2
        assert_books_balance(box)
    finally:
        box.shutdown()


def test_a_reservation_is_never_released_while_its_experiment_is_running(nutrient_box):
    """Stale reservations are released only when a run is reopened under the lock. `recover()` on a live box
    server waits its turn in the queue, finds nothing stale and releases nothing."""
    box = nutrient_box(SLOW, config={"repeats": "fresh"})
    out = []
    first = threading.Thread(target=lambda: out.append(box.run_experiment(nutrients("A")).content))
    first.start()
    wait_until_running(box)
    second = threading.Thread(target=lambda: out.append(box.run_experiment(nutrients("B")).content))
    second.start()                                    # a second call arrives while the first is measured
    assert box._store.run()["reserved"] == "1" and running(box) == 1
    assert box.recover() == 0                          # waited for both calls; nothing was stale
    first.join()
    second.join()
    assert sorted(r["experiment"] for r in out) == [1, 2]
    assert recount(box)["statuses"] == ["charged", "charged"]      # none abandoned
    assert_books_balance(box)


def test_a_stale_reservation_is_released_when_the_run_is_reopened_under_the_lock(nutrient_box, clock):
    class Killed(BaseException):
        pass

    box = nutrient_box()
    rt, run_dir = box.rt, box.run_dir
    box.run_experiment(nutrients("A"))
    real = rt.oracle

    def dies(*a, **k):
        raise Killed()

    rt.oracle = dies
    with pytest.raises(Killed):
        box.run_experiment(nutrients("B"))
    rt.oracle = real
    # While this box server lives, nothing judges the row stale: the reservation is held.
    assert box.status({}).content["budget"] == {"experiments_run": 1, "experiments_left": 6}
    assert recount(box)["statuses"] == ["charged", "running"]
    kill(box)
    again = reopen_run(run_dir, rt, clock=clock)
    try:
        assert recount(again)["statuses"] == ["charged", "abandoned"]
        assert again.status({}).content["budget"] == {"experiments_run": 1, "experiments_left": 7}
        assert_books_balance(again)
    finally:
        kill(again)


def tamper_during_the_oracle(box, statements):
    """Run SQL against the run's database while an experiment is being measured, as a second writer would."""
    real = box.rt.oracle

    def oracle(*a, **k):
        with box._store.tx() as db:
            for sql in statements:
                db.execute(sql)
        return real(*a, **k)

    box.rt.oracle = oracle
    return real


@pytest.mark.parametrize("statements, why", [
    (["UPDATE experiments SET status = 'abandoned' WHERE status = 'running'", "UPDATE run SET reserved = '0'"],
     "the row's reservation was released underneath it"),
    (["UPDATE run SET spent = budget"], "the charge would take spent plus reserved above the budget"),
    (["UPDATE run SET reserved = '0'"], "the reservation is gone from the books"),
])
def test_write_2_never_commits_a_charge_that_does_not_fit_the_budget(nutrient_box, statements, why):
    box = nutrient_box(config={"repeats": "fresh"})
    assert box.run_experiment(nutrients("A")).content["experiment"] == 1
    real = tamper_during_the_oracle(box, statements)
    result = box.run_experiment(nutrients("B"))
    box.rt.oracle = real
    content = is_free_refusal(result, "server_fault", opens="Sandbox fault, not charged. This was not your mistake.")
    assert "experiment" not in content and "report" not in content, why
    run = box._store.run()
    charged = box._store.all("SELECT number, cost FROM experiments WHERE status = 'charged'")
    assert [tuple(r) for r in charged] == [(1, "1")], why                 # no second charge was committed
    assert run["experiments_run"] == 1
    assert "write 2 refused" in (box.run_dir / "host" / "operator.log").read_text()
    # The books were never taken past the budget by the box server.
    assert float(run["spent"]) + float(run["reserved"]) <= float(run["budget"])


def test_a_box_server_failure_between_the_writes_gives_back_only_its_own_reservation(nutrient_box, monkeypatch):
    box = nutrient_box()

    def broken(*a, **k):
        raise OSError("disk is gone")

    monkeypatch.setattr(box.rt, "oracle", broken)
    is_free_refusal(box.run_experiment(nutrients("A")), "server_fault",
                    opens="Sandbox fault, not charged. This was not your mistake.")
    assert recount(box)["statuses"] == ["abandoned"] and box._store.run()["reserved"] == "0"
    assert_books_balance(box)
