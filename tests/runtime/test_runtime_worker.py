import json
import time

import pytest
from runtime_paths import NAMES, NUTRIENT, NUTRIENT_FIXED, RECORDED

from broadbox.runtime import Call, Fault, open_runtime
from broadbox.runtime.backends import WorkerBackend


def _calls(rt, world):
    zeros = {"effects": {n: 0 for n in NAMES}}
    return [rt.oracle(world, {"nutrients": list(r)}).to_dict() for r in ("", "A", "AC", "JIH")] + [
        rt.evaluate(world, zeros).to_dict(), rt.evaluate(world, rt.reference(world).answer).to_dict()]


@pytest.mark.parametrize("folder,seed", [(NUTRIENT, 9), (NUTRIENT_FIXED, None)])
def test_worker_backend_gives_the_same_answers_as_inline(folder, seed):
    inline = open_runtime(folder, backend="inline")
    worker = open_runtime(folder, backend="worker")
    try:
        a, b = _calls(inline, inline.build_world(seed)), _calls(worker, worker.build_world(seed))
    finally:
        worker.close()
    assert a == b


def test_worker_backend_gives_the_same_replay_reports_and_scores_as_inline():
    inline = open_runtime(RECORDED, backend="inline")
    worker = open_runtime(RECORDED, backend="worker")
    try:
        results = []
        for rt in (inline, worker):
            world = rt.build_world()
            results.append([rt.oracle(world, {"compound": "Compound 01", "dose": d}).to_dict()
                            for d in (0.01, 1, 30)] + [rt.evaluate(world, rt.reference(world).answer).to_dict()])
    finally:
        worker.close()
    assert results[0] == results[1]


SLOW = """
import time
def oracle(request, hidden, context):
    if "J" in request["nutrients"]:
        while True:
            time.sleep(0.05)
    return {"growth": 3}
def evaluate(hidden, submission, context):
    return {"effect_error": 0.0}
"""


def _with_limit(make_sandbox, code, seconds=1):
    experiment = json.loads((NUTRIENT_FIXED / "sandbox.json").read_text())["experiment"]
    return make_sandbox(code, config={"experiment": {**experiment, "max_seconds": seconds}})


def test_worker_kills_a_call_at_its_time_limit_and_the_next_call_still_works(make_sandbox):
    rt = open_runtime(_with_limit(make_sandbox, SLOW), backend="worker")
    try:
        world = rt.build_world()
        started = time.monotonic()
        out = rt.oracle(world, {"nutrients": ["J"]})
        took = time.monotonic() - started
        assert isinstance(out, Fault) and out.reason == "timeout"
        assert took < 4
        assert rt.oracle(world, {"nutrients": ["A"]}).report == {"growth": 3}
        assert rt.backend.restarts == 0
    finally:
        rt.close()


COUNTING = """
import os
with open(os.environ["BROADBOX_TEST_IMPORTS"], "a") as f:
    f.write("import\\n")
MODEL = {"loaded": True}
STATE = {"calls": 0}
def oracle(request, hidden, context):
    STATE["calls"] += 1
    print("creator output on standard output")
    return {"growth": STATE["calls"]}
def evaluate(hidden, submission, context):
    return {"effect_error": 0.0}
"""


def test_worker_imports_creator_code_once_and_keeps_nothing_between_calls(make_sandbox, tmp_path, monkeypatch):
    counter = tmp_path / "imports.txt"
    monkeypatch.setenv("BROADBOX_TEST_IMPORTS", str(counter))
    rt = open_runtime(make_sandbox(COUNTING), backend="worker")
    try:
        world = rt.build_world()
        reports = [rt.oracle(world, {"nutrients": []}).report for _ in range(4)]
    finally:
        rt.close()
    assert reports == [{"growth": 1}] * 4  # each call starts from the state left by the import
    assert counter.read_text().count("import") == 1  # the sandbox worker imported sandbox.py once


def test_worker_without_fork_starts_a_fresh_process_per_call(make_sandbox, tmp_path, monkeypatch):
    counter = tmp_path / "imports.txt"
    monkeypatch.setenv("BROADBOX_TEST_IMPORTS", str(counter))
    rt = open_runtime(make_sandbox(COUNTING), backend="worker", no_fork=True)
    try:
        world = rt.build_world()
        assert [rt.oracle(world, {"nutrients": []}).report for _ in range(2)] == [{"growth": 1}] * 2
    finally:
        rt.close()
    assert counter.read_text().count("import") == 3  # once in the worker, once per spawned call


def test_worker_that_dies_is_restarted_for_the_next_call(make_sandbox):
    rt = open_runtime(make_sandbox("""
        import os
        def oracle(request, hidden, context):
            if request["nutrients"] == ["J"]:
                os._exit(3)
            return {"growth": 3}
        def evaluate(hidden, submission, context):
            return {"effect_error": 0.0}
    """), backend="worker")
    try:
        world = rt.build_world()
        out = rt.oracle(world, {"nutrients": ["J"]})
        assert isinstance(out, Fault) and out.reason == "crashed"
        assert rt.oracle(world, {"nutrients": []}).report == {"growth": 3}
    finally:
        rt.close()


def test_worker_lost_when_the_whole_worker_hangs_is_a_fault(make_sandbox, monkeypatch):
    rt = open_runtime(_with_limit(make_sandbox, SLOW), backend="worker")
    monkeypatch.setattr(WorkerBackend, "grace_seconds", 0.5)
    try:
        world = rt.build_world()
        proc = rt.backend._procs["sandbox"]
        proc.proc.kill()
        proc.proc.wait()
        out = rt.oracle(world, {"nutrients": ["A"]}, Call())
        assert out.report == {"growth": 3}
        assert rt.backend.restarts == 1
    finally:
        rt.close()
