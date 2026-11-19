"""Credits, prices, budgets and bounds are exact decimals, read from the JSON text and never through float."""

from decimal import Decimal

import pytest

from broadbox.config import canonical_json, digest, parse_json, read_sandbox_text

TEMPLATE = """{
  "name": "n", "authors": ["a"],
  "oracle": {"kind": "dry"},
  "budget": %s,
  "experiment": {"request_schema": {"type": "object", "properties": {"x": {"type": "number", "minimum": %s}},
                                    "required": ["x"], "additionalProperties": false},
                 "max_seconds": %s},
  "final_submission": {"fields": {"f": {"type": "number", "min": %s, "max": 2, "description": "d"}}},
  "results": [{"name": "r", "direction": "lower", "meaning": "m", "ties_within": %s}]
}"""


def walk(value):
    if isinstance(value, dict):
        for v in value.values():
            yield from walk(v)
    elif isinstance(value, list):
        for v in value:
            yield from walk(v)
    else:
        yield value


@pytest.mark.parametrize("literal, exact", [("0.5", "0.5"), ("0.1", "0.1"), ("1e-3", "0.001")])
def test_prices_budgets_and_bounds_survive_reading_exactly(literal, exact):
    result = read_sandbox_text(TEMPLATE % ((literal,) * 5))
    assert result.problems == ()
    variant = result.sandbox.task().variant("default")
    for value in (variant.budget, variant.final_submission.fields["f"].min, variant.experiment.max_seconds,
                  variant.results[0].ties_within,
                  variant.experiment.request_schema["properties"]["x"]["minimum"]):
        assert isinstance(value, Decimal)
        assert value == Decimal(exact)
        assert str(value) in (literal, exact, literal.upper())
    assert not any(isinstance(v, float) for v in walk(variant.effective))
    assert f'"budget":{exact}' in canonical_json(variant.effective)


def test_variant_override_price_is_exact():
    result = read_sandbox_text('{"name": "n", "authors": ["a"], "oracle": {"kind": "dry"}, "budget": 0.3,'
                               '"variants": [{"name": "a", "budget": 0.1}, {"name": "b"}],'
                               '"final_submission": {"fields": {"f": {"type": "text", "description": "d"}}},'
                               '"results": [{"name": "r", "direction": "lower", "meaning": "m"}]}')
    a, b = result.sandbox.task().variants
    assert a.budget == Decimal("0.1") and b.budget == Decimal("0.3")
    assert a.budget + a.budget + a.budget == b.budget


def test_parse_json_never_makes_floats():
    data = parse_json('{"a": 0.1, "b": [1e-3, 2.50], "c": 7}')
    assert data == {"a": Decimal("0.1"), "b": [Decimal("0.001"), Decimal("2.5")], "c": 7}
    assert isinstance(data["c"], int)


@pytest.mark.parametrize("value, text", [
    (Decimal("0.5"), "0.5"), (Decimal("1e-3"), "0.001"), (Decimal("2.50"), "2.5"), (Decimal("8.0"), "8"),
    (Decimal("1E+3"), "1000"), (Decimal("1e-7"), "1e-7"), (Decimal("1e21"), "1e+21"), (Decimal("123e18"), "123000000000000000000"),
    (Decimal("-0.25"), "-0.25"), (Decimal("0"), "0"), (Decimal("-0.0"), "0"), (Decimal("1.5e-7"), "1.5e-7"),
    (12, "12"), (Decimal("0.1000000000000000055511151231257827"), "0.1000000000000000055511151231257827"),
])
def test_canonical_numbers_follow_the_ecmascript_form_and_stay_exact(value, text):
    assert canonical_json(value) == text


def test_whole_and_fractional_spellings_of_one_number_share_a_digest():
    assert digest({"budget": 8}) == digest({"budget": Decimal("8.0")}) == digest(parse_json('{"budget": 8e0}'))
    assert digest({"price": Decimal("0.1")}) != digest({"price": Decimal("0.10000000000000001")})
