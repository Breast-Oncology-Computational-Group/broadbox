"""The docker backend's commands, mounts and build context, without Docker. The backend itself was run with
Docker on Linux arm64 (see `src/broadbox/runtime/AGENTS.md`); these tests hold what that run found."""

import json
import os
import stat
from pathlib import Path

import pytest
from runtime_paths import NUTRIENT_FIXED

from broadbox.config import read_sandbox
from broadbox.runtime import docker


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
