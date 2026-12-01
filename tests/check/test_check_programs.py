"""`check` on a sandbox whose final answer is a program (contract 8.7): B11, E8's hard half (9.4 item 3), the local
executor that only `check` may use on runs of other purposes, and full mode's executor image. Quick mode
throughout, with the `local` executor: the build Mac has no Docker daemon, so the parts of B11 that need a
container (`memory_limit`, `isolation`) are tested only through their commands and their verdict on a probe's
output, never run.

The planted program that sleeps runs with the wall-clock limit lowered to `programs.PLANTED_WALL_SECONDS` (1 s, of
the fixture's 30 s); B11's measured values say so. Each run of `check` on the fixture takes about 7 seconds, so the
planted defects share runs where their tests are independent.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from check_helpers import by_id, check, copy_sandbox, small_policy

from broadbox.check import engine, load_policy, programs
from broadbox.check.context import Run, VariantRun
from broadbox.check.outcome import Recorder
from broadbox.config import read_sandbox
from broadbox.executor import docker as executor_docker
from broadbox.server import RunOpenError, open_run


class Keeping(Recorder):
    """The recorder of the last `check` run, with its passing findings, which the report leaves out of a test
    that has a worse one."""

    last = None

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        Keeping.last = self


def checked(folder, **options):
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(engine, "Recorder", Keeping)
        result = check(folder, **options)
    return result, Keeping.last


def part(rec: Recorder, test: str, name: str):
    found = [f for f in rec.findings if f.test == test and f.part == name]
    assert len(found) == 1, (test, name, found)
    return found[0]


def rewrite(path: Path, change) -> None:
    data = json.loads(path.read_text(encoding="utf-8"))
    change(data)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


# --- the fixture as it is ---------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def fixture_run(tmp_path_factory):
    folder = copy_sandbox("program-predictor", tmp_path_factory.mktemp("program"))
    result, rec = checked(folder)
    return folder, result, rec


def test_the_program_fixture_checks_with_no_hard_failure_and_no_internal_error(fixture_run):
    folder, result, _ = fixture_run
    counts = result.report["counts"]
    assert counts["hard_failure"] == 0 and counts["error"] == 0, [
        t for t in by_id(result).values() if t["status"] in ("hard_failure", "error")]
    assert result.exit_code == 0
    faults = folder / ".broadbox" / "check-faults.log"
    assert not faults.exists() or "check itself" not in faults.read_text()
    tests = by_id(result)
    for test_id in ("A3", "B1", "B2", "B4", "B5", "C1", "C2", "C7", "D1", "E1", "E8", "E12", "H1", "H2"):
        assert tests[test_id]["status"] == "pass", (test_id, tests[test_id])
    assert {"B11", "E8"}.isdisjoint(t["id"] for t in result.report["not_run_in_this_version"])
    assert counts["not_run"] == len([t for t in load_policy().tests.values() if not t.built]) == 16


def test_the_example_program_passes_its_run_check_and_a_two_phase_evaluation(fixture_run):
    _, result, rec = fixture_run
    example = part(rec, "B11", "example_program")
    assert example.status == "pass" and example.measured == {"field": "predictor", "cases": 5,
                                                             "same_seed_same_output": True}
    # The example program is scored in the tables through the box server's two phases, as a placeholder.
    world = result.report["variants"][0]["baselines"]["error"]["worlds"][0]
    assert world["example_submission"]["status"] == "scored" and world["example_submission"]["tagged"]
    assert world["placeholders"][0]["shape"] == "example" and world["placeholders"][0]["status"] == "scored"


def test_planted_programs_get_their_status_in_the_run_check(fixture_run):
    _, _, rec = fixture_run
    planted = part(rec, "B11", "planted_status")
    assert planted.status == "pass"
    assert planted.measured["ended"] == {"crash": "runtime_error", "wrong_form": "invalid_output",
                                         "sleep": "timeout"}
    assert planted.measured["sleep_wall_seconds"] == programs.PLANTED_WALL_SECONDS == 1
    assert planted.measured["declared_wall_seconds"] == 30
    # The wrong prediction is one both the field's `prediction_schema` and `validate_prediction` refuse.
    assert planted.measured["wrong_prediction"] == {"samples": [], "__broadbox_check__": programs.WRONG_FORM}
    assert part(rec, "B11", "prediction_checks").status == "pass"
    assert part(rec, "B11", "time_allowed").measured == {"example_requests": 2, "wall_seconds": 30,
                                                         "seconds": 90, "limit": 200}
    assert part(rec, "B11", "example_is_case").status == "pass"


def test_memory_and_isolation_need_docker_and_are_unchecked_in_quick_mode(fixture_run):
    _, _, rec = fixture_run
    for name in ("memory_limit", "isolation"):
        found = part(rec, "B11", name)
        assert found.status == "unchecked" and "full mode" in found.reason and "Docker" in found.reason


def test_the_largest_example_smaller_than_the_largest_case_is_a_flag_for_the_assistant(fixture_run):
    _, result, rec = fixture_run
    flag = part(rec, "B11", "largest_example")
    assert flag.status == "flag" and flag.answered_by == "assistant" and flag.question.endswith("?")
    assert flag.measured == {"set": "suite", "largest_example_chars": 31, "largest_case_chars": 35}
    assert by_id(result)["B11"]["status"] == "flag"


def test_e8_sends_every_secret_case_and_says_what_it_does_not_test(fixture_run):
    _, result, rec = fixture_run
    e8 = part(rec, "E8", "runs_like_any_other")
    assert e8.status == "pass" and e8.measured == {"cases_sent": 5, "sets": ["suite"]}
    lines = result.report["variants"][0]["not_tested"]
    assert any("overlap rate" in line and "`reveal_inputs`" in line for line in lines)


# --- planted defects ----------------------------------------------------------------------------------------------

def test_a_missing_example_program_fails_b1_and_b11_and_is_never_drafted(sandbox):
    folder = sandbox("program-predictor")
    shutil.rmtree(folder / "examples" / "submission")
    result, rec = checked(folder)
    [b1] = [f for f in rec.findings if f.test == "B1" and f.status == "hard_failure"]
    assert "There is no example program for `predictor`: `examples/submission/predictor/` does not exist" \
        in b1.message
    assert b1.fix.startswith("Write the example program in `examples/submission/predictor/`: a file `predictor.py` "
                             "at its top that defines `predict`, which takes the fields of one request as keyword "
                             "arguments, and `n_samples` and `seed`")
    example = part(rec, "B11", "example_program")
    assert example.status == "hard_failure" and example.where == "examples/submission/predictor/"
    assert not (folder / "examples" / "submission").exists()
    assert result.report["counts"]["error"] == 0
    # The planted programs still run: the answer is the program alone.
    assert part(rec, "B11", "planted_status").status == "pass"


@pytest.fixture(scope="module")
def case_defects(tmp_path_factory):
    """Two independent defects of the cases: an example request that is a hidden case, and a secret case the
    request format refuses."""
    folder = copy_sandbox("program-predictor", tmp_path_factory.mktemp("cases"))
    (folder / "examples" / "request.json").write_text(json.dumps(
        [{"amplitude": 1, "times": [0, 1, 2]}, {"amplitude": 4, "times": [0, 2, 4, 6, 8]}]), encoding="utf-8")
    rewrite(folder / "private" / "suite.json", lambda cases: cases[1]["input"].update(amplitude=3))
    return checked(folder)


def test_an_example_request_equal_to_a_hidden_case_fails_b11_naming_the_example(case_defects):
    _, rec = case_defects
    equal = part(rec, "B11", "example_is_case")
    assert equal.status == "hard_failure"
    assert equal.message.startswith("Example request 2 in `examples/request.json`, {\"amplitude\": 4, \"times\": "
                                    "[0, 2, 4, 6, 8]}, is the input of a case of the hidden held-out set `suite`")
    assert equal.measured == {"example": 2, "set": "suite"}
    # That example is as large as the largest case, which clears the flag on the size of the examples.
    assert part(rec, "B11", "largest_example").status == "pass"


def test_e8_fails_a_secret_case_that_breaks_the_request_format(case_defects):
    result, rec = case_defects
    e8 = part(rec, "E8", "runs_like_any_other")
    assert e8.status == "hard_failure"
    assert e8.message.startswith("The case `suite-3` of the hidden held-out set `suite`, sent as a request, did not "
                                 "run like any other request: it breaks the request format (request.amplitude: ")
    assert "1 of the 5 cases sent did not run." in e8.message
    assert e8.where == "private/suite.json; sandbox.json: experiment.request_schema"
    # The case's input is hidden: none of it is printed.
    text = json.dumps(result.report)
    assert "[1, 3, 5]" not in text and "[1,3,5]" not in text
    assert by_id(result)["E8"]["status"] == "hard_failure"


def test_e8_checks_every_case_but_simulates_a_fixed_few_in_quick_mode(tmp_path):
    # 2026-11-25: every case still goes through the box server, so a case the sandbox's rules refuse fails E8 even
    # when it is not simulated; only the first, the largest and the most expensive case reach `oracle`.
    import slow_boxes

    folder = copy_sandbox("program-predictor", tmp_path)
    slow_boxes.many_hidden_cases(folder, 40)
    result, rec = checked(folder)
    e8 = part(rec, "E8", "runs_like_any_other")
    assert e8.status == "pass" and e8.measured == {"cases_sent": 40, "sets": ["suite"]}
    lines = result.report["variants"][0]["not_tested"]
    assert any(re.match(r"E8 sent all 40 hidden cases through the box server, and simulated [234] of them", line)
               for line in lines)
    rewrite(folder / "private" / "suite.json", lambda cases: cases[20]["input"].update(amplitude=3))
    result, rec = checked(folder)
    e8 = part(rec, "E8", "runs_like_any_other")
    assert e8.status == "hard_failure" and "1 of the 40 cases sent did not run." in e8.message
    # Case ids follow the runtime's order of the cases, not the file's.
    assert re.match(r"The case `suite-\d+` of the hidden held-out set `suite`, sent as a request, did not run like any "
                    r"other request: it breaks the request format", e8.message)


def test_too_many_examples_for_the_time_allowed_and_no_prediction_checks(sandbox):
    folder = sandbox("program-predictor")

    def change(data):
        data["executor"] = {"wall_seconds": 100}
        del data["final_submission"]["fields"]["predictor"]["prediction_schema"]
        del data["experiment"]["report_schema"]

    rewrite(folder / "sandbox.json", change)
    (folder / "public.py").unlink()
    result, rec = checked(folder, write=False)        # writing would draft a report format from the example
    slow = part(rec, "B11", "time_allowed")
    assert slow.status == "hard_failure" and slow.measured == {"example_requests": 2, "wall_seconds": 100,
                                                               "seconds": 300, "limit": 200}
    assert "3 runs of up to 100 seconds each" in slow.message
    unchecked = part(rec, "B11", "prediction_checks")
    assert unchecked.status == "flag" and unchecked.answered_by == "assistant"
    assert "nothing checks the form of a prediction before it is scored" in unchecked.message
    assert unchecked.measured == {"field": "predictor", "prediction_schema": False, "report_schema": False,
                                  "validate_prediction": False}
    assert part(rec, "B11", "planted_status").measured["ended"]["wrong_form"] == "ok"
    assert result.report["counts"]["error"] == 0


def test_a_sandbox_without_a_program_skips_b11():
    from check_helpers import SOURCES

    folder = SOURCES["nutrient-effects-fixed"]
    variant = read_sandbox(folder).sandbox.task().variant("default")
    policy = load_policy()
    run = Run(folder=folder, policy=policy, mode="quick", backend="inline", rec=Recorder(policy))
    programs.program_tests(run, VariantRun(task="default", name="default", variant=variant))
    [b11] = run.rec.for_test("B11")
    assert b11.status == "skipped" and b11.reason == "the answer has no `program` field"


def test_the_policy_builds_b11_in_both_modes_and_e8_as_its_hard_half():
    from broadbox.check import POLICY_FILE

    policy = load_policy()
    b11, e8 = policy.test("B11"), policy.test("E8")
    assert b11.built and b11.modes == ("quick", "full")
    assert all(b11.is_by_construction(p) for p in ("planted_status", "memory_limit", "isolation"))
    assert not b11.is_by_construction("example_program")
    assert {b11.severity_for(p) for p in ("largest_example", "prediction_checks")} == {"flag"}
    assert policy.threshold("program.run_check_seconds") == 200
    raw = json.loads(POLICY_FILE.read_text(encoding="utf-8"))["checks"]["E8"]
    assert e8.built and e8.modes == ("quick", "full") and e8.severity_for("runs_like_any_other") == "hard_failure"
    assert raw["parts_not_built"] == ["reveal_inputs", "overlap_rate"]


# --- the local executor and full mode ---------------------------------------------------------------------------

def test_only_check_may_run_the_local_executor_on_a_run_of_another_purpose(tmp_path):
    from check_helpers import SOURCES

    with pytest.raises(RunOpenError, match="needs the `docker` executor"):
        open_run(SOURCES["program-predictor"], run_dir=tmp_path / "a", purpose="standard", executor="local",
                 backend="inline")
    server = open_run(SOURCES["program-predictor"], run_dir=tmp_path / "b", purpose="standard", executor="local",
                      backend="inline", allow_local_executor=True)
    server.shutdown()
    quick = Run(folder=tmp_path, policy=small_policy(), mode="quick", backend="inline", rec=Recorder(small_policy()))
    # A check waits for every measurement (`reply_seconds=None`): it never sees a `running` reply.
    assert quick.open_options() == {"allow_local_executor": True, "reply_seconds": None}


class FakeDocker:
    def __init__(self, code=0, output=""):
        self.code, self.output, self.calls = code, output, []

    def __call__(self, argv, **kwargs):
        self.calls.append(argv)
        return subprocess.CompletedProcess(argv, self.code, self.output, "")


def test_full_mode_builds_the_executor_image_and_runs_programs_in_it(tmp_path, monkeypatch):
    fake = FakeDocker()
    monkeypatch.setattr(subprocess, "run", fake)
    policy = small_policy()
    run = Run(folder=tmp_path, policy=policy, mode="full", backend="docker", rec=Recorder(policy))
    try:
        assert engine.build_executor_image(run) is True
        [argv] = fake.calls
        tag = executor_docker.image_tag()
        assert argv[:4] == ["docker", "build", "--tag", tag] and tag.startswith("broadbox-executor:")
        context = Path(argv[4])
        assert {p.name for p in context.iterdir()} == {"Dockerfile", "requirements.lock", "driver.py"}
        assert run.executor_image == tag
        assert run.open_options() == {"allow_local_executor": True, "executor": "docker", "executor_image": tag,
                                      "reply_seconds": None}
    finally:
        run.close()


def test_an_executor_image_that_does_not_build_is_broadboxs_error_on_b11(tmp_path, monkeypatch):
    monkeypatch.setattr(subprocess, "run", FakeDocker(1, "ERROR: No matching distribution found for numpy==2.1.3"))
    policy = small_policy()
    run = Run(folder=tmp_path, policy=policy, mode="full", backend="docker", rec=Recorder(policy))
    try:
        assert engine.build_executor_image(run) is False and run.executor_image is None
        [b11] = run.rec.for_test("B11")
        assert b11.status == "error" and "executor image" in b11.message and "numpy==2.1.3" in b11.message
    finally:
        run.close()


def test_the_planted_programs_of_full_mode_compile_and_allocate_past_the_limit():
    memory = programs.memory_source("predict", 1024 ** 3)
    compile(memory, "predictor.py", "exec")
    assert "range(24)" in memory and str(64 * 1024 * 1024) in memory          # 16 blocks fill 1 GiB; 8 more
    compile(programs.isolation_source("predict"), "predictor.py", "exec")


CLEAN = {"sandbox": False, "uid": 65534, "interfaces": ["lo"], "connection": "unreachable", "dns": "gaierror",
         "mounts": ["/", "/dev", "/dev/mqueue", "/dev/pts", "/dev/shm", "/etc/hostname", "/etc/hosts",
                    "/etc/resolv.conf", "/input", "/proc", "/proc/kcore", "/sbin/docker-init", "/sys",
                    "/sys/fs/cgroup", "/tmp", "/work/lab", "/work/submission/predictor"],
         "files": [["/work/submission/predictor/predictor.py", "1" * 64], ["/work/lab/description.json", "2" * 64],
                   ["/input/call.json", "3" * 64], ["/opt/broadbox/driver.py", "4" * 64]]}


def test_the_isolation_probe_finds_nothing_in_a_clean_container_and_names_what_it_finds():
    assert programs.isolation_findings(CLEAN, "predictor", {}) == []
    leaky = {**CLEAN, "sandbox": True, "interfaces": ["eth0", "lo"], "connection": "made",
             "mounts": CLEAN["mounts"] + ["/sandbox/private"],
             "files": CLEAN["files"] + [["/work/lab/copy.json", "5" * 64], ["/home/x/notes.txt", "6" * 64]]}
    found = programs.isolation_findings(leaky, "predictor", {"5" * 64: "private/suite.json"})
    text = " ".join(found)
    assert "`/sandbox` exists" in text and "the network is reachable" in text
    assert "`/sandbox/private`" in text
    assert "`/work/lab/copy.json` holds the content of `private/suite.json`" in text
    assert "`/home/x/notes.txt` is readable" in text


def test_known_contents_cover_private_files_and_the_runs_host_folder(sandbox, tmp_path):
    import hashlib

    folder = sandbox("program-predictor")
    host = tmp_path / "host"
    host.mkdir()
    (host / "evaluation.secret").write_text("a" * 64 + "\n")
    policy = small_policy()
    run = Run(folder=folder, policy=policy, mode="full", backend="docker", rec=Recorder(policy))
    # The lab folder the executor mounts is rebuilt under host/executor/lab-*: the program may read it (found in
    # the first full-mode run on spark06, 2026-11-24).
    (host / "executor" / "lab-0123").mkdir(parents=True)
    (host / "executor" / "lab-0123" / "description.json").write_text('{"task": "a public description"}\n')
    known = programs.known_contents(run, host)
    suite = hashlib.sha256((folder / "private" / "suite.json").read_bytes()).hexdigest()
    assert known[suite] == "private/suite.json"
    assert "the run's host/evaluation.secret" in known.values()
    assert not any("lab-0123" in v for v in known.values())
    mounts = {**CLEAN, "mounts": CLEAN["mounts"] + ["/usr/sbin/docker-init"]}
    assert programs.isolation_findings(mounts, "predictor", {}) == []


def test_f1_knows_the_program_folder_its_function_request_values_and_placeholders(sandbox):
    # Found on physim (2026-11-24): its instructions name all of these, and F1 flagged each as unknown.
    from broadbox.check.static import _schema_names

    folder = sandbox("program-predictor")
    (folder / "instructions.md").write_text(
        "Write `submission/predictor/predictor.py` with `predict(amplitude, times, n_samples, seed)`. A request is "
        "`{\"amplitude\": 1, \"times\": [0, 2]}`. Read `lab/experiments/<number>/report.json`.\n")
    f1 = by_id(check(folder))["F1"]
    assert f1["status"] == "pass", f1
    names: set = set()
    _schema_names({"oneOf": [{"properties": {"kind": {"const": "inject"}}}, {"properties": {"kind": {"const": "adjust"}}}]},
                  names)
    assert {"inject", "adjust"} <= names
