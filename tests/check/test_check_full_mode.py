"""Full mode (contract 13.1). Docker cannot run on the build machine, so these tests cover what can be
exercised: `check --full` without Docker says so and tests nothing, and the maintainer option runs full mode's
test set through the worker backend, with real time-limit kills and no container."""

from __future__ import annotations

import pytest
from check_helpers import by_id, check, edit, small_policy

from broadbox import cli
from broadbox.check import engine
from broadbox.commands import check as check_command


def test_full_mode_without_docker_says_so_and_tests_nothing(sandbox, monkeypatch, capsys):
    monkeypatch.setattr(engine, "docker_available", lambda: False)
    monkeypatch.setattr("broadbox.check.docker_available", lambda: False)
    folder = sandbox("nutrient-effects-fixed")
    code = cli.main(["check", "--full", str(folder)])
    out = capsys.readouterr().out
    assert code == check_command.EXIT_NOT_RUN == 3
    assert out.strip() == check_command.NO_DOCKER and "nothing was tested" in out
    assert not (folder / ".broadbox").exists()


def test_the_backend_option_belongs_to_full_mode(sandbox, capsys):
    assert cli.main(["check", "--backend", "worker", str(sandbox("nutrient-effects-fixed"))]) == 3
    assert "`--backend` and `--gpus` are used together with `--full`" in capsys.readouterr().err


@pytest.fixture(scope="module")
def worker_run(tmp_path_factory):
    from check_helpers import copy_sandbox

    folder = copy_sandbox("nutrient-effects", tmp_path_factory.mktemp("worker"))
    policy = small_policy(uninformed_draws=3, generated_requests=3, check_worlds_full=2)
    return folder, check(folder, mode="full", backend="worker", policy=policy)


def test_the_worker_backend_runs_full_modes_tests_and_is_labelled_as_no_container(worker_run):
    _, result = worker_run
    assert result.report["mode"] == "full" and result.report["backend"] == "worker"
    assert result.text.splitlines()[0].endswith("full mode's tests (worker process, no container)")
    assert result.exit_code == 0 and result.report["counts"]["error"] == 0
    found = by_id(result)
    assert len(result.report["variants"][0]["worlds"]) == 2          # `check_worlds_full` of the test policy
    # The tests that exist only in full mode ran, except the image build, which needs a container.
    assert found["A11"]["status"] == "pass" and found["A11"]["measured"]["max_seconds"] == 60
    assert found["E15"]["status"] == "pass" and found["E15"]["measured"] == {"checked": "the lab folder"}
    assert found["A1"]["status"] == "skipped" and "no container" in found["A1"]["reason"]
    # A2's second build ran in a second, fresh worker process.
    assert found["A2"]["status"] == "pass"
    for test_id in ("A3", "A4", "A5", "A6", "B1", "B2", "C1", "C3", "C7", "D1", "D2", "E1", "E2", "E3"):
        assert found[test_id]["status"] == "pass", test_id
    # Without a container the ready status still waits for BroadBox's own full run.
    assert result.report["readiness"]["full_mode"] is False
    status = result.readiness["status"]
    assert status.startswith("Not ready for review: ")                 # the fixture's flags have no note
    assert " ".join(result.text.split()).endswith(status + " " + result.readiness["plain"])
    assert any("only in full mode, which needs Docker" in line for line in result.report["variants"][0]["not_tested"])


def test_an_experiment_past_its_time_limit_is_killed_and_reported(sandbox):
    # The worker kills a call at its limit; the inline backend of quick mode cannot.
    folder = sandbox("nutrient-effects-fixed")
    edit(folder / "sandbox.json", '"experiment": {', '"experiment": {\n    "max_seconds": 1,')
    edit(folder / "sandbox.py", "def oracle(request, hidden, context):        # hidden is empty during a run; "
         "the fixed world is private/world.json\n",
         "def oracle(request, hidden, context):\n"
         "    import time\n"
         "    if request[\"nutrients\"] == [\"A\", \"C\"]:\n"
         "        time.sleep(30)\n")
    policy = small_policy(uninformed_draws=3, generated_requests=2)
    result = check(folder, mode="full", backend="worker", policy=policy)
    a3 = by_id(result)["A3"]
    assert a3["status"] == "hard_failure" and "ran past its time limit" in a3["message"]
    assert result.exit_code == 1


# --- what the first run with Docker added (Linux arm64): A1 starts the image, E15 looks inside it ---------------

class FakeDocker:
    """`subprocess.run` for `build_image` and E15 without Docker: `uv build` writes a wheel; `docker build` and
    `docker image inspect` succeed; the probe and the listing print what a test gives."""

    def __init__(self, probe, listing=(), probe_code=0):
        self.probe, self.listing, self.probe_code, self.calls = probe, list(listing), probe_code, []

    def __call__(self, argv, **kwargs):
        import json
        import subprocess
        from pathlib import Path

        self.calls.append(argv)
        out = ""
        if argv[:2] == ["uv", "build"]:
            folder = Path(argv[argv.index("--out-dir") + 1])
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "broadbox-0.1.0-py3-none-any.whl").write_bytes(b"wheel")
        elif argv[:3] == ["docker", "image", "inspect"]:
            out = "sha256:" + "0" * 64
        elif argv[:2] == ["docker", "run"] and "-c" in argv and "broadbox.runtime.worker" in argv[-1]:
            out = json.dumps(self.probe)
            return subprocess.CompletedProcess(argv, self.probe_code, out, "probe failed" if self.probe_code else "")
        elif argv[:2] == ["docker", "run"] and "-c" in argv:
            out = json.dumps(self.listing)
        return subprocess.CompletedProcess(argv, 0, out, "")


def _image_run(folder, monkeypatch, fake):
    import shutil as shutil_module
    import subprocess

    from broadbox.check.context import Run
    from broadbox.check.outcome import Recorder

    monkeypatch.setattr(subprocess, "run", fake)
    monkeypatch.setattr(shutil_module, "which", lambda name: "/usr/bin/" + name)
    policy = small_policy()
    return Run(folder=folder, policy=policy, mode="full", backend="docker", rec=Recorder(policy))


def test_a1_passes_only_when_the_image_starts_with_no_network(sandbox, monkeypatch):
    run = _image_run(sandbox("nutrient-effects-fixed"), monkeypatch,
                     FakeDocker({"interfaces": ["lo"], "connection": "unreachable"}))
    try:
        assert engine.build_image(run) is True and run.image_tag.startswith("broadbox-sandbox/")
        [a1] = run.rec.for_test("A1")
        assert a1.status == "pass" and a1.measured == {"interfaces": ["lo"], "connection": "unreachable"}
    finally:
        run.close()


def test_a1_fails_when_the_image_reaches_the_network_or_does_not_start(sandbox, monkeypatch):
    for probe, code, words in (({"interfaces": ["eth0", "lo"], "connection": "TimeoutError"}, 0, "could still reach"),
                               ({}, 1, "did not run BroadBox's start-up probe")):
        fake = FakeDocker(probe, probe_code=code)
        run = _image_run(sandbox("nutrient-effects-fixed"), monkeypatch, fake)
        try:
            assert engine.build_image(run) is False and run.image_tag is None
            [a1] = run.rec.for_test("A1")
            assert a1.status == "error" and words in a1.message
            started = [c for c in fake.calls if c[:2] == ["docker", "run"]]
            assert started and started[0][started[0].index("--network") + 1] == "none"
        finally:
            run.close()


def test_e15_looks_inside_the_image_for_private_and_strategy_files(sandbox, monkeypatch, tmp_path):
    import hashlib

    from broadbox.check import leak
    from broadbox.check.context import VariantRun

    folder = sandbox("nutrient-effects")
    secret = hashlib.sha256((folder / "private" / "HIDDEN.md").read_bytes()).hexdigest()
    clean = [["sandbox.py", hashlib.sha256((folder / "sandbox.py").read_bytes()).hexdigest()]]
    lab = tmp_path / "lab"
    lab.mkdir()
    for listing, status, words in ((clean, "pass", None),
                                   (clean + [["notes/HIDDEN.md", secret]], "error", "copy of `private/HIDDEN.md`"),
                                   (clean + [["private/x.json", "0" * 64]], "error", "/sandbox/private/x.json")):
        run = _image_run(folder, monkeypatch, FakeDocker({}, listing))
        run.image_tag = "broadbox-sandbox/nutrient-effects:test"
        vr = VariantRun(task="default", name="default", variant=None)
        vr.facts["lab_dir"] = str(lab)
        try:
            leak.container_contents(run, vr)
            [e15] = run.rec.for_test("E15", "default")
            assert e15.status == status, e15
            if words:
                assert words in e15.message
            else:
                assert e15.measured == {"checked": "the lab folder and the files of the image", "image_files": 1}
        finally:
            run.close()


def test_a11_in_a_variant_with_no_oracle_says_why_it_did_not_run(sandbox):
    # Found on the first full run with Docker (wet-design): A11 was skipped as "an earlier test failed".
    result = check(sandbox("wet-design"), mode="full", backend="worker",
                   policy=small_policy(uninformed_draws=3, generated_requests=2, check_worlds_full=1))
    a11 = by_id(result)["A11"]
    assert a11["status"] == "skipped" and a11["reason"] == "this variant has no experiments and no oracle to call"
