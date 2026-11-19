"""A schema in words, and refusal problems from jsonschema errors (contract 7.2, 7.10)."""

from broadbox.config import parse_json
from broadbox.text import (
    refusal_message, render_rules, rule_in_words, run_experiment_problems, schema_problems, schema_rules,
)
from text_testdata import REQUEST_SCHEMA

DOSE = {"enum": [parse_json(x) for x in ("0.01", "0.03", "0.1", "0.3", "1", "3", "10", "30")],
        "description": "Dose in micromolar."}
HAND_BUILT = {"type": "object",
              "properties": {"compound": {"enum": ["Compound 17", "Compound 18"], "description": "Compound to measure."},
                             "dose": DOSE},
              "required": ["compound", "dose"], "additionalProperties": False}


def test_dose_field_in_words():
    assert rule_in_words(DOSE) == "one of 0.01, 0.03, 0.1, 0.3, 1, 3, 10, 30"
    [_, dose] = schema_rules(REQUEST_SCHEMA)
    assert (dose.field, dose.path, dose.required) == ("dose", "request.dose", True)
    assert dose.line() == "- `dose` (required): one of 0.01, 0.03, 0.1, 0.3, 1, 3, 10, 30. Dose in micromolar."


def test_render_rules_ends_with_what_a_request_holds():
    text = render_rules(HAND_BUILT)
    assert text.splitlines() == [
        '- `compound` (required): one of "Compound 17", "Compound 18". Compound to measure.',
        "- `dose` (required): one of 0.01, 0.03, 0.1, 0.3, 1, 3, 10, 30. Dose in micromolar.",
        "A request holds only compound and dose.",
    ]


def test_the_two_problem_refusal_of_contract_7_2():
    request = parse_json('{"compound": "Compound 17", "dose": "high", "replicates": 3}')
    problems = schema_problems(request, HAND_BUILT)
    assert problems == [
        {"field": "request.dose", "rule": "one of 0.01, 0.03, 0.1, 0.3, 1, 3, 10, 30", "got": "high",
         "about": "Dose in micromolar."},
        {"field": "request.replicates", "rule": "not a field of a request; a request holds compound and dose",
         "got": "3", "about": ""},
    ]
    assert refusal_message(len(problems)) == (
        "Refused, not charged. This request has 2 problems. Fix them and send it again.")
    assert refusal_message(1) == "Refused, not charged. This request has 1 problem. Fix it and send it again."


def test_every_problem_at_once_and_floats_compared_exactly():
    problems = schema_problems({"dose": 0.3, "extra": "x" * 200}, HAND_BUILT)
    assert [p["field"] for p in problems] == ["request.compound", "request.extra"]
    assert problems[0]["rule"].startswith("required, and missing: one of")
    assert problems[0]["about"] == "Compound to measure."
    assert len(problems[1]["got"]) == 80
    assert schema_problems({"compound": "Compound 17", "dose": 0.3}, HAND_BUILT) == []


def test_other_rules_in_words():
    assert rule_in_words({"type": "integer", "minimum": 1, "maximum": 10}) == "a whole number from 1 to 10"
    assert rule_in_words({"type": "array", "maxItems": 4}) == "a list of at most 4 items"
    assert rule_in_words({"type": "number", "exclusiveMinimum": 0}) == "a number greater than 0"
    assert rule_in_words({"type": "number", "minimum": 0, "multipleOf": parse_json("0.5")}) == \
        "a number of at least 0, a multiple of 0.5"
    assert rule_in_words({"type": "string", "minLength": 1, "maxLength": 20}) == "text of 1 to 20 characters"
    assert rule_in_words({"type": "string", "pattern": "^[ACGT]+$"}) == "text, in the form the description gives"
    assert rule_in_words({"const": "A"}) == 'exactly "A"'
    assert rule_in_words({"type": "array", "uniqueItems": True, "unordered": True, "items": {"enum": ["A", "B"]}}) \
        == 'a list of different items, each one of "A", "B"; the order of the items carries no meaning'
    assert rule_in_words({"anyOf": [{"type": "integer"}, {"type": "null"}]}) == "either a whole number, or null"
    assert rule_in_words({"type": "array", "minItems": 2, "maxItems": 2}) == "a list of exactly 2 items"


def test_nested_fields():
    schema = {"type": "object", "properties": {"conditions": {"type": "array", "maxItems": 4, "items": {
        "type": "object", "properties": {"gene": {"enum": ["g1"]}, "level": {"type": "integer", "minimum": 0}},
        "required": ["gene"], "additionalProperties": False}}}, "required": ["conditions"]}
    fields = [r.field for r in schema_rules(schema)]
    assert fields == ["conditions", "conditions[].gene", "conditions[].level"]
    problems = schema_problems({"conditions": [{"gene": "g1", "level": -1, "x": 1}]}, schema)
    assert {p["field"] for p in problems} == {"request.conditions[0].level", "request.conditions[0].x"}
    unknown = next(p for p in problems if p["field"].endswith(".x"))
    assert unknown["rule"] == "not a field of `conditions[0]`; `conditions[0]` holds gene and level"


def test_rationale_is_a_required_argument_of_run_experiment():
    ok = {"request": {"compound": "Compound 17", "dose": 1}, "rationale": "Test the potent class at a middle dose."}
    assert run_experiment_problems(ok, HAND_BUILT) == []
    missing = run_experiment_problems({"request": ok["request"]}, HAND_BUILT)
    assert missing == [{"field": "rationale", "rule": "required, and missing: text of 1 to 4000 characters",
                        "got": "", "about": "Why you run this experiment and what you expect it to show."}]
    empty = run_experiment_problems({**ok, "rationale": "   "}, HAND_BUILT)
    assert [p["field"] for p in empty] == ["rationale"] and empty[0]["rule"] == "text of 1 to 4000 characters"
    long = run_experiment_problems({**ok, "rationale": "x" * 4001}, HAND_BUILT)
    assert [p["field"] for p in long] == ["rationale"]
    both = run_experiment_problems({"request": {"compound": "Compound 17", "dose": "high"}}, HAND_BUILT)
    assert [p["field"] for p in both] == ["request.dose", "rationale"]
