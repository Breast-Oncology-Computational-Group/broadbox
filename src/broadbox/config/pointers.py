"""The two pointers of contract section 5.1: `private:<file>` and `public:<name>`."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Mapping

PRIVATE_PREFIX = "private:"
PUBLIC_PREFIX = "public:"
VARIANT_PLACEHOLDER = "{variant}"
_BRACES = re.compile(r"\{[^{}]*\}")


class PointerError(ValueError):
    """A pointer that cannot be resolved, with a plain-language message."""


@dataclass(frozen=True)
class PrivatePointer:
    """A file in the private upload, by its path inside `private/`. The path may contain `{variant}`."""

    path: str

    @property
    def per_variant(self) -> bool:
        return VARIANT_PLACEHOLDER in self.path

    def for_variant(self, variant: str) -> str:
        return self.path.replace(VARIANT_PLACEHOLDER, variant)

    def __str__(self) -> str:
        return PRIVATE_PREFIX + self.path


@dataclass(frozen=True)
class PublicPointer:
    """A list in the public description, or, inside a request schema, a public setting of the variant."""

    name: str

    def __str__(self) -> str:
        return PUBLIC_PREFIX + self.name


def parse_pointer(value) -> PrivatePointer | PublicPointer | None:
    """The pointer a value holds, or None when it is not a pointer (or is an empty one)."""
    if not isinstance(value, str):
        return None
    if value.startswith(PRIVATE_PREFIX) and value[len(PRIVATE_PREFIX):]:
        return PrivatePointer(value[len(PRIVATE_PREFIX):])
    if value.startswith(PUBLIC_PREFIX) and value[len(PUBLIC_PREFIX):]:
        return PublicPointer(value[len(PUBLIC_PREFIX):])
    return None


def is_private(value) -> bool:
    return isinstance(parse_pointer(value), PrivatePointer)


def is_public(value) -> bool:
    return isinstance(parse_pointer(value), PublicPointer)


def private_path_problem(path: str) -> str | None:
    """Why a path inside `private/` is unusable, judged from its text alone, or None when it is usable."""
    if not path:
        return "the path after `private:` is empty"
    for placeholder in _BRACES.findall(path):
        if placeholder != VARIANT_PLACEHOLDER:
            return f"`{placeholder}` is not a placeholder BroadBox knows; the only one is `{{variant}}`"
    if "\\" in path:
        return "write the path with forward slashes (`/`)"
    pure = PurePosixPath(path.replace(VARIANT_PLACEHOLDER, "v"))
    if pure.is_absolute():
        return "the path must be relative to the `private/` folder, not start with `/`"
    depth = 0
    for part in pure.parts:
        if part == "..":
            depth -= 1
            if depth < 0:
                return "the path leads out of the `private/` folder"
        elif part != ".":
            depth += 1
    if depth == 0:
        return "the path names the `private/` folder itself, not a file in it"
    return None


def resolve_private(path_spec, sandbox_dir, variant: str) -> Path:
    """The file a `private:` pointer names for one variant, as a path inside `<sandbox_dir>/private/`.

    `path_spec` is `"private:<file>"`, a `PrivatePointer`, or the bare path inside `private/`. `{variant}` is
    replaced with the variant's name. Raises `PointerError` for a path that escapes `private/`, also through a
    symbolic link or a variant name such as `..`. The file need not exist.
    """
    if isinstance(path_spec, PrivatePointer):
        rel = path_spec.path
    elif isinstance(path_spec, str):
        rel = path_spec[len(PRIVATE_PREFIX):] if path_spec.startswith(PRIVATE_PREFIX) else path_spec
    else:
        raise PointerError("a private pointer is text of the form `private:<file>`")
    reason = private_path_problem(rel)
    if reason:
        raise PointerError(f"`private:{rel}`: {reason}")
    rel = rel.replace(VARIANT_PLACEHOLDER, variant)
    private_dir = (Path(sandbox_dir) / "private").resolve()
    target = (private_dir / rel).resolve()
    if target == private_dir or private_dir not in target.parents:
        raise PointerError(f"`private:{rel}` leads out of the `private/` folder of the sandbox")
    return target


def resolve_public(spec, public_description: Mapping):
    """The value a `public:<name>` pointer names in a public description (or a variant's public settings).

    Raises `PointerError` when the value is not a public pointer or the description has no such name.
    """
    pointer = spec if isinstance(spec, PublicPointer) else parse_pointer(spec)
    if not isinstance(pointer, PublicPointer):
        raise PointerError(f"{spec!r} is not of the form `public:<name>`")
    if pointer.name not in public_description:
        raise PointerError(f"the public description has no list named `{pointer.name}`")
    return public_description[pointer.name]


def public_names(value, skip_keys=("description",)) -> list[str]:
    """Every `public:<name>` written as a value anywhere inside a JSON value (not as a key), in order."""
    found: list[str] = []

    def walk(v, key=None):
        if isinstance(v, dict):
            for k, item in v.items():
                if not (k in skip_keys and isinstance(item, str)):
                    walk(item, k)
        elif isinstance(v, list):
            for item in v:
                walk(item)
        else:
            p = parse_pointer(v)
            if isinstance(p, PublicPointer):
                found.append(p.name)

    walk(value)
    return found


def substitute_public(schema, settings: Mapping, skip_keys=("description",)):
    """A copy of a schema with every keyword value `public:<name>` replaced by the variant's setting.

    Only a keyword's whole value is replaced, never an item inside a list; a name the settings lack is left as
    written (the reader reports it).
    """
    if isinstance(schema, dict):
        out = {}
        for k, v in schema.items():
            if k in skip_keys and isinstance(v, str):
                out[k] = v
                continue
            p = parse_pointer(v)
            if isinstance(p, PublicPointer) and p.name in settings:
                out[k] = settings[p.name]
            else:
                out[k] = substitute_public(v, settings, skip_keys)
        return out
    if isinstance(schema, list):
        return [substitute_public(item, settings, skip_keys) for item in schema]
    return schema
