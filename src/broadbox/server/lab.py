"""The lab folder (contract 7.15): the files the agent reads beside the tools, and the generic summary of a
report too large for one tool result.

The runner mounts the folder read-only at `lab/` in the agent's working directory, so every path a tool result
names starts with `lab/`. Everything written here is public or bought by this run: the description, the public
lists, each charged experiment's request and report, and the notebook.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from broadbox.text.results import notebook_markdown

from .envelope import compact, plain
from .platform import SUMMARY_ITEMS

MOUNT = "lab"
_SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,80}$")


def experiment_folder(number: int) -> str:
    return f"{MOUNT}/experiments/{number:04d}"


def report_path(number: int) -> str:
    return f"{experiment_folder(number)}/report.json"


# A temporary name starts with ".", which no report file's name may (report_files.NAME), so writing one file
# never replaces another.
# The lab folder is read by the agent, which may run as another user (an agent container as uid 1000 beside a
# box server running as the host's user): every folder is 755 and every file 644 whatever the umask, and all of
# it stays owned by the box server's user, so the agent can read it and change nothing.
FILE_MODE, FOLDER_MODE = 0o644, 0o755


def _folder(path: Path) -> None:
    missing = []
    p = path
    while not p.exists():
        missing.append(p)
        p = p.parent
    path.mkdir(parents=True, exist_ok=True)
    for made in missing:
        try:
            os.chmod(made, FOLDER_MODE)
        except OSError:
            pass


def _write(path: Path, text: str) -> None:
    _folder(path.parent)
    tmp = path.with_name("." + path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.chmod(tmp, FILE_MODE)
    os.replace(tmp, path)


def _write_bytes(path: Path, data: bytes) -> None:
    _folder(path.parent)
    tmp = path.with_name("." + path.name + ".tmp")
    tmp.write_bytes(data)
    os.chmod(tmp, FILE_MODE)
    os.replace(tmp, path)


class LabFolder:
    def __init__(self, folder):
        self.folder = Path(folder)
        _folder(self.folder)
        try:
            os.chmod(self.folder, FOLDER_MODE)
        except OSError:
            pass
        _folder(self.folder / "experiments")
        _folder(self.folder / "public")

    def write_description(self, description: dict) -> None:
        _write(self.folder / "description.json", compact(plain(description)) + "\n")

    def write_stage(self, number: int, opened: dict) -> list[str]:
        """What opens with a later stage (8.6 rule 3), as files under `lab/stage-<number>/`: its instructions,
        answer format and evaluation text. Returns the paths as the agent sees them."""
        folder = self.folder / f"stage-{number}"
        folder.mkdir(parents=True, exist_ok=True)
        out = []
        for key, name in (("instructions", "instructions.md"), ("answer_format", "answer-format.md"),
                          ("evaluation", "evaluation.md")):
            text = opened.get(key) or ""
            if text:
                _write(folder / name, text.rstrip() + "\n")
                out.append(f"{MOUNT}/stage-{number}/{name}")
        return out

    def write_public(self, public: dict) -> None:
        """One file per part of the public description (`lab/public/dose.json`), and the whole of it."""
        _write(self.folder / "public" / "public.json", compact(plain(public)) + "\n")
        for name, value in public.items():
            if _SAFE_NAME.match(name) and name != "public":
                _write(self.folder / "public" / f"{name}.json", compact(plain(value)) + "\n")

    def write_experiment(self, number: int, request, report, files=()) -> None:
        """The experiment's folder: `request.json`, `report.json` and each file inside the report, by name. The
        report is written last, so a folder that has it is complete."""
        base = self.folder / "experiments" / f"{number:04d}"
        _write(base / "request.json", compact(plain(request)) + "\n")
        for name, data in files:
            _write_bytes(base / name, data)
        _write(base / "report.json", compact(plain(report)) + "\n")

    def has_experiment(self, number: int) -> bool:
        return (self.folder / "experiments" / f"{number:04d}" / "report.json").is_file()

    def write_log(self, lines) -> None:
        """`lab/experiments.jsonl`: one line per charged experiment, rewritten whole so it always equals the
        box server's own log."""
        _write(self.folder / "experiments.jsonl", "".join(compact(plain(line)) + "\n" for line in lines))

    def append_log(self, line: dict) -> None:
        path = self.folder / "experiments.jsonl"
        new = not path.exists()
        with path.open("a", encoding="utf-8") as f:
            f.write(compact(plain(line)) + "\n")
        if new:
            os.chmod(path, FILE_MODE)

    def write_notebook(self, entries) -> None:
        _write(self.folder / "notebook.md", notebook_markdown(entries))


# --- the generic summary of a large report (7.15) ---------------------------------------------------------------

def _is_number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _numbers(value, out: list, budget: list) -> None:
    if budget[0] <= 0:
        return
    if _is_number(value):
        out.append(value)
        budget[0] -= 1
    elif isinstance(value, list):
        for v in value:
            _numbers(v, out, budget)
    elif isinstance(value, dict):
        for v in value.values():
            _numbers(v, out, budget)


def _short(value, depth: int = 0):
    """One item of a list, small enough to show."""
    if isinstance(value, str):
        return value if len(value) <= 200 else value[:197] + "..."
    if isinstance(value, list):
        if depth >= 1:
            return f"a list of {len(value)} items"
        return [_short(v, depth + 1) for v in value[:SUMMARY_ITEMS]] + (["..."] if len(value) > SUMMARY_ITEMS else [])
    if isinstance(value, dict):
        if depth >= 1:
            return f"an object with {len(value)} fields"
        keys = list(value)[:SUMMARY_ITEMS]
        out = {k: _short(value[k], depth + 1) for k in keys}
        if len(value) > SUMMARY_ITEMS:
            out["..."] = f"{len(value) - SUMMARY_ITEMS} more fields"
        return out
    return value


def _summary_of(value) -> dict:
    if isinstance(value, list):
        out: dict = {"kind": "list", "length": len(value)}
        if value and all(isinstance(v, list) for v in value):
            widths = {len(v) for v in value}
            out = {"kind": "table", "shape": [len(value), widths.pop() if len(widths) == 1 else None]}
        out["first"] = [_short(v) for v in value[:SUMMARY_ITEMS]]
        numbers: list = []
        _numbers(value, numbers, [1_000_000])
        if numbers:
            out["smallest"], out["largest"] = min(numbers), max(numbers)
        return out
    if isinstance(value, dict):
        out = {"kind": "object", "fields": len(value), "first": _short(value)}
        numbers = []
        _numbers(value, numbers, [1_000_000])
        if numbers:
            out["smallest"], out["largest"] = min(numbers), max(numbers)
        return out
    if isinstance(value, str) and len(value) > 400:
        return {"kind": "text", "characters": len(value), "first": value[:200]}
    return {"value": value}


def summarise(report: dict, *, fields: int = 40) -> dict:
    """Every top-level field of a report: a single value in full; for a list or a table its length or shape,
    its first three items and, for numbers, the smallest and largest (7.15). No creator code is involved."""
    report = plain(report)
    out = {name: _summary_of(report[name]) for name in list(report)[:fields]}
    if len(report) > fields:
        out["..."] = {"more_fields": len(report) - fields}
    return out
