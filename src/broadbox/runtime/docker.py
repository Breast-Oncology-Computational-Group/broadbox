"""The `docker` backend: the sandbox worker inside the sandbox's image (contract 6.1, 6.5, 7.5).

Run with Docker Engine 29.2.1 on Linux arm64 (2026-11-19): `check --full` on the four examples and the two
nutrient fixtures. Not run on Docker Desktop (macOS, Windows) or on amd64. The build Mac has no Docker; the unit
tests check the commands, the mounts and the build context without it.

- The image holds the sandbox's code at `/sandbox` and never its private upload. The default recipe is
  `DOCKERFILE`: `python:3.12-slim`, the `broadbox` wheel, then `requirements.txt`. The context's files are made
  readable by all, because the worker runs as uid 65534 and `COPY` keeps a file's mode.
- `sandbox` channel: one long-lived container per runtime, `docker run -i --rm --network none`, with a copy of
  the private upload that leaves out the held-out, truth and reference files, mounted read-only at
  `/sandbox/private`.
- `public` channel: the same image with no private mount.
- `evaluation` channel: a fresh container for every call, with a copy of the whole private upload mounted
  read-only. A call with a files folder (`Call.files_dir`, frozen `.npy` arrays) also gets a staged copy of that
  folder mounted read-only at `/broadbox/files`, made for the call and removed when it ends. Not yet run in a
  container: the unit tests check the command, the staging and the call with a stand-in `docker`.
- Every copy is made in a temporary folder only this user may open, readable inside it by the container's
  user. Containers are named `broadbox-<sandbox>-<channel>-<random>`.
- A sandbox that declares `sandbox_network` (package AGENTS.md, 2026-12-01) runs its `sandbox` and `evaluation`
  containers on Docker's default network instead of `--network none`. The `public` channel and test A1's probe
  never get a network. The agent never reaches these containers, so this changes what the team's code can
  reach, not what the agent can.
"""

from __future__ import annotations

import hashlib
import os
import re
import secrets
import shutil
import subprocess
import tempfile
from pathlib import Path

from . import wire
from .backends import WorkerBackend, _Process
from .api import is_closed
from .core import fault
from .heldout import protected_files
from .worlds import ARCHIVE_SUFFIXES, GENERATED_FOLDERS

DOCKERFILE = """\
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
COPY wheels/ /tmp/wheels/
RUN pip install /tmp/wheels/*.whl && rm -rf /tmp/wheels
COPY requirements.txt /tmp/requirements.txt
RUN pip install -r /tmp/requirements.txt
COPY sandbox/ /sandbox/
WORKDIR /sandbox
USER 65534:65534
"""

# `local/` holds files that never leave the scientist's computer; BroadBox's own copy has no such folder, so the
# image built here must not have one either.
EXCLUDED = ("private", "strategies", "local", ".git", "__pycache__", ".venv", *GENERATED_FOLDERS)
CONTAINER_SANDBOX = "/sandbox"
CONTAINER_PRIVATE = "/sandbox/private"
CONTAINER_FILES = "/broadbox/files"


def _excluded_top(folder: Path, name: str) -> bool:
    """Whether a top-level entry of the sandbox stays out of the image: by file identity and case-folded name,
    so `Private/` on a case-insensitive disk, or a link to `private/`, is left out like `private/`."""
    if name.casefold() in {e.casefold() for e in EXCLUDED}:
        return True
    return is_closed(folder / name, [folder / e for e in EXCLUDED if (folder / e).exists()])


def image_tag(sandbox_dir) -> str:
    """A tag named after the code: the digest of every file the image copies."""
    folder = Path(sandbox_dir).resolve()
    h = hashlib.sha256()
    for path in sorted(p for p in folder.rglob("*") if p.is_file()):
        rel = path.relative_to(folder)
        if rel.parts and (_excluded_top(folder, rel.parts[0]) or rel.name.endswith(ARCHIVE_SUFFIXES)):
            continue
        h.update(str(rel).encode("utf-8") + b"\0" + path.read_bytes() + b"\0")
    return f"broadbox-sandbox/{folder.name.lower()}:{h.hexdigest()[:12]}"


def readable(root) -> Path:
    """Folders 0755 and files 0644 (0755 when executable) under `root`, `root` included.

    `COPY` keeps a file's mode and makes root its owner, and a bind mount keeps the host's owner and mode, while
    the worker runs as uid 65534. A file that only its owner may read would be unreadable in the container."""
    root = Path(root)
    for path in [root, *root.rglob("*")]:
        if path.is_symlink():
            continue
        if path.is_dir():
            path.chmod(0o755)
        else:
            path.chmod(0o755 if path.stat().st_mode & 0o100 else 0o644)
    return root


def prepare_context(sandbox_dir, wheel, out_dir) -> Path:
    """A build context: `Dockerfile`, `wheels/<broadbox wheel>`, `requirements.txt`, `sandbox/` (no private
    upload, no strategies, no `local/`). `wheel` is a built `broadbox` wheel (`uv build --wheel`)."""
    folder, out = Path(sandbox_dir).resolve(), Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "Dockerfile").write_text(DOCKERFILE, encoding="utf-8")
    (out / "wheels").mkdir(exist_ok=True)
    shutil.copy2(wheel, out / "wheels" / Path(wheel).name)
    req = folder / "requirements.txt"
    (out / "requirements.txt").write_text(req.read_text(encoding="utf-8") if req.is_file() else "", "utf-8")
    shutil.copytree(folder, out / "sandbox", dirs_exist_ok=True,
                    ignore=lambda d, names: [n for n in names if Path(d) == folder and _excluded_top(folder, n)]
                    + [n for n in names if n == "__pycache__" or n.endswith(ARCHIVE_SUFFIXES)])
    return readable(out)


def build_command(context_dir, tag) -> list[str]:
    return ["docker", "build", "--tag", tag, str(context_dir)]


_STEP_PREFIX = re.compile(r"^(#\d+\s+)?\d+\.\d+\s+")


def build_failure(output: str, limit: int = 400) -> str:
    """What a failed `docker build` says went wrong: the `ERROR:` lines a step printed (pip's "No matching
    distribution found for ..."), each once, else the last three lines. BuildKit ends its output with the
    Dockerfile around the failed step, so its last lines rarely name the cause."""
    found = []
    for line in output.splitlines():
        line = _STEP_PREFIX.sub("", line.strip())
        if line.startswith("ERROR:") and "failed to solve" not in line and "did not complete" not in line \
                and line not in found:
            found.append(line)
    text = " ".join(found) if found else " ".join(output.strip().splitlines()[-3:])
    return text[:limit]


def container_name(sandbox_dir, channel: str) -> str:
    """`broadbox-<sandbox>-<channel>-<random>`: recognisable in `docker ps`, and removable by name when the
    `docker run` client had to be killed (which does not stop the container)."""
    slug = re.sub(r"[^a-z0-9_.-]+", "-", Path(sandbox_dir).name.lower()).strip("-.") or "sandbox"
    return f"broadbox-{slug[:40]}-{channel}-{secrets.token_hex(4)}"


def _run_prefix(name=None, private_mount=None, files_mount=None, gpus=None, network=False) -> list[str]:
    # `network`: the sandbox declares `sandbox_network` (package AGENTS.md, 2026-12-01). Its `sandbox` and
    # `evaluation` containers then get Docker's default network; every other container stays at `--network none`.
    argv = ["docker", "run", "-i", "--rm"] + ([] if network else ["--network", "none"]) + [
            "--read-only", "--tmpfs", "/tmp", "--cap-drop", "ALL", "--security-opt", "no-new-privileges"]
    if name is not None:
        argv += ["--name", name]
    if gpus:
        # The host's GPUs, as `docker run --gpus` names them (`all`, `1`, `device=0`). Needs the NVIDIA container
        # toolkit on the host. Never given to the public-only channel, which holds no model.
        argv += ["--gpus", str(gpus)]
    if private_mount is not None:
        argv += ["--volume", f"{Path(private_mount).resolve()}:{CONTAINER_PRIVATE}:ro"]
    if files_mount is not None:
        argv += ["--volume", f"{Path(files_mount).resolve()}:{CONTAINER_FILES}:ro"]
    return argv


def run_command(image, *, task, variant, role, access, private_mount=None, files_mount=None,
                name=None, gpus=None, worker_flags=(), network=False) -> list[str]:
    return _run_prefix(name, private_mount, files_mount, gpus, network) + [
        image, "python", "-m", "broadbox.runtime.worker", "--sandbox", CONTAINER_SANDBOX, "--task", task,
        "--variant", variant, "--role", role, "--access", access, *worker_flags]


# Run in the image with the worker's own flags (test A1): the worker's module imports, and no connection leaves
# the container. 192.0.2.1 is a documentation address (RFC 5737); with a network the attempt times out or is
# refused, without one it fails at once with "network unreachable".
PROBE = """\
import errno, json, os, socket
import broadbox.runtime.worker
out = {"interfaces": sorted(os.listdir("/sys/class/net")) if os.path.isdir("/sys/class/net") else None}
try:
    socket.create_connection(("192.0.2.1", 53), timeout=3).close()
    out["connection"] = "made"
except OSError as e:
    out["connection"] = "unreachable" if e.errno in (errno.ENETUNREACH, errno.EHOSTUNREACH) else type(e).__name__
print(json.dumps(out))
"""


def probe_command(image, name=None) -> list[str]:
    return _run_prefix(name) + [image, "python", "-c", PROBE]


LISTING = """\
import hashlib, json, os
out = []
for root, dirs, files in os.walk("/sandbox"):
    for name in files:
        path = os.path.join(root, name)
        try:
            with open(path, "rb") as f:
                out.append([os.path.relpath(path, "/sandbox"), hashlib.sha256(f.read()).hexdigest()])
        except OSError as e:
            out.append([os.path.relpath(path, "/sandbox"), "unreadable: " + type(e).__name__])
print(json.dumps(out))
"""


def listing_command(image, name=None) -> list[str]:
    """Every file of the image's `/sandbox`, with its SHA-256 (test E15 looks for private and strategy files)."""
    return _run_prefix(name) + [image, "python", "-c", LISTING]


def probe_has_no_network(found: dict) -> bool:
    """What the probe printed shows a container with no network: only the loopback interface, and a
    connection attempt that could not leave."""
    return found.get("connection") == "unreachable" and found.get("interfaces") in (["lo"], None)


def stage_private(sandbox_dir, out_dir, closed=frozenset()) -> Path:
    """A copy of the private upload, without the `closed` files, readable by the container's user. Mounting a
    local copy rather than `private/` itself also serves a sandbox on a network disk that the Docker daemon,
    running as root, may not read (root squash)."""
    folder = Path(sandbox_dir).resolve()
    private = folder / "private"
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    if private.is_dir():
        for path in sorted(p for p in private.rglob("*") if p.is_file()):
            if closed and is_closed(path, closed):
                continue
            target = out / path.relative_to(private)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target)
    return readable(out)


def stage_experiment_private(sandbox_dir, variant, out_dir) -> Path:
    """A copy of the private upload without the files closed in experiment mode (6.5)."""
    return stage_private(sandbox_dir, out_dir, protected_files(variant, Path(sandbox_dir).resolve()))


def stage_files(files_dir, out_dir) -> Path:
    """A copy of a call's files folder that the container's user can read: each `<sha256 hex>.npy` file at its
    top level (other names, links and folders are left out), in `out_dir` (0755).

    A file is hard-linked when the two folders are on one file system and the file is already readable by other
    users; otherwise it is copied with mode 0644. A hard link shares the frozen file's mode, so the staging never
    changes the mode of the frozen file itself."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    out.chmod(0o755)
    with os.scandir(files_dir) as entries:
        for entry in entries:
            if not entry.is_file(follow_symlinks=False) or not wire.ARRAY_FILE_NAME.fullmatch(entry.name):
                continue
            target = out / entry.name
            if entry.stat(follow_symlinks=False).st_mode & 0o004:
                try:
                    os.link(entry.path, target)
                    continue
                except OSError:
                    pass
            shutil.copyfile(entry.path, target)
            target.chmod(0o644)
    return out


class _Container(_Process):
    """A `docker run -i` client. Killing the client does not stop its container, so a container still there
    after an unclean stop is removed by name."""

    def __init__(self, argv, name, **kwargs):
        self.name = name
        super().__init__(argv, **kwargs)

    def stop(self) -> None:
        super().stop()
        if self.proc.returncode != 0:
            subprocess.run(["docker", "rm", "--force", self.name], capture_output=True, timeout=60)


class DockerBackend(WorkerBackend):
    """The sandbox worker in the sandbox's image. Where it has been run: see the module note."""

    name = "docker"

    def __init__(self, sandbox_dir, task="default", variant="default", *, image=None, variant_config=None,
                 gpus=None, startup_seconds=None, **_ignored):
        super().__init__(sandbox_dir, task, variant, gpus=gpus, startup_seconds=startup_seconds)
        self.image = image or image_tag(sandbox_dir)
        self._variant_config = variant_config
        self._staged: Path | None = None   # a folder only this user may open; the mounts are inside it

    def _stage_root(self) -> Path:
        if self._staged is None:
            self._staged = Path(tempfile.mkdtemp(prefix="broadbox-private-"))
        return self._staged

    def _variant(self):
        if self._variant_config is None:
            from broadbox.config import read_sandbox

            self._variant_config = read_sandbox(self.sandbox_dir).sandbox.task(self.task).variant(self.variant)
        return self._variant_config

    def _stage(self, kind: str) -> Path:
        out = self._stage_root() / kind
        if not out.exists():
            if kind == "full":
                stage_private(self.sandbox_dir, out)
            else:
                stage_experiment_private(self.sandbox_dir, self._variant(), out)
        return out

    def _experiment_private(self) -> Path:
        return self._stage("experiment")

    @property
    def network(self) -> bool:
        """The sandbox declares `sandbox_network`: its `sandbox` and `evaluation` containers reach the network.
        A configuration that cannot be read gives no network (`check` reports the configuration itself)."""
        try:
            return bool(getattr(self._variant(), "sandbox_network", False))
        except Exception:
            return False

    def argv(self, channel: str, name: str | None = None, files: Path | None = None) -> list[str]:
        """`files`: a staged files folder (`stage_files`), mounted only on the `evaluation` channel. The `public`
        channel never gets a network, whatever the sandbox declares."""
        if channel == "public":
            return run_command(self.image, task=self.task, variant=self.variant, role="public", access="none",
                               name=name)
        flags = self.worker_flags(channel)
        if channel == "evaluation":
            return run_command(self.image, task=self.task, variant=self.variant, role="sandbox", access="full",
                               private_mount=self._stage("full"), files_mount=files, name=name, gpus=self.gpus,
                               worker_flags=flags, network=self.network)
        return run_command(self.image, task=self.task, variant=self.variant, role="sandbox", access="experiment",
                           private_mount=self._experiment_private(), name=name, gpus=self.gpus, worker_flags=flags,
                           network=self.network)

    def _start(self, channel, files: Path | None = None) -> _Process:
        name = container_name(self.sandbox_dir, channel)
        return _Container(self.argv(channel, name, files), name, cwd=str(self.sandbox_dir))

    def call(self, channel, function, args, ctx, limit) -> dict:
        """A call with a files folder gets its own staged copy, mounted at `CONTAINER_FILES`, and the worker in
        the container is told that path instead of the host's."""
        files_dir = ctx.get("files_dir") if channel == "evaluation" else None
        if files_dir is None:
            return super().call(channel, function, args, ctx, limit)
        staged = Path(tempfile.mkdtemp(prefix="files-", dir=self._stage_root()))
        try:
            try:
                stage_files(files_dir, staged)
            except OSError as e:
                return fault("bad_return", f"the call's files folder cannot be staged: {e}")
            proc = self._start(channel, staged)
            try:
                return self._ask(proc, channel, function, args, {**ctx, "files_dir": CONTAINER_FILES}, limit,
                                 fresh=True)
            finally:
                proc.stop()
        finally:
            shutil.rmtree(staged, ignore_errors=True)

    def close(self) -> None:
        super().close()
        if self._staged is not None:
            shutil.rmtree(self._staged, ignore_errors=True)
            self._staged = None
