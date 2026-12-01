"""`broadbox pack` (contract 15.8): two archives to submit, and the lines for the form.

The public archive holds everything in the sandbox folder except `private/` and `local/`. The private archive
holds `private/` only. `local/` is for files that never leave the scientist's computer (the key from coded
names to real names, a raw lab export): it is in neither archive. Neither holds what `broadbox` commands write
(`.broadbox/`, run folders, earlier archives) or caches. Paths inside both are relative to the sandbox folder,
so unpacking the two in one place gives the sandbox back, without `local/`.

Nothing under `private/` may reach the public archive, and nothing under `local/` may reach either. A public
path that is a link into `private/` or out of the sandbox folder, a link into `local/` from anywhere, a hard
link to a private file, or a copy of one stops the packing with a sentence that names the path. A copy is told
by its content with line endings, trailing whitespace and a byte-order mark set aside, so a private table saved
again with Windows line endings is still a copy. A folder that differs from `private` or `local` only by upper
and lower case is that folder too, and a run folder is left out under any name. Archives are written with
fixed times and owners, so the same files give the same digest.

`pack` looks for whole copies. Hidden values pasted into another public file are test E3's to find, and
`broadbox pack` runs `check` first and stops on its hard failures that have no exception request. The checks in
this file have no exception: a link or a copy that would carry a private file always stops the packing.
"""

from __future__ import annotations

import gzip
import hashlib
import os
import re
import tarfile
from dataclasses import dataclass, field
from pathlib import Path

from broadbox.runtime.worlds import ARCHIVE_SUFFIXES, GENERATED_FOLDERS

PRIVATE = "private"
LOCAL = "local"
SKIPPED_FOLDERS = {*GENERATED_FOLDERS, "__pycache__", ".git", ".venv", "venv", ".pytest_cache", ".ruff_cache",
                   ".mypy_cache", ".ipynb_checkpoints", ".idea", ".vscode", "node_modules"}
SKIPPED_FILES = {".DS_Store", "Thumbs.db"}
SKIPPED_SUFFIXES = (".pyc", ".pyo", *ARCHIVE_SUFFIXES, *(s + ".part" for s in ARCHIVE_SUFFIXES))


MIN_COPY_CHARS = 16     # shorter content (an empty object, one number) is the same in many files by chance


class PackError(Exception):
    """The sandbox cannot be packed as it is. The message says which path to change."""


def content_digest(data: bytes) -> str | None:
    """A digest of a file's content that two copies share when they differ only in line endings, trailing
    whitespace, a byte-order mark or blank lines at the end. Content that is not text is digested as it is.
    None for content too short to tell a copy from a coincidence."""
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return hashlib.sha256(data).hexdigest() if len(data) >= MIN_COPY_CHARS else None
    lines = [line.rstrip() for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    normal = "\n".join(lines).strip("\n")
    if len(normal) < MIN_COPY_CHARS:
        return None
    return hashlib.sha256(normal.encode("utf-8")).hexdigest()


# Above this size a file is digested as it is, read in chunks, so packing a multi-gigabyte data file never holds it
# in memory (2026-12-01). An exact copy is still caught; a copy of a file this large that differs only in line
# endings is not.
LARGE_FILE_BYTES = 64 * 1024 * 1024


def _raw_digest(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def file_digest(path: Path, size: int) -> str | None:
    """`content_digest` of the file, or for a large file the digest of its bytes as they are."""
    return _raw_digest(path) if size > LARGE_FILE_BYTES else content_digest(path.read_bytes())


def is_private_name(name: str) -> bool:
    """`private`, in any mix of upper and lower case: on a disk that does not tell them apart, `Private/` is
    the folder the sandbox's code reads as `private/`."""
    return name.lower() == PRIVATE


def is_local_name(name: str) -> bool:
    """`local`, in any mix of upper and lower case: the sandbox's folder for files that never leave the
    scientist's computer. It is packed into neither archive, and no run or test of BroadBox reads it."""
    return name.lower() == LOCAL


def local_files(folder) -> list[str]:
    """The files under the sandbox's top-level `local/` folder, as paths relative to the sandbox folder."""
    folder = Path(folder)
    try:
        roots = [p for p in folder.iterdir() if p.is_dir() and not p.is_symlink() and is_local_name(p.name)]
    except OSError:
        return []
    return sorted(p.relative_to(folder).as_posix() for root in roots for p in root.rglob("*") if p.is_file())


def is_run_folder(path: Path) -> bool:
    """A folder the box server wrote for one run (its database is `host/box.sqlite`). It holds the world's
    hidden state, and it is never part of a sandbox, whatever it is called."""
    return (path / "host" / "box.sqlite").is_file()


@dataclass
class Archive:
    path: Path
    digest: str
    files: list = field(default_factory=list)
    size: int = 0


@dataclass
class Packed:
    name: str
    public: Archive
    private: Archive | None
    local: list = field(default_factory=list)       # the files of `local/`, left out of both archives


def archive_name(name: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", name or "").strip("-.")
    return slug or "sandbox"


def _skip(rel: Path) -> bool:
    return (any(part in SKIPPED_FOLDERS for part in rel.parts[:-1]) or rel.name in SKIPPED_FILES
            or rel.name in SKIPPED_FOLDERS or rel.name.endswith(SKIPPED_SUFFIXES))


def collect(folder) -> tuple[list, list]:
    """(public files, private files) as (path in the archive, path on disk), sorted. Raises `PackError` when a
    public path would carry something from `private/` or from outside the sandbox folder."""
    folder = Path(folder).resolve()
    named = sorted(p.name for p in folder.iterdir() if is_private_name(p.name))
    if len(named) > 1:
        raise PackError("The sandbox has several folders named like the private folder ("
                        + ", ".join(f"`{n}/`" for n in named) + "). Keep one, named `private/`.")
    private_root = folder / (named[0] if named else PRIVATE)
    local_roots = [(folder / p.name).resolve() for p in folder.iterdir() if is_local_name(p.name)]
    public, private = [], []
    for current, dirs, files in os.walk(folder, followlinks=False):
        here = Path(current)
        rel_here = here.relative_to(folder)
        in_private = bool(rel_here.parts) and is_private_name(rel_here.parts[0])
        kept = []
        for d in sorted(dirs):
            path = here / d
            rel = path.relative_to(folder)
            if not rel_here.parts and is_local_name(d):
                continue        # `local/` stays on the scientist's computer
            if d in SKIPPED_FOLDERS or (not path.is_symlink() and is_run_folder(path)):
                continue
            if path.is_symlink():
                target = path.resolve()
                if in_private:
                    raise PackError(f"`{rel.as_posix()}` is a link to a folder. Put the files themselves in "
                                    "`private/`.")
                raise PackError(f"`{rel.as_posix()}` is a link to a folder"
                                + (" inside `private/`" if _inside(target, private_root) else "")
                                + ". The public archive must not reach other folders through a link. Remove the "
                                "link, or copy in the files that are meant to be public.")
            kept.append(d)
        dirs[:] = kept
        for name in sorted(files):
            path = here / name
            rel = path.relative_to(folder)
            if _skip(rel):
                continue
            if not rel_here.parts and is_local_name(name):
                continue        # a file named `local` at the top: the scientist's, like the folder
            if path.is_symlink() and any(_inside(path.resolve(), root) for root in local_roots):
                raise PackError(f"`{rel.as_posix()}` is a link into `local/`, which stays on this computer and "
                                "goes into neither archive. Remove the link, or copy the file in if it is meant "
                                "to be submitted.")
            if in_private:
                if path.is_symlink() and not path.exists():
                    raise PackError(f"`{rel.as_posix()}` is a link to a file that does not exist.")
                # In the archive the folder is `private/`, whatever its case on this disk.
                private.append((Path(PRIVATE, *rel.parts[1:]).as_posix(), path))
                continue
            if path.is_symlink():
                target = path.resolve()
                if _inside(target, private_root):
                    raise PackError(f"The public path `{rel.as_posix()}` is a link to "
                                    f"`{target.relative_to(folder).as_posix()}`, so the public archive would "
                                    "carry a private file. Remove the link.")
                if not _inside(target, folder):
                    raise PackError(f"The public path `{rel.as_posix()}` is a link to a file outside the sandbox "
                                    "folder. Remove the link, or copy the file in if it is meant to be public.")
                if not target.is_file():
                    raise PackError(f"`{rel.as_posix()}` is a link to something that is not a file.")
            public.append((rel.as_posix(), path))
    inodes, digests = {}, {}
    for rel, path in private:
        try:
            st = path.stat()
            digest = file_digest(path, st.st_size)
        except OSError as e:
            raise PackError(f"`{rel}` cannot be read: {e.strerror or e}.") from None
        inodes[(st.st_dev, st.st_ino)] = rel
        if digest is not None:
            digests[digest] = rel
    for rel, path in public:
        try:
            st = path.stat()
            digest = file_digest(path, st.st_size)
        except OSError as e:
            raise PackError(f"`{rel}` cannot be read: {e.strerror or e}.") from None
        if (st.st_dev, st.st_ino) in inodes:
            raise PackError(f"The public file `{rel}` is a hard link to `{inodes[(st.st_dev, st.st_ino)]}`, so "
                            "the public archive would carry a private file. Remove it.")
        if digest is not None and digest in digests:
            raise PackError(f"The public file `{rel}` is a copy of `{digests[digest]}`, so the public archive "
                            "would carry a private file. Remove it.")
    return sorted(public), sorted(private)


def _inside(path: Path, root: Path) -> bool:
    root = root.resolve() if root.exists() else root
    return path == root or root in path.parents


def write_archive(path: Path, files: list) -> Archive:
    """A gzip-compressed tar archive of regular files only, with fixed times, owners and order. Written to disk as
    it is built, so its size is not limited by memory, and moved into place only when complete, so an earlier
    archive of the same name survives a failed run."""
    part = path.with_name(path.name + ".part")
    try:
        with open(part, "wb") as raw:
            with gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0) as gz:
                with tarfile.open(fileobj=gz, mode="w", format=tarfile.PAX_FORMAT) as tar:
                    for rel, source in files:
                        source = Path(source)
                        info = tarfile.TarInfo(rel)
                        info.size = source.stat().st_size
                        info.mtime = 0
                        info.mode = 0o755 if os.access(source, os.X_OK) else 0o644
                        info.uid = info.gid = 0
                        info.uname = info.gname = ""
                        with open(source, "rb") as f:
                            tar.addfile(info, f)
        digest, size = _raw_digest(part), part.stat().st_size
        os.replace(part, path)
    finally:
        part.unlink(missing_ok=True)
    return Archive(path, "sha256:" + digest, [rel for rel, _ in files], size)


def verify_public(archive: Archive) -> None:
    """Read the public archive back: regular files only, and none of them under `private/` or `local/`."""
    with tarfile.open(archive.path, mode="r:gz") as tar:
        for member in tar.getmembers():
            parts = Path(member.name).parts
            if not member.isfile() or (parts and (is_private_name(parts[0]) or is_local_name(parts[0]))) \
                    or ".." in parts or member.name.startswith("/"):
                archive.path.unlink(missing_ok=True)
                raise PackError(f"The public archive would hold `{member.name}`, which it must not. Nothing was "
                                "written. This is a problem in BroadBox itself; send the report to BroadBox.")


def write_archives(folder, name: str, out_dir=None) -> Packed:
    """Write `<name>.public.tar.gz` and `<name>.private.tar.gz` into `out_dir` (default: the sandbox folder)."""
    folder = Path(folder).resolve()
    out = Path(out_dir).resolve() if out_dir is not None else folder
    out.mkdir(parents=True, exist_ok=True)
    public_files, private_files = collect(folder)
    base = archive_name(name)
    public = write_archive(out / f"{base}.public.tar.gz", public_files)
    verify_public(public)
    private = write_archive(out / f"{base}.private.tar.gz", private_files) if private_files else None
    return Packed(base, public, private, local_files(folder))
