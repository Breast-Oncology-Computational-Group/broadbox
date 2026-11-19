"""Over real HTTP: the guarantees an adversarial review found broken at the transport, each named for what it
restores.

- a dropped client's immediate retry is replayed, not charged twice (contract 7.8);
- a run has one live box server, and `broadbox serve --resume` says so in plain words (7.5);
- a malformed argument is the agent's free refusal, never a `server_fault` (7.2);
- a tiny answer with a huge exponent cannot stall the server for the other clients.
"""

import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest
from mcp_helpers import NUTRIENT_FIXED, RECORDED, THEORY

from broadbox.mcp_server import serving

BROADBOX = Path(sys.executable).with_name("broadbox")
EXPERIMENT = {"request": {"nutrients": ["A", "B"]}, "rationale": "What A and B do together."}


def post(url, credential, tool, arguments_text, *, timeout=30.0):
    """One `tools/call` as raw JSON-RPC text, so the arguments can be anything at all. Returns the tool
    result's own JSON object."""
    body = ('{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"%s","arguments":%s}}'
            % (tool, arguments_text)).encode()
    request = urllib.request.Request(url, data=body, method="POST", headers={
        "Content-Type": "application/json", "Accept": "application/json, text/event-stream",
        "Authorization": f"Bearer {credential}", "MCP-Protocol-Version": "2025-11-25"})
    with urllib.request.urlopen(request, timeout=timeout) as reply:
        return json.loads(json.loads(reply.read())["result"]["content"][0]["text"])


def call(url, credential, tool, arguments, **options):
    return post(url, credential, tool, json.dumps(arguments), **options)


@pytest.fixture
def slow_fresh(tmp_path):
    """The fixed nutrient sandbox with `repeats: fresh` and an oracle that takes a second."""
    folder = tmp_path / "slow-fresh"
    shutil.copytree(NUTRIENT_FIXED, folder, ignore=shutil.ignore_patterns("__pycache__"))
    config = json.loads((folder / "sandbox.json").read_text())
    config["repeats"] = "fresh"
    (folder / "sandbox.json").write_text(json.dumps(config))
    code = (folder / "sandbox.py").read_text()
    (folder / "sandbox.py").write_text("import time\n" + code.replace(
        "def oracle(request, hidden, context):", "def oracle(request, hidden, context):\n    time.sleep(1.0)", 1))
    return folder


def test_a_dropped_clients_immediate_retry_over_http_is_replayed_and_charged_once(open_box, lab, slow_fresh):
    """The reviewer's case: the client gives up on a slow experiment after a fraction of a second, its connection
    closes, and it sends the identical request again at once. Under `repeats: fresh` that used to be charged
    twice, because the retry was already in the run's queue when the transport learned the reply was lost."""
    box = open_box(slow_fresh)
    credential = lab.runs.add(box)
    call(lab.url, credential, "write_notebook", THEORY)
    with pytest.raises((TimeoutError, urllib.error.URLError, OSError)):
        call(lab.url, credential, "run_experiment", EXPERIMENT, timeout=0.3)
    retry = call(lab.url, credential, "run_experiment", EXPERIMENT)
    assert retry["ok"] is True and retry["replayed"] is True and retry["experiment"] == 1
    assert retry["budget"] == {"experiments_run": 1, "experiments_left": 7}
    time.sleep(0.3)                     # let the first request's handler finish its own bookkeeping
    record = box.run_record()["experiments"]
    assert (record["charged"], record["repeats"], record["undelivered"], record["credits_spent"]) == (1, 1, 0, "1")
    rows = [tuple(r) for r in box._store.all("SELECT status, replayed, delivered FROM experiments ORDER BY seq")]
    assert rows == [("charged", 0, 1), ("repeat", 1, 1)]
    # The result reached the client with the retry, so the next identical request is measured anew and charged.
    third = call(lab.url, credential, "run_experiment", EXPERIMENT)
    assert third["experiment"] == 2 and "replayed" not in third
    assert box.run_record()["experiments"]["charged"] == 2


def test_a_client_that_stays_is_charged_for_each_fresh_measurement(open_box, lab, slow_fresh):
    box = open_box(slow_fresh)
    credential = lab.runs.add(box)
    call(lab.url, credential, "write_notebook", THEORY)
    first = call(lab.url, credential, "run_experiment", EXPERIMENT)
    second = call(lab.url, credential, "run_experiment", EXPERIMENT)
    assert (first["experiment"], second["experiment"]) == (1, 2) and "replayed" not in second
    assert box.run_record()["experiments"]["undelivered"] == 0


@pytest.mark.parametrize("tool, arguments_text, code, field, rule", [
    ("status", '{"experiment": NaN}', "invalid_request", "experiment", "a finite number"),
    ("status", '{"experiment": -Infinity}', "invalid_request", "experiment", "a finite number"),
    ("status", '{"experiment": %d}' % 2 ** 63, "invalid_request", "experiment",
     "a whole number from 1 to 1000000000"),
    ("status", '{"experiment": %d}' % 2 ** 70, "invalid_request", "experiment",
     "a whole number from 1 to 1000000000"),
    ("status", '{"experiments": {"from": %d, "to": %d}}' % (2 ** 70, 2 ** 70), "invalid_request",
     "experiments.from", "a whole number from 1 to 1000000000"),
    ("status", '{"experiment": 1e400}', "invalid_request", "experiment", "a finite number"),
    ("check_submission", json.dumps({"answer": '{"a":' * 3000 + "1" + "}" * 3000}), "invalid_submission",
     ("answer", "a"), "values nested at most 32 levels deep"),
    ("run_experiment", json.dumps({"request": "[" * 3000 + "]" * 3000, "rationale": "r"}), "invalid_request",
     "request", "values nested at most 32 levels deep"),
    ("check_submission", json.dumps({"answer": '{"predictions": {"Compound 03": {"1": 1e1000000}}}'}),
     "invalid_submission", "predictions.Compound 03.1",
     "a number written with at most 40 digits, and smaller in size than 1e400"),
])
def test_a_malformed_argument_sent_over_mcp_is_an_explained_refusal_never_a_server_fault(
        open_box, lab, tool, arguments_text, code, field, rule):
    box = open_box(RECORDED)
    credential = lab.runs.add(box)
    call(lab.url, credential, "write_notebook", THEORY)
    content = post(lab.url, credential, tool, arguments_text)
    assert content["ok"] is False and content["charged"] is False and content["code"] == code
    assert content["message"].startswith("Refused, not charged.")
    fields = field if isinstance(field, tuple) else (field,)
    assert content["problems"][0]["field"] in fields and content["problems"][0]["rule"] == rule
    assert not (box.run_dir / "host" / "operator.log").exists()


def test_a_tiny_answer_with_a_huge_exponent_does_not_stall_the_server_for_anyone(open_box, lab):
    """The reviewer's case over MCP: 65 bytes of answer text froze every thread of the server for as long as a
    million-digit integer took to compute, so a `status` call from a second client waited with it."""
    box = open_box(RECORDED)
    credential = lab.runs.add(box)
    call(lab.url, credential, "write_notebook", THEORY)
    evil = '{"predictions": {"Compound 03": {"1": 1e%s}}, "claims": "x"}'
    timings = {}

    def check(exponent):
        started = time.perf_counter()
        timings[exponent] = (call(lab.url, credential, "check_submission", {"answer": evil % exponent})["code"],
                             time.perf_counter() - started)

    threads = [threading.Thread(target=check, args=(e,)) for e in ("1000000", "900000000")]
    for t in threads:
        t.start()
    started = time.perf_counter()
    assert call(lab.url, credential, "status", {})["ok"] is True
    waited = time.perf_counter() - started
    for t in threads:
        t.join()
    assert waited < 2.0
    assert all(code == "invalid_submission" and seconds < 2.0 for code, seconds in timings.values())


def test_a_run_that_is_being_served_cannot_be_resumed_by_a_second_serve(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    served = serving.start_run(RECORDED, runs_dir=tmp_path / "runs", agent_dir=tmp_path / "agent", backend="inline")
    try:
        with pytest.raises(serving.ServeError) as refused:
            serving.resume_run(served.run_dir)
        message = str(refused.value)
        assert message.startswith("Another box server is serving the run in")
        assert "A run has one live box server at a time" in message
        # The first one is untouched and still serves.
        assert served.box.state == "open" and served.box.write_notebook(THEORY).content["ok"] is True
    finally:
        served.box.shutdown()
        served.runtime.close()
    again = serving.resume_run(served.run_dir)             # once it has stopped, the run resumes
    try:
        assert again.resumed and again.box.status({}).content["notebook_entries"] == 1
    finally:
        again.box.shutdown()


def test_serve_resume_reports_a_run_that_is_still_being_served(tmp_path):
    """`broadbox serve --resume <run folder>` while the first `serve` is still running: a plain message and exit
    code 1, where it used to start a second server on the same budget."""
    env = {**os.environ, "HOME": str(tmp_path / "home")}
    (tmp_path / "home").mkdir()
    first = subprocess.Popen([str(BROADBOX), "serve", str(NUTRIENT_FIXED), "--runs-dir", str(tmp_path / "runs")],
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env)
    try:
        lines = []
        for line in first.stdout:
            lines.append(line.rstrip("\n"))
            if line.startswith("The run ends when"):
                break
        run_dir = next(line for line in lines if line.startswith("Run folder:")).split(": ", 1)[1]
        second = subprocess.run([str(BROADBOX), "serve", "--resume", run_dir], capture_output=True, text=True,
                                timeout=120, env=env, check=False)
        assert second.returncode == 1
        assert "Another box server is serving the run in" in second.stdout
        assert "Address:" not in second.stdout and "Credential:" not in second.stdout
        assert first.poll() is None                         # the first serve goes on serving
    finally:
        first.kill()
        first.wait(30)
