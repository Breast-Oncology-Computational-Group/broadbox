"""What a call to creator code ends as, on the box server's side (contract 6.10, 7.3).

Every runtime method returns one of these and never raises for anything creator code did. Each has `kind` and
`to_dict()` (JSON values; credits as exact decimals written as text by `canonical_json`).
"""

from __future__ import annotations

import secrets
from dataclasses import dataclass, field
from decimal import Decimal

from .api import File, ResultValue


@dataclass(frozen=True)
class Report:
    """`oracle` returned a report. The box server still runs the report check (schema, size, cost <= quote).

    `cost` is the actual cost as an exact decimal, or None for the quote. `hidden` is the new hidden state of a
    world that changes (without the reserved parts), or None. `draws` maps each noise key id to the draws this
    call took; add them to the run's counts only when the experiment is charged. `files` lists the `File`
    values found inside the report (they stay in `report` as `File` objects).
    """

    report: dict
    cost: Decimal | None = None
    hidden: dict | None = None
    draws: dict = field(default_factory=dict)
    kind: str = "report"

    @property
    def files(self) -> list[File]:
        found = []

        def walk(v):
            if isinstance(v, File):
                found.append(v)
            elif isinstance(v, dict):
                for x in v.values():
                    walk(x)
            elif isinstance(v, list):
                for x in v:
                    walk(x)

        walk(self.report)
        return found

    def to_dict(self) -> dict:
        return {"kind": self.kind, "report": _plain_files(self.report), "cost": self.cost, "hidden": self.hidden,
                "draws": dict(self.draws)}


@dataclass(frozen=True)
class Refusal:
    """`oracle` returned `Refused`: refuse the whole request free, code `invalid_request` (7.7)."""

    problems: list
    kind: str = "refused"

    def to_dict(self) -> dict:
        return {"kind": self.kind, "problems": list(self.problems)}


@dataclass(frozen=True)
class PendingReport:
    """`oracle` returned `Pending`: the experiment is running elsewhere; keep the quote reserved."""

    reference: object = None
    kind: str = "pending"

    def to_dict(self) -> dict:
        return {"kind": self.kind, "reference": self.reference}


@dataclass(frozen=True)
class Fault:
    """Creator code crashed, timed out, raised (`InvalidInput` included), or returned something unusable.

    `reason`: `exception`, `invalid_input`, `timeout`, `bad_return`, `crashed`, `not_defined`, `worker_lost`.
    `detail` is for the operator's log only. The agent sees `agent_view()`: the code and the fault id.
    """

    reason: str
    detail: str = field(default="", repr=False)
    function: str = ""
    fault_id: str = field(default_factory=lambda: "f_" + secrets.token_hex(6))
    kind: str = "fault"

    def agent_view(self) -> dict:
        return {"code": "server_fault", "fault_id": self.fault_id}

    def to_dict(self) -> dict:
        return {"kind": self.kind, "reason": self.reason, "function": self.function, "fault_id": self.fault_id,
                "detail": self.detail}


@dataclass(frozen=True)
class Quote:
    """The price of a request: from `cost`, or `experiment.price` when `public.py` has no `cost`."""

    price: Decimal
    source: str  # "cost" or "price"
    kind: str = "quote"

    def to_dict(self) -> dict:
        return {"kind": self.kind, "price": self.price, "source": self.source}


@dataclass(frozen=True)
class Problems:
    """A validator's verdict: an empty list means the request or answer may go on. Each problem is a sentence or
    `{"field": ..., "message": ...}`; an `InvalidInput` counts as one sentence."""

    problems: list
    kind: str = "problems"

    @property
    def ok(self) -> bool:
        return not self.problems

    def to_dict(self) -> dict:
        return {"kind": self.kind, "problems": list(self.problems)}


@dataclass(frozen=True)
class Evaluation:
    """One `evaluate` call (one evaluation seed): a value for each declared computed result.

    `results[name]` is a `ResultValue` with status `scored` (with `value`, and `n`/`of` where known),
    `missing`, `invalid`, `not_comparable`, `abstained` or `evaluation_error`. `problems` explains
    evaluation errors for the operator (host only, like `reason`, never sent to the agent).
    """

    results: dict
    per_case: object = None
    problems: tuple = ()
    kind: str = "evaluation"

    def to_dict(self) -> dict:
        return {"kind": self.kind, "results": {k: v.to_dict() for k, v in self.results.items()},
                "per_case": self.per_case, "problems": list(self.problems)}


def result_value(d: dict) -> ResultValue:
    return ResultValue(d.get("status", "evaluation_error"), d.get("value"), d.get("n"), d.get("of"), d.get("reason"))


def _plain_files(v):
    if isinstance(v, File):
        return {"file": v.name, "media_type": v.media_type, "bytes": len(v.content)}
    if isinstance(v, dict):
        return {k: _plain_files(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_plain_files(x) for x in v]
    return v
