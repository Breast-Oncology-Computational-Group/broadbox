"""Values that cross the boundary between BroadBox and creator code.

Creator code receives plain JSON values: `dict`, `list`, `str`, `int`, `float`, `bool`, `None`. Exact decimals
from the configuration or a parsed request arrive as `float`. What creator code returns must be the same kind of
value with finite numbers; numpy scalars are accepted and turned into Python numbers. Marked forms carry what
JSON cannot: a `File` inside a report, a top-level `bytes` part of a hidden state (6.5, rule 4), an uploaded file
(`Upload`) and a frozen numpy array (`ArrayFile`), which travels as the name of its `.npy` file and never as data.

Every call goes through `encode` and `decode`, in the inline backend too, so the three backends hand creator
code identical values.
"""

from __future__ import annotations

import base64
import json
import math
import os
import re
import tempfile
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from .api import File

FILE_MARK = "__broadbox_file__"
BYTES_MARK = "__broadbox_bytes__"
UPLOAD_MARK = "__broadbox_upload__"
ARRAY_FILE_MARK = "__broadbox_array_file__"
ESCAPE_MARK = "__broadbox_escaped__"
MARKS = frozenset({FILE_MARK, BYTES_MARK, UPLOAD_MARK, ARRAY_FILE_MARK, ESCAPE_MARK})
ARRAY_FILE_NAME = re.compile(r"[0-9a-f]{64}\.npy")
UPLOAD_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}")
SHA256_HEX = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True)
class Upload:
    """The frozen copy of a `file` field, on its way to creator code (6.6, 8.5). Creator code receives a plain
    mapping instead: `{"name", "path", "sha256", "bytes"}`, where `path` is a read-only copy inside the worker,
    which lives as long as the call."""

    name: str
    sha256: str
    size: int
    data: bytes


@dataclass(frozen=True)
class ArrayFile:
    """A frozen numpy array on its way to creator code (8.7): the `.npy` file `name`, `<sha256 hex of its
    bytes>.npy`, in the call's files folder (`Call.files_dir`). Creator code receives the array itself, opened
    read-only and memory-mapped from that file; the data never travels on the worker's standard input."""

    name: str


class UploadFolder:
    """Where the uploads of one call are written inside the worker, created on first use."""

    def __init__(self):
        self.path: Path | None = None

    def write(self, upload: dict) -> dict:
        name, sha = upload.get("name"), upload.get("sha256")
        if not (isinstance(name, str) and UPLOAD_NAME.fullmatch(name) and not name.endswith(".")
                and isinstance(sha, str) and SHA256_HEX.fullmatch(sha)):
            raise WireError("upload", f"an upload is named by one plain file name and a SHA-256, not {name!r}")
        if self.path is None:
            self.path = Path(tempfile.mkdtemp(prefix="broadbox-upload-"))
        folder = self.path / upload["sha256"][:16]
        folder.mkdir(exist_ok=True)
        target = folder / upload["name"]
        if not target.exists():
            target.write_bytes(base64.b64decode(upload["data"]))
            os.chmod(target, 0o444)
        return {"name": upload["name"], "path": str(target), "sha256": upload["sha256"], "bytes": upload["size"]}

    def remove(self) -> None:
        if self.path is None:
            return
        for root, dirs, files in os.walk(self.path, topdown=False):
            for name in files:
                os.chmod(os.path.join(root, name), 0o600)
                os.unlink(os.path.join(root, name))
            for name in dirs:
                os.rmdir(os.path.join(root, name))
        os.rmdir(self.path)
        self.path = None


class WireError(ValueError):
    """A value that is not JSON: `path` says where it sits."""

    def __init__(self, path: str, message: str):
        super().__init__(f"{path}: {message}")
        self.path = path


def _number(value, path):
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise WireError(path, "a number that is not finite")
        return int(value) if value == value.to_integral_value() and value.as_tuple().exponent >= 0 else float(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            raise WireError(path, "a number that is not finite (NaN or infinity)")
        return value
    return value


def to_plain(value, *, files: bool = False, path: str = "$", escape: bool = True):
    """A copy of `value` made only of JSON values (with `File` markers when `files` is true).

    With `escape` (on the way to creator code), a mapping that holds one of the marker keys is wrapped in
    `{"__broadbox_escaped__": ...}`, so a value an agent wrote can never be read as a marker on the other side
    (an upload written to a path of its choosing, an array file opened): `restore` unwraps it as plain data.
    Raises `WireError` for anything else: a non-text key, a NaN, a set, an array, bytes.
    """
    if value is None or isinstance(value, (bool, str)):
        return value
    if isinstance(value, int):
        return int(value)
    if isinstance(value, (float, Decimal)):
        return _number(value, path)
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            if not isinstance(k, str):
                raise WireError(path, f"a key that is not text ({type(k).__name__})")
            out[k] = to_plain(v, files=files, path=f"{path}.{k}", escape=escape)
        if escape and not MARKS.isdisjoint(out):
            return {ESCAPE_MARK: out}
        return out
    if isinstance(value, (list, tuple)):
        return [to_plain(v, files=files, path=f"{path}[{i}]", escape=escape) for i, v in enumerate(value)]
    if files and isinstance(value, File):
        return {FILE_MARK: {"name": value.name, "media_type": value.media_type,
                            "data": base64.b64encode(value.content).decode("ascii")}}
    if isinstance(value, Upload):
        return {UPLOAD_MARK: {"name": value.name, "sha256": value.sha256, "size": value.size,
                              "data": base64.b64encode(value.data).decode("ascii")}}
    if isinstance(value, ArrayFile):
        return {ARRAY_FILE_MARK: {"name": _array_file_name(value.name, path)}}
    generic = _numpy_scalar(value)
    if generic is not None:
        return to_plain(generic, files=files, path=path, escape=escape)
    raise WireError(path, f"a value of type `{type(value).__name__}`, which is not JSON")


def _numpy_scalar(value):
    try:
        import numpy as np
    except ImportError:  # pragma: no cover
        return None
    if isinstance(value, np.generic) and not isinstance(value, (np.void, np.datetime64, np.timedelta64)):
        item = value.item()
        if isinstance(item, (bool, int, float, str)):
            return item
    return None


def hidden_to_plain(hidden, path="$", escape: bool = True):
    """A hidden state: JSON, plus top-level `bytes` values as binary parts (6.5, rule 4)."""
    if not isinstance(hidden, dict):
        raise WireError(path, "the hidden state must be a JSON object")
    out = {}
    for k, v in hidden.items():
        if not isinstance(k, str):
            raise WireError(path, "a key that is not text")
        if isinstance(v, (bytes, bytearray)):
            out[k] = {BYTES_MARK: base64.b64encode(bytes(v)).decode("ascii")}
        else:
            out[k] = to_plain(v, path=f"{path}.{k}", escape=escape)
    return out


def restore(value, uploads: UploadFolder | None = None, files_dir: str | None = None):
    """Turn `File` and `bytes` markers back into objects, write each upload into `uploads`, and open each array
    file in `files_dir` (the worker side of a call; without a folder an upload or array file marker is left as
    it is). Raises `WireError` for an array file that is badly named or cannot be opened."""
    if isinstance(value, dict):
        if len(value) == 1 and ESCAPE_MARK in value and isinstance(value[ESCAPE_MARK], dict):
            return {k: restore(v, uploads, files_dir) for k, v in value[ESCAPE_MARK].items()}
        if len(value) == 1 and FILE_MARK in value and isinstance(value[FILE_MARK], dict):
            f = value[FILE_MARK]
            return File(f["name"], base64.b64decode(f["data"]), f["media_type"])
        if len(value) == 1 and BYTES_MARK in value:
            return base64.b64decode(value[BYTES_MARK])
        if len(value) == 1 and UPLOAD_MARK in value and isinstance(value[UPLOAD_MARK], dict) and uploads is not None:
            return uploads.write(value[UPLOAD_MARK])
        if len(value) == 1 and ARRAY_FILE_MARK in value and files_dir is not None:
            return _open_array(value[ARRAY_FILE_MARK], files_dir)
        return {k: restore(v, uploads, files_dir) for k, v in value.items()}
    if isinstance(value, list):
        return [restore(v, uploads, files_dir) for v in value]
    return value


def _array_file_name(name, path: str) -> str:
    if not isinstance(name, str) or not ARRAY_FILE_NAME.fullmatch(name):
        raise WireError(path, f"an array file is named `<sha256 hex>.npy` (64 lowercase hex digits), not {name!r}")
    return name


def _open_array(marker, files_dir: str):
    """The array a marker names, read-only and memory-mapped; never unpickled."""
    import numpy as np

    name = _array_file_name(marker.get("name") if isinstance(marker, dict) else None, "array file")
    try:
        array = np.load(os.path.join(files_dir, name), mmap_mode="r", allow_pickle=False)
    except (OSError, ValueError, EOFError) as e:
        raise WireError("array file", f"{name} cannot be opened: {e}") from None
    if not isinstance(array, np.ndarray):
        array.close()
        raise WireError("array file", f"{name} is not a `.npy` file")
    return array


def dumps(value) -> str:
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def loads(text: str):
    return json.loads(text)


def through_wire(value):
    """What the other side of the boundary receives: an encode and decode, with markers kept."""
    return loads(dumps(value))
