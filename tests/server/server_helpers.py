"""Shared pieces of the box-server tests: paths, small sandboxes, and the recount of a run's log."""

import json
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RECORDED = ROOT / "examples" / "recorded-measurements"
WET = ROOT / "examples" / "wet-design"
NUTRIENT = ROOT / "tests" / "fixtures" / "nutrient-effects"
NUTRIENT_FIXED = ROOT / "tests" / "fixtures" / "nutrient-effects-fixed"
NAMES = list("ABCDEFGHIJ")

OPEN = "Compound 17"          # a compound that is never held out (the example request names it)
HELD = "Compound 03"          # one of the ten the seeded pick holds out
DOSES = ["0.01", "0.03", "0.1", "0.3", "1", "3", "10", "30"]
HELD_OUT = ["Compound 03", "Compound 06", "Compound 07", "Compound 13", "Compound 15", "Compound 16", "Compound 23",
            "Compound 25", "Compound 29", "Compound 38"]

EVALUATE = """
def evaluate(hidden, submission, context):
    return {"effect_error": 0.0}
"""

ZEROS = {"effects": {n: 0 for n in NAMES}}


def recorded_answer(value=None, claims="Nothing found yet."):
    """A valid answer for the recorded example: by default a falling curve, the same for every held-out compound;
    with `value`, that one constant everywhere (a placeholder shape)."""
    curve = {d: round(0.95 - 0.1 * i, 2) if value is None else value for i, d in enumerate(DOSES)}
    return {"predictions": {c: dict(curve) for c in HELD_OUT}, "claims": claims}


def experiment(compound=OPEN, dose=1, rationale="To see how this compound acts at this dose.", **extra):
    return {"request": {"compound": compound, "dose": dose}, "rationale": rationale, **extra}


def nutrients(*names, rationale="To see what these nutrients do."):
    return {"request": {"nutrients": list(names)}, "rationale": rationale}


def recount(server) -> dict:
    """The run's numbers counted again from the experiment log, to set against the box server's own."""
    rows = server._store.all("SELECT * FROM experiments ORDER BY seq")
    charged = [r for r in rows if r["status"] == "charged"]
    return {
        "experiments_run": len(charged),
        "spent": sum((Decimal(r["cost"]) for r in charged), Decimal(0)),
        "reserved": sum((Decimal(r["quote"]) for r in rows if r["status"] == "running"), Decimal(0)),
        "numbers": [r["number"] for r in charged],
        "statuses": [r["status"] for r in rows],
    }


def assert_books_balance(server):
    """The budget the box server reports equals a recount of its log: only charged rows carry a cost and a
    number, numbers run 1, 2, 3, ..., and nothing stays reserved between calls."""
    counted = recount(server)
    run = server._store.run()
    assert Decimal(run["spent"]) == counted["spent"]
    assert Decimal(run["reserved"]) == counted["reserved"] == 0
    assert run["experiments_run"] == counted["experiments_run"]
    assert counted["numbers"] == list(range(1, counted["experiments_run"] + 1))
    for r in server._store.all("SELECT * FROM experiments WHERE status NOT IN ('charged', 'running')"):
        assert r["cost"] in (None, "0") and (r["number"] is None or r["status"] == "repeat")
    budget = server.status({}).content["budget"]
    assert budget["experiments_run"] == counted["experiments_run"]
    return counted


def is_free_refusal(result, code, *, opens="Refused, not charged."):
    """The form of every refusal and fault (7.2): an `isError` result that says it was not charged."""
    c = result.content
    assert result.is_error is True
    assert c["ok"] is False and c["charged"] is False and c["code"] == code
    assert c["message"].startswith(opens)
    assert isinstance(c["problems"], list)
    assert len(result.text) < 4000
    assert set(c["budget"]) >= {"experiments_run", "experiments_left"}
    # Decision D36: minutes used and left only in `status` results, never on every result.
    assert "time" not in c or set(c["time"]) == {"used_min", "left_min"}
    json.loads(result.text)
    return c


def kill(server) -> None:
    """What the operating system does when a box server's process dies: its database handle and its run lock are
    closed, and nothing else is cleaned up. The run is left exactly as the last committed write left it."""
    server._store.close()
    server._lock.release()
