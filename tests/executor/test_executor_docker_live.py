"""The `docker` executor against a real Docker daemon (contract 8.7): the image, the statuses of the planted
programs, and what a program can reach. Skipped where no daemon answers (the build Mac); run on a Linux host
with `uv run pytest tests/executor/test_executor_docker_live.py`. The first run builds the executor image."""

import json
import subprocess
import tempfile
import textwrap
from decimal import Decimal
from pathlib import Path

import pytest

from broadbox.executor import Job, Policy
from broadbox.executor.docker import DockerExecutor, build_command, image_tag, prepare_context


def _daemon() -> bool:
    try:
        return subprocess.run(["docker", "info"], capture_output=True, timeout=20).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


pytestmark = pytest.mark.skipif(not _daemon(), reason="no Docker daemon")
MIB = 1024 * 1024
POLICY = Policy(cpus=Decimal(1), memory_bytes=256 * MIB, cpu_seconds=Decimal(3), wall_seconds=Decimal(5),
                output_bytes=8 * MIB, tmp_bytes=32 * MIB)


@pytest.fixture(scope="module")
def image():
    tag = image_tag()
    if subprocess.run(["docker", "image", "inspect", tag], capture_output=True).returncode != 0:
        with tempfile.TemporaryDirectory() as tmp:
            built = subprocess.run(build_command(prepare_context(Path(tmp) / "ctx"), tag), capture_output=True,
                                   text=True, timeout=1800)
            assert built.returncode == 0, built.stdout[-2000:] + built.stderr[-2000:]
    return tag


@pytest.fixture
def run(image, tmp_path):
    lab = tmp_path / "lab"
    (lab / "experiments" / "0001").mkdir(parents=True)
    (lab / "experiments" / "0001" / "report.json").write_text('{"readings": [1.0]}')
    for p in [lab, *lab.rglob("*")]:
        p.chmod(0o755 if p.is_dir() else 0o644)

    def go(source, policy=POLICY, **kwargs):
        folder = tmp_path / f"p{len(list(tmp_path.glob('p*')))}"
        folder.mkdir()
        (folder / "predictor.py").write_text(textwrap.dedent(source), encoding="utf-8")
        return DockerExecutor(policy, image=image).run(
            Job(program=folder, folder="predictor", entry="predictor.py:predict", kwargs=kwargs or {"x": 2},
                lab=lab))
    return go


def test_the_image_is_recorded_by_id_and_architecture(image):
    ident = DockerExecutor(POLICY, image=image).describe()
    assert ident["image_id"].startswith("sha256:") and ident["architecture"] and ident["isolation"] == "container"


def test_a_prediction_with_arrays_comes_back(run):
    out = run("""
        import numpy as np, scipy, pandas, sklearn
        def predict(x):
            return {"samples": np.ones((3, x)), "versions": [np.__version__, scipy.__version__, pandas.__version__,
                                                             sklearn.__version__]}
    """)
    assert out.status == "ok", (out.reason, out.error, out.detail)
    value = out.value()
    assert value["samples"].shape == (3, 2) and value["versions"] == ["2.1.3", "1.14.1", "2.2.3", "1.5.2"]


@pytest.mark.parametrize("source,status", [
    ("def predict(**kw):\n    raise ValueError('no')\n", "runtime_error"),
    ("import time\ndef predict(**kw):\n    time.sleep(60)\n", "timeout"),
    ("def predict(**kw):\n    while True:\n        pass\n", "timeout"),
    ("def predict(**kw):\n    return {'y': {1}}\n", "invalid_output"),
    ("import numpy as np\ndef predict(**kw):\n    return np.ones((2048, 1024))\n", "resource_limit"),
])
def test_each_planted_program_gets_its_status(run, source, status):
    out = run(source)
    assert out.status == status, (out.status, out.reason, out.error, out.detail)


def test_memory_past_the_limit_is_a_resource_limit(run):
    out = run("import numpy as np\ndef predict(**kw):\n    a = np.ones(64 * 1024 * 1024)\n    return float(a.sum())\n")
    assert out.status == "resource_limit", (out.status, out.reason, out.error, out.detail)


def test_threads_past_the_process_limit_are_a_resource_limit(run):
    out = run("""
        import threading, time
        def predict(**kw):
            for _ in range(10000):
                threading.Thread(target=time.sleep, args=(30,), daemon=True).start()
            return 1
    """)
    assert out.status in ("resource_limit", "timeout"), (out.status, out.reason, out.error)


def test_a_program_finds_nothing_beyond_its_program_lab_and_call(run):
    out = run("""
        import errno, json, os, socket
        def predict(**kw):
            found = {"uid": os.getuid(), "sandbox": os.path.exists("/sandbox"), "cwd": os.getcwd(),
                     "root": sorted(os.listdir("/")), "work": sorted(os.listdir("/work")),
                     "lab": sorted(os.listdir("/work/lab")), "input": sorted(os.listdir("/input")),
                     # GPG_KEY is the python image's public release-signing key id, not a secret.
                     "env": sorted(k for k in os.environ if ("KEY" in k or "TOKEN" in k or "SECRET" in k)
                                   and k != "GPG_KEY")}
            try:
                socket.create_connection(("192.0.2.1", 53), timeout=3).close()
                found["net"] = "made"
            except OSError as e:
                found["net"] = e.errno
            try:
                socket.getaddrinfo("pypi.org", 443)
                found["dns"] = "resolved"
            except OSError:
                found["dns"] = "failed"
            for path in ("/work/submission/predictor/x", "/work/lab/x", "/opt/broadbox/x", "/x"):
                try:
                    open(path, "w").close()
                    found.setdefault("wrote", []).append(path)
                except OSError:
                    pass
            open("/tmp/ok", "w").close()
            mounts = [line.split()[1] for line in open("/proc/self/mounts")]
            found["mounts"] = sorted(m for m in mounts if m.startswith(("/work", "/input", "/tmp", "/sandbox")))
            return found
    """)
    assert out.status == "ok", (out.reason, out.error, out.detail)
    f = out.value()
    assert f["uid"] == 65534 and not f["sandbox"] and f["cwd"] == "/work/submission/predictor"
    assert f["net"] in (errno_unreachable() | {"unreachable"}) and f["dns"] == "failed"
    assert "wrote" not in f, f.get("wrote")
    assert f["lab"] == ["experiments"] and f["input"] == ["call.json"] and f["env"] == []
    assert f["mounts"] == ["/input", "/tmp", "/work/lab", "/work/submission/predictor"], f["mounts"]


def errno_unreachable():
    import errno

    return {errno.ENETUNREACH, errno.EHOSTUNREACH}


def test_no_container_is_left_behind(run):
    run("def predict(**kw):\n    return 1\n")
    left = subprocess.run(["docker", "ps", "-a", "--filter", "label=broadbox.executor=1", "--format", "{{.Names}}"],
                          capture_output=True, text=True).stdout.split()
    assert left == []


def test_the_call_file_is_what_the_host_wrote(run):
    out = run("import json\ndef predict(**kw):\n    return json.load(open('/input/call.json'))['kwargs']\n", x=7)
    assert out.status == "ok" and out.value() == {"x": 7}
    json.dumps(out.value())
