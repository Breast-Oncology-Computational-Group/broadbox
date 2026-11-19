"""No input of any size or shape makes a tool method take more than a bounded time, and a malformed argument is
always the agent's free, explained refusal, never a `server_fault` (contract 7.2, 7.3).

A 65-byte answer, `{"predictions": {"Compound 03": {"1": 1e1000000}}}` sent as JSON text, used to freeze the
whole process: it was read as an exact decimal and turned into a million-digit integer while holding the
interpreter, so nothing answered, not `status`, not the time limit. Numbers are now bounded where they are
read, and nothing unbounded is ever converted, formatted, hashed or echoed.
"""

import json
import threading
import time
from decimal import Decimal

import pytest
from server_helpers import OPEN, assert_books_balance, experiment, is_free_refusal, recorded_answer

from broadbox.server import reading
from broadbox.server.envelope import plain

TOOLS = ("describe", "status", "write_notebook", "run_experiment", "check_submission", "submit")
REFUSALS = ("invalid_request", "invalid_submission")
EVIL_ANSWER = '{"predictions": {"Compound 03": {"1": 1e%s}}, "claims": "x"}'


def nested(levels, leaf=1, *, as_object=False):
    value = leaf
    for _ in range(levels):
        value = {"a": value} if as_object else [value]
    return value


def pathological_values():
    """One of every kind of value that used to hang, fault or reach a converter unbounded."""
    return {
        "a decimal with a huge exponent": Decimal("1e1000000"),
        "a decimal with a huge negative exponent": Decimal("1e-1000000"),
        "a decimal with ten thousand digits": Decimal("9" * 10_000),
        "an integer of ten thousand digits": 10 ** 10_000,
        "a negative integer of ten thousand digits": -(10 ** 10_000),
        "an integer just past 40 digits": 10 ** 40,
        "NaN": float("nan"),
        "Infinity": float("inf"),
        "minus Infinity": float("-inf"),
        "a decimal NaN": Decimal("NaN"),
        "a decimal Infinity": Decimal("Infinity"),
        "a list nested 5,000 deep": nested(5_000),
        "an object nested 5,000 deep": nested(5_000, as_object=True),
        "a list nested 40 deep": nested(40),
        "a megabyte of text": "x" * 1_000_000,
        "three megabytes of text": "x" * 3_000_000,
        "a megabyte of digits": "9" * 1_000_000,
        "a lone surrogate": "\ud800",
        "a lone surrogate inside text": "Compound 17\udc00",
        "a key that is a lone surrogate": {"\ud800": 1},
        "a megabyte key": {"k" * 1_000_000: 1},
        "a key that is not text": {1: 2},
        "something that is not JSON": {"a": {1, 2}},
        "bytes": b"\x00\x01",
        "a hundred thousand values": [0] * 100_000,
        "a number as text with a huge exponent": "1e999999",
        "a number as text with a tiny exponent": "1e-999999",
        "a number as text with an exponent a decimal cannot hold": "1e99999999999999999999",
    }


def pathological_texts():
    """JSON text an agent may send in place of `request` or `answer`."""
    return {
        "text with an exponent of a million": EVIL_ANSWER % "1000000",
        "text with an exponent of nine hundred million": EVIL_ANSWER % "900000000",
        "text with an exponent a decimal cannot hold": EVIL_ANSWER % "99999999999999999999",
        "text with a negative exponent of a million": EVIL_ANSWER % "-1000000",
        "text with a ten-thousand-digit integer": '{"predictions": {"Compound 03": {"1": %s}}}' % ("9" * 10_000),
        "text with a million-digit integer": '{"compound": "Compound 17", "dose": %s}' % ("9" * 1_000_000),
        "text nested 3,000 lists deep": '{"claims": %s}' % ("[" * 3_000 + "]" * 3_000),
        "text nested 3,000 objects deep": '{"a":' * 3_000 + "1" + "}" * 3_000,
        "text nested 100,000 deep": "[" * 100_000 + "]" * 100_000,
        "text that says NaN": '{"compound": "Compound 17", "dose": NaN}',
        "text that says Infinity": '{"predictions": {"Compound 03": {"1": -Infinity}}}',
        "text with a lone surrogate escape": '{"compound": "\\ud800", "dose": 1}',
        "text with 100 objects nested 30 deep": json.dumps([nested(30, as_object=True)] * 100),
    }


def calls_for(value):
    """Every place of every tool where a value can be sent. Each of these is wrong whatever the value is."""
    answer = recorded_answer()
    return [
        ("describe", value), ("describe", {"section": value}), ("describe", {"section": "task", "more": value}),
        ("status", value), ("status", {"experiment": value}), ("status", {"experiments": {"from": value, "to": value}}),
        ("status", {"notebook": {"from": 1, "to": value}}), ("status", {"experiment": 1, "offset": value}),
        ("write_notebook", value), ("write_notebook", {"entry": {"text": value}}), ("write_notebook", {"entry": [value]}),
        ("run_experiment", value), ("run_experiment", {"request": [value], "rationale": "why"}),
        ("run_experiment", {"request": {"compound": value, "dose": value}, "rationale": "why"}),
        ("run_experiment", {"request": {"compound": OPEN, "dose": value}, "rationale": "why"}),
        ("run_experiment", {"request": {"compound": OPEN, "dose": 1, "extra": value}, "rationale": "why"}),
        ("run_experiment", {"request": {"compound": OPEN, "dose": 3}, "rationale": [value]}),
        ("run_experiment", {"request": {"compound": OPEN, "dose": 3}, "rationale": "why", "request_id": [value]}),
        ("run_experiment", {"compound": OPEN, "dose": value, "rationale": "why"}),
        ("check_submission", value), ("check_submission", {"answer": [value]}),
        ("check_submission", {"answer": {**answer, "predictions": value}}),
        ("check_submission", {"answer": {**answer, "predictions": {**answer["predictions"], "Compound 03": {"1": value}}}}),
        ("check_submission", {"answer": {**answer, "claims": [value]}}),
        ("check_submission", {"answer": {**answer, "more": value}}),
        ("submit", {"answer": {**answer, "predictions": {"Compound 03": {"1": value}}}}),
        ("submit", {"answer": answer, "files": {"x": value}}),
    ]


def calls_for_text(text):
    return [("run_experiment", {"request": text, "rationale": "why"}), ("check_submission", {"answer": text}),
            ("submit", {"answer": text}), ("write_notebook", {"entry": {"note": text}}),
            ("describe", {"section": text}), ("status", {"experiment": text})]


@pytest.fixture
def box(recorded_box):
    server = recorded_box()
    assert server.run_experiment(experiment()).content["experiment"] == 1
    assert server.write_notebook({"entry": "Final account: one measurement; the rest is unresolved."}).content["ok"]
    return server                       # every gate is met, so only the arguments can be wrong


def check_refused_within_a_second(server, label, calls) -> int:
    for tool, arguments in calls:
        started = time.perf_counter()
        result = getattr(server, tool)(arguments)
        elapsed = time.perf_counter() - started
        where = f"{tool} with {label}"
        assert elapsed < 1.0, f"{where} took {elapsed:.2f} s"
        assert result.is_error is True, where
        content = result.content
        assert content["code"] in REFUSALS, f"{where}: {content['code']}"
        assert content["charged"] is False and content["message"].startswith("Refused, not charged."), where
        assert content["problems"], where
        text = result.text
        assert len(text) < 4000, where
        text.encode("utf-8")                                   # what goes on the wire can be written
        assert all(len(p["got"]) <= 80 and len(p["field"]) <= 210 for p in content["problems"]), where
    return len(calls)


def test_a_batch_of_pathological_inputs_through_every_tool_is_refused_within_a_second_each(box):
    done = 0
    for label, value in pathological_values().items():
        done += check_refused_within_a_second(box, label, calls_for(value))
    for label, text in pathological_texts().items():
        done += check_refused_within_a_second(box, label, calls_for_text(text))
    assert done > 800 and {tool for tool, _ in calls_for(0)} == set(TOOLS)
    # Nothing was charged, locked or faulted, and the run is exactly where it was.
    assert box.state == "open" and box.status({}).content["budget"] == {"experiments_run": 1, "experiments_left": 59}
    assert not (box.run_dir / "host" / "operator.log").exists()          # not one `server_fault`
    assert box.refused_calls() and all(r["code"] in REFUSALS for r in box.refused_calls())
    assert_books_balance(box)
    # Everything that was logged can be read back and written out.
    for row in box._store.all("SELECT request, rationale, problems FROM experiments"):
        for cell in row:
            assert cell is None or (len(cell) <= 40_000 and cell.encode("utf-8") is not None)
    box.close("cancelled")
    assert (box.run_dir / "reasoning.md").read_text(encoding="utf-8").startswith("# Reasoning record")


def test_a_65_byte_answer_with_a_huge_exponent_is_refused_at_once_and_explained(box):
    """The reviewer's case, word for word."""
    evil = EVIL_ANSWER % "1000000"
    assert len(evil) == 65
    started = time.perf_counter()
    result = box.check_submission({"answer": evil})
    assert time.perf_counter() - started < 1.0
    content = is_free_refusal(result, "invalid_submission")
    assert content["locked"] is False
    assert content["problems"] == [{
        "field": "predictions.Compound 03.1",
        "rule": "a number written with at most 40 digits, and smaller in size than 1e400",
        "got": "1e+1000000", "about": ""}]


def test_the_rest_of_the_process_keeps_answering_while_pathological_answers_arrive(box):
    """With an exponent of 900,000,000 nothing ever answered again. Another thread polls `status` throughout."""
    stop, gaps = threading.Event(), []

    def poll():
        last = time.perf_counter()
        while not stop.is_set():
            box.status({})
            now = time.perf_counter()
            gaps.append(now - last)
            last = now
            time.sleep(0.01)

    watcher = threading.Thread(target=poll)
    watcher.start()
    try:
        for _ in range(20):
            for exponent in ("1000000", "900000000", "-900000000"):
                for tool in ("check_submission", "submit"):
                    is_free_refusal(getattr(box, tool)({"answer": EVIL_ANSWER % exponent}), "invalid_submission")
                is_free_refusal(box.run_experiment({"request": '{"compound": "Compound 17", "dose": 1e%s}' % exponent,
                                                    "rationale": "why"}), "invalid_request")
    finally:
        stop.set()
        watcher.join()
    assert gaps and max(gaps) < 1.0                 # `status` was never kept waiting
    assert box.state == "open"


@pytest.mark.parametrize("arguments, field, rule", [
    ({"experiment": float("nan")}, "experiment", "a finite number"),
    ({"experiment": float("inf")}, "experiment", "a finite number"),
    ({"experiment": 2 ** 63}, "experiment", "a whole number from 1 to 1000000000"),
    ({"experiment": 2 ** 70}, "experiment", "a whole number from 1 to 1000000000"),
    ({"experiment": -(2 ** 70)}, "experiment", "a whole number from 1 to 1000000000"),
    ({"experiments": {"from": 2 ** 70, "to": 2 ** 70}}, "experiments.from", "a whole number from 1 to 1000000000"),
    ({"notebook": {"from": 1, "to": 2 ** 64}}, "notebook.to", "a whole number from 1 to 1000000000"),
    ({"experiment": 1, "offset": 2 ** 70}, "offset", "a whole number from 0 to 1000000000"),
    ({"experiment": 10 ** 50}, "experiment", "a number written with at most 40 digits, and smaller in size than "
                                             "1e400"),
])
def test_status_with_a_number_it_cannot_use_is_an_explained_refusal_not_a_fault(box, arguments, field, rule):
    content = is_free_refusal(box.status(arguments), "invalid_request")
    first = content["problems"][0]
    assert (first["field"], first["rule"]) == (field, rule)
    assert not (box.run_dir / "host" / "operator.log").exists()


def test_the_largest_number_status_accepts_still_answers(box):
    content = box.status({"experiment": 1_000_000_000, "experiments": {"from": 1, "to": 1_000_000_000}}).content
    assert content["ok"] is True and content["experiment"] is None and len(content["experiments"]) == 1


@pytest.mark.parametrize("tool, code", [("check_submission", "invalid_submission"), ("submit", "invalid_submission"),
                                        ("run_experiment", "invalid_request")])
def test_deeply_nested_json_text_is_an_explained_refusal_not_a_fault(box, tool, code):
    deep = '{"a":' * 3_000 + "1" + "}" * 3_000
    arguments = {"request": deep, "rationale": "why"} if tool == "run_experiment" else {"answer": deep}
    content = is_free_refusal(getattr(box, tool)(arguments), code)
    assert content["problems"][0]["rule"] == "values nested at most 32 levels deep"
    assert not (box.run_dir / "host" / "operator.log").exists()


def test_the_time_of_a_call_grows_no_faster_than_what_was_sent(nutrient_box):
    """A list that must hold different items, sent with thousands of objects in it: comparing every pair, as the
    schema library does for items it cannot sort, took minutes. One pass now, also at the size limit."""
    box = nutrient_box()
    for items in ([{"n": i} for i in range(9_000)], [{"n": 1}] * 9_000, [["A"], {"n": 1}, 2] * 3_000):
        started = time.perf_counter()
        content = is_free_refusal(box.run_experiment({"request": {"nutrients": items}, "rationale": "why"}),
                                  "invalid_request")
        assert time.perf_counter() - started < 3.0
        assert content["problems_total"] >= 9_000
    stored = box._store.one("SELECT problems FROM experiments ORDER BY seq DESC LIMIT 1")["problems"]
    assert len(json.loads(stored)) == 101 and len(stored) < 40_000     # the log keeps a bounded part of them
    assert "more problems, not stored" in stored


def test_values_at_the_bounds_are_still_read(box):
    """The bounds refuse nothing an agent has a reason to send."""
    assert box.check_submission({"answer": json.dumps(recorded_answer())}).content["ok"] is True
    answer = recorded_answer()
    answer["predictions"]["Compound 03"]["1"] = "0.5000000000000000000000000000000000000000"    # 41 characters
    assert box.check_submission({"answer": answer}).content["ok"] is True
    assert box.run_experiment({"request": {"compound": OPEN, "dose": "3e0"}, "rationale": "why"}).content["ok"]
    assert reading.check_bounds({"a": nested(30), "n": 10 ** 39, "x": Decimal("1e400"), "t": "é" * 1000}) == []
    assert reading.check_bounds(nested(32)) == [] and reading.check_bounds(nested(33)) != []


def test_a_number_is_never_turned_into_an_unbounded_integer():
    started = time.perf_counter()
    assert plain(Decimal("1e1000000")) is None and plain(Decimal("-1e900000000")) is None
    assert plain(Decimal("1e-1000000")) == 0.0 and plain(Decimal("NaN")) is None
    assert plain({"a": [Decimal("60"), Decimal("0.25"), Decimal("1e30")]}) == {"a": [60, 0.25, 10 ** 30]}
    assert reading.preview(10 ** 100_000) == "a whole number of about 100001 digits"
    assert reading.preview(Decimal("1e1000000")) == "1e+1000000"
    assert reading.preview({"k": ["x" * 10_000_000, nested(100_000)]}, 30) == '{"k":["' + "x" * 23
    assert reading.number_in_text("1e999999") is None and reading.number_in_text("9" * 1_000_000) is None
    assert reading.number_in_text("0.25") == Decimal("0.25")
    assert time.perf_counter() - started < 1.0
