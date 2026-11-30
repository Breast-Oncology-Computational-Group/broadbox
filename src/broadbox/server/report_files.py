"""Files inside a report (contract 6.3 `File`, 7.15), built 2026-11-26 for physim's observation files.

`oracle` may put `File(name, data, media_type)` anywhere inside its report. The box server checks each file, keeps
its bytes in the run's host folder by digest, writes it beside the report in the agent's lab folder
(`lab/experiments/<number>/<name>`) and puts that path in the report in its place. The agent, the experiment log
and the program executor (which reads a lab folder rebuilt from the log) all see the path; the bytes are read
from the file.

Deliberate choices the contract leaves open:
- `limits.report_bytes` caps the report's JSON, with each file replaced by its path. Files are capped apart:
  the files of one report hold at most `FILE_BYTES` in all (20 MiB, physim's own cap on one observation file
  and the executor's `file_mib`), so a run's files are bounded by its experiments.
- A file's name is a plain name of the lab's safe form, unique within the report ignoring case (a Mac's disk
  ignores it), and never `request.json` or `report.json`, which the experiment folder already holds.
- The report digest covers the files: with files, it is the digest of the report's text followed by one line per
  file, `<name> <sha256>`.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

from broadbox.runtime.api import File, npz_bytes  # noqa: F401  (npz_bytes: bulk fields)

FILE_BYTES = 20 * 2**20
RESERVED = ("request.json", "report.json")
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,80}$")
STORE = ("host", "files")      # under the run folder: one file per digest


def files_in(value) -> list[File]:
    found: list[File] = []

    def walk(v):
        if isinstance(v, File):
            found.append(v)
        elif isinstance(v, dict):
            for x in v.values():
                walk(x)
        elif isinstance(v, (list, tuple)):
            for x in v:
                walk(x)

    walk(value)
    return found


def sha256(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def descriptor(f: File) -> dict:
    """What a `File` reads as wherever a report is compared or measured without being stored (`check`)."""
    data = f.content
    return {"file": f.name, "media_type": f.media_type, "bytes": len(data), "sha256": sha256(data)}


def problems(files: list[File]) -> list[str]:
    """Why these files cannot be stored, for the operator and `check` (A7); empty when they can."""
    out, seen, total = [], set(), 0
    for f in files:
        key = f.name.casefold()
        if not NAME.match(f.name):
            out.append(f"the file name `{f.name[:80]}` is not a plain name of letters, digits, `.`, `_` and `-` "
                       "starting with a letter or digit, up to 81 characters")
        elif key in RESERVED:
            out.append(f"the file name `{f.name}` is taken: the experiment's folder already holds "
                       "`request.json` and `report.json`")
        elif key in seen:
            out.append(f"two files in one report are both named `{f.name}` (names that differ only in case count "
                       "as the same)")
        seen.add(key)
        total += len(f.content)
    if total > FILE_BYTES:
        out.append(f"the files of one report hold {total} bytes; they hold at most {FILE_BYTES} in all")
    return out


def with_paths(value, folder: str):
    """A copy of `value` with each `File` replaced by its path in the lab folder, `<folder>/<name>`."""
    if isinstance(value, File):
        return f"{folder}/{value.name}"
    if isinstance(value, dict):
        return {k: with_paths(v, folder) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [with_paths(v, folder) for v in value]
    return value


def stash(run_dir, files: list[File]) -> list[dict]:
    """Write each file's bytes to the run's host store (named by digest, so writing twice is harmless), before
    the charge's transaction, and return name, digest, size and media type for `rows`."""
    store = Path(run_dir).joinpath(*STORE)
    store.mkdir(parents=True, exist_ok=True)
    out = []
    for f in files:
        data = f.content
        digest = sha256(data)
        target = store / digest.removeprefix("sha256:")
        if not target.is_file():
            tmp = target.with_name("." + target.name + ".tmp")
            tmp.write_bytes(data)
            tmp.replace(target)
        out.append({"name": f.name, "sha256": digest, "bytes": len(data), "media_type": f.media_type})
    return out


def rows(stashed: list[dict], folder: str) -> list[dict]:
    """The rows the experiment keeps: each stashed file with its path in the lab folder."""
    return [{"name": s["name"], "path": f"{folder}/{s['name']}", "sha256": s["sha256"], "bytes": s["bytes"],
             "media_type": s["media_type"]} for s in stashed]


def read_kept(run_dir, row: dict) -> bytes:
    return Path(run_dir).joinpath(*STORE, row["sha256"].removeprefix("sha256:")).read_bytes()


def report_digest(report_text: str, rows: list[dict] | None) -> str:
    if not rows:
        return sha256(report_text.encode("utf-8"))
    lines = "".join(f"\n{r['name']} {r['sha256']}" for r in rows)
    return sha256((report_text + lines).encode("utf-8"))


# --- bulk fields (7.15, `experiment.bulk_fields`) --------------------------------------------------------------

MEDIA = {"npz": "application/x-npz", "csv": "text/csv", "json": "application/json"}


class BulkError(ValueError):
    """A declared bulk field's value cannot be written in its format."""


def _npz_arrays(field: str, value) -> dict:
    """The arrays of one `npz` bulk field: an object gives one array per key; a value numpy reads as one
    numeric array gives one array named after the field; any other list gives one array per item, named by its
    index (`0`, `1`, ...), as for one array per query of different shapes."""
    import numpy as np

    def numeric(v):
        try:
            a = np.asarray(v)
        except (ValueError, TypeError):
            return None
        return a if a.dtype.kind in "biuf" else None

    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            a = numeric(v)
            if a is None or not NAME.match(str(k)):
                raise BulkError(f"`{field}.{k}` is not an array of numbers with a plain name")
            out[str(k)] = a
        return out
    a = numeric(value)
    if a is not None:
        return {field: a}
    if isinstance(value, list):
        out = {}
        for i, v in enumerate(value):
            a = numeric(v)
            if a is None:
                raise BulkError(f"`{field}[{i}]` is not an array of numbers")
            out[str(i)] = a
        return out
    raise BulkError(f"`{field}` is not an array of numbers, a list of them, or an object of them")


def _csv_text(field: str, value) -> tuple[str, dict]:
    import csv
    import io

    if not isinstance(value, list) or not value:
        raise BulkError(f"`{field}` is not a non-empty list of rows")
    buf = io.StringIO()
    if all(isinstance(r, dict) for r in value):
        columns = list(value[0])
        if any(list(r) != columns for r in value):
            raise BulkError(f"the rows of `{field}` do not all have the same fields in the same order")
        w = csv.writer(buf, lineterminator="\n")
        w.writerow(columns)
        for r in value:
            w.writerow([r[c] for c in columns])
        return buf.getvalue(), {"rows": len(value), "columns": columns}
    if all(isinstance(r, list) for r in value):
        csv.writer(buf, lineterminator="\n").writerows(value)
        return buf.getvalue(), {"rows": len(value)}
    raise BulkError(f"`{field}` is neither a list of objects nor a list of lists")


def bulk(report, declared) -> dict:
    """`report` with each declared bulk field that it holds turned into a data file (7.15): the field's value
    becomes `{"file": File, "format": ..., ...}`, which the box server stores like any other file, plus the
    array shapes and types (`npz`), the row count and columns (`csv`) or the generic summary (`json`). Raises
    `BulkError` for a value its format cannot hold."""
    import json

    from .lab import _summary_of

    from .envelope import plain

    if not declared or not isinstance(report, dict):
        return report
    out = dict(report)
    for entry in declared:
        field, fmt = entry["field"], entry["format"]
        if field not in out or isinstance(out[field], File):
            continue
        value = plain(out[field])      # exact decimals (an example report read from a file) as numbers
        if fmt == "npz":
            arrays = _npz_arrays(field, value)
            info = {"arrays": {k: {"shape": list(a.shape), "dtype": str(a.dtype)} for k, a in arrays.items()}}
            data = npz_bytes(arrays)
        elif fmt == "csv":
            text, info = _csv_text(field, value)
            data = text.encode("utf-8")
        else:
            data = json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
            info = {"summary": _summary_of(value)}
        out[field] = {"file": File(f"{field}.{fmt}", data, MEDIA[fmt]), "format": fmt, **info}
    return out
