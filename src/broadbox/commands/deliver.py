"""`broadbox deliver`: hand the report of a pending experiment to its run (contract 14.2, step 5). Host only.

It writes one JSON file into the run folder's `host/inbox/`. The box server serving the run picks it up within a
second, checks the report as it checks any report, and stores and charges it, or records the fault. When no box
server is serving the run, the delivery waits there until the run is served again.
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import time
from pathlib import Path


def register(subparsers) -> None:
    p = subparsers.add_parser(
        "deliver", help="Hand the report of a pending experiment to its run (host only).",
        description="An oracle that returns Pending(reference) leaves its experiment running until its report "
                    "is delivered. This writes the report (or why the job failed) for the run in RUN_FOLDER; the "
                    "box server serving the run stores it within a second.")
    p.add_argument("run_folder", help="The run's folder (it holds host/box.sqlite).")
    p.add_argument("--reference", required=True, help="The pending experiment's reference.")
    what = p.add_mutually_exclusive_group(required=True)
    what.add_argument("--report", metavar="FILE", help="A JSON file holding the report object.")
    what.add_argument("--fault", metavar="TEXT", help="Why the job failed. Nothing is charged.")
    p.add_argument("--cost", default=None, help="The actual cost, at most the quote (default: the quote).")
    p.set_defaults(func=run)


def write_delivery(run_folder, reference: str, *, report=None, fault: str | None = None, cost=None) -> Path:
    """Write one delivery into `<run_folder>/host/inbox/`, atomically. Returns its path."""
    host = Path(run_folder) / "host"
    if not (host / "box.sqlite").is_file():
        raise ValueError(f"{run_folder} holds no run")
    inbox = host / "inbox"
    inbox.mkdir(exist_ok=True)
    item = {"reference": str(reference), "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    if fault is not None:
        item["fault"] = str(fault)
    else:
        item["report"] = report
    if cost is not None:
        from decimal import Decimal, InvalidOperation

        try:
            value = Decimal(str(cost))
        except (InvalidOperation, ValueError):
            raise ValueError(f"The cost `{cost}` is not a number.") from None
        if not value.is_finite() or value < 0:
            raise ValueError(f"The cost `{cost}` must be a finite number, 0 or more.")
        item["cost"] = str(cost)
    name = f"{time.time_ns():020d}-{secrets.token_hex(4)}.json"
    tmp = inbox / f".{name}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(item, f)
    path = inbox / name
    os.replace(tmp, path)
    return path


def run(args: argparse.Namespace) -> int:
    report = None
    if args.report is not None:
        try:
            report = json.loads(Path(args.report).read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            print(f"The report could not be read as JSON: {e}")
            return 1
        if not isinstance(report, dict):
            print("A report is one JSON object.")
            return 1
    try:
        path = write_delivery(args.run_folder, args.reference, report=report, fault=args.fault, cost=args.cost)
    except ValueError as e:
        print(str(e))
        return 1
    print(f"Delivered to {path}. The box server serving the run stores it within a second; the outcome is "
          f"written to {path.parent / 'done' / path.name}.")
    return 0
