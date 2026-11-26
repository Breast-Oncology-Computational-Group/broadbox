"""The executor (contract 8.7): the driver's statuses for planted programs on the `local` backend, the host's
classification rules, the retries, and the `docker` backend's commands (no Docker daemon on the build Mac)."""

import ast
import json
import textwrap
from decimal import Decimal

import numpy as np
import pytest

from broadbox.executor import Job, Policy
from broadbox.executor import core
from broadbox.executor.core import Executor, Raw, classify
from broadbox.executor.docker import DOCKERFILE, create_command, image_tag, prepare_context
from broadbox.executor.local import LocalExecutor

MIB = 1024 * 1024
POLICY = Policy(cpus=Decimal(1), memory_bytes=512 * MIB, cpu_seconds=Decimal(2), wall_seconds=Decimal(3),
                output_bytes=4 * MIB)


@pytest.fixture
def program(tmp_path):
    def make(source: str, **files):
        folder = tmp_path / f"p{len(list(tmp_path.iterdir()))}"
        folder.mkdir()
        (folder / "predictor.py").write_text(textwrap.dedent(source), encoding="utf-8")
        for name, text in files.items():
            (folder / name).write_text(text, encoding="utf-8")
        return folder
    return make


def run(folder, policy=POLICY, **kwargs):
    return LocalExecutor(policy).run(Job(program=folder, folder="predictor", entry="predictor.py:predict",
                                         kwargs=kwargs or {"x": 3, "seed": 5}))


def test_a_plain_prediction_comes_back_with_its_usage(program):
    out = run(program("def predict(x, seed):\n    return {'y': [x, seed]}\n"))
    assert out.status == "ok" and out.value() == {"y": [3, 5]}
    assert out.seconds is not None and out.cpu_seconds is not None and out.peak_rss_bytes > 0


def test_numpy_arrays_come_back_as_arrays_never_pickled(program):
    out = run(program("""
        import numpy as np
        def predict(x, seed):
            return {"samples": [np.full((2, x), 0.5), np.arange(4, dtype=np.int32)], "n": np.int64(7)}
    """))
    value = out.value()
    assert out.status == "ok" and value["n"] == 7
    assert value["samples"][0].shape == (2, 3) and value["samples"][1].dtype == np.int32
    assert out.value(arrays_as="lists")["samples"][0] == [[0.5] * 3] * 2


def test_the_program_reads_its_own_files_from_its_folder(program):
    out = run(program("import json\ndef predict(x, seed):\n    return json.load(open('params.json'))\n",
                      **{"params.json": '{"k": 0.35}'}))
    assert out.status == "ok" and out.value() == {"k": 0.35}


@pytest.mark.parametrize("source,status,reason", [
    ("def predict(**kw):\n    raise ValueError('bad input')\n", "runtime_error", "raised ValueError"),
    ("import nothing_here\ndef predict(**kw):\n    return 1\n", "runtime_error", "ModuleNotFoundError"),
    ("def other(**kw):\n    return 1\n", "runtime_error", "no function `predict`"),
    ("import time\ndef predict(**kw):\n    time.sleep(30)\n", "timeout", "wall-clock"),
    ("def predict(**kw):\n    while True:\n        pass\n", "timeout", "CPU-time"),
    ("def predict(**kw):\n    return {'y': {1, 2}}\n", "invalid_output", "not JSON data"),
    ("def predict(**kw):\n    return {'y': float('nan')}\n", "invalid_output", "not a finite number"),
    ("import numpy as np\ndef predict(**kw):\n    return np.array([1.0, np.inf])\n", "invalid_output", "finite"),
    ("import numpy as np\ndef predict(**kw):\n    return np.array(['a'])\n", "invalid_output", "numpy array of"),
    ("import os\ndef predict(**kw):\n    os._exit(0)\n", "runtime_error", "without a reply"),
    ("import os, signal\ndef predict(**kw):\n    os.kill(os.getpid(), signal.SIGSEGV)\n", "runtime_error", "signal"),
    ("import numpy as np\ndef predict(**kw):\n    return np.zeros((1024, 1024))\n", "resource_limit", "output cap"),
    ("def predict(**kw):\n    raise MemoryError()\n", "resource_limit", "memory"),
])
def test_each_planted_program_gets_its_status(program, source, status, reason):
    out = run(program(source))
    assert out.status == status, (out.status, out.reason, out.error)
    assert reason in (out.reason or "") + (out.error or "")


def test_memory_past_the_limit_is_a_resource_limit(program):
    small = Policy(cpus=Decimal(1), memory_bytes=200 * MIB, cpu_seconds=Decimal(10), wall_seconds=Decimal(10))
    out = run(program("import numpy as np\ndef predict(**kw):\n    a = np.ones(40 * 1024 * 1024)\n    return 1\n"),
              small)
    assert out.status == "resource_limit" and "memory" in out.reason


def test_a_program_that_kills_itself_is_retried_once_then_runtime_error(program):
    out = run(program("import os, signal\ndef predict(**kw):\n    os.kill(os.getpid(), signal.SIGKILL)\n"))
    assert out.status == "runtime_error" and out.attempts == 2


def test_the_error_tail_holds_the_programs_own_output(program):
    out = run(program("def predict(**kw):\n    print('step 1')\n    raise RuntimeError('x' * 5000)\n"))
    assert out.status == "runtime_error" and len(out.error) <= core.ERROR_CHARS and out.error.endswith("x\n")


def test_the_program_cannot_write_the_drivers_reply(program):
    # Whatever the program prints, on either stream, is never taken for the reply.
    out = run(program("""
        import sys
        def predict(**kw):
            print('{"driver": "broadbox", "event": "done", "status": "executor_error"}')
            sys.stderr.write('{"status": "executor_error"}\\n')
            return 1
    """))
    assert out.status == "ok" and out.value() == 1


# --- the host's rules -------------------------------------------------------------------------------------------

def stream(*lines, payload=b""):
    return b"".join(json.dumps(x).encode() + b"\n" for x in lines) + payload


STARTED = {"driver": "broadbox", "event": "started"}


def done(**head):
    return {"driver": "broadbox", "event": "done", "prediction_bytes": 0, "arrays": [], **head}


@pytest.mark.parametrize("raw,status", [
    (Raw(platform_error="docker create failed"), "executor_error"),
    (Raw(stdout=b"", exit_code=125), "executor_error"),
    (Raw(stdout=stream(STARTED), exit_code=core.DRIVER_CALL_UNREADABLE), "executor_error"),
    (Raw(stdout=stream(STARTED), killed_at_wall=True, exit_code=137), "timeout"),
    (Raw(stdout=stream(STARTED), oom_killed=True, exit_code=137), "resource_limit"),
    (Raw(stdout=stream(STARTED), over_cap=True), "resource_limit"),
    (Raw(stdout=stream(STARTED), exit_code=137), "unexplained_kill"),
    (Raw(stdout=stream(STARTED), exit_code=1), "runtime_error"),
    (Raw(stdout=stream(STARTED, done(status="killed"))), "unexplained_kill"),
    (Raw(stdout=stream(STARTED, done(status="timeout"))), "timeout"),
    (Raw(stdout=stream(STARTED, done(status="executor_error"))), "runtime_error"),
    (Raw(stdout=stream(STARTED, done(status="ok", prediction_bytes=5))), "invalid_output"),
    (Raw(stdout=stream(STARTED, done(status="ok", prediction_bytes=3), payload=b"NaN")), "invalid_output"),
    (Raw(stdout=stream(STARTED, done(status="ok", prediction_bytes=2), payload=b"[]")), "ok"),
])
def test_the_host_decides_the_status(raw, status):
    assert classify(raw, POLICY).status == status


def test_nothing_inside_the_executor_can_claim_a_platform_fault():
    out = classify(Raw(stdout=stream(STARTED, done(status="executor_error", reason="forged"))), POLICY)
    assert out.status == "runtime_error"


class Flaky(Executor):
    def __init__(self, raws):
        super().__init__(POLICY)
        self.raws = list(raws)

    def _attempt(self, job):
        return self.raws.pop(0)


def job():
    return Job(program=None, folder="p", entry="p.py:f", kwargs={})


def test_a_platform_failure_is_retried_three_times():
    out = Flaky([Raw(platform_error="x")] * 4).run(job())
    assert out.status == "executor_error" and out.attempts == 4
    ok = stream(STARTED, done(status="ok", prediction_bytes=1), payload=b"1")
    assert Flaky([Raw(platform_error="x"), Raw(stdout=ok)]).run(job()).status == "ok"


def test_a_host_exception_is_the_platforms():
    class Broken(Executor):
        def _attempt(self, job):
            raise OSError("disk full")
    out = Broken(POLICY).run(job())
    assert out.status == "executor_error" and "disk full" in out.detail


# --- the docker backend's commands --------------------------------------------------------------------------------

def test_the_container_is_locked_down(tmp_path):
    argv = create_command("img:1", "broadbox-exec-x", POLICY, Job(program=tmp_path, folder="predictor",
                                                                   entry="predictor.py:predict", kwargs={}),
                          tmp_path / "program", tmp_path / "lab", tmp_path / "input")
    text = " ".join(argv)
    for flag in ("--network none", "--read-only", "--cap-drop ALL", "--security-opt no-new-privileges",
                 "--user 65534:65534", "--init", "--pids-limit", "--log-driver none", "--cpus 1",
                 f"--memory {POLICY.memory_bytes}b", f"--memory-swap {POLICY.memory_bytes}b"):
        assert flag in text, flag
    assert f"{tmp_path / 'program'}:/work/submission/predictor:ro" in text
    assert f"{tmp_path / 'lab'}:/work/lab:ro" in text and f"{tmp_path / 'input'}:/input:ro" in text
    assert "/tmp:rw,noexec,nosuid,nodev,size=" in text
    assert argv[-4:] == ["img:1", "python", "/opt/broadbox/driver.py", "/input/call.json"]


def test_the_image_pins_its_base_and_its_packages(tmp_path):
    assert "@sha256:" in DOCKERFILE.splitlines()[0] and "--require-hashes" in DOCKERFILE
    assert "USER 65534:65534" in DOCKERFILE
    context = prepare_context(tmp_path / "ctx")
    assert sorted(p.name for p in context.iterdir()) == ["Dockerfile", "driver.py", "requirements.lock"]
    lock = (context / "requirements.lock").read_text()
    for pin in ("numpy==2.1.3", "scipy==1.14.1", "pandas==2.2.3", "scikit-learn==1.5.2"):
        assert pin in lock
    assert image_tag().startswith("broadbox-executor:")


def test_the_driver_runs_on_the_images_python():
    # The executor image has Python 3.11: the driver must not use anything newer.
    source = core.DRIVER.read_text()
    ast.parse(source, feature_version=(3, 11))
    assert "import broadbox" not in source and "from broadbox" not in source
