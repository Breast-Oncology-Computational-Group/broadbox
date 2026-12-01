"""The docker backend's commands, mounts and build context, without Docker. The backend itself was run with
Docker on Linux arm64 (see `src/broadbox/runtime/AGENTS.md`); these tests hold what that run found."""

import errno
import hashlib
import json
import os
import stat
import sys
from pathlib import Path

import numpy as np
import pytest
from runtime_paths import NUTRIENT_FIXED

from broadbox.config import read_sandbox
from broadbox.runtime import Call, docker, open_runtime, wire


def test_docker_run_command_has_no_network_and_mounts_private_read_only(tmp_path):
    argv = docker.run_command("img:1", task="default", variant="v", role="sandbox", access="experiment",
                              private_mount=tmp_path)
    assert argv[:4] == ["docker", "run", "-i", "--rm"]
    assert argv[argv.index("--network") + 1] == "none"
    assert f"{tmp_path.resolve()}:/sandbox/private:ro" in argv
    assert argv[-10:] == ["broadbox.runtime.worker", "--sandbox", "/sandbox", "--task", "default", "--variant",
                          "v", "--role", "sandbox", "--access", "experiment"][-10:]


def test_docker_public_channel_has_no_private_mount_and_evaluation_has_all(make_sandbox):
    folder = make_sandbox(config={"held_out": {"s": {"mode": "listed", "kind": "new_condition",
                                                     "cases": "private:cases.json", "same_case": ["nutrients"]}}},
                          private={"cases.json": [{"input": {"nutrients": ["A"]}, "truth": 1}]})
    variant = read_sandbox(folder).sandbox.task().variant("default")
    backend = docker.DockerBackend(folder, image="img:1", variant_config=variant)
    try:
        assert "--volume" not in backend.argv("public")
        evaluation = backend.argv("evaluation")
        mounted = Path(evaluation[evaluation.index("--volume") + 1].split(":")[0])
        assert evaluation[evaluation.index("--volume") + 1].endswith(":/sandbox/private:ro")
        assert {p.name for p in mounted.rglob("*")} >= {"world.json", "cases.json", "reference.json"}
        experiment = backend.argv("sandbox")
        staged = experiment[experiment.index("--volume") + 1].split(":")[0]
        names = {p.name for p in Path(staged).rglob("*")}
        assert "world.json" in names
        assert "cases.json" not in names and "reference.json" not in names
    finally:
        backend.close()
    assert not mounted.exists() and not Path(staged).exists()


@pytest.mark.skipif(os.name != "posix", reason="file modes")
def test_mounted_copies_are_readable_by_the_containers_user_and_hidden_from_other_users(make_sandbox):
    # Found on the first Docker run (Linux): the worker runs as uid 65534, and a bind mount keeps the host's
    # owner and mode, so a staged folder made by `mkdtemp` (0700) could not be read in the container. The
    # evaluation channel mounted `private/` itself, which a root daemon may not reach on a network disk.
    folder = make_sandbox(private={"secret.json": {"a": 1}})
    (folder / "private" / "secret.json").chmod(0o600)
    variant = read_sandbox(folder).sandbox.task().variant("default")
    backend = docker.DockerBackend(folder, image="img:1", variant_config=variant)
    try:
        for channel in ("sandbox", "evaluation"):
            argv = backend.argv(channel)
            mounted = Path(argv[argv.index("--volume") + 1].split(":")[0])
            assert not mounted.is_relative_to(folder)
            for path in [mounted, *mounted.rglob("*")]:
                mode = stat.S_IMODE(path.stat().st_mode)
                assert mode & (0o005 if path.is_dir() else 0o004), (channel, path, oct(mode))
            parent = stat.S_IMODE(mounted.parent.stat().st_mode)
            assert parent & 0o077 == 0, oct(parent)
            assert json.loads((mounted / "secret.json").read_text()) == {"a": 1}
    finally:
        backend.close()


def test_every_container_is_named_for_broadbox_and_the_sandbox(make_sandbox):
    folder = make_sandbox()
    backend = docker.DockerBackend(folder, image="img:1", variant_config=read_sandbox(folder).sandbox.task()
                                   .variant("default"))
    try:
        names = set()
        for channel in ("sandbox", "public", "evaluation"):
            name = docker.container_name(folder, channel)
            argv = backend.argv(channel, name)
            assert argv[argv.index("--name") + 1] == name
            assert name.startswith(f"broadbox-{folder.name.lower()}-{channel}-")
            names.add(name)
        assert len(names) == 3
    finally:
        backend.close()
    assert docker.container_name("/x/My Sandbox!", "probe").startswith("broadbox-my-sandbox-probe-")


def test_the_start_up_probe_runs_with_the_workers_flags_and_reads_no_network():
    argv = docker.probe_command("img:1", "broadbox-x-probe-1")
    assert argv[argv.index("--network") + 1] == "none" and "--read-only" in argv and "--rm" in argv
    assert argv[argv.index("img:1") + 1:argv.index("img:1") + 3] == ["python", "-c"]
    assert "import broadbox.runtime.worker" in argv[-1]
    assert docker.probe_has_no_network({"interfaces": ["lo"], "connection": "unreachable"})
    assert not docker.probe_has_no_network({"interfaces": ["eth0", "lo"], "connection": "unreachable"})
    assert not docker.probe_has_no_network({"interfaces": ["lo"], "connection": "made"})
    assert not docker.probe_has_no_network({"interfaces": ["lo"], "connection": "TimeoutError"})


def test_default_image_recipe_installs_requirements_and_leaves_private_out(tmp_path):
    wheel = tmp_path / "broadbox-0.1.0-py3-none-any.whl"
    wheel.write_bytes(b"wheel")
    out = docker.prepare_context(NUTRIENT_FIXED, wheel, tmp_path / "ctx")
    text = (out / "Dockerfile").read_text()
    assert "pip install -r /tmp/requirements.txt" in text and "COPY sandbox/ /sandbox/" in text
    assert (out / "sandbox" / "sandbox.py").is_file()
    assert not (out / "sandbox" / "private").exists() and not (out / "sandbox" / "strategies").exists()
    assert docker.build_command(out, "t:1") == ["docker", "build", "--tag", "t:1", str(out)]
    assert docker.image_tag(NUTRIENT_FIXED).startswith("broadbox-sandbox/nutrient-effects-fixed:")


@pytest.mark.skipif(os.name != "posix", reason="file modes")
def test_the_build_context_is_readable_by_the_images_user(make_sandbox, tmp_path):
    # `COPY` keeps a file's mode and makes root its owner; the worker runs as uid 65534.
    folder = make_sandbox()
    (folder / "sandbox.py").chmod(0o600)
    (folder / "examples").chmod(0o700)
    wheel = tmp_path / "broadbox-0.1.0-py3-none-any.whl"
    wheel.write_bytes(b"wheel")
    out = docker.prepare_context(folder, wheel, tmp_path / "ctx")
    for path in [out, *out.rglob("*")]:
        mode = stat.S_IMODE(path.stat().st_mode)
        assert mode & (0o005 if path.is_dir() else 0o004), (path, oct(mode))


BUILDKIT_FAILURE = """\
#9 [5/7] RUN pip install -r /tmp/requirements.txt
#9 1.201 ERROR: Could not find a version that satisfies the requirement nosuchpackage==9.9.9 (from versions: none)
#9 1.331
#9 1.331 [notice] A new release of pip is available: 25.0.1 -> 26.3
#9 1.331 ERROR: No matching distribution found for nosuchpackage==9.9.9
#9 ERROR: process "/bin/sh -c pip install -r /tmp/requirements.txt" did not complete successfully: exit code: 1
------
 > [5/7] RUN pip install -r /tmp/requirements.txt:
1.201 ERROR: Could not find a version that satisfies the requirement nosuchpackage==9.9.9 (from versions: none)
1.331 ERROR: No matching distribution found for nosuchpackage==9.9.9
------
Dockerfile:6
--------------------
   6 | >>> RUN pip install -r /tmp/requirements.txt
   7 |     COPY sandbox/ /sandbox/
   8 |     WORKDIR /sandbox
--------------------
ERROR: failed to build: failed to solve: process "/bin/sh -c pip install -r /tmp/requirements.txt" did not complete successfully: exit code: 1
"""


def test_a_failed_build_is_reported_by_pips_own_words_not_the_dockerfiles_last_lines():
    # Found on the first Docker run: A1 quoted BuildKit's last three lines, the Dockerfile around the failed step,
    # and never the requirement that failed.
    said = docker.build_failure(BUILDKIT_FAILURE)
    assert said == ("ERROR: Could not find a version that satisfies the requirement nosuchpackage==9.9.9 (from "
                    "versions: none) ERROR: No matching distribution found for nosuchpackage==9.9.9")
    assert docker.build_failure("step 1\nstep 2\nno space left on device\nend") == \
        "step 2 no space left on device end"


# --- A call's files folder (frozen `.npy` arrays, contract 8.7) --------------------------------------------------

def _hex_npy(seed: str) -> str:
    return hashlib.sha256(seed.encode()).hexdigest() + ".npy"


def test_only_an_evaluation_call_mounts_a_files_folder_read_only_at_a_fixed_path(make_sandbox, tmp_path):
    folder = make_sandbox()
    backend = docker.DockerBackend(folder, image="img:1", variant_config=read_sandbox(folder).sandbox.task()
                                   .variant("default"))
    staged = tmp_path / "staged"
    staged.mkdir()
    try:
        argv = backend.argv("evaluation", "broadbox-x-evaluation-1", staged)
        assert f"{staged.resolve()}:/broadbox/files:ro" in argv
        assert argv.index(f"{staged.resolve()}:/broadbox/files:ro") < argv.index("img:1")
        assert sum(a == "--volume" for a in argv) == 2
        assert not any(a.endswith(":/broadbox/files:ro") for a in backend.argv("evaluation"))
        for channel in ("sandbox", "public"):
            assert not any(a.endswith(":/broadbox/files:ro") for a in backend.argv(channel, None, staged))
    finally:
        backend.close()


@pytest.mark.skipif(os.name != "posix", reason="file modes and hard links")
def test_staged_files_are_hard_links_when_readable_by_all_and_copies_otherwise(tmp_path):
    source = tmp_path / "frozen"
    source.mkdir()
    shared, private = _hex_npy("shared"), _hex_npy("private")
    (source / shared).write_bytes(b"shared")
    (source / shared).chmod(0o444)
    (source / private).write_bytes(b"private")
    (source / private).chmod(0o600)
    (source / "notes.txt").write_text("not an array")
    (source / _hex_npy("link")).symlink_to(source / shared)
    (source / _hex_npy("folder")).mkdir()
    out = docker.stage_files(source, tmp_path / "staged")
    assert sorted(p.name for p in out.iterdir()) == sorted([shared, private])
    assert stat.S_IMODE(out.stat().st_mode) == 0o755
    assert (out / shared).stat().st_ino == (source / shared).stat().st_ino
    assert stat.S_IMODE((out / shared).stat().st_mode) == 0o444
    # Copied, because a hard link would have to change the frozen file's own mode to be readable.
    assert (out / private).stat().st_ino != (source / private).stat().st_ino
    assert stat.S_IMODE((out / private).stat().st_mode) == 0o644
    assert stat.S_IMODE((source / private).stat().st_mode) == 0o600
    assert (out / private).read_bytes() == b"private"


@pytest.mark.skipif(os.name != "posix", reason="file modes")
def test_staging_falls_back_to_copies_when_a_hard_link_cannot_be_made(tmp_path, monkeypatch):
    source = tmp_path / "frozen"
    source.mkdir()
    name = _hex_npy("a")
    (source / name).write_bytes(b"a")
    (source / name).chmod(0o644)

    def cross_device(src, dst, **kwargs):
        raise OSError(errno.EXDEV, "Invalid cross-device link")

    monkeypatch.setattr(docker.os, "link", cross_device)
    out = docker.stage_files(source, tmp_path / "staged")
    assert (out / name).stat().st_ino != (source / name).stat().st_ino
    assert stat.S_IMODE((out / name).stat().st_mode) == 0o644 and (out / name).read_bytes() == b"a"


# A stand-in for `docker run` on a machine without Docker: it runs the local worker with the sandbox folder as
# `/sandbox`, maps the files mount back to its host folder in each call's context, and logs each container's
# volumes. It tests the backend's plumbing (staging, mount, context, removal), not the container.
FAKE_DOCKER = """\
import json, os, subprocess, sys

args = sys.argv[1:]
if not args or args[0] != "run":
    sys.exit(0)
volumes, i = {}, 1
while args[i].startswith("-"):
    if args[i] in ("-i", "--rm", "--read-only"):
        i += 1
        continue
    if args[i] == "--volume":
        host, inside, mode = args[i + 1].rsplit(":", 2)
        volumes[inside] = host
    i += 2
command = args[i + 1:]
command[command.index("--sandbox") + 1] = os.getcwd()
with open(os.environ["FAKE_DOCKER_LOG"], "a") as log:
    log.write(json.dumps({"volumes": volumes}) + "\\n")
child = subprocess.Popen([sys.executable, *command[1:]], stdin=subprocess.PIPE, text=True)
for line in sys.stdin:
    message = json.loads(line)
    context = message.get("context") or {}
    if context.get("files_dir") in volumes:
        context["files_dir"] = volumes[context["files_dir"]]
    child.stdin.write(json.dumps(message) + "\\n")
    child.stdin.flush()
    if message.get("op") == "shutdown":
        break
child.stdin.close()
sys.exit(child.wait())
"""

EVALUATE_ARRAY = """
import os
import numpy as np

def oracle(request, hidden, context):
    return {"growth": 1}

def evaluate(hidden, submission, context):
    array = submission["effects"]["A"]
    return {"effect_error": float(array.sum()), "per_case": {"filename": array.filename,
            "inode": os.stat(array.filename).st_ino, "writeable": bool(array.flags.writeable)}}
"""


@pytest.mark.skipif(os.name != "posix", reason="a fake docker executable")
def test_an_evaluation_call_stages_mounts_and_removes_its_files_folder(make_sandbox, tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "docker").write_text(f"#!{sys.executable}\n" + FAKE_DOCKER)
    (bin_dir / "docker").chmod(0o755)
    log = tmp_path / "docker.log"
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_DOCKER_LOG", str(log))
    files = tmp_path / "frozen"
    files.mkdir()
    np.save(files / "x.npy", np.arange(5.0), allow_pickle=False)
    name = hashlib.sha256((files / "x.npy").read_bytes()).hexdigest() + ".npy"
    (files / "x.npy").rename(files / name)
    (files / name).chmod(0o644)
    rt = open_runtime(make_sandbox(EVALUATE_ARRAY), backend="docker", image="img:1")
    try:
        root = rt.backend._stage_root()
        out = rt.evaluate(rt.build_world(), {"effects": {"A": wire.ArrayFile(name)}},
                          Call(mode="final", files_dir=str(files)))
        assert out.results["effect_error"].value == 10.0
        mounted = [json.loads(line)["volumes"] for line in log.read_text().splitlines()]
        [evaluation] = [v for v in mounted if "/broadbox/files" in v]
        staged = Path(evaluation["/broadbox/files"])
        assert staged.parent == root.resolve()
        assert out.per_case["filename"] == str(staged / name) and out.per_case["writeable"] is False
        assert out.per_case["inode"] == (files / name).stat().st_ino
        assert not staged.exists() and (files / name).is_file()
    finally:
        rt.close()


def test_a_files_folder_that_cannot_be_staged_is_a_fault_and_no_staged_copy_outlives_its_call(make_sandbox, tmp_path,
                                                                                               monkeypatch):
    folder = make_sandbox()
    backend = docker.DockerBackend(folder, image="img:1", variant_config=read_sandbox(folder).sandbox.task()
                                   .variant("default"))
    try:
        out = backend.call("evaluation", "evaluate", {}, {"files_dir": str(tmp_path / "missing")}, 1)
        assert out["kind"] == "fault" and out["reason"] == "bad_return" and "cannot be staged" in out["detail"]
        files = tmp_path / "frozen"
        files.mkdir()
        (files / _hex_npy("a")).write_bytes(b"a")
        monkeypatch.setenv("PATH", str(tmp_path / "no-docker-here"))
        with pytest.raises(OSError):
            backend.call("evaluation", "evaluate", {}, {"files_dir": str(files)}, 1)
        assert not list(backend._stage_root().glob("files-*"))
    finally:
        backend.close()


def test_gpus_reach_the_sandbox_and_evaluation_containers_and_never_the_public_one(make_sandbox):
    argv = docker.run_command("img:1", task="default", variant="v", role="sandbox", access="experiment", gpus="all",
                              worker_flags=["--in-process"])
    assert argv[argv.index("--gpus") + 1] == "all" and argv[-1] == "--in-process"
    assert argv.index("--gpus") < argv.index("img:1")
    assert "--gpus" not in docker.run_command("img:1", task="t", variant="v", role="sandbox", access="experiment")
    folder = make_sandbox()
    variant = read_sandbox(folder).sandbox.task().variant("default")
    backend = docker.DockerBackend(folder, image="img:1", variant_config=variant, gpus="device=0")
    try:
        for channel in ("sandbox", "evaluation"):
            argv = backend.argv(channel)
            assert argv[argv.index("--gpus") + 1] == "device=0" and argv[-1] == "--in-process"
        public = backend.argv("public")
        assert "--gpus" not in public and "--in-process" not in public
    finally:
        backend.close()
