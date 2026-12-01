"""`broadbox check [folder]` (contract 13.1): technical validation of a sandbox, with no AI model."""

from __future__ import annotations

import json
import sys

NO_DOCKER = ("The full test needs Docker, which is not on this computer, so nothing was tested. That is fine: the "
             "quick test (`broadbox check`) is enough to submit, and BroadBox runs the full test itself on every "
             "submitted version.")
EXIT_NOT_RUN = 3


def register(subparsers) -> None:
    parser = subparsers.add_parser(
        "check", help="Test a sandbox: interfaces, scoring, leaks and the two gates. Uses no AI model.",
        description="Test the sandbox in FOLDER (default: the current folder). The report opens with the review "
                    "sheet. Exit status: 0 with no hard failure, 1 with a hard failure, 2 when a test failed "
                    "inside BroadBox itself, 3 when full mode was asked for and Docker is not available.")
    parser.add_argument("folder", nargs="?", default=".", help="the sandbox's folder (default: the current folder)")
    parser.add_argument("--full", action="store_true",
                        help="build the sandbox's image and repeat the tests through it (needs Docker)")
    parser.add_argument("--backend", choices=("docker", "worker"), default=None,
                        help="for BroadBox's maintainers, with --full: `worker` runs full mode's tests through a "
                             "local worker process with no container")
    parser.add_argument("--gpus", default=None,
                        help="with --full: GPUs the sandbox's code may use, as docker run --gpus names them (all, 1, "
                             "device=0); its calls then run in the worker's own process")
    parser.add_argument("--json", action="store_true", help="print the JSON report in place of the readable one")
    parser.add_argument("--no-write", action="store_true",
                        help="write nothing into the folder: no report file, no draft, no measured values of notes")
    parser.add_argument("--depth", choices=("standard", "light"), default="standard",
                        help="`light` runs every test with fewer generated requests, random answers and repeats, for "
                             "quick reruns while fixing; it has no ready status and is written to "
                             "`.broadbox/check-light.txt`. `pack` always uses the standard depth")
    parser.add_argument("--only", metavar="TESTS", default=None,
                        help="run only these tests, with what they need, while fixing them: test ids or levels "
                             "(static, functional, semantic, leak), comma-separated, as in `--only E3,F2`. A partial "
                             "run has no ready status and is written to `.broadbox/check-partial.txt`; run the "
                             "whole check before `pack`")
    parser.set_defaults(func=run)


def run(args) -> int:
    from broadbox.check import docker_available, run_check

    if (args.backend or args.gpus) and not args.full:
        print("`--backend` and `--gpus` are used together with `--full`.", file=sys.stderr)
        return EXIT_NOT_RUN
    mode, backend = ("full", args.backend or "docker") if args.full else ("quick", "inline")
    if backend == "docker" and not docker_available():
        print(NO_DOCKER)
        return EXIT_NOT_RUN
    only = None
    if args.only is not None:
        from broadbox.check import load_policy
        from broadbox.check.engine import resolve_only

        only, unknown = resolve_only(load_policy(), args.only.split(","))
        if unknown or not only:
            print(f"`--only` names no test BroadBox knows: {', '.join(unknown) or args.only}. Use test ids such as "
                  "E3 or F2, or a level: static, functional, semantic, leak.", file=sys.stderr)
            return EXIT_NOT_RUN
    result = run_check(args.folder, mode=mode, backend=backend, write=not args.no_write, only=only,
                       depth=args.depth, gpus=args.gpus)
    print(json.dumps(result.report, indent=1, ensure_ascii=False) if args.json else result.text)
    return result.exit_code
