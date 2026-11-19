"""Adding one entry to `sandbox.json` without rewriting the file.

`check` writes two things into a creator's `sandbox.json`: a drafted `experiment.report_schema` (contract 5.4)
and the `measured` values of a note (13.8). Both are insertions of one new member into an existing object. The
rest of the file keeps its text, its order and its exact numbers. An entry that exists is never changed.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from broadbox.config import canonical_json, parse_json


@dataclass
class Span:
    kind: str                 # "object", "array" or "scalar"
    start: int
    end: int                  # one past the last character
    members: dict = field(default_factory=dict)   # object: key -> Span
    items: list = field(default_factory=list)     # array: Span


class _Scanner:
    def __init__(self, text: str):
        self.s = text

    def ws(self, i: int) -> int:
        while i < len(self.s) and self.s[i] in " \t\r\n":
            i += 1
        return i

    def string(self, i: int) -> int:
        i += 1
        while self.s[i] != '"':
            i += 2 if self.s[i] == "\\" else 1
        return i + 1

    def value(self, i: int) -> Span:
        i = self.ws(i)
        c = self.s[i]
        if c == "{":
            span = Span("object", i, i)
            j = self.ws(i + 1)
            while self.s[j] != "}":
                end = self.string(j)
                key = json.loads(self.s[j:end])
                j = self.ws(end)
                if self.s[j] != ":":
                    raise ValueError("expected ':'")
                child = self.value(j + 1)
                span.members[key] = child
                j = self.ws(child.end)
                if self.s[j] == ",":
                    j = self.ws(j + 1)
            span.end = j + 1
            return span
        if c == "[":
            span = Span("array", i, i)
            j = self.ws(i + 1)
            while self.s[j] != "]":
                child = self.value(j)
                span.items.append(child)
                j = self.ws(child.end)
                if self.s[j] == ",":
                    j = self.ws(j + 1)
            span.end = j + 1
            return span
        if c == '"':
            return Span("scalar", i, self.string(i))
        j = i
        while j < len(self.s) and self.s[j] not in ",]} \t\r\n":
            j += 1
        return Span("scalar", i, j)


def locate(text: str, path) -> Span | None:
    """The span of the value at `path` (a list of keys and list indexes), or None when it is absent."""
    try:
        node = _Scanner(text).value(0)
    except (IndexError, ValueError):
        return None
    for part in path:
        if isinstance(part, int) and node.kind == "array" and 0 <= part < len(node.items):
            node = node.items[part]
        elif isinstance(part, str) and node.kind == "object" and part in node.members:
            node = node.members[part]
        else:
            return None
    return node


def _line_indent(text: str, pos: int) -> str:
    start = text.rfind("\n", 0, pos) + 1
    end = start
    while end < len(text) and text[end] in " \t":
        end += 1
    return text[start:end]


def insert_member(text: str, object_path, key: str, value) -> str | None:
    """`text` with `"key": value` added as the last member of the object at `object_path`.

    Returns None, and changes nothing, when the object is absent, when the key already exists, or when the
    result would not read back as the old data plus the new member.
    """
    span = locate(text, object_path)
    if span is None or span.kind != "object" or key in span.members:
        return None
    member = f"{json.dumps(key)}: {json.dumps(value, ensure_ascii=False)}"
    close = span.end - 1
    if not span.members:
        new = text[:span.start + 1] + member + text[close:]
    else:
        last = max(span.members.values(), key=lambda m: m.end)
        multiline = "\n" in text[span.start:span.end]
        if multiline:
            first = min(span.members.values(), key=lambda m: m.start)
            key_start = text.rfind('"' + _first_key(span, first) + '"', span.start, first.start)
            indent = _line_indent(text, key_start) if "\n" in text[span.start:key_start] else None
            glue = ",\n" + indent if indent is not None else ", "
        else:
            glue = ", "
        new = text[:last.end] + glue + member + text[last.end:]
    try:
        before, after = parse_json(text), parse_json(new)
    except ValueError:
        return None
    target = before
    for part in object_path:
        target = target[part]
    target[key] = parse_json(json.dumps(value, ensure_ascii=False))
    return new if canonical_json(before) == canonical_json(after) else None


def _first_key(span: Span, first: Span) -> str:
    for key, member in span.members.items():
        if member is first:
            return key
    return ""
