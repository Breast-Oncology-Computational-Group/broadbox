"""Every entry of `sandbox.json` (contract section 5), with its type, whether a variant may override it (the V
column of section 5.4) and whether version 0.1 builds it.

Each spec checks one value and returns a cleaned copy, or `MISSING` when the value is unusable. Problems go to
the `Ctx`. Nothing here raises on bad input.
"""

from __future__ import annotations

import re
from decimal import Decimal

from .canonical import canonical_json
from .model import ALWAYS_FILE_TYPES, AS_FILE_TYPES, EXECUTOR_CEILINGS, FILE_FORMATS, FILE_MIB_CEILING
from .pointers import PRIVATE_PREFIX, PublicPointer, parse_pointer, private_path_problem
from .problems import (
    CONTRADICTION,
    DUPLICATE_ENTRY,
    INVALID_VALUE,
    MISPLACED_ENTRY,
    MISSING_ENTRY,
    NOT_AVAILABLE,
    NOT_AVAILABLE_KIND,
    OVERRIDE_NOT_ALLOWED,
    UNKNOWN_ENTRY,
    UNKNOWN_VALUE,
    WRONG_TYPE,
    Problem,
    suggest,
)
from .schemas import request_schema_problems, schema_validity_problem, standard_keyword_problems

MISSING = object()


def join(path: str, key) -> str:
    if isinstance(key, int):
        return f"{path}[{key}]"
    return f"{path}.{key}" if path else str(key)


def describe(value) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true or false"
    if isinstance(value, (int, Decimal)):
        return "a number"
    if isinstance(value, str):
        return "text"
    if isinstance(value, list):
        return "a list"
    if isinstance(value, dict):
        return "an object"
    return type(value).__name__


def code(value) -> str:
    if value is True:
        return "true"
    if value is False:
        return "false"
    return str(value)


class Ctx:
    def __init__(self):
        self.problems: list[Problem] = []

    def add(self, kind, path, message, test="H5", suggestion=None):
        self.problems.append(Problem(kind=kind, path=path or "$", message=message, test=test,
                                     suggestion=suggestion))

    def wrong_type(self, path, expected, value):
        self.add(WRONG_TYPE, path, f"`{path}` must be {expected}; it is {describe(value)}.")

    def invalid(self, path, message):
        self.add(INVALID_VALUE, path, message)

    def not_available(self, path, what, fix):
        self.add(NOT_AVAILABLE_KIND, path, f"`{what}`: {NOT_AVAILABLE}. {fix}")

    def unknown_value(self, path, value, allowed):
        hint = suggest(value, allowed)
        listed = ", ".join(f"`{a}`" for a in allowed)
        self.add(UNKNOWN_VALUE, path,
                 f"`{path}` cannot be `{value}`. " + (f"Did you mean `{hint}`? " if hint else "")
                 + f"Write one of: {listed}.", suggestion=hint)

    def duplicates(self, path, value):
        for key in getattr(value, "duplicates", ()):
            self.add(DUPLICATE_ENTRY, join(path, key),
                     f"`{join(path, key)}` is written more than once. Keep one of them; JSON keeps only the last.")


class Spec:
    expect = "a value"

    def __init__(self, *, available=True, variant=False, variant_only=False, default=MISSING, fix=None):
        self.fix = fix
        self.available = available
        self.variant = variant
        self.variant_only = variant_only
        self.default = default

    def check(self, value, path, ctx):
        return plain(value, path, ctx)

    def fix_text(self) -> str:
        if self.fix:
            return self.fix
        if self.default is MISSING:
            return "Leave it out."
        return f"Leave it out; the default is `{code(self.default)}`."


def plain(value, path, ctx):
    """A copy with plain dicts, reporting keys written twice anywhere inside."""
    if isinstance(value, dict):
        ctx.duplicates(path, value)
        return {k: plain(v, join(path, k), ctx) for k, v in value.items()}
    if isinstance(value, list):
        return [plain(v, join(path, i), ctx) for i, v in enumerate(value)]
    return value


class AnyValue(Spec):
    pass


class AnyObject(Spec):
    expect = "an object"

    def check(self, value, path, ctx):
        if not isinstance(value, dict):
            ctx.wrong_type(path, self.expect, value)
            return MISSING
        return plain(value, path, ctx)


class Text(Spec):
    expect = "text"

    def check(self, value, path, ctx):
        if not isinstance(value, str):
            ctx.wrong_type(path, self.expect, value)
            return MISSING
        if not value.strip():
            ctx.invalid(path, f"`{path}` is empty. Write the text, or leave the entry out if it is optional.")
            return MISSING
        return value


class TextOrNull(Text):
    """Text, or `null` where the contract gives `null` a meaning: a note whose `variant` is `null` covers every
    variant (13.8)."""

    expect = "text or `null`"

    def check(self, value, path, ctx):
        if value is None:
            return None
        return super().check(value, path, ctx)


class NoteBy(Text):
    """`by` of a note in `check_notes` (an addition of 2026-11-21): `assistant` when the coding assistant answered
    a technical flag itself and the scientist never saw the note. Without it, the scientist confirmed the note."""

    expect = "`assistant`"

    def check(self, value, path, ctx):
        if value != "assistant":
            ctx.add(UNKNOWN_VALUE, path, f"`{path}` can only be `assistant`; it is {describe(value)}. Write "
                    "`\"by\": \"assistant\"` when the assistant answered the flag itself, and leave `by` out when "
                    "the scientist confirmed the note.", suggestion="assistant")
            return MISSING
        return value


class Bool(Spec):
    expect = "`true` or `false`"

    def check(self, value, path, ctx):
        if not isinstance(value, bool):
            ctx.wrong_type(path, self.expect, value)
            return MISSING
        return value


class Number(Spec):
    def __init__(self, *, minimum=None, maximum=None, above=None, whole=False, max_reason=None, **kw):
        super().__init__(**kw)
        self.minimum, self.maximum, self.above, self.whole = minimum, maximum, above, whole
        self.max_reason = max_reason
        self.expect = "a whole number" if whole else "a number"

    def check(self, value, path, ctx):
        if isinstance(value, bool) or not isinstance(value, (int, Decimal)):
            ctx.wrong_type(path, self.expect, value)
            return MISSING
        if self.whole:
            if isinstance(value, Decimal):
                if value.adjusted() > 18 or value != value.to_integral_value():
                    ctx.invalid(path, f"`{path}` must be a whole number; it is {value}.")
                    return MISSING
                value = int(value)
        if self.minimum is not None and value < self.minimum:
            ctx.invalid(path, f"`{path}` must be {self.minimum} or more; it is {value}.")
            return MISSING
        if self.above is not None and value <= self.above:
            ctx.invalid(path, f"`{path}` must be above {self.above}; it is {value}.")
            return MISSING
        if self.maximum is not None and value > self.maximum:
            ctx.invalid(path, f"`{path}` must be at most {self.maximum}; it is {value}."
                        + (f" {self.max_reason}" if self.max_reason else ""))
            return MISSING
        return value


class Enum(Spec):
    def __init__(self, values, *, unavailable=(), **kw):
        super().__init__(**kw)
        self.values = list(values)
        self.unavailable = set(unavailable)
        self.expect = "one of " + ", ".join(f"`{v}`" for v in self.values)

    def check(self, value, path, ctx):
        if not isinstance(value, str):
            ctx.wrong_type(path, self.expect, value)
            return MISSING
        if value not in self.values:
            ctx.unknown_value(path, value, self.values)
            return MISSING
        if value in self.unavailable:
            usable = [v for v in self.values if v not in self.unavailable]
            ctx.not_available(path, f"{path}: {value}",
                              "Write " + " or ".join(f"`{v}`" for v in usable)
                              + (", or leave the entry out." if self.default is not MISSING else "."))
        return value


class ListOf(Spec):
    expect = "a list"

    def __init__(self, item, *, min_items=0, unique=False, **kw):
        super().__init__(**kw)
        self.item, self.min_items, self.unique = item, min_items, unique

    def check(self, value, path, ctx):
        if not isinstance(value, list):
            ctx.wrong_type(path, self.expect, value)
            return MISSING
        if len(value) < self.min_items:
            ctx.invalid(path, f"`{path}` must hold at least {self.min_items} item{'s' if self.min_items > 1 else ''}.")
            return MISSING
        out = []
        for i, item in enumerate(value):
            r = self.item.check(item, join(path, i), ctx)
            if r is not MISSING:
                out.append(r)
        if self.unique:
            seen = set()
            for item in out:
                if isinstance(item, str):
                    if item in seen:
                        ctx.invalid(path, f"`{path}` lists `{item}` more than once.")
                    seen.add(item)
        return out


class Obj(Spec):
    """A closed object whose keys are known entries or settings."""

    expect = "an object"

    def __init__(self, entries: dict, *, required=(), namespace=False, **kw):
        super().__init__(**kw)
        self.entries = entries
        self.required = tuple(required)
        self.namespace = namespace

    def check(self, value, path, ctx):
        if not isinstance(value, dict):
            ctx.wrong_type(path, self.expect, value)
            return MISSING
        ctx.duplicates(path, value)
        out = {}
        for key, item in value.items():
            at = join(path, key)
            spec = self.entries.get(key)
            if spec is None:
                unknown_entry(ctx, key, path, self.entries)
                continue
            if spec.variant_only:
                ctx.add(MISPLACED_ENTRY, at, f"`{key}` belongs to a variant only. Move it into the variant it "
                        "describes, inside `variants`.")
                continue
            if not spec.available:
                ctx.not_available(at, at, spec.fix_text())
            r = spec.check(item, at, ctx)
            if r is not MISSING:
                out[key] = r
        for key in self.required:
            if key not in value:
                ctx.add(MISSING_ENTRY, join(path, key), f"`{join(path, key)}` is required. Add it.")
        return out


class MapOf(Spec):
    """An object with names chosen by the creator, each holding the same kind of value."""

    expect = "an object"

    def __init__(self, item, *, min_items=0, **kw):
        super().__init__(**kw)
        self.item, self.min_items = item, min_items

    def check(self, value, path, ctx):
        if not isinstance(value, dict):
            ctx.wrong_type(path, self.expect, value)
            return MISSING
        ctx.duplicates(path, value)
        if len(value) < self.min_items:
            ctx.invalid(path, f"`{path}` must name at least {self.min_items}.")
            return MISSING
        out = {}
        for key, item in value.items():
            if not key.strip():
                ctx.invalid(path, f"`{path}` has an empty name. Give it a name.")
                continue
            r = self.item.check(item, join(path, key), ctx)
            if r is not MISSING:
                out[key] = r
        return out


class PrivatePath(Text):
    expect = "`private:<file>`"

    def check(self, value, path, ctx):
        value = super().check(value, path, ctx)
        if value is MISSING:
            return MISSING
        if not value.startswith(PRIVATE_PREFIX):
            ctx.invalid(path, f"`{path}` must name a file in the private upload as `private:<file>`, for "
                        f"example `private:{value.lstrip('/')}`.")
            return MISSING
        reason = private_path_problem(value[len(PRIVATE_PREFIX):])
        if reason:
            ctx.invalid(path, f"`{path}`: {reason}.")
            return MISSING
        return value


LOCAL_FOLDER_PROBLEM = ("names a file in `local/`. That folder stays on the scientist's computer and is never "
                        "submitted, so BroadBox would not find the file")


def names_local_folder(value: str) -> bool:
    """A path relative to the sandbox folder that starts in `local/` (in any case)."""
    return value.replace("\\", "/").lstrip("./").split("/")[0].casefold() == "local"


class SandboxFile(Text):
    """A file of the sandbox, as a path relative to the sandbox folder. It is read when the sandbox runs, so it
    may not be in `local/`."""

    def check(self, value, path, ctx):
        value = super().check(value, path, ctx)
        if value is MISSING:
            return MISSING
        if names_local_folder(value):
            ctx.invalid(path, f"`{path}` {LOCAL_FOLDER_PROBLEM}. Put the file beside `sandbox.json` instead.")
            return MISSING
        return value


class RubricPath(Text):
    """A rubric file: a path in the repository, relative to the sandbox folder, or `private:<file>`."""

    expect = "a path relative to the sandbox folder, or `private:<file>`"

    def check(self, value, path, ctx):
        value = super().check(value, path, ctx)
        if value is MISSING:
            return MISSING
        if value.startswith(PRIVATE_PREFIX):
            return PrivatePath().check(value, path, ctx)
        reason = private_path_problem(value)
        if reason:
            ctx.invalid(path, f"`{path}`: {reason.replace('`private/` folder', 'sandbox folder')}.")
            return MISSING
        if value.replace("\\", "/").lstrip("./").split("/")[0] == "private":
            ctx.invalid(path, f"`{path}` names a file in the private upload; write it as "
                        f"`private:{value.split('private/', 1)[1]}`.")
            return MISSING
        if names_local_folder(value):
            ctx.invalid(path, f"`{path}` {LOCAL_FOLDER_PROBLEM}. Keep the rubric in `rubrics/`, or in `private/` "
                        "as `private:<file>`.")
            return MISSING
        return value


class PublicRef(Text):
    expect = "`public:<name>`"

    def check(self, value, path, ctx):
        value = super().check(value, path, ctx)
        if value is MISSING:
            return MISSING
        if not isinstance(parse_pointer(value), PublicPointer):
            ctx.invalid(path, f"`{path}` takes `public:<name>` and nothing else: the name of a list in the public "
                        f"description, for example `public:{value}`.")
            return MISSING
        return value


class TextOrList(Spec):
    expect = "text or a list of text"

    def check(self, value, path, ctx):
        if isinstance(value, str):
            return Text().check(value, path, ctx)
        if isinstance(value, list):
            return ListOf(Text(), min_items=1, unique=True).check(value, path, ctx)
        ctx.wrong_type(path, self.expect, value)
        return MISSING


class WebAccess(Spec):
    expect = '`false`, or `{"reason": "..."}`'

    def check(self, value, path, ctx):
        if value is False:
            return False
        if isinstance(value, dict):
            return Obj({"reason": Text()}, required=("reason",)).check(value, path, ctx)
        if value is True:
            ctx.invalid(path, f'`{path}` is `false`, or `{{"reason": "..."}}` with one sentence on why the agent '
                        "needs the web; `true` is not a value.")
            return MISSING
        ctx.wrong_type(path, self.expect, value)
        return MISSING


class SandboxNetwork(Spec):
    """`sandbox_network` (a starter addition of 2026-12-01, package AGENTS.md): whether the sandbox's own code may
    reach the network in its containers. Shaped as `web_access` is, so `true` alone is never a value."""
    expect = '`false`, or `{"reason": "..."}`'

    def check(self, value, path, ctx):
        if value is False:
            return False
        if isinstance(value, dict):
            return Obj({"reason": Text()}, required=("reason",)).check(value, path, ctx)
        if value is True:
            ctx.invalid(path, f'`{path}` is `false`, or `{{"reason": "..."}}` with one sentence on why the '
                        "sandbox's own code needs the network (an online model, database or service); `true` is "
                        "not a value.")
            return MISSING
        ctx.wrong_type(path, self.expect, value)
        return MISSING


class ResolutionRule(Spec):
    """One field's rule in `held_out.<set>.resolution` (5.6, 9.2): exactly one of `ratio` (above 1) or `abs`
    (above 0) for a number, or `hamming` or `edit` (a whole number from 1) for text. Built 2026-12-01."""
    expect = '`{"ratio": r}`, `{"abs": a}`, `{"hamming": k}` or `{"edit": k}`'
    RULES = {"ratio": Number(above=1), "abs": Number(above=0), "hamming": Number(whole=True, minimum=1),
             "edit": Number(whole=True, minimum=1)}

    def check(self, value, path, ctx):
        if not isinstance(value, dict) or not value:
            ctx.wrong_type(path, self.expect, value)
            return MISSING
        out = Obj(self.RULES).check(value, path, ctx)
        if out is not MISSING and len(value) != 1:
            ctx.invalid(path, f"`{path}` holds one rule: {self.expect}. It names "
                        + ", ".join(f"`{k}`" for k in value) + ".")
            return MISSING
        return out


class RequestFile(Spec):
    expect = '`false`, or `{"max_mib": <number>}`'

    def check(self, value, path, ctx):
        if value is False:
            return False
        if isinstance(value, dict):
            return Obj({"max_mib": Number(above=0)}, required=("max_mib",)).check(value, path, ctx)
        ctx.wrong_type(path, self.expect, value)
        return MISSING


class Repeatability(Spec):
    expect = '`"exact"`, or `{"relative": <number>, "absolute": <number>}`'

    def check(self, value, path, ctx):
        if value == "exact":
            return value
        if isinstance(value, dict):
            return Obj({"relative": Number(minimum=0), "absolute": Number(minimum=0)}).check(value, path, ctx)
        if isinstance(value, str):
            ctx.unknown_value(path, value, ["exact"])
            return MISSING
        ctx.wrong_type(path, self.expect, value)
        return MISSING


class Cases(Spec):
    expect = '`"instances"`, `"private:<file>"` or `{"pick": <whole number>}`'

    def check(self, value, path, ctx):
        if value == "instances":
            return value
        if isinstance(value, str):
            if value.startswith(PRIVATE_PREFIX):
                return PrivatePath().check(value, path, ctx)
            ctx.unknown_value(path, value, ["instances", "private:<file>"])
            return MISSING
        if isinstance(value, dict):
            return Obj({"pick": Number(whole=True, minimum=1)}, required=("pick",)).check(value, path, ctx)
        ctx.wrong_type(path, self.expect, value)
        return MISSING


class Range(Spec):
    """A result's possible values, `[low, high]`, with `null` for an end that has no bound (contract 5.7 writes
    `[worst, best]`; see AGENTS.md of this folder)."""

    expect = "a list of two numbers, `[low, high]`, either of which may be `null`"

    def check(self, value, path, ctx):
        if not isinstance(value, list) or len(value) != 2 or any(
                v is not None and (isinstance(v, bool) or not isinstance(v, (int, Decimal))) for v in value):
            ctx.wrong_type(path, self.expect, value)
            return MISSING
        low, high = value
        if low is None and high is None:
            ctx.invalid(path, f"`{path}` gives neither end. Write the lowest or the highest value the result can "
                        "take, or leave `range` out.")
            return MISSING
        if low is not None and high is not None and low > high:
            ctx.invalid(path, f"`{path}`: the low end ({low}) is above the high end ({high}). Write `[low, high]`.")
            return MISSING
        return list(value)


class Hardware(Text):
    def check(self, value, path, ctx):
        value = super().check(value, path, ctx)
        if value is not MISSING and value != "cpu":
            ctx.not_available(path, f"{path}: {value}", "Write `cpu`, or leave the entry out.")
        return value


class Placeholders(Spec):
    expect = "`true`, `false`, or an object of shapes, each `true` or `false`"

    def check(self, value, path, ctx):
        if isinstance(value, bool):
            return value
        if isinstance(value, dict):
            return MapOf(Bool()).check(value, path, ctx)
        ctx.wrong_type(path, self.expect, value)
        return MISSING


class JsonSchemaSpec(Spec):
    expect = "a JSON Schema (an object)"

    def __init__(self, mode, **kw):
        super().__init__(**kw)
        self.mode = mode

    def check(self, value, path, ctx):
        if not isinstance(value, dict):
            ctx.wrong_type(path, self.expect, value)
            return MISSING
        value = plain(value, path, ctx)
        bad = False
        if self.mode == "request":
            for kind, at, message, hint in request_schema_problems(value, path):
                ctx.add(kind, at, message, test="B6", suggestion=hint)
                bad = True
        elif self.mode == "standard":
            for at, message, hint in standard_keyword_problems(value, path):
                ctx.add(INVALID_VALUE, at, message, suggestion=hint)
                bad = True
        reason = schema_validity_problem(value)
        if reason:
            ctx.invalid(path, f"`{path}`: {reason}.")
            bad = True
        return MISSING if bad and self.mode != "request" else value


def unknown_entry(ctx, key, path, known, extra_candidates=()):
    where = f"of `{path}`" if path else "of sandbox.json"
    candidates = list(known) + list(extra_candidates)
    hint = suggest(key, candidates)
    elsewhere = LEAF_INDEX.get(key) if not hint else None
    if elsewhere:
        hint = elsewhere[0]
        message = f"`{key}` is not an entry {where}. It belongs at `{hint}`; move it there."
    elif hint:
        message = f"`{key}` is not an entry {where}. Did you mean `{hint}`?"
    else:
        message = f"`{key}` is not an entry {where}. Remove it, or use one of: " + \
            ", ".join(f"`{c}`" for c in candidates) + "."
    ctx.add(UNKNOWN_ENTRY, join(path, key), message, suggestion=hint)


_CEILING = "That is BroadBox's ceiling for a program's resources (section 8.7)."

# --- Final-submission fields (section 5.5) ------------------------------------------------------------------

FIELD_TYPES = ["number", "choice", "text", "values", "json", "ranking", "selection", "set", "table", "file",
               "request", "program"]
FIELD_TYPES_NOT_BUILT: set = set()


class Choices(Spec):
    """The allowed values of a `choice` column: `public:<name>`, or a list of text or numbers."""

    expect = "`public:<name>` or a list of allowed values"

    def check(self, value, path, ctx):
        if isinstance(value, str):
            return PublicRef().check(value, path, ctx)
        if isinstance(value, list) and value and all(isinstance(v, (str, int, Decimal)) and not isinstance(v, bool)
                                                     for v in value):
            if len({canonical_json(v) for v in value}) != len(value):
                ctx.invalid(path, f"`{path}` lists one value more than once.")
                return MISSING
            return value
        ctx.wrong_type(path, self.expect, value)
        return MISSING


TABLE_COLUMN = Obj({
    "type": Enum(["text", "number", "choice"]),
    "description": Text(),
    "min": Number(), "max": Number(), "integer": Bool(),
    "from": Choices(),
    "max_chars": Number(whole=True, minimum=1),
}, required=("type",))

FIELD_BASE = {
    "type": Enum(FIELD_TYPES, unavailable=FIELD_TYPES_NOT_BUILT),
    "description": Text(),
    "role": Enum(["scored", "reviewed", "recorded"], default="scored"),
    "used_for": Text(),
    "as": Enum(["inline", "file"]),
    "file": Text(),
    "abstain": Bool(available=False, default=False),
    "placeholders": Placeholders(available=False, default=True),
    "required": Bool(default=True),
}

FIELD_SETTINGS = {
    "number": {"min": Number(), "max": Number(), "integer": Bool()},
    "choice": {"from": PublicRef()},
    "text": {"min_chars": Number(whole=True, minimum=0), "max_chars": Number(whole=True, minimum=1),
             "headings": ListOf(Text(), unique=True)},
    "values": {"keys": ListOf(PublicRef(), min_items=1), "min": Number(), "max": Number(),
               "incomplete": Enum(["refuse", "accept"], unavailable={"accept"}, default="refuse")},
    "json": {"schema": JsonSchemaSpec("standard")},
    "ranking": {"of": PublicRef()},
    "selection": {"from": PublicRef(), "k": Number(whole=True, minimum=1), "ordered": Bool()},
    "set": {"count": Number(whole=True, minimum=1), "item": AnyObject(), "unique": Bool()},
    "table": {"columns": MapOf(TABLE_COLUMN, min_items=1), "max_rows": Number(whole=True, minimum=1)},
    "file": {"max_mib": Number(above=0), "suffix": Text()},
    "request": {},
    "program": {"folder": Text(), "entry": Text(), "predicts": Text(), "arguments": AnyObject(),
                "seed_argument": Text(), "prediction_schema": JsonSchemaSpec("report")},
}

FIELD_REQUIRED = {
    "choice": ("from",), "values": ("keys",), "json": ("schema",), "ranking": ("of",),
    "selection": ("from", "k"), "table": ("columns",), "program": ("entry", "predicts"),
}

# A file name in `submission/`: one plain name, portable across file systems (8.5: no path that leaves the folder).
SUBMISSION_FILE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")
INLINE_ONLY_TYPES = ("number", "choice", "json", "ranking", "selection")


def _file_rules(out: dict, ftype, path, ctx) -> None:
    """The delivery rules of 8.5: which types are files, and what a file name may be."""
    delivery = out.get("as")
    as_at = join(path, "as")
    if ftype in ALWAYS_FILE_TYPES and delivery == "inline":
        ctx.invalid(as_at, f"`{as_at}`: a `{ftype}` field is always handed in as a file. Leave `as` out.")
    if ftype in INLINE_ONLY_TYPES and delivery == "file":
        ctx.invalid(as_at, f"`{as_at}`: a `{ftype}` field is always handed in inline. Leave `as` out.")
    is_file = ftype in ALWAYS_FILE_TYPES or (ftype in AS_FILE_TYPES and delivery == "file")
    name = out.get("file")
    file_at = join(path, "file")
    if ftype == "program":
        if name is not None:
            ctx.invalid(file_at, f"`{file_at}`: a `program` is handed in as a folder. Name it with `folder`.")
        return
    if name is not None and not is_file:
        ctx.invalid(file_at, f"`{file_at}` names the file of a field handed in as a file. Add `\"as\": \"file\"`, "
                    "or leave `file` out.")
        return
    if name is not None and (not SUBMISSION_FILE_NAME.match(name) or name.endswith(".")):
        ctx.invalid(file_at, f"`{file_at}` is `{name}`. A file name here is one plain name of letters, digits, "
                    "`.`, `_` and `-`, at most 100 characters, starting with a letter or digit, with no folder, "
                    "such as `predictions.csv`.")
        return
    if is_file and ftype in FILE_FORMATS:
        lower = (name or "").lower()
        if lower.endswith(".gz"):
            lower = lower[:-3]
        suffix = lower[lower.rfind("."):] if name and "." in lower else None
        if name is not None and suffix not in FILE_FORMATS[ftype]:
            ctx.invalid(file_at, f"`{file_at}` is `{name}`. A `{ftype}` file is read from its suffix: "
                        + ", ".join(f"`{x}`" for x in FILE_FORMATS[ftype])
                        + ", each optionally followed by `.gz`. For any other format, use a `file` field.")
    if ftype == "file":
        suffix = out.get("suffix")
        if suffix is not None and (not suffix.startswith(".") or not SUBMISSION_FILE_NAME.match("x" + suffix)):
            ctx.invalid(join(path, "suffix"), f"`{join(path, 'suffix')}` is a file ending such as `.pdb`.")
        elif suffix is not None and name is not None and not name.lower().endswith(suffix.lower()):
            ctx.invalid(file_at, f"`{file_at}` is `{name}`, which does not end in its `suffix` `{suffix}`.")
        cap = out.get("max_mib")
        if cap is not None and cap > FILE_MIB_CEILING:
            ctx.invalid(join(path, "max_mib"), f"`{join(path, 'max_mib')}` is {cap}; the most a file may hold is "
                        f"{FILE_MIB_CEILING} MiB.")


ENTRY = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\.py:([A-Za-z_][A-Za-z0-9_]*)$")
IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _program_rules(out: dict, path, ctx) -> None:
    """A `program` field's settings (8.7): its folder, the entry function, the fixed arguments and the seed."""
    folder = out.get("folder")
    if folder is not None and (not SUBMISSION_FILE_NAME.match(folder) or "." in folder):
        ctx.invalid(join(path, "folder"), f"`{join(path, 'folder')}` is `{folder}`. A folder name here is one plain "
                    "name of letters, digits, `_` and `-`, starting with a letter or digit, such as `predictor`.")
    entry = out.get("entry")
    if entry is not None and not ENTRY.match(entry):
        ctx.invalid(join(path, "entry"), f"`{join(path, 'entry')}` is `{entry}`. Write the file at the top of the "
                    "folder and the function in it as `<file>.py:<function>`, such as `predictor.py:predict`.")
    seed = out.get("seed_argument")
    if seed is not None and not IDENTIFIER.match(seed):
        ctx.invalid(join(path, "seed_argument"), f"`{join(path, 'seed_argument')}` is `{seed}`, which is not a "
                    "Python keyword argument name. Write one such as `seed`.")
    arguments = out.get("arguments")
    if isinstance(arguments, dict):
        for key in arguments:
            if not IDENTIFIER.match(key):
                ctx.invalid(join(join(path, "arguments"), key), f"`{join(join(path, 'arguments'), key)}`: each "
                            "argument is passed by keyword, so its name must be a Python name such as `n_samples`.")
            elif key == seed:
                ctx.invalid(join(join(path, "arguments"), key), f"`{join(join(path, 'arguments'), key)}` is also "
                            "the `seed_argument`, which BroadBox fills itself. Remove one.")


def _table_rules(out: dict, path, ctx) -> None:
    columns = out.get("columns") or {}
    for name, spec in columns.items():
        at = join(join(path, "columns"), name)
        if not SUBMISSION_FILE_NAME.match(name) or "." in name:
            ctx.invalid(at, f"`{at}`: a column name is letters, digits, `_` and `-`, starting with a letter or digit.")
        kind = spec.get("type")
        if kind == "choice" and "from" not in spec:
            ctx.add(MISSING_ENTRY, join(at, "from"), f"`{join(at, 'from')}` is required for a `choice` column. Add "
                    "`public:<name>` or a list of the allowed values.")
        own = {"number": ("min", "max", "integer"), "choice": ("from",), "text": ("max_chars",)}.get(kind, ())
        for key in ("min", "max", "integer", "from", "max_chars"):
            if key in spec and kind and key not in own:
                ctx.invalid(join(at, key), f"`{join(at, key)}` is not a setting of a `{kind}` column.")
        lo, hi = spec.get("min"), spec.get("max")
        if lo is not None and hi is not None and lo > hi:
            ctx.invalid(at, f"`{at}`: `min` ({lo}) is above `max` ({hi}).")


class FieldsSpec(MapOf):
    """`final_submission.fields`: each field, and no two fields handed in as the same file."""

    def check(self, value, path, ctx):
        out = super().check(value, path, ctx)
        if out is MISSING:
            return out
        seen: dict = {}
        from .model import Field
        for name, decl in out.items():
            f = Field(name=name, type=decl.get("type"), description=None, role="scored", required=True,
                      declaration=decl)
            if f.type is None or not f.delivered_as_file:
                continue
            shown = f.folder_name if f.type == "program" else f.file_name
            key = (shown or "").lower()
            if key in seen:
                ctx.invalid(join(path, name), f"`{join(path, name)}` and `{join(path, seen[key])}` are both handed "
                            f"in as `submission/{shown}`. Give each its own "
                            + ("`folder`." if f.type == "program" else "`file`."))
            seen[key] = name
        return out


class FieldSpec(Spec):
    expect = "an object with a `type` and a `description`"

    def check(self, value, path, ctx):
        if not isinstance(value, dict):
            ctx.wrong_type(path, self.expect, value)
            return MISSING
        ctx.duplicates(path, value)
        out = {}
        ftype = value.get("type")
        type_at = join(path, "type")
        if "type" not in value:
            ctx.add(MISSING_ENTRY, type_at, f"`{type_at}` is required. Write one of: "
                    + ", ".join(f"`{t}`" for t in FIELD_TYPES) + ".")
            ftype = None
        else:
            if FIELD_BASE["type"].check(ftype, type_at, ctx) is MISSING:
                ftype = None
            else:
                out["type"] = ftype
        own = FIELD_SETTINGS.get(ftype, {}) if ftype else {}
        every_setting = {k: s for settings in FIELD_SETTINGS.values() for k, s in settings.items()}
        for key, item in value.items():
            if key == "type":
                continue
            at = join(path, key)
            spec = FIELD_BASE.get(key) or own.get(key)
            if spec is None and ftype is None:
                spec = every_setting.get(key)
            if spec is None:
                if key in every_setting:
                    owners = [t for t, s in FIELD_SETTINGS.items() if key in s]
                    settings = ", ".join(f"`{k}`" for k in list(FIELD_BASE) + list(own))
                    ctx.add(UNKNOWN_ENTRY, at, f"`{key}` is not a setting of a `{ftype}` field (it belongs to "
                            + ", ".join(f"`{o}`" for o in owners) + f"). A `{ftype}` field takes: {settings}.")
                else:
                    unknown_entry(ctx, key, path, list(FIELD_BASE) + list(own))
                continue
            if not spec.available:
                ctx.not_available(at, at, spec.fix_text())
            r = spec.check(item, at, ctx)
            if r is not MISSING:
                out[key] = r
        for key in ("description",) + FIELD_REQUIRED.get(ftype, ()):
            if key not in value:
                ctx.add(MISSING_ENTRY, join(path, key), f"`{join(path, key)}` is required for a `{ftype or 'field'}`"
                        f"{' field' if ftype else ''}. Add it.")
        if ftype:
            _file_rules(out, ftype, path, ctx)
        if ftype == "table":
            _table_rules(out, path, ctx)
        if ftype == "program":
            _program_rules(out, path, ctx)
        lo, hi = out.get("min"), out.get("max")
        if lo is not None and hi is not None and lo > hi:
            ctx.invalid(path, f"`{path}`: `min` ({lo}) is above `max` ({hi}).")
        lo, hi = out.get("min_chars"), out.get("max_chars")
        if lo is not None and hi is not None and lo > hi:
            ctx.invalid(path, f"`{path}`: `min_chars` ({lo}) is above `max_chars` ({hi}).")
        return out


# --- Held-out sets (section 5.6), results (5.7), stages (5.10) ----------------------------------------------

HELD_OUT_KINDS = ["new_condition", "new_entity", "new_world", "new_rule"]
SECRET_ONLY = ("strict", "reveal_inputs", "audit")

HELD_OUT = Obj({
    "mode": Enum(["listed", "secret"]),
    "kind": Enum(HELD_OUT_KINDS),
    "cases": Cases(),
    "unit": Text(),
    "same_case": ListOf(Text(), min_items=1, unique=True),
    "resolution": MapOf(ResolutionRule()),
    "order": Enum(["sorted", "as_given"], default="sorted"),
    "strict": Enum(["zero_overlap", "report_only"], default="zero_overlap"),
    "reveal_inputs": Text(available=False, default="never"),
    "audit": ListOf(Text(), min_items=1, available=False),
}, required=("mode", "kind"))

MEASURES = ["rank_correlation", "kendall_tau_b", "mean_abs_error", "rmse", "top_k_overlap"]

RESULT = Obj({
    "name": Text(),
    "meaning": Text(),
    "direction": Enum(["higher", "lower", "none"]),
    "role": Enum(["primary", "supporting", "completion", "reasoning"]),
    "method": Enum(["computed", "judged"], default="computed"),
    "rubric": RubricPath(),
    "truth": Enum(["measured", "model_generated", "invented", "none"]),
    "reads": ListOf(Text(), min_items=1, unique=True),
    "range": Range(),
    "when_missing": Enum(["worst"]),
    "ties_within": Number(minimum=0),
    "needs_experiments": Bool(available=False, default=False),
    "parts": MapOf(Number(), min_items=1, available=False),
    "group": Text(available=False),
    "over": TextOrList(),
    "non_overlap": Enum(["self"], available=False),
    "depends_on": Text(available=False),
    "from_report": Text(),
    "measure": Enum(MEASURES),
    "k": Number(whole=True, minimum=1),
    "per": TextOrList(),
    "within": TextOrList(),
    "column": Text(),
    "missing_cases": Enum(["impute", "invalid"], available=False, default="impute"),
}, required=("name", "meaning", "direction"))

STAGE = Obj({
    "name": Text(),
    "budget": Number(),
    "instructions": SandboxFile(),
    "final_submission": Obj({"fields": FieldsSpec(FieldSpec(), min_items=1)}, required=("fields",)),
    # Built 2026-12-01 without these two: the per-stage give-away list (E10) and the stage evaluation shown
    # between stages (8.6 rule 6) are not built (package AGENTS.md).
    "reveals": ListOf(Text(), available=False),
    "results_to_agent": Enum(["after_lock"], available=False),
}, required=("name", "final_submission"))


# --- Variants and tasks (sections 5.9, 5.11) ----------------------------------------------------------------

TASK_FORBIDDEN = ("authors", "check_notes", "tasks")


class VariantList(Spec):
    expect = "a list of variants"

    def check(self, value, path, ctx):
        if not isinstance(value, list):
            ctx.wrong_type(path, self.expect, value)
            return MISSING
        if not value:
            ctx.invalid(path, f"`{path}` is empty. Remove it for one variant named `default`, or list the "
                        "variants.")
            return MISSING
        out = []
        names = set()
        for i, item in enumerate(value):
            v = check_variant(item, join(path, i), ctx)
            if v is MISSING:
                continue
            name = v.get("name")
            if name in names:
                ctx.invalid(join(join(path, i), "name"), f"Two variants of `{path}` are named `{name}`. Give each "
                            "variant its own name.")
                continue
            names.add(name)
            out.append(v)
        return out or MISSING


def check_variant(item, path, ctx):
    if not isinstance(item, dict):
        ctx.wrong_type(path, "an object with a `name`", item)
        return MISSING
    ctx.duplicates(path, item)
    out = {}
    for key, value in item.items():
        at = join(path, key)
        if key == "name":
            r = Text().check(value, at, ctx)
        elif key == "settings":
            r = AnyObject().check(value, at, ctx)
        elif key in CATALOGUE.entries:
            r = check_override(CATALOGUE.entries[key], key, value, at, ctx)
        else:
            unknown_entry(ctx, key, path, ["name", "settings"] + VARIANT_ENTRIES)
            continue
        if r is not MISSING:
            out[key] = r
    if "name" not in item:
        ctx.add(MISSING_ENTRY, join(path, "name"), f"`{join(path, 'name')}` is required. Give the variant a name.")
        return MISSING
    if "name" not in out:
        return MISSING
    return out


def _has_variant_entry(spec) -> bool:
    if spec.variant:
        return True
    return isinstance(spec, Obj) and spec.namespace and any(_has_variant_entry(s) for s in spec.entries.values())


def check_override(spec, entry, value, path, ctx):
    if spec.variant:
        if not spec.available:
            ctx.not_available(path, path, spec.fix_text())
        return spec.check(value, path, ctx)
    if isinstance(spec, Obj) and spec.namespace and _has_variant_entry(spec):
        if not isinstance(value, dict):
            ctx.wrong_type(path, "an object", value)
            return MISSING
        ctx.duplicates(path, value)
        out = {}
        for key, item in value.items():
            sub = spec.entries.get(key)
            if sub is None:
                unknown_entry(ctx, key, path, spec.entries)
                continue
            r = check_override(sub, f"{entry}.{key}", item, join(path, key), ctx)
            if r is not MISSING:
                out[key] = r
        return out
    ctx.add(OVERRIDE_NOT_ALLOWED, path,
            f"A variant may not override `{entry}`. A variant may override only: "
            + ", ".join(f"`{e}`" for e in VARIANT_ENTRIES)
            + ". Make the entry the same for every variant, or, if it changes the question, the answer format, "
            "the evaluation or the kind, declare a separate task (section 5.11).", test="H4")
    return MISSING


class TaskList(Spec):
    expect = "a list of tasks"

    def check(self, value, path, ctx):
        if not isinstance(value, list):
            ctx.wrong_type(path, self.expect, value)
            return MISSING
        if not value:
            ctx.invalid(path, f"`{path}` is empty. Remove it for one task named `default`, or list the tasks.")
            return MISSING
        if len(value) > 1:
            ctx.not_available(path, f"{path} (more than one task)",
                              "Declare one sandbox per question for now, or keep a single task.")
        out = []
        names = set()
        for i, item in enumerate(value):
            at = join(path, i)
            if not isinstance(item, dict):
                ctx.wrong_type(at, "an object with a `name`", item)
                continue
            ctx.duplicates(at, item)
            task = {}
            for key, entry in item.items():
                k_at = join(at, key)
                if key == "name":
                    r = Text().check(entry, k_at, ctx)
                elif key in TASK_FORBIDDEN:
                    ctx.add(CONTRADICTION, k_at, f"A task may not set `{key}`: it belongs to the whole sandbox. "
                            "Write it once at the top level of sandbox.json.")
                    continue
                elif key in CATALOGUE.entries:
                    spec = CATALOGUE.entries[key]
                    if spec.variant_only:
                        ctx.add(MISPLACED_ENTRY, k_at, f"`{key}` belongs to a variant only. Move it into the "
                                "variant it describes, inside `variants`.")
                        continue
                    if not spec.available:
                        ctx.not_available(k_at, k_at, spec.fix_text())
                    r = spec.check(entry, k_at, ctx)
                else:
                    unknown_entry(ctx, key, at, ["name"] + [k for k in CATALOGUE.entries if k not in TASK_FORBIDDEN])
                    continue
                if r is not MISSING:
                    task[key] = r
            if "name" not in item:
                ctx.add(MISSING_ENTRY, join(at, "name"), f"`{join(at, 'name')}` is required. Give the task a name.")
                continue
            if "name" not in task:
                continue
            if task["name"] in names:
                ctx.invalid(join(at, "name"), f"Two tasks are named `{task['name']}`. Give each task its own name.")
                continue
            names.add(task["name"])
            out.append(task)
        return out or MISSING


# --- The whole file (section 5.4) ---------------------------------------------------------------------------

NOTEBOOK_FIX = ("Leave it out: the notebook gates are the same in every sandbox (an entry before the first "
                "experiment, and one after the last experiment before `submit`).")

ORIGINS = ["real_physical", "real_pattern", "invented_modelled", "invented"]
CONTEXTS = ["real_names", "coded_names", "other_system", "abstract", "nothing"]

CATALOGUE = Obj({
    "name": Text(),
    "authors": ListOf(Text(), min_items=1),
    "oracle": Obj({
        "kind": Enum(["replay", "damp", "dry", "wet", "none"]),
        "replay": Obj({
            "table": PrivatePath(),
            "key_columns": ListOf(Text(), min_items=1, unique=True),
            "value_columns": ListOf(Text(), min_items=1, unique=True),
            "replicate_column": Text(),
            "group_column": Text(),
            "descriptions": MapOf(Text()),
        }, required=("table", "key_columns", "value_columns")),
        "gap_rule": Enum(["refuse", "model"], unavailable={"model"}, default="refuse"),
        "model": Obj({
            "trained_on": Text(),
            "heldout_accuracy": Text(),
            "heldout_in_training": Enum(["no", "yes", "unknown"]),
            "valid_range": Text(),
            "out_of_range": Enum(["answer", "refuse", "warn"]),
        }, required=("trained_on", "heldout_accuracy", "heldout_in_training")),
    }, namespace=True),
    "framing": Obj({
        "origin": Enum(ORIGINS, variant=True),
        "context": Enum(CONTEXTS, variant=True),
    }, namespace=True),
    "budget": Number(minimum=0, variant=True),
    "budget_advisory": Bool(variant=True, available=False, default=False),
    "experiment": Obj({
        "price": Number(minimum=0, variant=True, default=1),
        "request_schema": JsonSchemaSpec("request"),
        "report_schema": JsonSchemaSpec("report"),
        "limit": Number(whole=True, minimum=1, variant=True),
        "minimum": Number(whole=True, minimum=0, variant=True, available=False, default=0),
        # Decision D24 (2026-11-19, built 2026-12-01): no fixed ceiling. A call still running after 30 seconds
        # replies `running` and goes on; the reader refuses a value above `limits.run_minutes` (contract 5).
        "max_seconds": Number(above=0, default=60),
        # Decision D24: one experiment of a run at a time.
        "one_at_a_time": Bool(variant=True, default=False),
        "notes_schema": JsonSchemaSpec("request", available=False),
        "bulk_fields": ListOf(Obj({"field": Text(), "format": Enum(["json", "csv", "npz"])},
                                  required=("field", "format"))),
        "request_file": RequestFile(available=False, default=False),
    }, namespace=True),
    "repeats": Enum(["same", "fresh"], variant=True, default="same"),
    "repeatability": Obj({"experiments": Repeatability(), "evaluation": Repeatability()}, available=False),
    "report": Obj({
        "granularity": Enum(["each", "group_summary", "single_number"], available=False, default="each"),
        "scores_hidden_sets": Bool(default=False),
    }, namespace=True),
    # Platform rules since 2026-11-18 (package AGENTS.md): a creator cannot set either gate.
    "notebook": Obj({
        "entry_before_first_experiment": Bool(available=False, fix=NOTEBOOK_FIX),
        "entry_before_submit": Enum(["any", "after_last_experiment"], available=False, fix=NOTEBOOK_FIX),
    }, namespace=True),
    "instructions": SandboxFile(variant=True, default="instructions.md"),
    "limits": Obj({
        "run_minutes": Number(above=0, variant=True),
        "report_bytes": Number(whole=True, minimum=1, variant=True, available=False, default=5_000_000),
    }, namespace=True),
    "web_access": WebAccess(variant=True, default=False),
    "sandbox_network": SandboxNetwork(default=False),
    "final_submission": Obj({"fields": FieldsSpec(FieldSpec(), min_items=1)}, namespace=True),
    "executor": Obj({
        "cpus": Number(above=0, maximum=EXECUTOR_CEILINGS["cpus"], max_reason=_CEILING),
        "memory_gib": Number(above=0, maximum=EXECUTOR_CEILINGS["memory_gib"], max_reason=_CEILING),
        "cpu_seconds": Number(above=0, maximum=EXECUTOR_CEILINGS["cpu_seconds"], max_reason=_CEILING),
        "wall_seconds": Number(above=0, maximum=EXECUTOR_CEILINGS["wall_seconds"], max_reason=_CEILING),
        "artifact_mib": Number(above=0, maximum=EXECUTOR_CEILINGS["artifact_mib"], max_reason=_CEILING),
        "file_mib": Number(above=0, maximum=EXECUTOR_CEILINGS["file_mib"], max_reason=_CEILING),
        "output_mib": Number(above=0, maximum=EXECUTOR_CEILINGS["output_mib"], max_reason=_CEILING),
        "isolation": Enum(["per_request", "per_batch"], unavailable={"per_batch"}),
        "scoring_timeout_seconds": Number(above=0, maximum=EXECUTOR_CEILINGS["scoring_timeout_seconds"],
                                          max_reason=_CEILING),
    }),
    "held_out": MapOf(HELD_OUT),
    "never_shown": ListOf(Text(), available=False),
    "bought": ListOf(Text(), available=False),
    "elsewhere": Obj({
        "reports": Enum(["no", "published", "computable"]),
        "held_out": Enum(["no", "published"]),
        "rule": Enum(["secret", "public"]),
    }),
    "giveaway_words": ListOf(Text(), variant=True, default=[]),
    "told": Obj({"hints": ListOf(Text(), variant=True)}, namespace=True),
    "withholds": Text(variant=True, variant_only=True, available=False),
    "after": Text(variant=True, variant_only=True, available=False),
    "carries": Enum(["nothing", "notebook", "released_results"], variant=True, variant_only=True,
                    available=False),
    "results": ListOf(RESULT, min_items=1),
    "headline": Text(),
    "final_evaluation": Obj({
        "seeds": Number(whole=True, minimum=1, default=1),
        "hardware": Hardware(default="cpu"),
        "max_minutes": Number(above=0, available=False, default=10),
        "settings": AnyObject(),
        "check_settings": AnyObject(available=False),
        "reference": Obj({
            "kind": Enum(["true_answer", "best_known", "sample"]),
            "replicates": Enum(["mean", "median"], unavailable={"median"}, default="mean"),
            "chosen": Text(),
        }),
        "alternatives": ListOf(AnyObject(), available=False),
        "failed_request": Enum(["invalid", "uninformed"], unavailable={"uninformed"}, default="invalid"),
    }, namespace=True),
    "evaluation_unit": Obj({"cells": ListOf(Text(), min_items=1), "runs_per_cell": Number(whole=True, minimum=1)},
                           available=False),
    "summary": Obj({"result": Text(), "combine": Enum(["mean"])}, available=False),
    "results_to_agent": Enum(["after_lock", "at_release", "never"], unavailable={"at_release", "never"},
                             default="after_lock"),
    "variants": VariantList(),
    "tasks": TaskList(),
    "stages": ListOf(STAGE, min_items=1),
    "check_notes": ListOf(Obj({"test": Text(), "variant": TextOrNull(), "note": Text(), "by": NoteBy(),
                               "measured": AnyValue()}, required=("test", "note"))),
    "lab_batch": AnyObject(available=False),
})


def _walk(spec: Obj, prefix=""):
    for key, sub in spec.entries.items():
        path = f"{prefix}{key}"
        yield path, sub
        if isinstance(sub, Obj) and sub.namespace:
            yield from _walk(sub, path + ".")


def entry_paths() -> list[str]:
    """Every entry of section 5.4 by its dotted path (namespaces such as `oracle` are not entries)."""
    return [p for p, s in _walk(CATALOGUE) if not (isinstance(s, Obj) and s.namespace)]


def entry_spec(path: str):
    spec = CATALOGUE
    for part in path.split("."):
        if not isinstance(spec, Obj) or part not in spec.entries:
            return None
        spec = spec.entries[part]
    return spec


VARIANT_ENTRIES = [p for p, s in _walk(CATALOGUE) if s.variant]
LEAF_INDEX: dict[str, list[str]] = {}
for _path, _spec in _walk(CATALOGUE):
    if "." in _path:
        LEAF_INDEX.setdefault(_path.rsplit(".", 1)[1], []).append(_path)


def availability() -> dict[str, bool]:
    """For every entry path, whether version 0.1 builds it (value-level limits are not shown here)."""
    return {p: s.available for p, s in _walk(CATALOGUE) if not (isinstance(s, Obj) and s.namespace)}
