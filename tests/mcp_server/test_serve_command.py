"""`broadbox serve` as a subprocess, end to end, driven by `broadbox call` (contract 12.1, 12.8, 17.5, 11.5)."""

import json
import os
import queue
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from mcp_helpers import EXPERIMENT, FINAL, RECORDED, ROOT, THEORY, WET, answer

BROADBOX = Path(sys.executable).with_name("broadbox")


class Served:
    """A `broadbox serve` process, its output read line by line in the background."""

    def __init__(self, *args, cwd=None, env=None):
        self.process = subprocess.Popen([str(BROADBOX), "serve", *map(str, args)], stdout=subprocess.PIPE,
                                        stderr=subprocess.STDOUT, text=True, cwd=cwd, env=env)
        self.lines: list[str] = []
        self._queue: queue.Queue = queue.Queue()
        threading.Thread(target=self._read, daemon=True).start()
        self.url = self.wait_for("Address:").split()[-1]
        self.credential = self.wait_for("Credential:").split()[-1]
        self.wait_for("The run ends when")

    def _read(self):
        for line in self.process.stdout:
            self._queue.put(line.rstrip("\n"))
        self._queue.put(None)

    def wait_for(self, start, timeout=60):
        deadline = time.monotonic() + timeout
        for line in self.lines:
            if line.startswith(start):
                return line
        while time.monotonic() < deadline:
            try:
                line = self._queue.get(timeout=0.2)
            except queue.Empty:
                continue
            if line is None:
                break
            self.lines.append(line)
            if line.startswith(start):
                return line
        raise AssertionError(f"no line starting {start!r} in:\n" + "\n".join(self.lines))

    def line(self, start):
        return next(line for line in self.lines if line.startswith(start))

    def call(self, tool, arguments=None, *, credential=None):
        env = {**os.environ, "BROADBOX_URL": self.url, "BROADBOX_CREDENTIAL": credential or self.credential}
        command = [str(BROADBOX), "call", tool] + ([json.dumps(arguments)] if arguments is not None else [])
        done = subprocess.run(command, env=env, capture_output=True, text=True, timeout=120)
        return done.returncode, (json.loads(done.stdout) if done.stdout.strip().startswith("{") else done.stdout), \
            done.stderr

    def finish(self, timeout=120):
        code = self.process.wait(timeout)
        self.wait_for("This was your own trial", timeout=10)
        return code

    def stop(self, signum=signal.SIGINT):
        self.process.send_signal(signum)
        return self.finish()

    @property
    def run_dir(self):
        return Path(self.line("Run folder:").split(": ", 1)[1])

    @property
    def agent_dir(self):
        return Path(self.line("Agent's folder:").split(": ", 1)[1])

    def kill(self):
        if self.process.poll() is None:
            self.process.kill()
            self.process.wait(30)


@pytest.fixture
def home(tmp_path):
    """The home folder `serve` sees, so its default agent folder (~/broadbox-trials/<run id>) lands in tmp_path."""
    folder = tmp_path / "home"
    folder.mkdir()
    return folder


@pytest.fixture
def serve(tmp_path, home):
    started = []

    def start(*args, sandbox=RECORDED):
        sandbox = Path(sandbox)
        if tmp_path not in sandbox.resolve().parents:
            # Serve a clean copy: a starter example in a checkout may hold `.broadbox/` or `runs/` left by an
            # earlier `check` or `serve`, and what `serve` prints depends on them.
            clean = tmp_path / "served" / sandbox.name
            if not clean.exists():
                shutil.copytree(sandbox, clean, ignore=shutil.ignore_patterns(".broadbox", "runs", "__pycache__"))
            sandbox = clean
        served = Served(sandbox, "--runs-dir", tmp_path / "runs", *args, env={**os.environ, "HOME": str(home)})
        started.append(served)
        return served

    yield start
    for served in started:
        served.kill()


def test_serve_prints_what_a_creator_needs_and_a_whole_session_ends_on_the_lock(serve, home, tmp_path):
    served = serve()
    text = "\n".join(served.lines)
    run_dir, agent_dir = served.run_dir, served.agent_dir
    # The agent's folder is away from the sandbox and its repository, and holds only lab/; the opening message
    # and the hidden world stay in the run folder.
    assert run_dir.parent == tmp_path / "runs" and agent_dir == home / "broadbox-trials" / run_dir.name
    assert sorted(p.name for p in agent_dir.iterdir()) == ["lab"]
    assert served.line("Opening message:").endswith(str(run_dir / "opening-message.txt"))
    assert "so the agent does not start among your sandbox's files" in text and "Warning" not in text
    assert "never an official score; when BroadBox runs agents itself, they will not see your files" in text
    # The scientist's steps come first, right after the line that names the run (rehearsals of 2026-11-20).
    steps = served.lines.index("To start the trial (the one step the scientist does by hand):")
    assert steps == 2 and served.lines[steps + 2] == f"  2. Paste: cd {agent_dir}"
    assert served.lines[steps + 4].endswith(f"give it the whole text of {run_dir / 'opening-message.txt'} as its "
                                            "first message.")
    assert steps < served.lines.index(served.line("Address:"))
    assert "This sandbox has several" not in text and "agent-view" not in text
    assert served.url.startswith("http://127.0.0.1:") and served.url.endswith("/mcp")
    assert served.credential.startswith("bbx_") and len(served.credential) >= 30
    for expected in ("claude mcp add-json lab", "codex -c 'mcp_servers.lab.url=", '"type":"remote"',
                     "broadbox call --bridge", "opening-message.txt", "is not walled off", "never an official score",
                     "one-time password for this run",
                     "The agent gets 6 tools"):
        assert expected in text, expected
    assert "—" not in text
    opening = (run_dir / "opening-message.txt").read_text()
    assert opening.startswith("Run rules (version 5)") and "180 minutes" in opening and "{{" not in opening

    assert served.call("write_notebook", THEORY)[0] == 0
    code, content, _ = served.call("run_experiment", EXPERIMENT)
    assert code == 0 and content["experiment"] == 1 and content["files"] == ["lab/experiments/0001/report.json"]
    code, content, _ = served.call("run_experiment", {"request": {"compound": "Compound 17", "dose": "high"}})
    assert code == 1 and content["ok"] is False and content["code"] == "invalid_request"
    code, content, stderr = served.call("status", {}, credential="bbx_wrong")
    assert code == 2 and "refused the credential" in stderr
    assert served.call("write_notebook", FINAL)[0] == 0
    code, content, _ = served.call("check_submission", answer())
    assert code == 0 and content["locked"] is False
    code, content, _ = served.call("submit", answer())
    assert code == 0 and content["locked"] is True

    assert served.finish() == 0
    text = "\n".join(served.lines)
    for expected in ("The agent handed in its final answer.", "Experiments used: 1 of 60.",
                     "Refused requests: 1, none counted against the budget.",
                     "  run_experiment: invalid_request (the request did not fit the request format), 1 time",
                     "Final answer: the agent handed it in at ", ", after checking it once.",
                     "Results (raw scores; part 3 of the report", "Reasoning record"):
        assert expected in text, expected
    assert "scaled" not in text          # raw results are the record (2026-11-21)
    for name in ("potency rank correlation", "mean abs error"):      # each scored, with its number
        line = served.line(f"  {name}: ")
        float(line.split(": ", 1)[1])
    record = json.loads((run_dir / "run.json").read_text())
    assert record["purpose"] == "creator_local" and record["agent_identity_source"] == "self_reported"
    assert record["world"]["entrant_view"] == "creator"
    assert record["launch"] == {"by": "broadbox serve", "transport": "mcp_http", "agent_isolated": False,
                                "agent_dir": str(agent_dir)}
    assert record["agent_facing"]["opening_message_digest"].startswith("sha256:")
    assert record["environment"]["limits"]["wall_clock_s"] == 180 * 60
    assert record["outcome"]["end"]["reason"] == "agent_finished"
    assert record["outcome"]["evaluation"]["status"] == "scored"
    for name in ("reasoning.md", "reasoning.json", "submission.json", "config.json", "opening-message.txt"):
        assert (run_dir / name).is_file(), name
    for name in ("lab/notebook.md", "lab/experiments/0001/report.json", "lab/description.json"):
        assert (agent_dir / name).is_file(), name
    assert sorted(p.name for p in agent_dir.iterdir()) == ["lab"]
    assert not list(agent_dir.rglob("opening-message.txt")) and not (run_dir / "agent").exists()
    assert not (run_dir / "agent" / "host").exists()


def test_ctrl_c_ends_the_run_and_collects_the_last_checked_answer(serve):
    served = serve()
    served.call("write_notebook", THEORY)
    served.call("check_submission", answer())
    assert served.stop(signal.SIGINT) == 0
    text = "\n".join(served.lines)
    assert "You stopped the run." in text and "Experiments used: 0 of 60." in text
    assert "The last answer the agent checked was collected at the end of the run." in text
    record = json.loads((served.run_dir / "run.json").read_text())
    assert record["outcome"]["end"]["reason"] == "cancelled"
    assert record["outcome"]["submission"]["final"]["source"] == "platform_collected"


def test_the_run_ends_by_itself_when_its_time_limit_passes(serve):
    served = serve("--minutes", "0.05")
    assert "its time limit of 0.05 minutes passes" in "\n".join(served.lines)
    assert served.finish(timeout=60) == 0
    text = "\n".join(served.lines)
    assert "The time limit passed." in text and "Final answer: none." in text
    assert "  potency rank correlation: no score (missing" in text
    record = json.loads((served.run_dir / "run.json").read_text())
    assert record["outcome"]["end"]["reason"] == "time_limit"


def test_a_budget_0_sandbox_is_served_with_five_tools(serve):
    served = serve(sandbox=WET)
    assert "The agent gets 5 tools" in "\n".join(served.lines)
    code, content, _ = served.call("run_experiment", {"request": {}, "rationale": "x"})
    assert code == 1 and content["code"] == "experiments_closed"
    assert served.stop() == 0


def test_an_interrupted_run_is_listed_and_served_again_with_its_experiments(serve, tmp_path):
    served = serve()
    served.call("write_notebook", THEORY)
    served.call("run_experiment", EXPERIMENT)
    run_dir, agent_dir = served.run_dir, served.agent_dir
    served.kill()                       # as if the machine stopped: nothing closed the run
    listed = subprocess.run([str(BROADBOX), "serve", str(RECORDED), "--runs-dir", str(tmp_path / "runs"), "--list"],
                            capture_output=True, text=True, timeout=60)
    assert str(run_dir) in listed.stdout and "not ended" in listed.stdout
    assert f"agent's folder: {agent_dir}" in listed.stdout
    again = serve("--resume", run_dir)
    assert again.credential != served.credential and again.agent_dir == agent_dir
    assert (agent_dir / "lab" / "experiments" / "0001" / "report.json").is_file()
    assert (run_dir / "resume-message.txt").read_text().startswith("The run was interrupted and has resumed.")
    code, content, _ = again.call("status", {})
    assert code == 0 and content["budget"]["experiments_run"] == 1 and content["notebook_entries"] == 1
    assert again.stop() == 0
    assert "Experiments used: 1 of 60." in "\n".join(again.lines)
    ended = subprocess.run([str(BROADBOX), "serve", "--resume", str(run_dir)], capture_output=True, text=True,
                           timeout=60)
    assert ended.returncode == 1 and "already ended" in ended.stdout


def test_call_without_an_address_says_so():
    env = {k: v for k, v in os.environ.items() if k not in ("BROADBOX_URL", "BROADBOX_CREDENTIAL")}
    done = subprocess.run([str(BROADBOX), "call", "status"], env=env, capture_output=True, text=True, timeout=60)
    assert done.returncode == 2 and "BROADBOX_URL" in done.stderr


def test_a_chosen_agent_folder_under_the_sandbox_or_in_a_repository_gets_a_one_line_warning(serve, tmp_path):
    import shutil

    sandbox = tmp_path / "sandbox"
    shutil.copytree(RECORDED, sandbox, ignore=shutil.ignore_patterns("__pycache__", "runs"))
    inside = serve("--agent-dir", sandbox / "trial", sandbox=sandbox)
    warnings = [line for line in inside.lines if line.startswith("Warning:")]
    assert len(warnings) == 1 and "inside the sandbox's folder" in warnings[0]
    assert inside.agent_dir == sandbox / "trial" and inside.stop() == 0

    repository = tmp_path / "repository"
    (repository / ".git").mkdir(parents=True)
    in_git = serve("--agent-dir", repository / "trial")
    warnings = [line for line in in_git.lines if line.startswith("Warning:")]
    assert len(warnings) == 1 and "git repository" in warnings[0]
    assert in_git.stop() == 0


def test_an_agent_folder_that_is_not_empty_or_holds_the_run_is_refused(tmp_path, home):
    taken = tmp_path / "taken"
    taken.mkdir()
    (taken / "notes.txt").write_text("mine")
    env = {**os.environ, "HOME": str(home)}
    for agent_dir in (taken, tmp_path / "runs"):
        done = subprocess.run([str(BROADBOX), "serve", str(RECORDED), "--runs-dir", str(tmp_path / "runs"),
                               "--agent-dir", str(agent_dir)], capture_output=True, text=True, timeout=60, env=env)
        assert done.returncode == 1 and "--agent-dir" in done.stdout
    assert (taken / "notes.txt").read_text() == "mine" and not list((tmp_path / "runs").glob("r_*"))


def test_the_placement_warning(tmp_path):
    from broadbox.mcp_server.serving import placement_warning

    sandbox = tmp_path / "sandbox"
    (sandbox / "runs").mkdir(parents=True)
    assert "sandbox's folder" in placement_warning(sandbox / "runs" / "r_1" / "agent", sandbox)
    (tmp_path / "repo" / ".git").mkdir(parents=True)
    assert "git repository" in placement_warning(tmp_path / "repo" / "deep" / "trial", sandbox)
    (tmp_path / "shared").mkdir()
    (tmp_path / "shared" / "AGENTS.md").write_text("Build a sandbox.")
    assert "AGENTS.md" in placement_warning(tmp_path / "shared" / "trial", sandbox)
    assert placement_warning(tmp_path / "elsewhere" / "trial", sandbox) is None


GENE_NETWORK = ROOT / "examples" / "gene-network"


def test_with_several_variants_and_none_named_serve_names_the_one_it_serves_and_the_others(serve):
    served = serve(sandbox=GENE_NETWORK)
    first = served.lines[0]
    assert "(task default, variant small)." in first
    assert first.endswith("This sandbox has several variants: serving `small`; the others are `large`; "
                          "choose with --variant.")
    assert served.stop() == 0
    chosen = serve("--variant", "large", sandbox=GENE_NETWORK)
    assert "variant large)." in chosen.lines[0] and "several" not in chosen.lines[0]
    assert chosen.stop() == 0


def test_an_unknown_variant_names_the_ones_that_exist(tmp_path, home):
    done = subprocess.run([str(BROADBOX), "serve", str(GENE_NETWORK), "--variant", "default", "--runs-dir",
                           str(tmp_path / "runs")], capture_output=True, text=True, timeout=60,
                          env={**os.environ, "HOME": str(home)})
    assert done.returncode == 1 and "no variant `default`" in done.stdout and "`small`, `large`" in done.stdout


def test_the_choice_of_task_and_variant(tmp_path):
    from broadbox.mcp_server.serving import choose

    def sandbox(**entries):
        folder = tmp_path / f"s{len(list(tmp_path.iterdir()))}"
        folder.mkdir()
        data = json.loads((RECORDED / "sandbox.json").read_text())
        (folder / "sandbox.json").write_text(json.dumps({**data, **entries}))
        return folder

    assert choose(sandbox(), None, None) == ("default", "default", "")
    task, variant, note = choose(sandbox(tasks=[{"name": "growth", "variants": [{"name": "x"}, {"name": "y"}]}]),
                                 None, None)
    assert (task, variant) == ("growth", "x") and note == ("This sandbox has several variants: serving `x`; the "
                                                           "others are `y`; choose with --variant.")
    task, variant, note = choose(sandbox(tasks=[{"name": "one"}, {"name": "two"}]), None, None)
    assert (task, variant) == ("one", "default") and "several tasks: serving `one`; the others are `two`" in note
    assert choose(sandbox(variants=[{"name": "default"}, {"name": "hard"}]), None, "hard")[2] == ""


def _broken_copy(tmp_path, change):
    import shutil

    folder = tmp_path / "broken"
    shutil.copytree(NUTRIENT, folder, ignore=shutil.ignore_patterns("__pycache__"))
    change(folder)
    return folder


NUTRIENT = ROOT / "tests" / "fixtures" / "nutrient-effects-fixed"


@pytest.mark.parametrize("what", ["configuration", "functions"])
def test_a_sandbox_with_hard_failures_is_not_served_and_every_failure_is_listed(tmp_path, home, what):
    def configuration(folder):
        data = json.loads((folder / "sandbox.json").read_text())
        (folder / "sandbox.json").write_text(json.dumps({**data, "budget": "eight", "budgett": 8}))

    def functions(folder):
        (folder / "sandbox.py").write_text("import a_module_that_does_not_exist\n")

    folder = _broken_copy(tmp_path, configuration if what == "configuration" else functions)
    started = time.monotonic()
    done = subprocess.run([str(BROADBOX), "serve", str(folder), "--runs-dir", str(tmp_path / "runs")],
                          capture_output=True, text=True, timeout=60, env={**os.environ, "HOME": str(home)})
    assert done.returncode == 1 and time.monotonic() - started < 30
    lines = done.stdout.splitlines()
    assert lines[0].startswith("The sandbox has ") and "so no run starts on it" in lines[0]
    assert lines[-1] == "Run broadbox check for the full report, with how to fix each one."
    listed = [line for line in lines if line.startswith("  ")]
    if what == "configuration":
        assert len(listed) >= 2 and any("budget" in line for line in listed)
    else:
        assert any("sandbox.py" in line for line in listed)
    assert "Address:" not in done.stdout
    assert not list((tmp_path / "runs").glob("r_*")) and not (home / "broadbox-trials").exists() or \
        not list((home / "broadbox-trials").iterdir())


def test_serve_points_to_the_agent_view_check_writes_when_it_exists(serve, tmp_path):
    folder = tmp_path / "with-view"
    shutil.copytree(RECORDED, folder, ignore=shutil.ignore_patterns("__pycache__", "runs", ".broadbox"))
    (folder / ".broadbox" / "agent-view").mkdir(parents=True)
    served = serve(sandbox=folder)
    line = served.line("To read what the agent reads without starting a run")
    assert str(folder / ".broadbox" / "agent-view") in line
    assert served.stop() == 0


def test_for_helper_lets_a_fixed_bridge_find_the_run_and_removes_the_file_at_the_end(serve, home):
    # 2026-11-22: a coding assistant's trial helper (.claude/agents/broadbox-trial.md) starts
    # `broadbox call --bridge` from a fixed definition, so the bridge reads the run from the file serve writes.
    import stat

    import anyio
    from mcp import Client, StdioServerParameters

    served = serve("--for-helper")
    file = home / "broadbox-trials" / "serving.json"
    assert served.wait_for("For the coding assistant's trial helper").endswith("until the run ends.")
    assert stat.S_IMODE(file.stat().st_mode) == 0o600
    found = json.loads(file.read_text())
    assert (found["url"], found["credential"]) == (served.url, served.credential)
    env = {k: v for k, v in os.environ.items() if k not in ("BROADBOX_URL", "BROADBOX_CREDENTIAL")}
    env["HOME"] = str(home)

    async def main():
        params = StdioServerParameters(command=str(BROADBOX), args=["call", "--bridge"], env=env)
        async with Client(params, mode="legacy") as client:
            names = [t.name for t in (await client.list_tools()).tools]
            status = await client.call_tool("status", {})
            return names, status
    names, status = anyio.run(main)
    assert len(names) == 6 and not status.is_error
    assert served.stop() == 0
    assert not file.exists()
    assert served.line("This was your own trial").startswith(
        "This was your own trial, played by the coding assistant's trial helper, which cannot read your files.")


def test_a_plain_call_never_reads_the_helper_file(serve, home):
    served = serve("--for-helper")
    env = {k: v for k, v in os.environ.items() if k not in ("BROADBOX_URL", "BROADBOX_CREDENTIAL")}
    env["HOME"] = str(home)
    done = subprocess.run([str(BROADBOX), "call", "status"], env=env, capture_output=True, text=True, timeout=60)
    assert done.returncode == 2 and "--url" in done.stderr and "--for-helper" not in done.stderr
    assert served.stop() == 0


def test_a_served_agent_hands_in_a_file_from_its_folder(serve, tmp_path):
    # File answers (8.5): under `serve` the box server reads `submission/` in the agent's folder itself.
    sandbox = tmp_path / "file-answer"
    shutil.copytree(RECORDED, sandbox, ignore=shutil.ignore_patterns(".broadbox", "runs", "__pycache__"))
    data = json.loads((sandbox / "sandbox.json").read_text())
    data["final_submission"]["fields"]["predictions"].update({"as": "file", "file": "predictions.csv"})
    (sandbox / "sandbox.json").write_text(json.dumps(data, indent=2))
    served = serve(sandbox=sandbox)
    agent_dir = served.agent_dir
    assert sorted(p.name for p in agent_dir.iterdir()) == ["lab", "submission"]
    assert "and submission/, where the agent writes the files of its answer." in "\n".join(served.lines)
    predictions = answer()["answer"]["predictions"]
    rows = "".join(f"{c},{d},{v}\n" for c, curve in predictions.items() for d, v in curve.items())
    (agent_dir / "submission" / "predictions.csv").write_text("held_out_compounds,dose,predictions\n" + rows)
    served.call("write_notebook", THEORY)
    code, result, _ = served.call("submit", {"answer": {"claims": "Viability falls with dose."}})
    assert code == 0 and result["locked"] is True, result
    assert result["receipt"]["fields"]["predictions"].startswith("submission/predictions.csv, ")
    assert served.finish() == 0
    record = json.loads((served.run_dir / "run.json").read_text())
    files = record["outcome"]["submission"]["final"]["files"]
    assert [f["name"] for f in files] == ["predictions.csv"]
    assert (served.run_dir / "files" / files[0]["sha256"]).is_file()


# --- what a runner needs (overnight runs; contract 12.1, 12.4) ------------------------------------------------------

def _until(condition, timeout=30):
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.05)


def test_the_connection_file_gives_a_runner_everything_to_start_the_agent_readable_only_by_its_user(serve, tmp_path):
    import stat

    path = tmp_path / "runner" / "connection.json"
    served = serve("--connection-file", path, "--minutes", "30")
    _until(path.exists)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    found = json.loads(path.read_text())
    assert set(found) == {"connection_version", "url", "credential", "run_id", "sandbox", "task", "variant",
                          "web_access", "backend", "gpus", "run_dir", "agent_dir", "lab_dir", "submission_dir",
                          "wall_clock_s", "first_message_file", "resumed", "state_file", "tools", "tool_timeout_s",
                          "pid"}
    assert found["connection_version"] == 1
    assert (found["url"], found["credential"]) == (served.url, served.credential)
    assert Path(found["run_dir"]) == served.run_dir and Path(found["agent_dir"]) == served.agent_dir
    assert found["lab_dir"] == str(served.agent_dir / "lab") and found["submission_dir"] is None
    assert found["wall_clock_s"] == 1800 and found["resumed"] is False and found["pid"] == served.process.pid
    assert (found["backend"], found["gpus"], found["web_access"]) == ("worker", None, False)
    assert found["task"] == "default" and found["variant"] == "default" and found["sandbox"]
    assert found["tools"][0] == "describe" and "run_experiment" in found["tools"]
    opening = Path(found["first_message_file"])
    assert opening.parent == served.run_dir and opening.read_text().strip()
    state = Path(found["state_file"])
    assert state == served.run_dir / "host" / "state.json" and stat.S_IMODE(state.stat().st_mode) == 0o600
    assert json.loads(state.read_text())["state"] == "open"
    assert served.stop(signal.SIGTERM) == 0
    after = json.loads(state.read_text())
    assert after["closed"] is True and after["end_reason"] == "cancelled" and after["ended_at"]


@pytest.mark.parametrize("written, reason", [("provider_error\n", "provider_error"), ("agent_limit", "agent_limit"),
                                             ("agent_finished", "cancelled"), ("tired", "cancelled"), (None, "cancelled")])
def test_sigterm_ends_the_run_with_the_reason_the_runner_left_in_the_stop_reason_file(serve, tmp_path, written, reason):
    path = tmp_path / "stop-reason"
    served = serve("--stop-reason-file", path)
    if written is not None:
        path.write_text(written)
    assert served.stop(signal.SIGTERM) == 0
    record = json.loads((served.run_dir / "run.json").read_text())
    assert record["outcome"]["end"]["reason"] == reason
    if reason != "cancelled":
        assert f"Stopped by the runner ({reason}). Closing the run." in served.lines


def test_the_backend_and_gpu_options_are_checked_and_belong_to_a_new_run(tmp_path, home):
    env = {**os.environ, "HOME": str(home)}
    done = subprocess.run([str(BROADBOX), "serve", str(RECORDED), "--backend", "inline", "--runs-dir",
                           str(tmp_path / "runs")], capture_output=True, text=True, timeout=60, env=env)
    assert done.returncode == 2 and "--backend" in done.stderr
    done = subprocess.run([str(BROADBOX), "serve", "--resume", str(tmp_path / "nowhere"), "--gpus", "all"],
                          capture_output=True, text=True, timeout=60, env=env)
    assert done.returncode != 0 and "--gpus" in done.stdout + done.stderr


def test_a_docker_run_lets_an_agent_of_another_user_write_its_folder_and_read_the_lab(tmp_path):
    import stat

    from broadbox.mcp_server.serving import share_agent_folder
    from broadbox.server.lab import LabFolder

    agent, submission = tmp_path / "agent", tmp_path / "agent" / "submission"
    submission.mkdir(parents=True)
    share_agent_folder(agent, submission)
    for folder in (agent, submission):
        assert stat.S_IMODE(folder.stat().st_mode) == 0o1777
    old = os.umask(0o077)
    try:
        lab = LabFolder(agent / "lab")
        lab.write_experiment(1, {"x": 1}, {"y": 2}, [])
        lab.append_log({"experiment": 1})
    finally:
        os.umask(old)
    for path in [agent / "lab", *(agent / "lab").rglob("*")]:
        mode = stat.S_IMODE(path.stat().st_mode)
        assert mode == (0o755 if path.is_dir() else 0o644), (path, oct(mode))


def test_a_stop_while_serve_prints_its_connection_still_closes_the_run(tmp_path, home, monkeypatch):
    # Regression (code review, 2026-12-01): the stop handlers were installed before the `try`, so a SIGTERM that
    # arrived while serve printed the connection skipped `finish` and left the run and its state file open. The
    # stop is simulated as the KeyboardInterrupt serve's own handler raises, during the printing.
    import io

    from broadbox.mcp_server import serving

    monkeypatch.setenv("HOME", str(home))
    clean = tmp_path / "served" / RECORDED.name
    shutil.copytree(RECORDED, clean, ignore=shutil.ignore_patterns(".broadbox", "runs", "__pycache__"))
    served = serving.start_run(clean, runs_dir=tmp_path / "runs", backend="worker")

    def interrupted(*args, **kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(serving, "connection_text", interrupted)
    out = io.StringIO()
    assert serving.serve(served, repo=ROOT, out=out) == 0
    state = json.loads((served.run_dir / "host" / "state.json").read_text())
    assert state["closed"] is True and state["end_reason"] == "cancelled"
    assert "Stopped. Closing the run." in out.getvalue()
