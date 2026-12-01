"""Test H1: the specification is complete and its choice lines agree with sandbox.json (contract 4.10, 13.7)."""

import pytest

from broadbox.spec import (
    agreement_problems, completeness_problems, not_sure_problems, read_hidden_notes, read_specification,
)
from spec_testdata import FIXTURES, NUTRIENT, RECORDED, edited_spec, raw_config, sandbox_of


def only(problems, line):
    found = [p for p in problems if p.line == line]
    assert found, [p.message for p in problems]
    return found


@pytest.mark.parametrize("folder", FIXTURES, ids=lambda p: p.name)
def test_h1_passes_on_the_fixtures(folder):
    spec = read_specification(folder)
    sandbox = sandbox_of(folder)
    assert completeness_problems(spec, sandbox, hidden_notes=read_hidden_notes(folder)) == []
    assert agreement_problems(spec, sandbox, specimens=40, possible_requests=240) == []
    assert not_sure_problems(spec) == []


def test_budget_disagrees():
    raw = raw_config(RECORDED)
    raw["budget"] = 50
    [p] = agreement_problems(read_specification(RECORDED), sandbox_of(RECORDED, raw))
    assert (p.test, p.severity, p.line, p.entry) == ("H1", "hard_failure", "B3", "budget")
    assert (p.spec_value, p.config_value) == ("60", "50")
    assert p.line_number == 30
    assert "`Budget` says 60" in p.message and "is 50" in p.message and "Set `budget` to 60" in p.message


def test_oracle_kind_disagrees():
    spec = edited_spec(RECORDED, "Oracle (where the feedback comes from): recorded measurements",
                       "Oracle (where the feedback comes from): a predictive model")
    problems = agreement_problems(spec, sandbox_of(RECORDED))
    [p] = only(problems, "B1")
    assert p.entry == "oracle.kind"
    assert "`damp`" in p.spec_value and "`replay`" in p.config_value
    assert "Set `oracle.kind` to `damp`" in p.message


def test_held_out_mode_disagrees():
    spec = edited_spec(RECORDED, "Held-out cases: told to the agent", "Held-out cases: hidden from the agent")
    [p] = agreement_problems(spec, sandbox_of(RECORDED))
    assert p.line == "B4" and p.entry == "held_out.held_out_compounds.mode"
    assert p.config_value == "`listed`"
    assert "hidden from the agent" in p.spec_value


def test_held_out_none_but_set_declared():
    spec = edited_spec(RECORDED, "Held-out cases: told to the agent, 10 whole compounds, picked by BroadBox (default)",
                       "Held-out cases: none")
    [p] = agreement_problems(spec, sandbox_of(RECORDED))
    assert p.line == "B4" and p.entry == "held_out" and "Remove the `held_out` entry" in p.message


def test_held_out_count_disagrees():
    raw = raw_config(RECORDED)
    raw["held_out"]["held_out_compounds"]["cases"] = {"pick": 12}
    [p] = agreement_problems(read_specification(RECORDED), sandbox_of(RECORDED, raw))
    assert p.line == "B4" and p.entry == "held_out.held_out_compounds.cases"
    assert '{"pick": 10}' in p.message


def test_absent_held_out_line_on_a_table_means_a_quarter_picked_by_broadbox():
    spec = edited_spec(RECORDED, "Held-out cases: told to the agent, 10 whole compounds, picked by BroadBox (default). "
                       "A held-out compound cannot\nbe measured at any dose.\n", "")
    assert agreement_problems(spec, sandbox_of(RECORDED), specimens=40) == []
    raw = raw_config(RECORDED)
    raw["held_out"]["held_out_compounds"]["cases"] = {"pick": 5}
    [p] = agreement_problems(spec, sandbox_of(RECORDED, raw), specimens=40)
    assert p.line == "B4" and "not written" in p.message and "default" in p.message


def test_framing_answer_disagrees():
    spec = edited_spec(RECORDED, "The hidden system is: a real physical system (default)",
                       "The hidden system is: invented")
    [p] = agreement_problems(spec, sandbox_of(RECORDED))
    assert p.line == "B6" and p.entry == "framing.origin"
    assert "`invented`" in p.spec_value and "`real_physical`" in p.config_value


def test_absent_default_line_but_the_entry_is_set():
    spec = edited_spec(RECORDED, "The agent is told it is: the real thing, with coded names\n", "")
    raw = raw_config(RECORDED)
    raw["framing"] = {"context": "other_system"}
    [p] = agreement_problems(spec, sandbox_of(RECORDED, raw))
    assert p.line == "B7" and p.entry == "framing.context" and p.line_number is None
    assert "is not written" in p.message and "which means the default" in p.message
    # Real names are the default for recorded measurements since 2026-12-01 (package AGENTS.md).
    assert "`real_names`" in p.spec_value and "`other_system`" in p.config_value


def test_results_before_no_disagrees_with_a_budget():
    spec = edited_spec(RECORDED, "Results before the final answer: yes, after each experiment (default)\nBudget: 60",
                       "Results before the final answer: no")
    [p] = agreement_problems(spec, sandbox_of(RECORDED))
    assert p.line == "B2" and p.entry == "budget" and "budget of 0" in p.message


def test_where_else_disagrees():
    raw = raw_config(RECORDED)
    raw["elsewhere"] = {"reports": "published", "held_out": "published", "rule": "secret"}
    [p] = agreement_problems(read_specification(RECORDED), sandbox_of(RECORDED, raw))
    assert p.line == "B8" and p.entry == "elsewhere" and "Remove the `elsewhere` entry" in p.message


def test_dry_defaults_follow_the_kind():
    assert agreement_problems(read_specification(NUTRIENT), sandbox_of(NUTRIENT)) == []
    spec = edited_spec(NUTRIENT, "The hidden system is: invented (default)\n", "")
    raw = raw_config(NUTRIENT)
    raw["framing"] = {"origin": "real_physical"}
    [p] = agreement_problems(spec, sandbox_of(NUTRIENT, raw))
    assert p.line == "B6" and "`invented`" in p.spec_value


def test_not_sure_budget_uses_a_quarter_of_possible_requests_and_flags():
    spec = edited_spec(RECORDED, "Budget: 60", "Budget: not sure")
    assert agreement_problems(spec, sandbox_of(RECORDED), possible_requests=240) == []
    [flag] = not_sure_problems(spec)
    assert (flag.test, flag.severity, flag.line) == ("H3", "flag", "B3")
    raw = raw_config(RECORDED)
    raw["budget"] = 30
    [p] = agreement_problems(spec, sandbox_of(RECORDED, raw), possible_requests=240)
    assert p.line == "B3" and "60" in p.spec_value
    no_count = completeness_problems(spec, sandbox_of(RECORDED))
    assert [p.line for p in no_count] == ["B3"]


def test_a_variant_name_the_configuration_lacks():
    spec = edited_spec(RECORDED, "Budget: 60", "Budget: 60\nBudget (fast): 10")
    problems = completeness_problems(spec, sandbox_of(RECORDED))
    assert any(p.line == "B3" and 'no variant named "fast"' in p.message for p in problems)


def test_hidden_notes_are_required_for_written_rules(tmp_path):
    spec = read_specification(NUTRIENT)
    empty = read_hidden_notes(tmp_path)
    problems = completeness_problems(spec, sandbox_of(NUTRIENT), hidden_notes=empty)
    assert any(p.line == "A13" and "rules the team wrote" in p.message for p in problems)


def test_a_specification_with_coded_names_and_no_framing_entry_names_the_exact_entry_to_add():
    # Since 2026-12-01 real names are the default for tables and models, so a sandbox whose specification says
    # coded names but whose sandbox.json never wrote it now disagrees; the message names the exact fix.
    raw = raw_config(RECORDED)
    raw.get("framing", {}).pop("context", None)
    if raw.get("framing") == {}:
        raw.pop("framing")
    problems = agreement_problems(read_specification(RECORDED), sandbox_of(RECORDED, raw))
    [p] = only(problems, "B7")
    assert p.config_value.startswith("`real_names`")
    assert '"framing": {"context": "coded_names"}' in p.message
    assert "real names are the default for this kind of oracle since 2026-12-01" in p.message
