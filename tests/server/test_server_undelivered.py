"""A retried call is not run again and not charged again when its first reply was not delivered (contract 7.8,
case 3), also when the retry is already waiting in the run's queue.

Under `repeats: fresh` an identical request is a new measurement, so a client that gives up on a slow experiment
and sends it again at once used to be charged twice: the transport could only say the reply was undelivered
after the queue had moved on to the retry. Now the transport flags the call while it is still running, and the
box server records the result as undelivered at step 13, before it lets go of the queue.
"""

import threading

from server_helpers import assert_books_balance, nutrients

SLOW_FRESH = """
import time
def oracle(request, hidden, context):
    time.sleep(0.5)
    return {"growth": int(context.rng().integers(0, 10**9))}
def evaluate(hidden, submission, context):
    return {"effect_error": 0.0}
"""


def fresh_box(nutrient_box):
    return nutrient_box(SLOW_FRESH, config={"repeats": "fresh"})


def wait_until_running(box) -> None:
    while box._store.value("SELECT COUNT(*) FROM experiments WHERE status = 'running'") == 0:
        pass


def test_a_dropped_clients_immediate_retry_is_replayed_and_not_charged_twice(nutrient_box):
    box = fresh_box(nutrient_box)
    gone = threading.Event()
    out = {}

    def first():
        out["first"] = box.run_experiment(nutrients("A", "B"), client_gone=gone.is_set).content

    def retry():
        out["retry"] = box.run_experiment(nutrients("A", "B")).content

    a = threading.Thread(target=first)
    a.start()
    wait_until_running(box)
    gone.set()                                   # the client gives up while the experiment is still measured ...
    b = threading.Thread(target=retry)
    b.start()                                    # ... and sends the identical request again at once
    a.join()
    b.join()
    assert out["first"]["experiment"] == 1 and out["first"]["cost"] == 1
    assert out["retry"]["replayed"] is True and out["retry"]["experiment"] == 1
    assert out["retry"]["report"] == out["first"]["report"]
    assert out["retry"]["budget"] == {"experiments_run": 1, "experiments_left": 7}
    rows = box._store.all("SELECT status, replayed, delivered FROM experiments ORDER BY seq")
    assert [tuple(r) for r in rows] == [("charged", 0, 1), ("repeat", 1, 1)]
    assert box.run_record()["experiments"] == {**box.run_record()["experiments"], "charged": 1, "repeats": 1,
                                               "undelivered": 0, "credits_spent": "1"}
    # The result has now reached the client, so the next identical request is a new measurement again.
    third = box.run_experiment(nutrients("A", "B")).content
    assert third["experiment"] == 2 and "replayed" not in third and third["report"] != out["first"]["report"]
    assert_books_balance(box)


def test_the_flag_is_asked_once_at_delivery_and_a_client_that_stayed_is_not_marked(nutrient_box):
    box = fresh_box(nutrient_box)
    asked = []

    def still_here():
        asked.append(box._store.one("SELECT status FROM experiments ORDER BY seq DESC LIMIT 1")["status"])
        return False

    assert box.run_experiment(nutrients("A"), client_gone=still_here).content["experiment"] == 1
    assert asked == ["charged"]                  # asked after write 2, at step 13
    assert box.run_record()["experiments"]["undelivered"] == 0
    assert box.run_experiment(nutrients("A")).content["experiment"] == 2          # fresh: a new measurement


def test_a_refusal_or_a_fault_is_never_marked_undelivered(nutrient_box):
    box = fresh_box(nutrient_box)
    for arguments in (nutrients("Z"), {"request": {"nutrients": ["A"]}}):
        assert box.run_experiment(arguments, client_gone=lambda: True).content["ok"] is False
    assert box.run_record()["experiments"]["undelivered"] == 0
    assert box._store.value("SELECT COUNT(*) FROM experiments WHERE delivered = 0") == 0


def test_a_replay_to_a_client_that_has_left_too_stays_undelivered(nutrient_box):
    box = fresh_box(nutrient_box)
    first = box.run_experiment(nutrients("A"), client_gone=lambda: True).content
    assert box.run_record()["experiments"]["undelivered"] == 1
    again = box.run_experiment(nutrients("A"), client_gone=lambda: True).content       # this client leaves too
    assert again["replayed"] is True and box.run_record()["experiments"]["undelivered"] == 1
    last = box.run_experiment(nutrients("A")).content                                  # this one stays
    assert last["replayed"] is True and last["experiment"] == first["experiment"] == 1
    assert box.run_record()["experiments"]["undelivered"] == 0 and box.run_record()["experiments"]["charged"] == 1


def test_a_transport_whose_flag_fails_never_fails_the_call(nutrient_box):
    box = fresh_box(nutrient_box)

    def broken():
        raise RuntimeError("the transport's own bookkeeping failed")

    result = box.run_experiment(nutrients("A"), client_gone=broken)
    assert result.is_error is False and result.content["experiment"] == 1
    assert box.run_record()["experiments"]["undelivered"] == 0


def test_a_request_id_still_replays_whatever_the_delivery_flag_says(nutrient_box):
    box = fresh_box(nutrient_box)
    first = box.run_experiment({**nutrients("A"), "request_id": "call-1"}).content
    again = box.run_experiment({**nutrients("A"), "request_id": "call-1"}).content
    assert again["replayed"] is True and again["experiment"] == first["experiment"] == 1
    assert box.run_record()["experiments"]["charged"] == 1
