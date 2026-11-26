"""The `docker` executor (contract 8.7): a fresh, locked-down container for every prediction request.

- **The image** is BroadBox's own: the base image of the agent image of the PR #30 harness, pinned by digest,
  with the same scientific packages (numpy 2.1.3, scipy 1.14.1, pandas 2.2.3, scikit-learn 1.5.2, from
  `requirements.lock` with hashes) and the driver at `/opt/broadbox/driver.py`. It holds no agent program, no
  key, and none of the sandbox's code. Its tag is named after the recipe; the image id and architecture are
  recorded with every use.
- **Mounted read-only**: the frozen program at `/work/submission/<folder>`, the lab folder rebuilt from the box
  server's log at `/work/lab`, and the call at `/input`. Writable: `/tmp`, a size-capped tmpfs (it counts
  against the memory limit).
- **Limits**: `--network none`, `--read-only`, `--cap-drop ALL`, `no-new-privileges`, user 65534, `--init`, a
  process limit, `--cpus`, `--memory` with no swap, and the driver's wall-clock and CPU-time limits; the host
  kills the container at the wall-clock limit plus a grace.
- **The reply** comes back on the attached standard output, read with a cap, not through the archive interface
  the contract names: a tmpfs is gone once the container stops and `docker cp` cannot read one (Docker's
  documentation and `daemon/containerfs_linux.go`). The container is created, started attached, inspected for
  `State.OOMKilled`, and removed by name in a `finally`.

Not run on this Mac (no Docker daemon); run on Linux arm64 with Docker Engine (see `AGENTS.md`).
"""

from __future__ import annotations

import hashlib
import json
import secrets
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from . import core
from .core import Executor, Job, Policy, Raw
from .local import read_capped, read_tail, thread_env

BASE_IMAGE = ("python:3.11-slim-bookworm@sha256:"
              "0a310eeecf4e1f5a0743f9a6520c90c88d089c903ca5fd283f501e3a805f5f89")
LOCK = Path(__file__).with_name("requirements.lock")
DOCKERFILE = f"""\
FROM {BASE_IMAGE}
COPY requirements.lock /tmp/requirements.lock
RUN pip install --no-cache-dir --require-hashes --no-deps -r /tmp/requirements.lock && rm /tmp/requirements.lock
COPY driver.py /opt/broadbox/driver.py
RUN chmod 0755 /opt/broadbox && chmod 0644 /opt/broadbox/driver.py && mkdir -p /work && chmod 0755 /work
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONHASHSEED=0 HOME=/tmp MPLCONFIGDIR=/tmp MPLBACKEND=Agg LANG=C.UTF-8
USER 65534:65534
WORKDIR /work
"""
PACKAGES = "Python 3.11 with numpy 2.1.3, scipy 1.14.1, pandas 2.2.3 and scikit-learn 1.5.2"
CONTAINER_PROGRAM = "/work/submission"
CONTAINER_LAB = "/work/lab"
CONTAINER_INPUT = "/input"
PIDS_LIMIT = 128
LABEL = "broadbox.executor"
START_SECONDS = 30            # creating and starting a container, before the driver's own clock begins


def image_tag() -> str:
    h = hashlib.sha256(DOCKERFILE.encode() + b"\0" + LOCK.read_bytes() + b"\0" + core.DRIVER.read_bytes())
    return f"broadbox-executor:{h.hexdigest()[:12]}"


def prepare_context(out_dir) -> Path:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "Dockerfile").write_text(DOCKERFILE, encoding="utf-8")
    shutil.copy2(LOCK, out / "requirements.lock")
    shutil.copy2(core.DRIVER, out / "driver.py")
    for p in (out / "Dockerfile", out / "requirements.lock", out / "driver.py"):
        p.chmod(0o644)
    return out


def build_command(context_dir, tag=None) -> list[str]:
    return ["docker", "build", "--tag", tag or image_tag(), str(context_dir)]


def create_command(image, name, policy: Policy, job: Job, program: Path, lab: Path | None, inputs: Path) -> list[str]:
    tmp_mib = max(1, policy.tmp_bytes // core.MIB)
    argv = ["docker", "create", "--name", name, "--label", f"{LABEL}=1", "--init",
            "--network", "none", "--read-only", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
            "--user", "65534:65534", "--pids-limit", str(PIDS_LIMIT), "--cpus", str(policy.cpus),
            "--memory", f"{policy.memory_bytes}b", "--memory-swap", f"{policy.memory_bytes}b",
            "--ulimit", "core=0", "--log-driver", "none",
            "--tmpfs", f"/tmp:rw,noexec,nosuid,nodev,size={tmp_mib}m",
            "--volume", f"{Path(program).resolve()}:{CONTAINER_PROGRAM}/{job.folder}:ro",
            "--volume", f"{Path(inputs).resolve()}:{CONTAINER_INPUT}:ro"]
    if lab is not None:
        argv += ["--volume", f"{Path(lab).resolve()}:{CONTAINER_LAB}:ro"]
    for key, value in thread_env(policy.cpus).items():
        argv += ["--env", f"{key}={value}"]
    return argv + ["--workdir", "/work", image, "python", "/opt/broadbox/driver.py", f"{CONTAINER_INPUT}/call.json"]


def readable(root: Path) -> Path:
    """Folders 0755 and files 0644 under `root`: the container's user is uid 65534 and a bind mount keeps the
    host's modes (runtime/AGENTS.md, "Both mounts are copies")."""
    for path in [root, *root.rglob("*")]:
        if path.is_symlink():
            continue
        path.chmod(0o755 if path.is_dir() else (0o755 if path.stat().st_mode & 0o100 else 0o644))
    return root


class DockerExecutor(Executor):
    name = "docker"
    isolation = "container"

    def __init__(self, policy: Policy, image: str | None = None):
        super().__init__(policy)
        self.image = image or image_tag()
        self._identity: dict | None = None

    def describe(self) -> dict:
        if self._identity is None:
            found = subprocess.run(["docker", "image", "inspect", "--format", "{{.Id}} {{.Architecture}}",
                                    self.image], capture_output=True, text=True, timeout=60)
            image_id, _, arch = found.stdout.strip().partition(" ")
            self._identity = {"backend": self.name, "isolation": self.isolation, "image": self.image,
                              "image_id": image_id or None, "architecture": arch or None}
        return dict(self._identity)

    def _attempt(self, job: Job) -> Raw:
        stage = Path(tempfile.mkdtemp(prefix="broadbox-exec-"))
        name = f"broadbox-exec-{secrets.token_hex(6)}"
        try:
            inputs = stage / "input"
            inputs.mkdir()
            program_path = f"{CONTAINER_PROGRAM}/{job.folder}"
            (inputs / "call.json").write_text(json.dumps(job.call(program_path, self.policy)), encoding="utf-8")
            readable(inputs)
            program = readable(Path(shutil.copytree(job.program, stage / "program")))
            argv = create_command(self.image, name, self.policy, job, program, job.lab, inputs)
            made = subprocess.run(argv, capture_output=True, text=True, timeout=START_SECONDS * 2)
            if made.returncode != 0:
                return Raw(platform_error=f"docker create failed ({made.returncode}): {made.stderr.strip()[:2000]}")
            return self._start(name)
        finally:
            subprocess.run(["docker", "rm", "--force", name], capture_output=True, timeout=120)
            shutil.rmtree(stage, ignore_errors=True)

    def _start(self, name: str) -> Raw:
        start = time.monotonic()
        proc = subprocess.Popen(["docker", "start", "--attach", name], stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        out: dict = {}
        err: dict = {}
        readers = [threading.Thread(target=read_capped, args=(proc.stdout, self.policy.output_bytes
                                                              + core.HEAD_BYTES * 2, out), daemon=True),
                   threading.Thread(target=read_tail, args=(proc.stderr, err), daemon=True)]
        for t in readers:
            t.start()
        limit = float(self.policy.wall_seconds) + core.GRACE_SECONDS + START_SECONDS
        killed = False
        try:
            proc.wait(limit)
        except subprocess.TimeoutExpired:
            killed = True
            subprocess.run(["docker", "kill", name], capture_output=True, timeout=60)
            try:
                proc.wait(30)
            except subprocess.TimeoutExpired:
                proc.kill()
        for t in readers:
            t.join(30)
        seconds = time.monotonic() - start
        state = subprocess.run(["docker", "inspect", "--format", "{{json .State}}", name], capture_output=True,
                               text=True, timeout=60)
        try:
            info = json.loads(state.stdout) if state.returncode == 0 else {}
        except ValueError:
            info = {}
        platform = None
        if state.returncode != 0:
            platform = f"docker inspect failed: {state.stderr.strip()[:500]}"
        elif info.get("Error"):
            platform = f"the container reported: {info['Error'][:500]}"
        return Raw(stdout=out.get("data", b""), over_cap=bool(out.get("over")), stderr_tail=err.get("text", ""),
                   exit_code=info.get("ExitCode", proc.returncode), killed_at_wall=killed,
                   oom_killed=bool(info.get("OOMKilled")), seconds=seconds, platform_error=platform)
