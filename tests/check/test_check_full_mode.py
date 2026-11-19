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
    assert "`--backend` is used together with `--full`" in capsys.readouterr().err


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
    assert result.text.splitlines()[-1].startswith("Not ready for review: ")    # the fixture's flags have no note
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
