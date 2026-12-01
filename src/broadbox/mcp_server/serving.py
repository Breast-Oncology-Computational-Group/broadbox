"""What `broadbox serve` does: one run of a creator's sandbox, served over HTTP, then closed, evaluated and
summed up in plain words (contract 12.1, 12.8, 17.5, 8.5, 11.5).

A run made this way is a run BroadBox did not launch, on the creator's own sandbox and machine: `purpose:
creator_local` (so `world.entrant_view: creator`) and `agent_identity_source: self_reported` (11.4, 11.5).
"""

from __future__ import annotations

import dataclasses
import json
import os
import secrets
import shlex
import shutil
import signal
import sys
import time
from pathlib import Path

from broadbox.config import read_rubric, read_sandbox
from broadbox.runtime import RuntimeOpenError, WorldError, open_runtime
from broadbox.server import RunOpenError, open_run, reopen_run
from broadbox.server.server import new_run_id
from broadbox.spec import format_number, read_specification
from broadbox.text import NO_SPEND_CAP, RunLimits, compose_opening_message, read_instructions_file

from .client import CREDENTIAL_ENV, URL_ENV
from .http import HttpServer, RunTable

DEFAULT_RUN_MINUTES = 180            # the contract's standard example (12.4), for a sandbox with no `limits.run_minutes`
BACKENDS = ("worker", "docker")
CONNECTION_VERSION = 1
TOOL_TIMEOUT_S = 300                 # set in every agent program (7.16, 12.3)
OPENING_FILE = "opening-message.txt"
RESUME_FILE = "resume-message.txt"
TRIALS_DIR = "broadbox-trials"     # under the home folder: the default parent of each run's agent folder
HELPER_FILE = "serving.json"          # in ~/broadbox-trials/: the run `serve --for-helper` serves (see helper_file)
INSTRUCTION_FILES = ("AGENTS.md", "CLAUDE.md")
RESUME_MESSAGE = ("The run was interrupted and has resumed. Your budget, experiments and notebook are unchanged; "
                  "read them with the status tool.")   # 12.10, word for word


def identity(agent_dir: Path) -> dict:
    return {"agent_identity_source": "self_reported",
            "launch": {"by": "broadbox serve", "transport": "mcp_http", "agent_isolated": False,
                       "agent_dir": str(agent_dir)}}


# "Isolated", "self-reported" and "model provider" meant nothing to the scientists who read this (rehearsals of
# 2026-11-20). The run record still says `agent_identity_source: self_reported` and `agent_isolated: false`.
NOT_ISOLATED = ("This agent is not walled off. It runs on your computer and can open any of your files, this "
                "sandbox's hidden answers included. So this trial is only your own rough look, never an official "
                "score; when BroadBox runs agents itself, they will not see your files.")
CODE_WORDS = {
    "invalid_request": "the request did not fit the request format",
    "held_out": "the request named a case kept back for scoring",
    "over_budget": "not enough budget was left",
    "limit_reached": "the experiment limit was reached",
    "experiments_closed": "this sandbox has no experiments",
    "notebook_required": "the notebook entry that must come first was missing",
    "invalid_submission": "the answer did not fit the answer format",
    "run_check_failed": "the program answer failed its run on the example requests",
    "run_closed": "the run had already ended",
    "server_fault": "something failed while answering it",
}
AGENT_VIEW = Path(".broadbox") / "agent-view"   # written by `broadbox check`: what the agent reads, without a run
PROBLEMS_SHOWN = 10


class ServeError(RuntimeError):
    """A problem `broadbox serve` reports in plain words and stops on."""


@dataclasses.dataclass
class Served:
    box: object
    runtime: object | None
    run_dir: Path
    agent_dir: Path
    opening_path: Path
    sandbox_dir: Path
    resumed: bool = False
    problems: list = dataclasses.field(default_factory=list)
    choice: str = ""        # how the task and variant were chosen when the creator named none and there are several

    @property
    def lab_dir(self) -> Path:
        return self.agent_dir / "lab"


def declared_run_minutes(variant):
    """The wall-clock minutes a run of `variant` gets when the command line names none: the variant's
    `limits.run_minutes` (a request, which the runner may lower; 5.4), else `DEFAULT_RUN_MINUTES`."""
    declared = (variant.effective.get("limits") or {}).get("run_minutes")
    return DEFAULT_RUN_MINUTES if declared is None else declared


def _gigabytes(n: float) -> str:
    return f"{max(1, round(n / 1e9))} GB"


def machine_limits(run_minutes, run_dir: Path, *, cpus=None, memory=None, disk=None, gpu=None) -> RunLimits:
    """The six values of 12.5 for a run on this machine. Nothing enforces them under `broadbox serve`, so by
    default they describe the machine itself; the model spending is not capped."""
    if memory is None:
        try:
            memory = _gigabytes(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES"))
        except (ValueError, OSError, AttributeError):
            memory = "the machine's"
    if disk is None:
        disk = _gigabytes(shutil.disk_usage(run_dir).free)
    return RunLimits(run_minutes=run_minutes, cpus=cpus or os.cpu_count() or 1, memory=memory, disk=disk,
                     gpu=gpu or "no GPU", spend_cap_usd=NO_SPEND_CAP)


def _rubrics(rt) -> dict:
    out = {}
    for r in rt.variant.results:
        pointer = r.declaration.get("rubric")
        if r.method == "judged" and pointer:
            rubric, _ = read_rubric(pointer, rt.folder, rt.variant.name)
            if rubric is not None:
                out[r.name] = dict(rubric.raw)
    return out


def opening_message(rt, world, limits: RunLimits):
    folder = Path(rt.folder)
    spec = read_specification(folder) if (folder / "SPECIFICATION.md").is_file() else None
    return compose_opening_message(rt.variant, instructions=read_instructions_file(folder, rt.variant), spec=spec,
                                   public_lists=world.public, limits=limits, rubrics=_rubrics(rt),
                                   example_requests=rt.example_requests()
                                   if rt.variant.final_submission.program_fields else None)


def _problem_lines(problems) -> list[str]:
    lines = [f"  {p.path}: {p.message}" if getattr(p, "path", None) not in (None, "$") else f"  {p.message}"
             for p in problems[:PROBLEMS_SHOWN]]
    if len(problems) > PROBLEMS_SHOWN:
        lines.append(f"  ... and {len(problems) - PROBLEMS_SHOWN} more.")
    return lines


def not_ready(problems) -> ServeError:
    """The sandbox's own problems (the configuration as read, and the creator's functions), every one shown:
    a sandbox with any of them does not start a run."""
    word = "problem" if len(problems) == 1 else "problems"
    return ServeError("\n".join([f"The sandbox has {len(problems)} {word}, so no run starts on it:",
                                 *_problem_lines(problems),
                                 "Run broadbox check for the full report, with how to fix each one."]))


def choose(folder: Path, task: str | None, variant: str | None) -> tuple[str, str, str]:
    """The task and variant to serve, and a sentence on the choice. Without a name: `default` when there is one,
    else the first in the file, and the sentence names the others and the option that picks them."""
    read = read_sandbox(folder)
    if read.sandbox is None:
        raise not_ready(read.problems)
    tasks = [t.name for t in read.sandbox.tasks]
    notes = []

    def pick(kind, given, names):
        if given is not None:
            if given not in names:
                raise ServeError(f"This sandbox has no {kind} `{given}`. Its {kind}s: "
                                 + ", ".join(f"`{n}`" for n in names) + ".")
            return given
        chosen = "default" if "default" in names else names[0]
        if len(names) > 1:
            others = ", ".join(f"`{n}`" for n in names if n != chosen)
            notes.append(f"This sandbox has several {kind}s: serving `{chosen}`; the others are {others}; "
                         f"choose with --{kind}.")
        return chosen

    task = pick("task", task, tasks)
    variant = pick("variant", variant, [v.name for v in read.sandbox.task(task).variants])
    return task, variant, " ".join(notes)


def default_agent_dir(run_id: str) -> Path:
    return Path.home() / TRIALS_DIR / run_id


def helper_file() -> Path:
    """Where `serve --for-helper` puts the address and credential of the run it serves, so that a coding
    assistant's trial helper (`.claude/agents/broadbox-trial.md`) reaches the run through `broadbox call --bridge`
    without either being written into the helper's definition. The one place a credential is on disk: readable
    only by its owner, beside the agents' folders, away from the sandbox and the repository, and removed when the
    run ends (2026-11-22)."""
    return Path.home() / TRIALS_DIR / HELPER_FILE


def write_helper_file(path: Path, url: str, credential: str, run_id: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump({"url": url, "credential": credential, "run_id": run_id}, f)
    os.chmod(path, 0o600)


def remove_helper_file(path: Path, run_id: str) -> None:
    """Remove the file only while it still names this run: a later `serve --for-helper` may have replaced it."""
    try:
        if json.loads(path.read_text(encoding="utf-8")).get("run_id") == run_id:
            path.unlink()
    except (OSError, ValueError):
        pass


def read_helper_file(path: Path | None = None) -> tuple[str, str] | None:
    try:
        found = json.loads((path or helper_file()).read_text(encoding="utf-8"))
        return found["url"], found["credential"]
    except (OSError, ValueError, KeyError, TypeError):
        return None


def placement_warning(agent_dir: Path, sandbox_dir: Path) -> str | None:
    """One line when the agent's folder sits where an agent program would find the sandbox's files or someone
    else's instructions: under the sandbox folder, inside a git repository, or below an instruction file."""
    agent_dir, sandbox_dir = Path(agent_dir).resolve(), Path(sandbox_dir).resolve()
    if agent_dir == sandbox_dir or sandbox_dir in agent_dir.parents:
        return (f"Warning: the agent's folder is inside the sandbox's folder {sandbox_dir}, so the agent starts "
                "among your sandbox's files.")
    for parent in (agent_dir, *agent_dir.parents):
        if (parent / ".git").exists():
            return (f"Warning: the agent's folder is inside the git repository {parent}, so the agent program may "
                    "load that repository's instruction files.")
        found = [name for name in INSTRUCTION_FILES if (parent / name).is_file()]
        if found and parent != Path.home():
            return (f"Warning: {parent / found[0]} is above the agent's folder, so the agent program may load it "
                    "as its instructions.")
    return None


def _make_agent_dir(agent_dir: Path) -> None:
    if agent_dir.exists() and (not agent_dir.is_dir() or any(agent_dir.iterdir())):
        raise ServeError(f"The agent's folder {agent_dir} already exists and is not empty. Choose another with "
                         "--agent-dir.")
    agent_dir.mkdir(parents=True, exist_ok=True)


def start_run(folder, *, task=None, variant=None, seed=None, run_minutes=None,
              runs_dir=None, agent_dir=None, cpus=None, memory=None, disk=None, gpu=None,
              backend="worker", image=None, gpus=None) -> Served:
    """Open a new run of the sandbox in `folder`, compose the opening message and write it into the run folder.
    The agent's folder, which holds only `lab/` (and `submission/` when the answer has files), is `agent_dir`
    (default `~/broadbox-trials/<run_id>`), apart from the run folder (default `<folder>/runs/<run_id>`).
    `run_minutes` None means the variant's `limits.run_minutes`, or `DEFAULT_RUN_MINUTES` when it declares none.

    `backend`: `worker` (the sandbox's code in a local process) or `docker` (in the sandbox's image, built by
    `broadbox check --full`; `image` names another tag). `gpus`: the GPUs the sandbox's code may use (`all`, `1`,
    `device=0`); with `docker` they are passed to `docker run --gpus` on the containers that hold the model, and
    either way those calls run inside the worker's own process. `gpu` is only what the agent is told about its
    own machine."""
    folder = Path(folder).resolve()
    if not (folder / "sandbox.json").is_file():
        raise ServeError(f"There is no sandbox.json in {folder}. Run this command in a sandbox's folder, or name "
                         "the folder.")
    task, variant, choice = choose(folder, task, variant)
    runs_dir = Path(runs_dir).resolve() if runs_dir else folder / "runs"
    run_id = new_run_id()
    run_dir = runs_dir / run_id
    agent_dir = Path(agent_dir).expanduser().resolve() if agent_dir else default_agent_dir(run_id)
    if agent_dir == run_dir or run_dir in agent_dir.parents or agent_dir in run_dir.parents:
        raise ServeError("The agent's folder cannot be the run folder, inside it, or around it: the run folder "
                         "holds the hidden world. Choose another with --agent-dir.")
    agent_existed = agent_dir.exists()
    _make_agent_dir(agent_dir)
    (run_dir / "host").mkdir(parents=True)

    def clean_up():
        shutil.rmtree(run_dir, ignore_errors=True)
        if not agent_existed:
            shutil.rmtree(agent_dir, ignore_errors=True)

    if backend not in ("inline", *BACKENDS):
        clean_up()
        raise ServeError(f"`{backend}` is not a backend broadbox serve uses; use worker or docker.")
    options = {}
    if gpus:
        options["gpus"] = gpus
    if backend == "docker" and image:
        options["image"] = image
    try:
        rt = open_runtime(folder, task, variant, backend, store=run_dir / "host" / "worlds", **options)
    except RuntimeOpenError as e:
        clean_up()
        if getattr(e, "problems", None):
            raise not_ready(e.problems) from None
        raise ServeError(f"The sandbox could not be opened: {e}") from None
    try:
        if rt.problems:
            raise not_ready(rt.problems)
        if rt.has_instances and seed is None:
            seed = secrets.randbelow(2**31)   # never printed: seeds stay out of what people and agents read
        elif not rt.has_instances and seed is not None:
            raise ServeError("This sandbox has one fixed world, so it takes no seed. Leave out --seed.")
        try:
            world = rt.build_world(seed)
        except (WorldError, ValueError) as e:
            raise ServeError(f"The world could not be built: {e}") from None
        if run_minutes is None:
            run_minutes = declared_run_minutes(rt.variant)
        limits = machine_limits(run_minutes, run_dir, cpus=cpus, memory=memory, disk=disk, gpu=gpu)
        message = opening_message(rt, world, limits)
        box = open_run(rt, run_dir=run_dir, world=world, lab_dir=agent_dir / "lab", limits=limits,
                       purpose="creator_local", opening_message=message, identity=identity(agent_dir),
                       run_id=run_id)
    except RunOpenError as e:
        rt.close()
        clean_up()
        raise ServeError(str(e)) from None
    except BaseException:
        rt.close()
        clean_up()
        raise
    if backend == "docker":
        share_agent_folder(agent_dir, box.submission_dir)
    # 12.4: never an instruction file the agent finds on disk. It stays in the run folder, for the creator.
    opening_path = run_dir / OPENING_FILE
    opening_path.write_text(message.text, encoding="utf-8")
    return Served(box=box, runtime=rt, run_dir=run_dir, agent_dir=agent_dir, opening_path=opening_path,
                  sandbox_dir=folder, problems=[p.message for p in message.problems], choice=choice)


def share_agent_folder(agent_dir: Path, submission_dir: Path) -> None:
    """With `--backend docker` the agent usually runs in a container as another user (uid 1000) while the box
    server runs as the host's user. The agent's folder and `submission/` are made writable by every user
    (1777: anyone may add files, only a file's owner may remove it), so the agent can work and hand in files;
    `lab/` stays the box server's own, readable by all (`server/lab.py`). The agent must leave its answer files
    readable (mode 644, a umask of 022)."""
    for folder in (agent_dir, submission_dir):
        if folder.is_dir():
            os.chmod(folder, 0o1777)


def resume_run(run_dir) -> Served:
    """Reopen an interrupted run (7.5 `reopen_run`) on the backend, image and GPUs it started with. Its
    experiments, budget and notebook are kept; its clock kept running while nothing served it."""
    run_dir = Path(run_dir).resolve()
    try:
        box = reopen_run(run_dir)
    except RunOpenError as e:
        raise ServeError(str(e)) from None
    if box.state != "open":
        box.shutdown()
        raise ServeError("This run has already ended. Its records are in " + str(run_dir) + ".")
    (run_dir / RESUME_FILE).write_text(RESUME_MESSAGE + "\n", encoding="utf-8")
    agent_dir = (box.run_record().get("launch") or {}).get("agent_dir")
    return Served(box=box, runtime=None, run_dir=run_dir,
                  agent_dir=Path(agent_dir) if agent_dir else run_dir / "agent",
                  opening_path=run_dir / OPENING_FILE, sandbox_dir=Path(box.rt.folder), resumed=True)


def list_runs(runs_dir) -> list[dict]:
    """The run folders under `runs_dir` with their state, newest first, read from each `run.json`."""
    out = []
    for path in sorted(Path(runs_dir).glob("*/run.json"), key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        outcome = record.get("outcome") or {}
        out.append({"run_dir": path.parent, "run_id": record.get("run_id"), "started_at": record.get("started_at"),
                    "experiments": (record.get("experiments") or {}).get("charged", 0),
                    "ended": (outcome.get("end") or {}).get("reason"),
                    "agent_dir": (record.get("launch") or {}).get("agent_dir"),
                    "launched_by_serve": (record.get("launch") or {}).get("by") == "broadbox serve"})
    return out


# --- what serve prints ---------------------------------------------------------------------------------------


def connection_text(served: Served, url: str, credential: str, *, repo: Path, web_access) -> str:
    box = served.box
    auth = f"Bearer {credential}"
    claude_json = json.dumps({"type": "http", "url": url, "headers": {"Authorization": auth},
                              "timeout": TOOL_TIMEOUT_S * 1000}, separators=(",", ":"))
    opencode_json = json.dumps({"$schema": "https://opencode.ai/config.json", "mcp": {"servers": {"lab": {
        "type": "remote", "url": url, "oauth": False, "headers": {"Authorization": auth},
        "timeout": {"execution": TOOL_TIMEOUT_S * 1000}}}}}, separators=(",", ":"))
    codex = (f"codex -c 'mcp_servers.lab.url=\"{url}\"' "
             f"-c 'mcp_servers.lab.http_headers={{\"Authorization\"=\"{auth}\"}}' "
             f"-c mcp_servers.lab.tool_timeout_sec={TOOL_TIMEOUT_S}")
    claude_start = "ENABLE_TOOL_SEARCH=false claude"
    if not web_access:
        codex += " -c 'web_search=\"disabled\"'"
        claude_start += " --disallowedTools WebSearch WebFetch"
    tools = ", ".join(box.tools)
    wall = ((box.run_record().get("environment") or {}).get("limits") or {}).get("wall_clock_s")
    minutes = None if wall is None else wall / 60
    first = (f"give it the whole text of {served.run_dir / RESUME_FILE} as its next message" if served.resumed
             else f"give it the whole text of {served.opening_path} as its first message")
    ends = "when the agent hands in its final answer, " + (
        f"when its {minutes:g} minutes have passed, " if minutes is not None else "") + "or when BroadBox is stopped"
    lines = [
        ("BroadBox has resumed run " if served.resumed else "BroadBox is serving run ") + f"{box.run_id} of the "
        f"sandbox {box.rt.sandbox.name} (task {box.variant.task}, variant {box.variant.name})."
        + (f" {served.choice}" if served.choice else ""),
        "",
        # The scientist's steps first: they used to be spread over 40 lines (rehearsals of 2026-11-20).
        "To start the trial (the one step the scientist does by hand):",
        "  1. Open a new terminal window.",
        f"  2. Paste: cd {shlex.quote(str(served.agent_dir))}",
        "  3. Start your agent program there with its settings below: for Claude Code or Codex CLI, paste its lines "
        "one at a time; for OpenCode, first save its settings in that folder as opencode.jsonc.",
        f"  4. When the program is ready, {first}.",
        f"  5. Keep BroadBox running. The run ends {ends} with Ctrl-C.",
        "",
        NOT_ISOLATED,
        "",
        f"The agent gets {len(box.tools)} tools from the MCP server named lab: {tools}.",
        "",
        f"Address:     {url}",
        f"Credential:  {credential}",
        "The credential is a one-time password for this run; it stops working when the run ends. Do not share it.",
        "",
        f"Agent's folder: {served.agent_dir}",
        "It holds only lab/, where every report and the notebook are saved as files"
        + (", and submission/, where the agent writes the files of its answer." if box.variant
           .final_submission.file_fields else "."),
        "It is apart from your sandbox so the agent does not start among your sandbox's files.",
    ]
    warning = placement_warning(served.agent_dir, served.sandbox_dir)
    if warning:
        lines.append(warning)
    lines += [
        "",
        "Claude Code. Add the server for that folder only, then start Claude Code there:",
        f"  claude mcp add-json lab '{claude_json}'",
        f"  {claude_start}",
        "  Remove the server afterwards with: claude mcp remove lab",
        "",
        "Codex CLI. Start it with the server given on the command line (your config files stay as they are):",
        f"  {codex}",
        "",
        "OpenCode. Put this in opencode.jsonc in that folder (the OpenCode V2 form; OpenCode V1 takes the "
        "server directly under \"mcp\", with \"timeout\": " + str(TOOL_TIMEOUT_S * 1000) + "):",
        f"  {opencode_json}",
        "",
        "An agent program that can only start a local server process can use the stdio bridge instead. Command:",
        f"  uv run --project {repo} broadbox call --bridge",
        f"  with the environment {URL_ENV}={url} and {CREDENTIAL_ENV}={credential}",
        "Each of these settings sends the credential as the header \"Authorization: Bearer <credential>\".",
        "",
    ]
    if served.resumed:
        lines += [f"Message to continue: {served.run_dir / RESUME_FILE}",
                  "Send it to the agent as its next prompt. The run's clock kept running while it was not served.",
                  f"Its first message is still here: {served.opening_path}"]
    else:
        lines += [f"Opening message: {served.opening_path}",
                  "Give the whole file to the agent as its first prompt. It is kept out of the agent's folder."]
    view = served.sandbox_dir / AGENT_VIEW
    if view.is_dir():
        lines.append(f"To read what the agent reads without starting a run, see {view}, which broadbox check "
                     "writes.")
    if served.problems:
        lines.append(f"The opening message has {len(served.problems)} problems. Run broadbox check to see them.")
    lines += [
        f"Run folder: {served.run_dir}",
        "It holds the records and the hidden world under host/. The agent never needs it.",
        "",
    ]
    if not web_access:
        lines += ["This sandbox does not allow the web, and the opening message says so. Nothing here enforces it. "
                  "The settings above turn off each program's own web tools, but the agent's shell can still "
                  "reach the web.", ""]
    lines += [
        "The run ends when the agent hands in its final answer, when "
        + (f"its time limit of {minutes:g} minutes passes" if minutes is not None else "you stop it")
        + ", or when you press Ctrl-C.",
    ]
    return "\n".join(lines)


END_WORDS = {
    "agent_finished": "The agent handed in its final answer.",
    "time_limit": "The time limit passed.",
    "cancelled": "You stopped the run.",
    "sandbox_error": "The sandbox's own code kept failing, so the run stopped.",
    "platform_error": "BroadBox itself failed, so the run stopped.",
}


def _number(value) -> str:
    if isinstance(value, float):
        return f"{value:.4g}"
    return str(value)


def summary_text(served: Served, evaluation: dict | None, *, evaluation_error: str | None = None,
                 helper: bool = False) -> str:
    box, run_dir = served.box, served.run_dir
    record = box.run_record()
    experiments = record.get("experiments") or {}
    outcome = record.get("outcome") or {}
    end = outcome.get("end") or {}
    final = (outcome.get("submission") or {}).get("final") or {}
    lines = ["", "The run has ended.", END_WORDS.get(end.get("reason"), f"It ended with the reason {end.get('reason')}.")]
    charged = experiments.get("charged", 0)
    spent = experiments.get("credits_spent")
    left = experiments.get("credits_left")
    priced = spent is not None and str(spent) != str(charged)
    budget = box.variant.budget
    line = f"Experiments used: {charged}" + (f" of {format_number(budget)}" if budget and not priced else "") + "."
    if priced:
        line += f" Credits spent: {spent}. Credits left: {left}."
    if experiments.get("repeats"):
        line += f" Repeated requests answered free: {experiments['repeats']}."
    lines.append(line)
    refused = box.refused_calls()
    if refused:
        lines.append(f"Refused requests: {sum(r['count'] for r in refused)}, none counted against the budget.")
        lines += [f"  {r['tool']}: {r['code']}" + (f" ({CODE_WORDS[r['code']]})" if r["code"] in CODE_WORDS else "")
                  + f", {r['count']} time" + ("s" if r["count"] != 1 else "") for r in refused]
    else:
        lines.append("Refused requests: none.")
    source = final.get("source")
    if source == "agent_submitted":
        checks = final.get("checks", 0)
        times = {0: "without checking it first", 1: "after checking it once", 2: "after checking it twice"}.get(
            checks, f"after checking it {checks} times")
        lines.append(f"Final answer: the agent handed it in at {_clock(final.get('locked_at'))}, {times}.")
    elif source == "platform_collected":
        validity = "It passed the answer checks." if final.get("validity") == "valid" else \
            "It failed the answer checks, so it gets no number."
        lines.append("Final answer: the agent did not hand one in. The last answer the agent checked was collected "
                     f"at the end of the run. {validity}")
    else:
        lines.append("Final answer: none. The agent handed in no answer and checked none, so nothing was "
                     "collected.")
    if evaluation_error:
        lines.append(f"The evaluation could not run: {evaluation_error}")
    elif evaluation is not None:
        lines.append("Results (raw scores; part 3 of the report of BroadBox's test shows what other answers score "
                     "on the same results):")
        for name, result in (evaluation.get("results") or {}).items():
            status = result.get("status")
            text = f"  {name.replace('_', ' ')}: "
            if status == "scored" and "value" in result:
                text += _number(result["value"])
            else:
                text += f"no score ({str(status).replace('_', ' ')}"
                if result.get("reason"):
                    text += ": " + str(result["reason"]).replace("`", "")
                text += ")"
            lines.append(text)
        if not evaluation.get("results"):
            lines.append("  This task declares no results.")
    lines += [
        f"Reasoning record (notebook and experiments in one timeline): {run_dir / 'reasoning.md'}",
        f"Run record: {run_dir / 'run.json'}",
        f"Lab folder: {served.lab_dir}",
        "This was your own trial, played by the coding assistant's trial helper, which cannot read your files. Its "
        "score is never an official one." if helper else
        "This was your own trial. The agent could read your files, so its score proves little and is never an "
        "official one.",
    ]
    return "\n".join(lines)


def _clock(stamp) -> str:
    """A record's UTC stamp as this computer's local time of day, "14:32"."""
    from broadbox.server.clock import parse_stamp

    try:
        return parse_stamp(stamp).astimezone().strftime("%H:%M")
    except (TypeError, ValueError):
        return str(stamp)


# --- the loop ----------------------------------------------------------------------------------------------------


def _raise_interrupt(signum, frame):
    raise KeyboardInterrupt


def first_message_path(served: Served) -> Path:
    """The file holding the exact message the agent is given first: the opening message, or for a resumed run
    the message to continue."""
    return served.run_dir / RESUME_FILE if served.resumed else served.opening_path


def connection_data(served: Served, url: str, credential: str) -> dict:
    """What `--connection-file` holds (see `AGENTS.md`, "The connection file")."""
    box = served.box
    wall = ((box.run_record().get("environment") or {}).get("limits") or {}).get("wall_clock_s")
    return {"connection_version": CONNECTION_VERSION, "url": url, "credential": credential, "run_id": box.run_id,
            "sandbox": box.rt.sandbox.name, "task": box.variant.task, "variant": box.variant.name,
            "web_access": bool(box.variant.web_access), "backend": box.rt.backend.name,
            "gpus": getattr(box.rt.backend, "gpus", None),
            "run_dir": str(served.run_dir), "agent_dir": str(served.agent_dir), "lab_dir": str(served.lab_dir),
            "submission_dir": str(box.submission_dir) if box.submission_dir.is_dir() else None,
            "wall_clock_s": wall, "first_message_file": str(first_message_path(served)),
            "resumed": served.resumed, "state_file": str(box.state_path), "tools": list(box.tools),
            "tool_timeout_s": TOOL_TIMEOUT_S, "pid": os.getpid()}


def write_private_json(path: Path, data: dict) -> None:
    """Write `data` to `path` atomically, readable by this user only (mode 600)."""
    path = Path(path).expanduser().resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
        f.write("\n")
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def stop_reason(path) -> str:
    """The end reason a runner left in `path` before stopping the run (`--stop-reason-file`): one of the end
    reasons of 11.6 on the first line, or `cancelled` when the file is missing or holds anything else."""
    from broadbox.records import END_REASONS

    if path is None:
        return "cancelled"
    try:
        text = Path(path).read_text(encoding="utf-8").strip().splitlines()
    except (OSError, UnicodeDecodeError):
        return "cancelled"
    reason = text[0].strip() if text else ""
    return reason if reason in END_REASONS and reason != "agent_finished" else "cancelled"


def serve(served: Served, *, host="127.0.0.1", port=0, repo: Path, out=sys.stdout, poll: float = 0.5,
          on_ready=None, helper: bool = False, connection_file=None, stop_reason_file=None) -> int:
    """Serve the run until the agent locks its answer, the time limit passes or the creator stops it (Ctrl-C or
    SIGTERM); then close the run, evaluate it, write the records and print what happened. Returns an exit code.
    With `helper`, the address and credential also go in `helper_file()` until the run ends. With
    `connection_file`, the address, credential and paths are written there once the server listens."""
    box = served.box
    runs = RunTable()
    credential = runs.add(box)
    try:
        http = HttpServer(runs, host=host, port=port)
    except OSError as e:
        raise ServeError(f"Could not listen on {host}:{port}: {e.strerror or e}.") from None
    http.start()
    previous: dict = {}
    reason = "agent_finished"
    # Everything from here is inside the `try`, so a stop that arrives while the handlers are installed or the
    # connection is printed still closes the run (code review, 2026-12-01).
    try:
        # Ctrl-C and a plain kill both stop the run the same way, also when a shell started this process in the
        # background with SIGINT ignored.
        if _main_thread():
            for signum in (signal.SIGINT, signal.SIGTERM):
                previous[signum] = signal.signal(signum, _raise_interrupt)
        print(connection_text(served, http.url, credential, repo=repo, web_access=box.variant.web_access),
              file=out, flush=True)
        if helper:
            write_helper_file(helper_file(), http.url, credential, box.run_id)
            print(f"For the coding assistant's trial helper, the address and credential are also in "
                  f"{helper_file()}, readable only by you, until the run ends.", file=out, flush=True)
        if connection_file is not None:
            write_private_json(Path(connection_file), connection_data(served, http.url, credential))
        if on_ready is not None:
            on_ready(http.url, credential)
        while True:
            if box.state != "open":
                print("\nThe agent handed in its final answer. Closing the run.", file=out, flush=True)
                time.sleep(1.0)   # the reply to submit is on its way out
                break
            if box.time_is_up():
                reason = "time_limit"
                print("\nThe time limit has passed. Closing the run.", file=out, flush=True)
                break
            time.sleep(poll)
    except KeyboardInterrupt:
        reason = stop_reason(stop_reason_file)
        print("\nStopped. Closing the run." if reason == "cancelled" else
              f"\nStopped by the runner ({reason}). Closing the run.", file=out, flush=True)
    finally:
        for signum, handler in previous.items():
            signal.signal(signum, handler)
        http.stop()
        if helper:
            remove_helper_file(helper_file(), box.run_id)
    return finish(served, reason, out=out, helper=helper)


def finish(served: Served, reason: str, *, out=sys.stdout, helper: bool = False) -> int:
    box = served.box
    evaluation, error = None, None
    try:
        box.close(reason)
        try:
            evaluation = box.evaluate()
        except Exception as e:  # noqa: BLE001 - say so in plain words; the run's records stay complete
            error = str(e) or type(e).__name__
        box.write_records()
        print(summary_text(served, evaluation, evaluation_error=error, helper=helper), file=out, flush=True)
    finally:
        box.shutdown()
        if served.runtime is not None:
            served.runtime.close()
    return 0


def _main_thread() -> bool:
    import threading

    return threading.current_thread() is threading.main_thread()
