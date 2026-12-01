"""`broadbox serve`: a box server for one run, for an agent that connects over plain MCP (contract 12.1, 12.8,
17.5). See `broadbox/mcp_server/AGENTS.md`."""

from __future__ import annotations

import argparse
from pathlib import Path

import broadbox


def register(subparsers) -> None:
    p = subparsers.add_parser(
        "serve", help="Serve one run of a sandbox to an agent program over MCP.",
        description="Start a run of the sandbox in FOLDER and serve it as the MCP server named lab, on this "
                    "machine only. It prints the address, the run credential, settings to paste into Claude Code, "
                    "Codex CLI or OpenCode, and where the agent's first message was written. It runs until the "
                    "agent locks its final submission, the time limit passes, or you press Ctrl-C. Then it "
                    "evaluates the run and prints what happened. The agent is not isolated from your files, so "
                    "the result is your own trial and never an official score.")
    p.add_argument("folder", nargs="?", default=".", help="The sandbox's folder (default: this folder).")
    p.add_argument("--task", default=None,
                   help="The task to run. Default: the one named default, else the first; serve names the "
                        "others.")
    p.add_argument("--variant", default=None,
                   help="The variant to run. Default: the one named default, else the first; serve names the "
                        "others.")
    p.add_argument("--seed", type=int, default=None,
                   help="For a sandbox that builds its worlds from seeds: the seed of the world. Default: a random "
                        "one, never shown.")
    p.add_argument("--minutes", type=float, default=None,
                   help="Wall-clock minutes for the whole run (default: the sandbox's `limits.run_minutes`, else 180).")
    p.add_argument("--host", default="127.0.0.1", help="The address to listen on (default: 127.0.0.1, this "
                                                       "machine only).")
    p.add_argument("--port", type=int, default=0, help="The port (default: any free port).")
    p.add_argument("--runs-dir", default=None, help="Where run folders go: the records and the hidden world "
                                                    "(default: FOLDER/runs).")
    p.add_argument("--agent-dir", default=None,
                   help="The folder the agent program is started in. It holds only lab/, and submission/ when "
                        "the answer has files. Default: "
                        "~/broadbox-trials/<run id>, away from the sandbox and its repository.")
    p.add_argument("--cpus", type=int, default=None, help="CPUs to state to the agent (default: this machine's).")
    p.add_argument("--memory", default=None, help="Memory to state to the agent, as text such as \"8 GB\" "
                                                  "(default: this machine's).")
    p.add_argument("--disk", default=None, help="Disk to state to the agent (default: free space here).")
    p.add_argument("--gpu", default=None, help="GPU to state to the agent (default: \"no GPU\").")
    p.add_argument("--backend", choices=("worker", "docker"), default="worker",
                   help="Where the sandbox's code runs: worker, a process on this machine (default), or docker, "
                        "the sandbox's image built by broadbox check --full (no network, hidden files mounted only "
                        "there).")
    p.add_argument("--image", default=None, help="With --backend docker: the image tag (default: the one "
                                                 "broadbox check --full builds for this sandbox).")
    p.add_argument("--gpus", default=None,
                   help="GPUs the sandbox's code may use, as docker run --gpus names them (all, 1, device=0). The "
                        "calls that hold the model then run in the worker's own process. Not what the agent is "
                        "told: that is --gpu.")
    p.add_argument("--connection-file", default=None, metavar="PATH",
                   help="Once listening, write the address, credential, run folder, time limit and the file of "
                        "the agent's first message to PATH as JSON, readable only by you (for a runner).")
    p.add_argument("--stop-reason-file", default=None, metavar="PATH",
                   help="For a runner: when the run is stopped (SIGTERM or Ctrl-C) and PATH holds an end reason "
                        "(agent_limit, model_refusal, agent_program_error, provider_error, platform_error, "
                        "spend_limit, time_limit, sandbox_error), the run ends with it instead of cancelled.")
    p.add_argument("--resume", metavar="RUN_FOLDER", default=None,
                   help="Serve an interrupted run again: its experiments, budget and notebook are kept. It gets a "
                        "new credential. Its clock kept running while it was not served.")
    p.add_argument("--for-helper", action="store_true",
                   help="Also write the address and credential to ~/broadbox-trials/serving.json, readable only "
                        "by you, until the run ends, so that a coding assistant's trial helper can play the run "
                        "through broadbox call --bridge.")
    p.add_argument("--list", action="store_true", help="List the run folders under the runs folder and stop.")
    p.set_defaults(func=run)


def _repo() -> Path:
    root = Path(broadbox.__file__).resolve().parents[2]
    return root if (root / "pyproject.toml").is_file() else Path.cwd()


def run(args: argparse.Namespace) -> int:
    from broadbox.mcp_server import serving

    folder = Path(args.folder).resolve()
    if args.list:
        runs_dir = Path(args.runs_dir).resolve() if args.runs_dir else folder / "runs"
        found = serving.list_runs(runs_dir)
        if not found:
            print(f"There are no run folders in {runs_dir}.")
            return 0
        for r in found:
            state = f"ended ({r['ended']})" if r["ended"] else "not ended: serve it again with --resume"
            print(f"{r['run_dir']}  started {r['started_at']}, {r['experiments']} experiments charged, {state}")
            if r.get("agent_dir"):
                print(f"  agent's folder: {r['agent_dir']}")
        return 0
    try:
        if args.resume:
            if any(v is not None for v in (args.seed, args.minutes, args.cpus, args.memory, args.disk, args.gpu,
                                           args.agent_dir, args.image, args.gpus)) or args.backend != "worker":
                print("A resumed run keeps its world, its limits, its agent's folder and where its code runs. "
                      "Leave out --seed, --minutes, --agent-dir, --backend, --image, --gpus and the machine values.")
                return 2
            served = serving.resume_run(args.resume)
        else:
            served = serving.start_run(folder, task=args.task, variant=args.variant, seed=args.seed,
                                       run_minutes=args.minutes,
                                       runs_dir=args.runs_dir, agent_dir=args.agent_dir, cpus=args.cpus,
                                       memory=args.memory, disk=args.disk, gpu=args.gpu, backend=args.backend,
                                       image=args.image, gpus=args.gpus)
        return serving.serve(served, host=args.host, port=args.port, repo=_repo(), helper=args.for_helper,
                             connection_file=args.connection_file, stop_reason_file=args.stop_reason_file)
    except serving.ServeError as e:
        print(str(e))
        return 1
