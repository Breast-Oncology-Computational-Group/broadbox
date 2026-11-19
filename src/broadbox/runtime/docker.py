"""The `docker` backend: the sandbox worker inside the sandbox's image (contract 6.1, 6.5, 7.5).

NOT EXERCISED: Docker cannot run on the build machine (too little disk and swap). The unit tests check only the
commands this module would run. Treat the first real use as untested.

- The image holds the sandbox's code at `/sandbox` and never its private upload. The default recipe is
  `DOCKERFILE`: `python:3.12-slim`, the `broadbox` wheel, then `requirements.txt`.
- `sandbox` channel: one long-lived container per runtime, `docker run -i --rm --network none`, with a copy of
  the private upload that leaves out the held-out, truth and reference files, mounted read-only at
  `/sandbox/private`.
- `public` channel: the same image with no private mount.
- `evaluation` channel: a fresh container for every call, with the whole private upload mounted read-only.
"""

from __future__ import annotations

import hashlib
import shutil
import tempfile
from pathlib import Path

from .backends import WorkerBackend
from .api import is_closed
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

EXCLUDED = ("private", "strategies", ".git", "__pycache__", ".venv", *GENERATED_FOLDERS)
CONTAINER_SANDBOX = "/sandbox"
CONTAINER_PRIVATE = "/sandbox/private"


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


def prepare_context(sandbox_dir, wheel, out_dir) -> Path:
    """A build context: `Dockerfile`, `wheels/<broadbox wheel>`, `requirements.txt`, `sandbox/` (no private
    upload, no strategies). `wheel` is a built `broadbox` wheel (`uv build --wheel`)."""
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
    return out


def build_command(context_dir, tag) -> list[str]:
    return ["docker", "build", "--tag", tag, str(context_dir)]


def run_command(image, *, task, variant, role, access, private_mount=None) -> list[str]:
    argv = ["docker", "run", "-i", "--rm", "--network", "none", "--read-only", "--tmpfs", "/tmp",
            "--cap-drop", "ALL", "--security-opt", "no-new-privileges"]
    if private_mount is not None:
        argv += ["--volume", f"{Path(private_mount).resolve()}:{CONTAINER_PRIVATE}:ro"]
    argv += [image, "python", "-m", "broadbox.runtime.worker", "--sandbox", CONTAINER_SANDBOX, "--task", task,
             "--variant", variant, "--role", role, "--access", access]
    return argv


def stage_experiment_private(sandbox_dir, variant, out_dir) -> Path:
    """A copy of the private upload without the files closed in experiment mode (6.5)."""
    folder = Path(sandbox_dir).resolve()
    private = folder / "private"
    closed = protected_files(variant, folder)
    out = Path(out_dir)
    for path in sorted(p for p in private.rglob("*") if p.is_file()):
        if is_closed(path, closed):
            continue
        target = out / path.relative_to(private)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)
    return out


class DockerBackend(WorkerBackend):
    """The sandbox worker in the sandbox's image. Not exercised; see the module note."""

    name = "docker"

    def __init__(self, sandbox_dir, task="default", variant="default", *, image=None, variant_config=None,
                 **_ignored):
        super().__init__(sandbox_dir, task, variant)
        self.image = image or image_tag(sandbox_dir)
        self._variant_config = variant_config
        self._staged: Path | None = None

    def _experiment_private(self) -> Path:
        if self._staged is None:
            if self._variant_config is None:
                from broadbox.config import read_sandbox

                self._variant_config = read_sandbox(self.sandbox_dir).sandbox.task(self.task).variant(self.variant)
            self._staged = Path(tempfile.mkdtemp(prefix="broadbox-private-"))
            stage_experiment_private(self.sandbox_dir, self._variant_config, self._staged)
        return self._staged

    def argv(self, channel: str) -> list[str]:
        if channel == "public":
            return run_command(self.image, task=self.task, variant=self.variant, role="public", access="none")
        if channel == "evaluation":
            return run_command(self.image, task=self.task, variant=self.variant, role="sandbox", access="full",
                               private_mount=self.sandbox_dir / "private")
        return run_command(self.image, task=self.task, variant=self.variant, role="sandbox", access="experiment",
                           private_mount=self._experiment_private())

    def _env(self):
        return None

    def close(self) -> None:
        super().close()
        if self._staged is not None:
            shutil.rmtree(self._staged, ignore_errors=True)
            self._staged = None
