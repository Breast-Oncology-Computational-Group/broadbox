"""The `broadbox` command.

Each subcommand lives in its own module under `broadbox.commands` and exposes
`register(subparsers)`, which adds its parser and sets `func` to a callable
taking the parsed arguments and returning an exit code.
"""

import argparse
import importlib
import pkgutil
import sys

from broadbox import __version__, commands


def build_parser():
    parser = argparse.ArgumentParser(
        prog="broadbox", description="Build, check and run BroadBox science sandboxes."
    )
    parser.add_argument("--version", action="version", version=f"broadbox {__version__}")
    subparsers = parser.add_subparsers(dest="command", metavar="<command>")
    for info in sorted(pkgutil.iter_modules(commands.__path__), key=lambda m: m.name):
        if info.name.startswith("_"):
            continue
        module = importlib.import_module(f"broadbox.commands.{info.name}")
        module.register(subparsers)
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return 2
    return args.func(args) or 0


if __name__ == "__main__":
    sys.exit(main())
