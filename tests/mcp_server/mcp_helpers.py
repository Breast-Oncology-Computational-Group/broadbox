"""Shared pieces of the MCP-server tests: paths, the session runner, and the answers the examples accept."""

import json
import re
from pathlib import Path

import anyio
import mcp.types as types

from broadbox.mcp_server import call_raw, connect, result_text

ROOT = Path(__file__).resolve().parents[2]
RECORDED = ROOT / "examples" / "recorded-measurements"
WET = ROOT / "examples" / "wet-design"
NUTRIENT_FIXED = ROOT / "tests" / "fixtures" / "nutrient-effects-fixed"
MODES = ("legacy", "auto")   # the initialize handshake (2025-11-25); the 2026-07-28 revision, found by server/discover

DOSES = ["0.01", "0.03", "0.1", "0.3", "1", "3", "10", "30"]
HELD_OUT = ["Compound 03", "Compound 06", "Compound 07", "Compound 13", "Compound 15", "Compound 16", "Compound 23",
            "Compound 25", "Compound 29", "Compound 38"]
THEORY = {"entry": "Working theory: compounds of one target class share one dose-response curve."}
EXPERIMENT = {"request": {"compound": "Compound 17", "dose": 1}, "rationale": "To see how a compound acts at 1."}
FINAL = {"entry": "Final account: one measurement only, so the class curves remain unresolved."}


def answer():
    curve = {d: round(0.95 - 0.1 * i, 2) for i, d in enumerate(DOSES)}
    return {"answer": {"predictions": {c: dict(curve) for c in HELD_OUT}, "claims": "Viability falls with dose."}}


def run(fn, *args):
    """Run an async function from a plain test."""
    return anyio.run(fn, *args)


def session(url, credential, body, *, mode="legacy"):
    """Open an SDK client on `url` and run `body(client)` in it; returns what `body` returns."""
    async def main():
        async with connect(url, credential, mode=mode) as client:
            return await body(client)
    return anyio.run(main)


async def call(client, name, arguments=None):
    """One tool call: the parsed JSON object, the `isError` flag, and the SDK result."""
    result = await call_raw(client, name, arguments)
    assert len(result.content) == 1 and isinstance(result.content[0], types.TextContent)
    return json.loads(result_text(result)), result.is_error, result


def without_time(content):
    """A tool result without the parts that legitimately differ between two runs: time, stamps, run ids."""
    text = json.dumps(content, sort_keys=True)
    text = re.sub(r'"r_[0-9a-f]+"', '"RUN"', text)
    return json.loads(text)
