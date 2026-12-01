"""`sandbox_network` (package AGENTS.md, 2026-12-01): a sandbox may let its own code reach the network. The entry,
the docker commands of each channel, A1's probe and the run record (check's A15 flag and the review sheet:
`tests/check/test_check_sandbox_network.py`). No Docker is used: the commands are checked as built."""

import json

import pytest
from broadbox.config import VARIANT_ENTRIES, read_sandbox
from broadbox.runtime import docker

REASON = "Each experiment asks an online structure-prediction service."


@pytest.fixture
def _read(make_sandbox):
    return lambda **changes: read_sandbox(make_sandbox(config=changes or None))


def test_the_entry_is_off_by_default_and_in_the_effective_configuration(_read):
    v = _read().sandbox.task().variant("default")
    assert v.sandbox_network is False and v.effective["sandbox_network"] is False


def test_a_reason_turns_it_on_and_changes_the_configuration_digest(_read):
    off = _read().sandbox.task().variant("default")
    on = _read(sandbox_network={"reason": REASON}).sandbox.task().variant("default")
    assert on.sandbox_network == {"reason": REASON} and on.effective["sandbox_network"] == {"reason": REASON}
    assert on.config_digest != off.config_digest


@pytest.mark.parametrize("value", [True, {}, {"reason": ""}, "yes", 1, {"reason": REASON, "hosts": ["x"]}])
def test_true_alone_a_missing_reason_or_another_shape_is_a_hard_failure(_read, value):
    result = _read(sandbox_network=value)
    assert any(p.path.startswith("sandbox_network") and p.severity == "hard_failure" for p in result.problems), \
        [p.to_dict() for p in result.problems]


def test_a_variant_may_not_override_it(_read):
    assert "sandbox_network" not in VARIANT_ENTRIES
    result = _read(variants=[{"name": "online", "sandbox_network": {"reason": REASON}}])
    assert any("sandbox_network" in p.path for p in result.problems)


def _backend(make_sandbox, network):
    folder = make_sandbox(config={"sandbox_network": {"reason": REASON}} if network else None)
    variant = read_sandbox(folder).sandbox.task().variant("default")
    return docker.DockerBackend(folder, image="img:1", variant_config=variant)


def test_with_the_entry_the_sandbox_and_evaluation_containers_get_the_default_network(make_sandbox):
    backend = _backend(make_sandbox, network=True)
    try:
        assert backend.network
        for channel in ("sandbox", "evaluation"):
            argv = backend.argv(channel)
            assert "--network" not in argv, channel                  # Docker's default network
            for kept in ("--read-only", "--cap-drop", "no-new-privileges"):
                assert kept in argv, (channel, kept)
        public = backend.argv("public")
        assert public[public.index("--network") + 1] == "none"     # the public-only container never gets one
    finally:
        backend.close()


def test_without_the_entry_every_container_has_no_network(make_sandbox):
    backend = _backend(make_sandbox, network=False)
    try:
        assert not backend.network
        for channel in ("sandbox", "evaluation", "public"):
            argv = backend.argv(channel)
            assert argv[argv.index("--network") + 1] == "none", channel
    finally:
        backend.close()


def test_a1s_probe_and_e15s_listing_stay_offline_whatever_the_sandbox_declares():
    for argv in (docker.probe_command("img:1"), docker.listing_command("img:1")):
        assert argv[argv.index("--network") + 1] == "none"
    assert docker.run_command("img:1", task="t", variant="v", role="sandbox", access="full", network=True)[:5] == \
        ["docker", "run", "-i", "--rm", "--read-only"]


def test_the_run_record_says_whether_the_sandboxs_code_could_reach_the_network(make_sandbox, tmp_path):
    from broadbox.server import open_run

    for network, expected in ((True, {"reason": REASON}), (False, False)):
        folder = make_sandbox(config={"sandbox_network": {"reason": REASON}} if network else None)
        box = open_run(folder, run_dir=tmp_path / f"run-{network}", backend="inline")
        try:
            assert box.run_record()["environment"]["sandbox_network"] == expected
        finally:
            box.close()
