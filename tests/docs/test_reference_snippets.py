"""Every configuration snippet in REFERENCE.md is read by the configuration reader without a problem.

A fenced block whose info string is `json sandbox.json` is a whole file. `json fields`, `json results` and
`json held_out` are fragments, put into a minimal valid file: a small simulator by default, or the recorded
example's file when the info string ends in `replay`. The wrapper adds what a fragment assumes: a budget of 0
for a `request` field, and a field for each name a result `reads`.
"""

import copy
import json
import re
from pathlib import Path

import pytest

from broadbox.config import read_sandbox_text

ROOT = Path(__file__).resolve().parents[2]
REFERENCE = ROOT / "REFERENCE.md"
FENCE = re.compile(r"^```json (sandbox\.json|fields|results|held_out)( replay)?\n(.*?)^```", re.M | re.S)

DRY = {
    "name": "reference-snippet",
    "authors": ["A. Scientist"],
    "oracle": {"kind": "dry"},
    "budget": 5,
    "experiment": {
        "request_schema": {
            "type": "object",
            "properties": {"dose": {"type": "number", "minimum": 0, "maximum": 10, "description": "The dose."}},
            "required": ["dose"],
            "additionalProperties": False,
        },
        "report_schema": {"type": "object", "properties": {"growth": {"type": "number"}}, "required": ["growth"]},
    },
    "final_submission": {"fields": {"effect": {"type": "number", "min": -1, "max": 1,
                                               "description": "The effect of the dose."}}},
    "results": [{"name": "effect_error", "direction": "lower", "meaning": "Distance from the true effect."}],
}


def replay_base():
    return json.loads((ROOT / "examples" / "recorded-measurements" / "sandbox.json").read_text(encoding="utf-8"))


def snippets():
    found = [(m.group(1), bool(m.group(2)), m.group(3)) for m in FENCE.finditer(REFERENCE.read_text("utf-8"))]
    return [pytest.param(kind, replay, text, id=f"{kind}{'-replay' if replay else ''}-{i}")
            for i, (kind, replay, text) in enumerate(found)]


def test_reference_has_snippets():
    kinds = {p.values[0] for p in snippets()}
    assert kinds == {"sandbox.json", "fields", "results", "held_out"}


@pytest.mark.parametrize("kind,replay,text", snippets())
def test_snippet_reads_clean(kind, replay, text):
    fragment = json.loads(text)
    if kind == "sandbox.json":
        data = fragment
    else:
        data = replay_base() if replay else copy.deepcopy(DRY)
        data.pop("check_notes", None)
        if kind == "fields":
            data["final_submission"]["fields"] = fragment
            if any(f.get("type") == "request" for f in fragment.values()):
                data["budget"] = 0  # a one-round design: the oracle's report on it is the evaluation
        elif kind == "results":
            data["results"] = fragment
            fields = data["final_submission"]["fields"]
            for name in {n for r in fragment for n in r.get("reads", [])} - set(fields):
                fields[name] = {"type": "number", "min": 0, "max": 1, "description": "A field the result reads."}
        else:
            data["held_out"] = fragment
            if replay:
                name = next(iter(fragment))
                data["final_submission"]["fields"]["predictions"]["keys"][0] = f"public:{name}"
    result = read_sandbox_text(json.dumps(data))
    assert list(result.problems) == [], [p.to_dict() for p in result.problems]
