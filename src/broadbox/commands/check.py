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
    parser.add_argument("--json", action="store_true", help="print the JSON report in place of the readable one")
    parser.add_argument("--no-write", action="store_true",
                        help="write nothing into the folder: no report file, no draft, no measured values of notes")
    parser.set_defaults(func=run)


def run(args) -> int:
    from broadbox.check import docker_available, run_check

    if args.backend and not args.full:
        print("`--backend` is used together with `--full`.", file=sys.stderr)
        return EXIT_NOT_RUN
    mode, backend = ("full", args.backend or "docker") if args.full else ("quick", "inline")
    if backend == "docker" and not docker_available():
        print(NO_DOCKER)
        return EXIT_NOT_RUN
    result = run_check(args.folder, mode=mode, backend=backend, write=not args.no_write)
    print(json.dumps(result.report, indent=1, ensure_ascii=False) if args.json else result.text)
    return result.exit_code
