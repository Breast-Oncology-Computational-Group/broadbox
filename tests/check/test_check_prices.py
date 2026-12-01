"""Prices in `broadbox check` (built 2026-12-01): a fixed `experiment.price` and a `cost` function are stated to
the agent (F2), strategies play within a budget in credits (D1), charging stays exact (A6), and the review sheet
says what an experiment costs."""

from __future__ import annotations

import json

from check_helpers import by_id, check

COST = '''
def cost(request, public):
    """One credit for each nutrient added, and one credit for the plain medium."""
    return max(1, len(request["nutrients"]))
'''


def _config(folder, **changes):
    path = folder / "sandbox.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    for key, value in changes.items():
        if isinstance(value, dict) and isinstance(data.get(key), dict):
            data[key] = {**data[key], **value}
        else:
            data[key] = value
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return folder


def _sheet(result) -> str:
    return " ".join(result.report["variants"][0]["review_sheet"].split())


def test_a_fixed_price_passes_check_and_is_on_the_sheet(sandbox):
    folder = _config(sandbox("nutrient-effects-fixed"), budget=16, experiment={"price": 2})
    result = check(folder, mode="quick", only=frozenset({"F2", "A6", "D1"}))
    tests = by_id(result)
    assert tests["F2"]["status"] in ("pass", "flag"), tests["F2"]
    assert tests["A6"]["status"] == "pass", tests["A6"]
    assert tests["D1"]["status"] == "pass", tests["D1"]
    sheet = _sheet(result)
    assert "Budget: 16 credits" in sheet and "each experiment costs 2 credits" in sheet


def test_prices_from_cost_pass_check_with_the_rule_shown(sandbox):
    folder = sandbox("nutrient-effects-fixed")
    (folder / "public.py").write_text(COST, encoding="utf-8")
    result = check(_config(folder, budget=16), mode="quick", only=frozenset({"F2", "A6", "D1"}))
    tests = by_id(result)
    assert tests["F2"]["status"] in ("pass", "flag"), tests["F2"]
    assert tests["A6"]["status"] == "pass" and tests["D1"]["status"] == "pass"
    sheet = _sheet(result)
    assert "Budget: 16 credits" in sheet
    assert ("the price of an experiment depends on its request: One credit for each nutrient added, and one "
            "credit for the plain medium.") in sheet


def test_cost_without_a_docstring_fails_f2(sandbox):
    folder = sandbox("nutrient-effects-fixed")
    (folder / "public.py").write_text(COST.replace(
        '    """One credit for each nutrient added, and one credit for the plain medium."""\n', ""), encoding="utf-8")
    result = check(_config(folder, budget=16), mode="quick", only=frozenset({"F2"}))
    f2 = by_id(result)["F2"]
    assert f2["status"] == "hard_failure"
    assert "docstring of `cost`" in json.dumps(f2)
