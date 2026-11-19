"""The docker backend is not exercised here (no Docker on the build machine); these check its commands only."""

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
        assert f"{(folder / 'private').resolve()}:/sandbox/private:ro" in evaluation
        experiment = backend.argv("sandbox")
        staged = experiment[experiment.index("--volume") + 1].split(":")[0]
        from pathlib import Path

        names = {p.name for p in Path(staged).rglob("*")}
        assert "world.json" in names
        assert "cases.json" not in names and "reference.json" not in names
    finally:
        backend.close()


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
