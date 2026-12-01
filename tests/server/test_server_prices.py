"""Experiments with prices (contract 5.4 `experiment.price`, 6.7 `cost`, 7.2 and 7.5 steps 8 to 12; built
2026-12-01): a fixed price per variant, or a price `cost(request, public)` sets from the request, with the quote
reserved while an experiment runs, the actual cost charged when the report is stored, and the price stated to
the agent."""

from __future__ import annotations

import threading
import time
from decimal import Decimal

import pytest
from server_helpers import assert_books_balance, is_free_refusal, nutrients

from broadbox.server.recording import timeline
from broadbox.text import RunLimits, compose_opening_message, describe_sections

SANDBOX = """
from broadbox import Result

def oracle(request, hidden, context):
    n = request["nutrients"]
    if n == ["B"]:
        raise RuntimeError("boom")
    if n == ["C"]:
        return Result({"growth": 1}, cost=0.5)          # an actual cost below the quote
    return {"growth": len(n)}

def evaluate(hidden, submission, context):
    return {"effect_error": 0.0}
"""

COST = '''
def cost(request, public):
    """One credit for each nutrient added, and one credit for the plain medium."""
    return max(1, len(request["nutrients"]))
'''

COST_NO_DOC = '''
def cost(request, public):
    return max(1, len(request["nutrients"]))
'''


def hold(box, *requests):
    release = threading.Event()
    real = box.rt.oracle
    held = [sorted(r) for r in requests]

    def oracle(world, request, call, **kw):
        if sorted(request.get("nutrients", [])) in held:
            assert release.wait(30)
        return real(world, request, call, **kw)

    box.rt.oracle = oracle
    return release


def running(box, arguments):
    box._reply_seconds = 0
    try:
        return box.run_experiment(arguments)
    finally:
        box._reply_seconds = None


def until(condition, timeout=20.0):
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.01)


# --- a fixed price ------------------------------------------------------------------------------------------------

def test_a_fixed_price_is_charged_and_shown_in_credits(nutrient_box):
    box = nutrient_box(SANDBOX, config={"budget": 8, "experiment": {"price": 2}})
    out = box.run_experiment(nutrients("A")).content
    assert out["ok"] and out["cost"] == 2
    assert out["budget"] == {"spent": 2, "left": 6, "experiments_run": 1, "experiments_left": 3}
    assert "Experiment budget: 8 credits. Each experiment costs 2 credits." in compose_opening_message(box.variant, limits=RunLimits(run_minutes=180)).text
    assert "costs 2 credits" in box.describe({"section": "experiments"}).text
    assert_books_balance(box)


def test_a_fractional_price_is_exact(nutrient_box):
    box = nutrient_box(SANDBOX, config={"budget": 1, "experiment": {"price": 0.3}})
    for name in ("A", "D", "E"):
        assert box.run_experiment(nutrients(name)).content["ok"]
    budget = box.status({}).content["budget"]
    assert Decimal(str(budget["spent"])) == Decimal("0.9") and Decimal(str(budget["left"])) == Decimal("0.1")
    c = is_free_refusal(box.run_experiment(nutrients("F")), "over_budget")
    assert "0.3 credits" in c["message"] and "0.1 credits" in c["message"]
    assert_books_balance(box)


def test_a_price_of_zero_makes_experiments_free_but_a_limit_still_counts(nutrient_box):
    box = nutrient_box(SANDBOX, config={"budget": 0.5, "experiment": {"price": 0, "limit": 2}})
    assert box.run_experiment(nutrients("A")).content["cost"] == 0
    assert box.run_experiment(nutrients("D")).content["budget"]["experiments_left"] == 0
    is_free_refusal(box.run_experiment(nutrients("E")), "limit_reached")


def test_a_variant_may_set_its_own_price(nutrient_box):
    box = nutrient_box(SANDBOX, variant="dear", config={
        "budget": 8, "variants": [{"name": "cheap"}, {"name": "dear", "experiment": {"price": 4}}]})
    assert box.run_experiment(nutrients("A")).content["cost"] == 4


def test_a_repeat_is_free_and_a_fault_releases_the_quote(nutrient_box):
    box = nutrient_box(SANDBOX, config={"budget": 8, "experiment": {"price": 2}}, fault_limit=None)
    assert box.run_experiment(nutrients("A")).content["cost"] == 2
    again = box.run_experiment(nutrients("A")).content
    assert again["ok"] and again.get("repeat_of") == 1 and again["budget"]["spent"] == 2
    is_free_refusal(box.run_experiment(nutrients("B")), "server_fault", opens="")
    assert box.status({}).content["budget"]["left"] == 6
    assert_books_balance(box)


def test_an_actual_cost_below_the_quote_is_charged_and_logged_with_its_quote(nutrient_box):
    box = nutrient_box(SANDBOX, config={"budget": 8, "experiment": {"price": 2}})
    assert box.run_experiment(nutrients("C")).content["cost"] == 0.5
    [item] = [i for i in timeline(box) if i["kind"] == "experiment"]
    assert item["quote"] == 2 and item["cost"] == 0.5


def test_a_running_experiment_reserves_its_quote(nutrient_box):
    box = nutrient_box(SANDBOX, reply_seconds=None, config={"budget": 8, "experiment": {"price": 3}})
    release = hold(box, ["A"])
    first = running(box, nutrients("A")).content
    assert first["ok"] and first["state"] == "running"
    assert first["budget"]["left"] == 5 and first["budget"]["experiments_left"] == 1
    assert box.run_experiment(nutrients("D")).content["ok"]          # 3 of the 5 left
    is_free_refusal(box.run_experiment(nutrients("E")), "over_budget")  # 2 left, the quote is 3
    release.set()
    until(lambda: box.status({}).content["budget"]["experiments_run"] == 2)
    assert box.status({}).content["budget"] == {"spent": 6, "left": 2, "experiments_run": 2, "experiments_left": 0}
    assert_books_balance(box)


# --- prices from `cost` -------------------------------------------------------------------------------------------

def test_cost_sets_the_price_from_the_request_and_the_agent_is_told_the_rule(nutrient_box):
    box = nutrient_box(SANDBOX, public_py=COST, config={"budget": 8})
    assert box.variant.experiment.prices_vary
    rule = "One credit for each nutrient added, and one credit for the plain medium."
    opening = compose_opening_message(box.variant, limits=RunLimits(run_minutes=180)).text
    assert "Experiment budget: 8 credits. The price of an experiment depends on its request: " + rule in opening
    assert rule in box.describe({"section": "experiments"}).text
    out = box.run_experiment(nutrients("A", "D", "E")).content
    assert out["cost"] == 3
    # Prices vary and no `experiment.limit` is set, so the number of experiments left is unknown (7.2).
    assert out["budget"] == {"spent": 3, "left": 5, "experiments_run": 1, "experiments_left": None}
    c = is_free_refusal(box.run_experiment(nutrients("A", "D", "E", "F", "G", "H")), "over_budget")
    assert "6 credits" in c["message"] and "5 credits" in c["message"]
    assert_books_balance(box)


def test_with_cost_and_a_limit_the_limit_counts_experiments_left(nutrient_box):
    box = nutrient_box(SANDBOX, public_py=COST, config={"budget": 20, "experiment": {"limit": 3}})
    assert box.run_experiment(nutrients("A")).content["budget"]["experiments_left"] == 2


@pytest.mark.parametrize("returned", ["'two'", "float('nan')", "-1", "True", "None"])
def test_a_cost_that_is_not_a_finite_price_of_zero_or_more_is_a_free_fault(nutrient_box, returned):
    public = f'def cost(request, public):\n    """A broken rule."""\n    return {returned}\n'
    box = nutrient_box(SANDBOX, public_py=public, config={"budget": 8}, fault_limit=None)
    result = box.run_experiment(nutrients("A"))
    assert result.is_error and result.content["charged"] is False
    assert box.status({}).content["budget"]["experiments_run"] == 0
    assert_books_balance(box)


def test_cost_together_with_experiment_price_does_not_load(make_sandbox, open_box):
    from broadbox.runtime import RuntimeOpenError

    folder = make_sandbox(SANDBOX, public_py=COST, config={"experiment": {"price": 2}})
    with pytest.raises(Exception) as caught:
        open_box(folder)
    assert "experiment.price" in str(caught.value) or isinstance(caught.value, RuntimeOpenError)


def test_describe_text_is_generated_from_the_variant_alone(nutrient_box):
    box = nutrient_box(SANDBOX, public_py=COST, config={"budget": 8})
    text = describe_sections(box.variant, section="experiments")["experiments"]
    assert "depends on its request" in text and "refused free" in text


# --- regressions from the code review of 2026-12-01 ----------------------------------------------------------------

COST_FLOAT = '''
def cost(request, public):
    """A tenth of a credit for each nutrient."""
    return 0.1 * len(request["nutrients"])
'''


def test_a_float_price_from_cost_is_rounded_so_prices_that_fill_the_budget_fit(nutrient_box):
    # 0.1 * 3 is 0.30000000000000004 in floating point: before the fix the third experiment, which the stated rule
    # says fits the budget exactly, was refused over_budget.
    box = nutrient_box(SANDBOX, public_py=COST_FLOAT, config={"budget": 1, "repeats": "fresh"})
    costs = [box.run_experiment(nutrients(*names)).content.get("cost")
             for names in (["A", "D", "E"], ["A", "D", "E", "F"], ["G", "H", "I"])]
    assert [Decimal(str(c)) for c in costs] == [Decimal("0.3"), Decimal("0.4"), Decimal("0.3")]
    run = box._store.run()
    assert Decimal(run["spent"]) == 1 and Decimal(run["reserved"]) == 0
    assert_books_balance(box)
