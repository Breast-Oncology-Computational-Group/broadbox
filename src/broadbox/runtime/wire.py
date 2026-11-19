"""Values that cross the boundary between BroadBox and creator code.

Creator code receives plain JSON values: `dict`, `list`, `str`, `int`, `float`, `bool`, `None`. Exact decimals
from the configuration or a parsed request arrive as `float`. What creator code returns must be the same kind of
value with finite numbers; numpy scalars are accepted and turned into Python numbers. Two marked forms carry
what JSON cannot: a `File` inside a report, and a top-level `bytes` part of a hidden state (6.5, rule 4).

Every call goes through `encode` and `decode`, in the inline backend too, so the three backends hand creator
code identical values.
"""

from __future__ import annotations

import base64
import json
import math
from decimal import Decimal

from .api import File

FILE_MARK = "__broadbox_file__"
BYTES_MARK = "__broadbox_bytes__"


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


def to_plain(value, *, files: bool = False, path: str = "$"):
    """A copy of `value` made only of JSON values (with `File` markers when `files` is true).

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
            out[k] = to_plain(v, files=files, path=f"{path}.{k}")
        return out
    if isinstance(value, (list, tuple)):
        return [to_plain(v, files=files, path=f"{path}[{i}]") for i, v in enumerate(value)]
    if files and isinstance(value, File):
        return {FILE_MARK: {"name": value.name, "media_type": value.media_type,
                            "data": base64.b64encode(value.content).decode("ascii")}}
    generic = _numpy_scalar(value)
    if generic is not None:
        return to_plain(generic, files=files, path=path)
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


def hidden_to_plain(hidden, path="$"):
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
            out[k] = to_plain(v, path=f"{path}.{k}")
    return out


def restore(value):
    """Turn `File` and `bytes` markers back into objects."""
    if isinstance(value, dict):
        if len(value) == 1 and FILE_MARK in value and isinstance(value[FILE_MARK], dict):
            f = value[FILE_MARK]
            return File(f["name"], base64.b64decode(f["data"]), f["media_type"])
        if len(value) == 1 and BYTES_MARK in value:
            return base64.b64decode(value[BYTES_MARK])
        return {k: restore(v) for k, v in value.items()}
    if isinstance(value, list):
        return [restore(v) for v in value]
    return value


def dumps(value) -> str:
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def loads(text: str):
    return json.loads(text)


def through_wire(value):
    """What the other side of the boundary receives: an encode and decode, with markers kept."""
    return loads(dumps(value))
