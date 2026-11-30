"""Program answers in the box server (contract 8.7): the run check before the lock, phase 1 after it (predict
and freeze), phase 2 (`evaluate` on the frozen predictions), and what stays on the host. The `local` executor
throughout: the build Mac has no Docker daemon."""

import dataclasses
import json
import shutil
import textwrap
from decimal import Decimal

import pytest
from server_helpers import ROOT

from broadbox.executor.core import Executor, Raw
from broadbox.server import RunOpenError

PROGRAM = ROOT / "tests" / "fixtures" / "program-predictor"
EXAMPLE = PROGRAM / "examples" / "submission" / "predictor"
GOOD = EXAMPLE.joinpath("predictor.py").read_text().replace("0.3 *", "0.35 *")


@pytest.fixture
def program_box(open_box):
    def make(**options):
        server = open_box(PROGRAM, **options)
        assert server.write_notebook({"entry": "Plan: read the decay at a few times."}).content["ok"]
        return server
    return make


def write_program(box, source=GOOD, **files):
    folder = box.submission_dir / "predictor"
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    (folder / "predictor.py").write_text(textwrap.dedent(source), encoding="utf-8")
    for name, text in files.items():
        (folder / name).write_text(text, encoding="utf-8")
    return folder


def submit(box):
    return box.submit({"answer": {}}).content


def test_a_program_passes_its_run_check_and_locks_with_a_receipt(program_box):
    box = program_box()
    write_program(box)
    checked = box.check_submission({"answer": {}}).content
    assert checked["ok"] and not checked["locked"]
    assert checked["notes"][0].startswith("Run check passed on 2 example requests. Slowest: ")
    assert "of 30 seconds. Peak memory: " in checked["notes"][0] and checked["notes"][0].endswith("of 1 GiB.")
    assert "The same seed gave the same output." in checked["notes"]
    assert any("without isolation" in n for n in checked["notes"])
    out = submit(box)
    assert out["locked"] and out["receipt"]["fields"]["predictor"].startswith("submission/predictor/, 1 file, ")
    entry = json.loads(box._store.one("SELECT entry FROM submission")["entry"])
    assert entry["run_checks"]["predictor"]["executor"]["backend"] == "local"
    assert entry["files"][0]["name"] == "predictor/" and entry["files"][0]["files"] == 1


@pytest.mark.parametrize("source,status,shown", [
    ("def predict(**kw):\n    raise ValueError('cannot fit')\n", "runtime_error", "ValueError: cannot fit"),
    ("import time\ndef predict(**kw):\n    time.sleep(60)\n", "timeout", None),
    ("import numpy as np\ndef predict(times, **kw):\n    return {'samples': np.zeros((8, len(times) + 1))}\n",
     "invalid_output", "one column per requested time"),
    ("def predict(**kw):\n    return {'samples': [], 'extra': 1}\n", "invalid_output", "extra"),
])
def test_a_program_that_fails_is_refused_free_and_not_locked(program_box, source, status, shown):
    box = program_box()
    box._executor().policy = dataclasses.replace(box._executor().policy, wall_seconds=Decimal(2))
    write_program(box, source)
    out = submit(box)
    assert not out["ok"] and out["code"] == "run_check_failed" and not out["locked"]
    assert out["problems"][0]["got"].startswith(status)
    if shown:
        assert shown in json.dumps(out["problems"])
    assert box.state == "open"


def test_a_folder_without_its_entry_file_is_refused_before_any_run(program_box):
    box = program_box()
    write_program(box)
    (box.submission_dir / "predictor" / "predictor.py").rename(box.submission_dir / "predictor" / "model.py")
    out = submit(box)
    assert out["code"] == "invalid_submission"
    assert "predictor.py at its top" in out["problems"][0]["rule"]


def test_links_in_the_folder_are_refused(program_box, tmp_path):
    box = program_box()
    folder = write_program(box)
    secret = tmp_path / "elsewhere.txt"
    secret.write_text("x")
    (folder / "data.txt").symlink_to(secret)
    out = submit(box)
    assert out["code"] == "invalid_submission" and "symbolic link" in json.dumps(out["problems"])


def test_the_verdict_is_kept_until_the_program_or_the_log_changes(program_box):
    box = program_box()
    write_program(box)
    cache = box.run_dir / "host" / "executor" / "run_checks"
    box.check_submission({"answer": {}})
    box.check_submission({"answer": {}})
    assert len(list(cache.iterdir())) == 1
    (box.submission_dir / "predictor" / "notes.txt").write_text("fitted by hand")
    box.check_submission({"answer": {}})
    assert len(list(cache.iterdir())) == 2
    box.run_experiment({"request": {"amplitude": 4, "times": [0, 2]}, "rationale": "the decay"})
    box.check_submission({"answer": {}})
    assert len(list(cache.iterdir())) == 3


def test_the_example_program_unchanged_is_a_placeholder(program_box):
    box = program_box()
    write_program(box, EXAMPLE.joinpath("predictor.py").read_text())
    assert submit(box)["locked"]
    entry = json.loads(box._store.one("SELECT entry FROM submission")["entry"])
    assert entry["placeholder"] == "full"


def test_phase_one_freezes_on_the_host_and_phase_two_scores(program_box):
    box = program_box()
    write_program(box)
    assert submit(box)["locked"]
    record = box.evaluate()
    assert record["results"]["error"]["status"] == "scored" and record["results"]["error"]["n"] == 5
    assert record["results"]["error"]["value"] < 0.1
    summary = record["programs"]["predictor"]
    assert summary["statuses"] == {"ok": 5} and summary["predictions_fingerprint"].startswith("fp:")
    assert set(summary) == {"field", "set", "requests", "statuses", "frozen_at", "predictions_fingerprint",
                            "executor"}
    frozen = list((box.run_dir / "host" / "predictions").glob("freeze-*.json"))
    assert len(frozen) == 1
    entries = json.loads(frozen[0].read_text())["entries"]
    assert [e["status"] for e in entries] == ["ok"] * 5 and all(e["prediction"] for e in entries)
    # Nothing from the hidden cases outside `host/`: the ids, the predictions, the inputs.
    for path in box.run_dir.rglob("*"):
        if path.is_file() and "host" not in path.relative_to(box.run_dir).parts:
            text = path.read_text(errors="ignore")
            assert "suite-1" not in text and "[0, 2, 4, 6, 8]" not in text, path


def test_a_request_without_a_prediction_makes_the_result_invalid(program_box):
    box = program_box()
    # The two example requests pass; the hidden one with amplitude 0.5 does not.
    write_program(box, GOOD.replace("    rng = ", "    assert amplitude != 0.5, 'never seen a small pulse'\n    rng = "))
    assert submit(box)["locked"]
    record = box.evaluate()
    error = record["results"]["error"]
    assert error["status"] == "invalid" and "value" not in error
    assert record["programs"]["predictor"]["statuses"] == {"ok": 4, "runtime_error": 1}
    frozen = json.loads(next((box.run_dir / "host" / "predictions").glob("freeze-*.json")).read_text())
    failed = [e for e in frozen["entries"] if e["status"] != "ok"]
    assert len(failed) == 1 and "never seen a small pulse" in failed[0]["error"]
    assert "never seen a small pulse" not in json.dumps(record)


class Down(Executor):
    """An executor whose host cannot start anything."""

    name, isolation = "local", "none"

    def __init__(self, policy, fail=True):
        super().__init__(policy)
        self.fail = fail

    def _attempt(self, job):
        return Raw(platform_error="no daemon")


def test_a_platform_failure_is_never_scored_and_a_retry_runs_only_those_requests(program_box):
    box = program_box()
    write_program(box)
    assert submit(box)["locked"]
    real = box._executor()
    box._executor_obj = Down(real.policy)
    box._executor_obj.describe = real.describe
    record = box.evaluate()
    assert record["results"]["error"]["status"] == "evaluation_error"
    assert record["programs"]["predictor"]["statuses"] == {"executor_error": 5}
    box._executor_obj = real
    again = box.evaluate(retry=True)
    assert again["results"]["error"]["status"] == "scored" and again["supersedes"] == record["id"]
    assert again["programs"]["predictor"]["statuses"] == {"ok": 5}


def test_scoring_refuses_an_executor_other_than_the_run_checks(program_box):
    box = program_box()
    write_program(box)
    assert submit(box)["locked"]
    real = box._executor()
    box._executor_obj.describe = lambda: {**real.__class__.describe(real), "python": "/elsewhere/python"}
    record = box.evaluate()
    assert record["results"]["error"]["status"] == "evaluation_error"


def test_the_local_executor_is_only_for_a_creators_own_runs(open_box):
    with pytest.raises(RunOpenError, match="docker"):
        open_box(PROGRAM, purpose="standard")


def test_a_run_that_ends_without_submit_collects_and_run_checks_the_program(program_box, clock):
    box = program_box()
    write_program(box)
    box.check_submission({"answer": {}})
    clock.advance(minutes=181)
    box.status({})
    entry = json.loads(box._store.one("SELECT entry FROM submission")["entry"])
    assert entry["source"] == "platform_collected" and entry["validity"] == "valid"
    assert entry["run_checks"]["predictor"]["key"]


def test_a_collected_program_that_fails_its_run_check_is_invalid(program_box, clock):
    box = program_box()
    write_program(box, "def predict(**kw):\n    raise ValueError('no')\n")
    box.check_submission({"answer": {}})
    clock.advance(minutes=181)
    box.status({})
    entry = json.loads(box._store.one("SELECT entry FROM submission")["entry"])
    assert entry["validity"] == "invalid" and "runtime_error" in json.dumps(entry["problems"])


def test_the_answer_format_tells_the_agent_how_its_program_is_called(program_box):
    text = program_box().description()["final_submission"]
    assert "`predict(**request, n_samples=8, seed=<seed>)`" in text
    assert "1 CPU, 1 GiB of memory, 20 seconds of CPU time, 30 seconds in all" in text
    assert '1. {"amplitude": 1, "times": [0, 1, 2]}' in text
    assert "send `answer` as an empty object" in text


def test_a_seeded_program_whose_output_changes_with_the_same_seed_is_refused_free(program_box):
    # Kevin, 2026-11-26: with `seed_argument`, the run check's second call of example 1 must give the same output.
    box = program_box()
    write_program(box, GOOD.replace("np.random.default_rng(seed)", "np.random.default_rng()"))
    checked = box.check_submission({"answer": {}}).content
    assert not checked["ok"] and checked["code"] == "run_check_failed"
    problem = checked["problems"][0]
    assert "gave different output" in json.dumps(problem) and "numpy.random.default_rng(seed)" in json.dumps(problem)
    out = submit(box)
    assert not out.get("locked") and out["code"] == "run_check_failed"
    write_program(box)
    assert submit(box)["locked"]


def test_without_a_seed_a_changing_output_is_only_noted(open_box, tmp_path):
    folder = tmp_path / "no-seed"
    shutil.copytree(PROGRAM, folder, ignore=shutil.ignore_patterns("runs", ".broadbox", "__pycache__"))
    data = json.loads((folder / "sandbox.json").read_text())
    data["final_submission"]["fields"]["predictor"].pop("seed_argument")
    (folder / "sandbox.json").write_text(json.dumps(data))
    box = open_box(folder)
    assert box.write_notebook({"entry": "Plan: read the decay at a few times."}).content["ok"]
    write_program(box, GOOD.replace("n_samples=8, seed=0", "n_samples=8").replace("np.random.default_rng(seed)",
                                                                                    "np.random.default_rng()"))
    checked = box.check_submission({"answer": {}}).content
    assert checked["ok"]
    assert any(n.startswith("The same seed gave different output") for n in checked["notes"])


def _collected(box, clock):
    clock.advance(minutes=181)
    box.status({})
    return json.loads(box._store.one("SELECT entry FROM submission")["entry"])


def test_run_end_collects_the_last_checked_program_not_a_later_edit(program_box, clock):
    # Kevin, 2026-11-26: the last answer sent to check_submission, with its files as they were then.
    box = program_box()
    write_program(box)
    assert box.check_submission({"answer": {}}).content["ok"]
    write_program(box, "raise RuntimeError('half-written')\n")
    entry = _collected(box, clock)
    assert (entry["source"], entry["validity"], entry["collected_by"]) == \
        ("platform_collected", "valid", "last_checked_candidate")


def test_run_end_takes_the_files_as_they_stand_when_nothing_was_checked(program_box, clock):
    box = program_box()
    write_program(box)
    entry = _collected(box, clock)
    assert (entry["source"], entry["validity"], entry["collected_by"]) == \
        ("platform_collected", "valid", "folder_snapshot")


def test_a_failed_last_check_is_what_run_end_collects(program_box, clock):
    box = program_box()
    write_program(box)
    assert box.check_submission({"answer": {}}).content["ok"]
    write_program(box, "raise RuntimeError('broken')\n")
    assert not box.check_submission({"answer": {}}).content["ok"]
    write_program(box)                       # fixed after the last check, never checked again
    entry = _collected(box, clock)
    assert (entry["validity"], entry["collected_by"]) == ("invalid", "last_checked_candidate")
