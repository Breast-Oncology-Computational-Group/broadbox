"""The form of every tool result (contract 7.2): one compact JSON object plus the `isError` flag."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from decimal import Decimal

from .platform import PROBLEMS_SHOWN, REFUSAL_LIMIT

FIELD_CHARS = 200
PROBLEMS_STORED = 100


def plain_number(value: Decimal):
    """An exact decimal as a JSON number: `int` when whole, `float` otherwise, None when it is not finite. A
    decimal with a huge exponent is never turned into an integer: `int(Decimal("1e1000000"))` computes a
    million-digit number while holding the interpreter, so anything beyond 40 digits goes through `float`."""
    if not value.is_finite():
        return None
    if value.adjusted() <= 40 and value == value.to_integral_value():
        return int(value)
    number = float(value)
    return number if math.isfinite(number) else None


def plain(value):
    """A copy made only of JSON values: exact decimals become `int` when whole and `float` otherwise."""
    if isinstance(value, Decimal):
        return plain_number(value)
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, dict):
        return {str(k): plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [plain(v) for v in value]
    if value is None or isinstance(value, (bool, int, str)):
        return value
    from broadbox.runtime.api import File

    if isinstance(value, File):
        # A file inside a report that is compared or measured without being stored (`check`): its name, size
        # and digest, never its bytes. The box server replaces it by its path before storing (report_files).
        from .report_files import descriptor

        return descriptor(value)
    return str(value)


def compact(value) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


@dataclass(frozen=True)
class ToolResult:
    """What a tool method returns: `content`, one JSON-serialisable object, and `is_error`, the MCP `isError`
    flag. `text` is the one text block an MCP server sends (7.2)."""

    content: dict
    is_error: bool = False

    @property
    def text(self) -> str:
        return compact(self.content)

    def to_mcp(self) -> dict:
        return {"content": [{"type": "text", "text": self.text}], "isError": self.is_error}


def success(body: dict, budget: dict, time: dict | None = None) -> ToolResult:
    """`time` only in `status` results (decision D36): no countdown on every tool result."""
    out = {"ok": True, **body, "budget": budget}
    if time is not None:
        out["time"] = time
    return ToolResult(plain(out), False)


def _cut(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:max(0, limit - 3)] + "..."


def stored_problems(problems) -> list:
    """The problems of one refusal as the log keeps them: every field path cut (it can hold a key the agent
    chose, of any length), and at most `PROBLEMS_STORED` of them, with one last line counting the rest. So one
    refused call can never write more than a bounded amount, whatever it sent."""
    problems = list(problems)
    kept = [{**p, "field": _cut(str(p.get("field", "")), FIELD_CHARS)} for p in problems[:PROBLEMS_STORED]]
    if len(problems) > PROBLEMS_STORED:
        kept.append({"field": "", "rule": f"{len(problems) - PROBLEMS_STORED} more problems, not stored", "got": "",
                     "about": ""})
    return plain(kept)


def failure(code: str, message: str, problems, budget: dict, time: dict | None = None, *,
            extra: dict | None = None, locked: bool | None = None) -> ToolResult:
    """A refusal or a fault: `ok` false, `charged` false, the code, the message, every problem (at most 10
    shown, with `problems_total` beyond that), and the same budget as a success (and time, in `status`). The
    whole object stays under 4,000 characters: long rules and descriptions are cut first, then the last problems
    are left out."""
    # A field path can hold a key the agent chose, of any length: it is cut like everything else echoed.
    problems = [{**p, "field": _cut(str(p.get("field", "")), FIELD_CHARS)} for p in problems]
    total = len(problems)
    shown = problems[:PROBLEMS_SHOWN]

    def build(items):
        body = {"ok": False, "charged": False}
        if locked is not None:
            body["locked"] = locked
        body.update({"code": code, "message": message, "problems": items})
        if total > len(items):
            body["problems_total"] = total
        body.update(extra or {})
        body["budget"] = budget
        if time is not None:
            body["time"] = time
        return plain(body)

    content = build(shown)
    for limit in (400, 160, 80):
        if len(compact(content)) < REFUSAL_LIMIT:
            break
        shown = [{**p, "rule": _cut(str(p.get("rule", "")), limit), "about": _cut(str(p.get("about", "")), limit),
                  "field": _cut(str(p.get("field", "")), limit)} for p in shown]
        content = build(shown)
    while len(compact(content)) >= REFUSAL_LIMIT and shown:
        shown = shown[:-1]
        content = build(shown)
    if len(compact(content)) >= REFUSAL_LIMIT:
        content = build([])
        content["message"] = _cut(content["message"], 1000)
    return ToolResult(content, True)
