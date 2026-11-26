"""Collecting the files of an answer handed in as files (contract 8.5) and keeping their frozen copies.

The agent writes its files in the folder `submission/` of its working folder and calls `check_submission` or
`submit` with no file content. Step 1 of the pipeline (8.2) copies the declared files out, and every later step
reads the copy, so an edit in the working folder after a check or the lock changes nothing.

Under the runner, the runner copies the files out of the agent's container (8.5); that collector is not built.
Under `broadbox serve`, and in `check` and scripted strategies, the box server and the agent share one computer
and the box server reads `submission/` itself (`FolderCollector`). The rules are the runner's: only the
declared names, only regular files (no symbolic or hard links, devices, sockets or folders), the caps enforced
while reading, and a SHA-256 of each file. A file that is not declared is never read.
"""

from __future__ import annotations

import errno
import hashlib
import os
import stat
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from broadbox.config import canonical_json
from broadbox.config.model import PROGRAM_MAX_DEPTH, PROGRAM_MAX_FILES
from broadbox.text import results as words
from broadbox.text.platform import FILE_MIB, FILE_MIB_CEILING, MIB, STAGE_FILES_MIB

CHUNK = 1 << 20


@dataclass(frozen=True)
class Collected:
    """One collected file: its frozen copy in the run's file store."""

    field: str
    name: str
    size: int
    sha256: str
    path: Path

    def entry(self) -> dict:
        """The file's line in `outcome.submission.files` (8.14)."""
        return {"field": self.field, "name": self.name, "bytes": self.size, "sha256": self.sha256}


@dataclass(frozen=True)
class CollectedFolder:
    """One collected program folder (8.7): every file kept by content in the run's file store, and a manifest
    (sorted relative paths with their SHA-256, size and executable bit) kept the same way. The folder's digest
    is the manifest's SHA-256."""

    field: str
    name: str
    files: tuple            # ((path, sha256, size, executable), ...), sorted by path
    size: int
    sha256: str             # of the manifest
    path: Path              # the manifest's frozen copy

    def entry(self) -> dict:
        return {"field": self.field, "name": self.name + "/", "bytes": self.size, "sha256": self.sha256,
                "files": len(self.files)}

    def canonical(self) -> dict:
        """The field's value in the canonical submission: the folder's digest stands for its content."""
        return {"folder": self.name, "manifest": "sha256:" + self.sha256, "files": len(self.files),
                "bytes": self.size}


def manifest_bytes(files) -> bytes:
    return (canonical_json({"files": [list(f) for f in files]}) + "\n").encode("utf-8")


def read_manifest(store: "FileStore", sha256: str) -> list:
    """The files of a frozen program folder: [(path, sha256, size, executable), ...]."""
    import json

    return [tuple(f) for f in json.loads(store.read(sha256.removeprefix("sha256:")))["files"]]


def materialize(store: "FileStore", manifest_sha256: str, target: Path) -> Path:
    """Write a frozen program folder into `target` (created): folders 0755, files 0644 or 0755, so a container's
    unprivileged user can read them."""
    target = Path(target)
    target.mkdir(parents=True, exist_ok=True)
    target.chmod(0o755)
    for rel, sha, _size, executable in read_manifest(store, manifest_sha256):
        out = target / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        for parent in out.relative_to(target).parents:
            (target / parent).chmod(0o755)
        out.write_bytes(store.read(sha))
        out.chmod(0o755 if executable else 0o644)
    return target


class FileStore:
    """Frozen copies, one per content, named by their SHA-256, under the run folder's `files/`."""

    def __init__(self, folder: Path):
        self.folder = Path(folder)

    def path(self, sha256: str) -> Path:
        return self.folder / sha256

    def keep(self, data: bytes) -> tuple[str, Path]:
        sha = hashlib.sha256(data).hexdigest()
        target = self.path(sha)
        if not target.exists():
            self.folder.mkdir(parents=True, exist_ok=True)
            tmp = self.folder / f".{sha}.{os.getpid()}.part"
            tmp.write_bytes(data)
            os.chmod(tmp, 0o444)
            os.replace(tmp, target)
        return sha, target

    def read(self, sha256: str) -> bytes:
        return self.path(sha256).read_bytes()


def cap_mib(field) -> int | Decimal:
    """The stored-size cap of one field's file: the platform's, or a `file` field's own `max_mib`."""
    own = field.declaration.get("max_mib") if field.type == "file" else None
    if own is None:
        return FILE_MIB
    return min(Decimal(str(own)), Decimal(FILE_MIB_CEILING))


class FolderCollector:
    """Reads the declared files from a `submission/` folder on this computer."""

    kind = "folder_snapshot"

    def __init__(self, folder: Path):
        self.folder = Path(folder)

    def collect(self, fields: dict, store: FileStore) -> tuple[dict, dict]:
        """({field name: Collected}, {field name: [problems]}). A field whose file is absent is in neither."""
        found: dict = {}
        problems: dict = {}
        if not fields:
            return found, problems
        try:
            st = os.lstat(self.folder)
        except FileNotFoundError:
            return found, problems
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
            for name, f in fields.items():
                problems[name] = [words.file_problem(f, words.FOLDER_LINK_RULE, "a link" if stat.S_ISLNK(
                    st.st_mode) else "not a folder")]
            return found, problems
        dir_fd = os.open(self.folder, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | os.O_NOFOLLOW)
        try:
            total = 0
            for name, f in fields.items():
                got = self._one(dir_fd, f, store)
                if isinstance(got, Collected):
                    total += got.size
                    found[name] = got
                elif got is not None:
                    problems[name] = [got]
            if total > STAGE_FILES_MIB * MIB:
                first = next(iter(found))
                problems.setdefault(first, []).append(
                    words.file_problem(fields[first], words.files_total_rule(STAGE_FILES_MIB), words.size_got(total)))
        finally:
            os.close(dir_fd)
        return found, problems

    def _one(self, dir_fd: int, field, store: FileStore):
        """A `Collected`, a problem, or None when the file is absent."""
        name = field.file_name
        try:
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=dir_fd)
        except FileNotFoundError:
            return None
        except OSError as e:
            if e.errno == errno.ELOOP or _is_link(dir_fd, name):
                return words.file_problem(field, words.FILE_LINK_RULE, "a symbolic link")
            if e.errno in (errno.EISDIR, errno.ENXIO, errno.EOPNOTSUPP):
                return words.file_problem(field, words.FILE_REGULAR_RULE, "not a regular file")
            return words.file_problem(field, words.FILE_REGULAR_RULE, "a file that could not be read")
        try:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode):
                return words.file_problem(field, words.FILE_REGULAR_RULE, "a folder" if stat.S_ISDIR(st.st_mode)
                                          else "not a regular file")
            if st.st_nlink > 1:
                return words.file_problem(field, words.FILE_HARD_LINK_RULE, "a hard link")
            cap = int(cap_mib(field) * MIB)
            chunks, size = [], 0
            while True:
                chunk = os.read(fd, CHUNK)
                if not chunk:
                    break
                size += len(chunk)
                if size > cap:
                    return words.file_problem(field, words.file_size_rule(cap_mib(field)),
                                              "more than " + words.size_got(cap))
                chunks.append(chunk)
        finally:
            os.close(fd)
        data = b"".join(chunks)
        sha, path = store.keep(data)
        return Collected(field=field.name, name=name, size=size, sha256=sha, path=path)


SKIPPED_DIRS = ("__pycache__",)
SKIPPED_SUFFIXES = (".pyc",)
MAX_FOLDER_PROBLEMS = 5


class _FolderLimits(Exception):
    pass


def collect_folder(submission: Path, field, store: FileStore, policy):
    """A program field's folder under `submission/` (8.7): a `CollectedFolder`, a list of problems, or None when
    the folder is absent. Only folders and regular files; a link, a hard link, a device, a socket or a pipe is a
    problem naming its path. Python's own caches (`__pycache__/`, `*.pyc`) are left out, since the agent's own
    test imports write them. Caps: `policy.file_mib` per file, `policy.artifact_mib` in all, and the counts of
    `PROGRAM_MAX_FILES` files and `PROGRAM_MAX_DEPTH` folder levels, each enforced while reading."""
    name = field.folder_name
    shown = f"submission/{name}/"
    try:
        st = os.lstat(submission)
    except FileNotFoundError:
        return None
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
        return [words.file_problem(field, words.FOLDER_LINK_RULE,
                                   "a link" if stat.S_ISLNK(st.st_mode) else "not a folder")]
    root_fd = os.open(submission, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | os.O_NOFOLLOW)
    try:
        try:
            fd = os.open(name, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | os.O_NOFOLLOW, dir_fd=root_fd)
        except FileNotFoundError:
            return None
        except OSError as e:
            if e.errno == errno.ELOOP or _is_link(root_fd, name):
                return [words.file_problem(field, words.program_rule("a folder, not a symbolic link"),
                                           f"{shown} is a symbolic link")]
            return [words.file_problem(field, words.program_rule("a folder"), f"{shown} is not a folder")]
        file_cap = int(policy.file_mib * MIB)
        total_cap = int(policy.artifact_mib * MIB)
        files: list = []
        problems: list = []
        state = {"total": 0}

        def problem(rule, got):
            problems.append(words.file_problem(field, words.program_rule(rule), got))
            if len(problems) >= MAX_FOLDER_PROBLEMS:
                raise _FolderLimits

        def walk(dir_fd: int, prefix: str, depth: int) -> None:
            for entry in sorted(os.listdir(dir_fd)):
                rel = prefix + entry
                try:
                    est = os.lstat(entry, dir_fd=dir_fd)
                except OSError:
                    problem("a program folder whose files can be read", f"{shown}{rel} could not be read")
                    continue
                if stat.S_ISDIR(est.st_mode):
                    if entry in SKIPPED_DIRS:
                        continue
                    if depth + 1 > PROGRAM_MAX_DEPTH:
                        problem(f"a program folder at most {PROGRAM_MAX_DEPTH} folders deep", f"{shown}{rel}/ is deeper")
                        continue
                    try:
                        sub = os.open(entry, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | os.O_NOFOLLOW,
                                      dir_fd=dir_fd)
                    except OSError:
                        problem("a program folder whose folders can be read", f"{shown}{rel}/ could not be read")
                        continue
                    try:
                        walk(sub, rel + "/", depth + 1)
                    finally:
                        os.close(sub)
                    continue
                if entry.endswith(SKIPPED_SUFFIXES) and stat.S_ISREG(est.st_mode):
                    continue
                if stat.S_ISLNK(est.st_mode):
                    problem("regular files and folders, not symbolic links", f"{shown}{rel} is a symbolic link")
                    continue
                if not stat.S_ISREG(est.st_mode):
                    problem("regular files and folders", f"{shown}{rel} is not a regular file")
                    continue
                if est.st_nlink > 1:
                    problem("files with one name, not hard links", f"{shown}{rel} is a hard link")
                    continue
                if len(files) >= PROGRAM_MAX_FILES:
                    problem(f"at most {PROGRAM_MAX_FILES:,} files", f"{shown} holds more")
                    raise _FolderLimits
                got = _read_capped(dir_fd, entry, file_cap)
                if got is None:
                    problem("regular files", f"{shown}{rel} could not be read as a regular file")
                    continue
                if got is False:
                    problem(f"a program folder whose files are each at most {words.format_number(policy.file_mib)} MiB",
                            f"{shown}{rel} is larger")
                    continue
                data, mode = got
                state["total"] += len(data)
                if state["total"] > total_cap:
                    problem(f"at most {words.format_number(policy.artifact_mib)} MiB in all",
                            f"{shown} holds more")
                    raise _FolderLimits
                sha, _ = store.keep(data)
                files.append((rel, sha, len(data), bool(mode & 0o100)))

        try:
            walk(fd, "", 0)
        except _FolderLimits:
            pass
        finally:
            os.close(fd)
    finally:
        os.close(root_fd)
    if problems:
        return problems
    if not files:
        return [words.file_problem(field, words.program_rule("a folder holding your program"),
                                   f"{shown} is empty")]
    files.sort()
    sha, path = store.keep(manifest_bytes(files))
    return CollectedFolder(field=field.name, name=name, files=tuple(files), size=state["total"], sha256=sha,
                           path=path)


def _read_capped(dir_fd: int, name: str, cap: int):
    """(bytes, mode), False when the file is over `cap`, None when it is not a regular file that can be read."""
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=dir_fd)
    except OSError:
        return None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_nlink > 1:
            return None
        chunks, size = [], 0
        while True:
            chunk = os.read(fd, CHUNK)
            if not chunk:
                break
            size += len(chunk)
            if size > cap:
                return False
            chunks.append(chunk)
        return b"".join(chunks), st.st_mode
    finally:
        os.close(fd)


def _is_link(dir_fd: int, name: str) -> bool:
    try:
        return stat.S_ISLNK(os.lstat(name, dir_fd=dir_fd).st_mode)
    except OSError:
        return False
