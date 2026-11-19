"""Variables (B6), literal configured numbers (F2), limits never shown (F2), tools a variant lacks (F1),
exact numbers, and the describe sections."""

from decimal import Decimal

from broadbox.spec import format_number
from broadbox.text import (
    RunLimits, compose_opening_message, configured_number_flags, default_instructions, describe_sections,
    fill_variables, find_numbers, limits_not_shown, missing_tools_named, variable_problems,
)
from text_testdata import (
    EXAMPLE_REPORT, EXAMPLE_REQUEST, PUBLIC_LISTS, recorded_raw, recorded_spec, recorded_variant,
)


def test_variables_are_filled_from_the_effective_configuration():
    v = recorded_variant()
    text, problems = fill_variables(
        "{{budget}} / {{ experiment.price }} / {{final_submission.fields.predictions.max}} / "
        "{{held_out.held_out_compounds.cases.pick}} / {{oracle.replay.key_columns}} / {{run_minutes}}", v,
        runner={"run_minutes": 180})
    assert problems == []
    assert text == "60 / 1 / 1.5 / 10 / compound, dose / 180"


def test_unknown_and_broken_variables_are_b6():
    v = recorded_variant()
    problems = variable_problems("{{experiment.prise}} {{experiment_limit}} {budget}} {{budget", v)
    tests = {p.test for p in problems}
    assert tests == {"B6"} and all(p.severity == "hard_failure" for p in problems)
    unknown = next(p for p in problems if p.value == "{{experiment.prise}}")
    assert unknown.suggestion == "experiment.price"
    unset = next(p for p in problems if p.value == "{{experiment_limit}}")
    assert "sets no experiment limit" in unset.message
    assert sum("missing braces" in p.message for p in problems) == 2


def test_numbers_render_exactly():
    assert format_number(Decimal("0.10")) == "0.1"
    assert format_number(0.1) == "0.1"
    assert format_number(Decimal("1E-7")) == "0.0000001"
    assert format_number(Decimal("60")) == "60"
    assert format_number(Decimal("6E+1")) == "60"
    raw = recorded_raw()
    raw["budget"] = Decimal("12.50")
    raw["experiment"] = {"limit": 7}
    text, _ = fill_variables("{{budget}} credits, {{experiment_limit}} experiments", recorded_variant(raw))
    assert text == "12.5 credits, 7 experiments"


def test_a_literal_number_equal_to_the_budget_is_flagged():
    v = recorded_variant()
    flags = configured_number_flags("You may run 60 experiments on Compound 17 at dose 3.", [v])
    by_number = {f.value: f for f in flags}
    assert "60" in by_number
    flag = by_number["60"]
    assert (flag.test, flag.severity) == ("F2", "flag")
    assert "budget" in flag.paths and "{{budget}}" in flag.message
    assert "17" not in by_number
    assert configured_number_flags("You may run {{budget}} experiments.", [v]) == []


def test_find_numbers_skips_names_versions_and_variables():
    found = [n.text for n in find_numbers("H5 and v1.2.3, {{budget}} or 1,000 wells at 0.5 and -2.")]
    assert found == ["1,000", "0.5", "-2"]


def test_limits_never_shown_are_hard_failures():
    v = recorded_variant()
    message = compose_opening_message(v, spec=recorded_spec(), public_lists=PUBLIC_LISTS)
    assert limits_not_shown(v, [message.text]) == []
    problems = limits_not_shown(v, ["Nothing about limits here."])
    paths = {p.paths[0] for p in problems}
    assert {"budget", "limits.run_minutes", "final_submission.fields.predictions.max",
            "final_submission.fields.claims.max_chars"} <= paths
    assert all(p.test == "F2" and p.severity == "hard_failure" for p in problems)
    assert not any(p.value == "run_minutes" for p in limits_not_shown(v, ["180 minutes"], run_minutes=180))


def test_a_tool_the_variant_lacks():
    raw = recorded_raw()
    raw["budget"] = 0
    zero = recorded_variant(raw)
    [p] = missing_tools_named("First call run_experiment a few times.", zero)
    assert (p.test, p.severity, p.value) == ("F1", "hard_failure", "run_experiment")
    assert missing_tools_named("First call run_experiment.", recorded_variant()) == []


def test_default_instructions_quote_numbers_as_written():
    d = default_instructions(recorded_spec(), recorded_variant())
    assert "which 10 compounds are held out" in d.text and "{{" not in d.text.split("-->", 1)[1]
    assert d.numbers == ["40", "10", "30", "8"]
    assert "Hints" not in d.text


def test_describe_sections():
    v = recorded_variant()
    sections = describe_sections(v, spec=recorded_spec(), public_lists=PUBLIC_LISTS, example_request=EXAMPLE_REQUEST,
                                 example_report=EXAMPLE_REPORT, limits=RunLimits(run_minutes=180))
    assert list(sections) == ["task", "experiments", "final_submission", "limits"]
    exp = sections["experiments"]
    assert "Each experiment is one call of run_experiment with two separate arguments: request" in exp
    assert "- `dose` (required): one of 0.01, 0.03, 0.1, 0.3, 1, 3, 10, 30. Dose in micromolar." in exp
    assert ("- `rationale` (required): text of 1 to 4000 characters. Why you run this experiment and what you "
            "expect it to show.") in exp
    assert "A request holds only compound and dose." in exp
    assert "- `viability` (required): a list, each a number." in exp
    assert 'request: {"compound":"Compound 17","dose":1}' in exp
    assert "Held out for evaluation: the cases in the list `held_out_compounds`" in exp
    assert "Compound 03, Compound 06" in exp
    assert "Results are exact." in exp
    assert sections["final_submission"].startswith("Answer format\n\nHand in your final submission")
    assert "How your final submission is evaluated\n\n1. " in sections["final_submission"]
    assert "Time: 180 minutes of wall-clock time" in sections["limits"]
    assert "Experiment budget: 60 experiments." in sections["limits"]
    assert "A rationale holds 1 to 4000 characters." in sections["limits"]
    assert describe_sections(v, spec=recorded_spec(), section="limits") == {"limits": sections["limits"].replace(
        "180 minutes", "{{run_minutes}} minutes")}
    message = compose_opening_message(v, spec=recorded_spec(), public_lists=PUBLIC_LISTS)
    assert sections["task"] == message.parts["Task"]


def test_describe_for_a_budget_of_zero():
    raw = recorded_raw()
    raw["budget"] = 0
    exp = describe_sections(recorded_variant(raw), spec=recorded_spec())["experiments"]
    assert exp.startswith("Experiments: none in this run. There is no run_experiment tool.")
    assert "rationale" not in exp


def test_describe_makes_request_and_rationale_separate_arguments():
    import json
    exp = describe_sections(recorded_variant(), spec=recorded_spec(), example_request=EXAMPLE_REQUEST,
                            example_report=EXAMPLE_REPORT, section="experiments")["experiments"]
    assert "The rationale is not a field of the request." in exp
    assert "The first argument, request. The request object holds only these fields:" in exp
    assert "The second argument, rationale:" in exp
    call = exp.split("The arguments of one whole call, as JSON:\n")[1].split("\n")[0]
    parsed = json.loads(call)
    assert list(parsed) == ["request", "rationale"]
    assert parsed["request"] == {"compound": "Compound 17", "dose": 1}
    assert parsed["rationale"] == "<why you run this experiment and what you expect>"
    no_example = describe_sections(recorded_variant(), spec=recorded_spec(), section="experiments")["experiments"]
    assert '{"request": {"compound": "<compound>", "dose": "<dose>"}, "rationale": ' in no_example
