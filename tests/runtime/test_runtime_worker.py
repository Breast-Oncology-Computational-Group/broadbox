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


SLEEPY = """
import time
def oracle(request, hidden, context):
    time.sleep(1)
    return {"growth": len(request["nutrients"])}
def evaluate(hidden, submission, context):
    return {"effect_error": 0.0}
"""


def test_the_forking_worker_runs_calls_side_by_side(make_sandbox):
    # Slow experiments (decision D24) are measured at the same time: three calls of a second each, side by side.
    import threading

    rt = open_runtime(make_sandbox(SLEEPY), backend="worker")
    try:
        world = rt.build_world()
        rt.oracle(world, {"nutrients": []})              # the worker is up before the clock starts
        out = {}

        def ask(n):
            out[n] = rt.oracle(world, {"nutrients": list("ABC"[:n])}).report

        threads = [threading.Thread(target=ask, args=(n,)) for n in (1, 2, 3)]
        started = time.monotonic()
        for t in threads:
            t.start()
        for t in threads:
            t.join(30)
        took = time.monotonic() - started
    finally:
        rt.close()
    assert out == {1: {"growth": 1}, 2: {"growth": 2}, 3: {"growth": 3}}
    assert took < 2.5


def test_with_a_gpu_the_worker_runs_calls_in_its_own_process_and_keeps_memory_between_them(make_sandbox, tmp_path,
                                                                                           monkeypatch):
    # A CUDA context does not survive a fork, so with `gpus` the sandbox channel runs each call in the worker's own
    # process (`--in-process`): a model loaded once stays loaded, and what a call leaves in memory stays too.
    counter = tmp_path / "imports.txt"
    monkeypatch.setenv("BROADBOX_TEST_IMPORTS", str(counter))
    rt = open_runtime(make_sandbox(COUNTING), backend="worker", gpus="all")
    try:
        assert rt.backend.worker_flags("sandbox") == ["--in-process"]
        assert rt.backend.worker_flags("public") == []
        world = rt.build_world()
        reports = [rt.oracle(world, {"nutrients": []}).report for _ in range(3)]
    finally:
        rt.close()
    assert reports == [{"growth": 1}, {"growth": 2}, {"growth": 3}]
    assert counter.read_text().count("import") == 1


def test_an_in_process_call_past_its_limit_is_a_timeout_and_the_next_call_gets_a_fresh_worker(make_sandbox):
    rt = open_runtime(_with_limit(make_sandbox, SLOW), backend="worker", gpus="all")
    try:
        world = rt.build_world()
        assert rt.oracle(world, {"nutrients": ["A"]}).report == {"growth": 3}
        started = time.monotonic()
        out = rt.oracle(world, {"nutrients": ["J"]})
        assert isinstance(out, Fault) and out.reason == "timeout" and time.monotonic() - started < 4
        assert rt.oracle(world, {"nutrients": ["A"]}).report == {"growth": 3}
        assert rt.backend.restarts == 1
    finally:
        rt.close()


def test_the_worker_flags_are_exclusive_and_hello_says_the_mode(make_sandbox):
    import subprocess
    import sys

    folder = make_sandbox(SLEEPY)
    base = [sys.executable, "-m", "broadbox.runtime.worker", "--sandbox", str(folder), "--role", "sandbox",
            "--access", "experiment"]
    both = subprocess.run(base + ["--no-fork", "--in-process"], capture_output=True, text=True, timeout=60)
    assert both.returncode != 0
    for flags, mode in (([], "fork"), (["--no-fork"], "spawn"), (["--in-process"], "in_process")):
        backend = WorkerBackend(folder, no_fork=flags == ["--no-fork"], gpus="all" if "--in-process" in flags else None)
        try:
            assert backend.hello("sandbox")["mode"] == mode
        finally:
            backend.close()


# --- regressions from the code review of 2026-12-01 ----------------------------------------------------------------

def test_with_a_gpu_calls_that_arrive_together_run_one_at_a_time_each_with_its_whole_limit(make_sandbox):
    # The in-process worker runs one call at a time. Before the fix the calls waited inside the worker with their
    # clocks running: the second passed its limit while running, the worker exited and the third was lost.
    import threading

    experiment = json.loads((NUTRIENT_FIXED / "sandbox.json").read_text())["experiment"]
    folder = make_sandbox(SLEEPY, config={"experiment": {**experiment, "max_seconds": 1.6}})
    rt = open_runtime(folder, backend="worker", gpus="all")
    try:
        world = rt.build_world()
        rt.oracle(world, {"nutrients": []})
        out = {}

        def ask(n):
            r = rt.oracle(world, {"nutrients": list("ABC"[:n])})
            out[n] = r.reason if isinstance(r, Fault) else r.report

        threads = [threading.Thread(target=ask, args=(n,)) for n in (1, 2, 3)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(30)
        restarts = rt.backend.restarts
    finally:
        rt.close()
    assert out == {1: {"growth": 1}, 2: {"growth": 2}, 3: {"growth": 3}}
    assert restarts == 0


SLOW_IMPORT = """
import time
time.sleep(2.5)   # a model loaded at import
def oracle(request, hidden, context):
    if "J" in request["nutrients"]:
        while True:
            time.sleep(0.05)
    return {"growth": 3}
def evaluate(hidden, submission, context):
    return {"effect_error": 0.0}
"""


def test_a_replacement_gpu_worker_loads_the_sandbox_before_its_first_call_is_timed(make_sandbox, monkeypatch):
    # Before the fix the replacement worker was started without `hello`, so loading the model counted against the
    # next call's limit: every call after a timeout was answered `worker_lost`.
    monkeypatch.setattr(WorkerBackend, "grace_seconds", 0.5)
    rt = open_runtime(_with_limit(make_sandbox, SLOW_IMPORT), backend="worker", gpus="all")
    try:
        world = rt.build_world()
        assert rt.oracle(world, {"nutrients": ["A"]}).report == {"growth": 3}
        out = rt.oracle(world, {"nutrients": ["J"]})
        assert isinstance(out, Fault) and out.reason == "timeout"
        assert rt.oracle(world, {"nutrients": ["A"]}).report == {"growth": 3}
        assert rt.oracle(world, {"nutrients": ["A"]}).report == {"growth": 3}
        assert rt.backend.restarts == 1
    finally:
        rt.close()


def test_the_worker_startup_time_is_configurable(tmp_path, monkeypatch):
    monkeypatch.delenv("BROADBOX_STARTUP_SECONDS", raising=False)
    assert WorkerBackend(tmp_path).startup_seconds == 60
    assert WorkerBackend(tmp_path, startup_seconds=600).startup_seconds == 600
    monkeypatch.setenv("BROADBOX_STARTUP_SECONDS", "900")
    assert WorkerBackend(tmp_path).startup_seconds == 900


AT_THE_DEADLINE = """
import time
def oracle(request, hidden, context):
    time.sleep(0.5)
    return {"growth": 3}
def evaluate(hidden, submission, context):
    return {"effect_error": 0.0}
"""


def test_an_in_process_call_that_ends_at_its_deadline_is_answered_once(make_sandbox):
    # A call finishing just as its limit passes was answered twice before the fix (its report, then a timeout), and
    # the worker exited under the next call, which came back `worker_lost`.
    rt = open_runtime(_with_limit(make_sandbox, AT_THE_DEADLINE, seconds=0.5), backend="worker", gpus="all")
    try:
        world = rt.build_world()
        outcomes = []
        for _ in range(12):
            r = rt.oracle(world, {"nutrients": ["A"]})
            outcomes.append(r.reason if isinstance(r, Fault) else "report")
    finally:
        rt.close()
    assert "worker_lost" not in outcomes
    assert set(outcomes) <= {"report", "timeout"}
