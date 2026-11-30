"""What creator code imports from `broadbox` (contract 6.2 to 6.4), and the guard behind `private_file`."""

from __future__ import annotations

import contextvars
import io
import os
import zipfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

from broadbox.config.pointers import (
    PRIVATE_PREFIX,
    VARIANT_PLACEHOLDER,
    private_path_problem,
)


class InvalidInput(Exception):
    """The one error type a public-only function raises on purpose. It counts as one problem (6.2, rule 3).

    Raised by `oracle`, `evaluate` or `instances` it is a fault like any other exception.
    """

    def __init__(self, message):
        super().__init__(message)
        self.message = str(message)


@dataclass(frozen=True)
class Result:
    """A report with an actual cost below the quote, or with a new hidden state (6.3)."""

    report: Any
    cost: Any = None
    hidden: Any = None


@dataclass(frozen=True)
class Pending:
    """The experiment runs elsewhere; the report arrives later through `status` (6.3)."""

    reference: Any = None


@dataclass(frozen=True)
class File:
    """A file inside a report: an image, a time series. `data` is bytes, or text written as UTF-8."""

    name: str
    data: bytes | str
    media_type: str = "application/octet-stream"

    def __post_init__(self):
        if not isinstance(self.name, str) or not self.name or "/" in self.name or "\\" in self.name \
                or self.name in (".", ".."):
            raise ValueError("A File needs a plain file name, such as `trace.csv`, with no folder in it.")
        if not isinstance(self.data, (bytes, str)):
            raise TypeError("A File's data is bytes or text.")

    @property
    def content(self) -> bytes:
        return self.data.encode("utf-8") if isinstance(self.data, str) else self.data


def npz_bytes(arrays: dict) -> bytes:
    """The bytes of a compressed `.npz` file holding `arrays` (name to array, or to text), for a `File` of
    arrays. The archive's timestamps are fixed, so the same arrays always give the same bytes:
    `numpy.savez_compressed` stamps the current time on every member, which would make two equal reports differ.
    Read it with `numpy.load(path, allow_pickle=False)`."""
    import numpy as np

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as z:
        for name, value in arrays.items():
            member = io.BytesIO()
            np.lib.format.write_array(member, np.asanyarray(value), allow_pickle=False)
            info = zipfile.ZipInfo(f"{name}.npy", date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, member.getvalue())
    return buf.getvalue()


@dataclass(frozen=True)
class Refused:
    """The hidden instance makes the request unrunnable (6.3, 7.7). `problems` is a list, as validators return."""

    problems: Any = field(default_factory=list)

    def __post_init__(self):
        if isinstance(self.problems, (str, dict)):
            object.__setattr__(self, "problems", [self.problems])


STATUSES = ("scored", "missing", "invalid", "not_comparable", "abstained", "evaluation_error", "pending")


@dataclass(frozen=True)
class ResultValue:
    """One result's value and status, as `evaluate` returns it through the helpers below (6.4, 10.3)."""

    status: str
    value: float | None = None
    n: int | None = None
    of: int | None = None
    reason: str | None = None

    def to_dict(self) -> dict:
        return {k: v for k, v in (("status", self.status), ("value", self.value), ("n", self.n), ("of", self.of),
                                  ("reason", self.reason)) if v is not None}


def scored(value, n=None, of=None) -> ResultValue:
    return ResultValue("scored", value, n, of)


def missing(reason: str = "") -> ResultValue:
    return ResultValue("missing", reason=str(reason))


def invalid(reason: str = "") -> ResultValue:
    return ResultValue("invalid", reason=str(reason))


def not_comparable(reason: str = "") -> ResultValue:
    return ResultValue("not_comparable", reason=str(reason))


def abstained() -> ResultValue:
    return ResultValue("abstained")


# --- private_file and its guard ------------------------------------------------------------------------------


class PrivateFileError(PermissionError):
    """`private_file` was called where the private upload, or that file of it, is not available."""


@dataclass(frozen=True)
class PrivateAccess:
    """What `private_file` may open in the current call.

    `private_dir` is None in a public-only function and in a process without the private upload. `protected`
    holds the held-out, truth and reference files, which are closed in experiment mode (6.5).
    """

    private_dir: Path | None
    variant: str = "default"
    protected: frozenset = frozenset()
    why_closed: str = ""


_ACCESS: contextvars.ContextVar[PrivateAccess | None] = contextvars.ContextVar("broadbox_private_access",
                                                                                default=None)


def set_access(access: PrivateAccess | None):
    return _ACCESS.set(access)


def reset_access(token) -> None:
    _ACCESS.reset(token)


def resolve_inside(private_dir: Path, name: str, variant: str) -> Path:
    """The path of `name` inside `private_dir`, refusing any path that leaves it (also through a link)."""
    rel = name.removeprefix(PRIVATE_PREFIX)
    reason = private_path_problem(rel)
    if reason:
        raise PrivateFileError(f"private_file({name!r}): {reason}")
    rel = rel.replace(VARIANT_PLACEHOLDER, variant)
    if PurePosixPath(rel).is_absolute():
        raise PrivateFileError(f"private_file({name!r}): the name must be relative to the private upload")
    root = Path(private_dir).resolve()
    target = (root / rel).resolve()
    if target == root or root not in target.parents:
        raise PrivateFileError(f"private_file({name!r}) leads out of the private upload")
    return target


def same_file(a, b) -> bool:
    """Whether two paths name one file, by what the operating system says (device and inode), not by spelling.

    On a case-insensitive disk `HELD.json` and `held.json` are one file, and so are a file and a hard link to it.
    When either path does not exist, the two are compared case-folded, so a spelling of a closed file is still
    treated as that file.
    """
    try:
        return os.path.samefile(a, b)
    except OSError:
        return os.path.normcase(os.fspath(a)).casefold() == os.path.normcase(os.fspath(b)).casefold()


def is_closed(path, closed) -> bool:
    """Whether `path` is one of the `closed` files, by file identity (`same_file`)."""
    return any(same_file(path, c) for c in closed)


def private_file(name: str) -> str:
    """The path of a file in the private upload (6.2).

    It works only in the sandbox container. It raises inside a public-only function, and in experiment mode
    for the files of held-out sets, their truth files and the reference answer (6.5).
    """
    access = _ACCESS.get()
    if access is None or access.private_dir is None:
        why = access.why_closed if access is not None and access.why_closed else (
            "private_file() works only in the sandbox container, where the private upload is mounted; it is not "
            "available in a public-only function or outside a sandbox call")
        raise PrivateFileError(why)
    target = resolve_inside(access.private_dir, str(name), access.variant)
    if is_closed(target, access.protected):
        raise PrivateFileError(
            f"private_file({name!r}): this file holds held-out cases, their truths or the reference answer, and "
            "is open only to `evaluate` and to `oracle` in final mode")
    return str(target)
