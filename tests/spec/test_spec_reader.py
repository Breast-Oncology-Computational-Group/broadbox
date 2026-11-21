"""Reading SPECIFICATION.md (contract 4.3, "How a line is read")."""

import re

import pytest

from broadbox.spec import (
    LINES, completeness_problems, read_hidden_notes, read_specification, read_specification_text,
)
from broadbox.spec.template import all_prompt_segments
from spec_testdata import FIXTURES, RECORDED, TEMPLATE, edited_spec, spec_text

ALL_IDS = [line.id for line in LINES]
DEFAULT_LINES = {"B5", "A12", "B2", "A10"}


@pytest.mark.parametrize("folder", FIXTURES, ids=lambda p: p.name)
def test_fixture_specifications_read_completely(folder):
    spec = read_specification(folder)
    assert spec.problems == []
    assert spec.unread == []
    assert [ln.id for ln in spec.lines] == ALL_IDS
    assert len(spec.lines) == 23
    for ln in spec.lines:
        assert ln.answered, ln.id
        assert not ln.blank and not ln.partly_blank


def test_recorded_example_values():
    spec = read_specification(RECORDED)
    assert spec.title == "drug response in one cell line"
    assert spec.authors == ["A. Scientist", "B. Colleague"]
    assert spec.line("B1").option_value == "replay"
    assert spec.line("B3").number == 60
    b4 = spec.line("B4")
    assert b4.option_value == "listed" and b4.default_mark
    assert b4.held_out == {"count": 10, "fraction": None, "kind": "new_entity", "picked_by": "broadbox"}
    assert "(default)" not in b4.value
    assert spec.line("B8").option_value == "nowhere"
    assert spec.line("A7").cells == ("Compound 17, 1 uM", "0.40, 0.45, 0.43")
    q = spec.line("A2")
    assert (q.line_number, q.end_line) == (6, 7)
    assert q.value.startswith("From a limited number") and q.value.endswith("never measured?")


def test_blank_template_reads_as_every_line_still_blank():
    spec = read_specification(TEMPLATE)
    assert [ln.id for ln in spec.lines] == ALL_IDS
    for ln in spec.lines:
        if ln.id in DEFAULT_LINES:
            assert ln.default_mark and ln.answered, ln.id
        else:
            assert ln.blank and not ln.answered, ln.id


def test_wrapped_choice_lines_of_the_template_are_read_as_one_line():
    spec = read_specification(TEMPLATE)
    b1, b6, b7 = spec.line("B1"), spec.line("B6"), spec.line("B7")
    assert (b1.line_number, b1.end_line) == (11, 12)
    assert b1.value == ("<recorded measurements (replay, in the damp track) | a predictive model (damp) | rules we "
                        "wrote (dry) | a real lab (wet) | nothing is measured (no oracle; every result is judged)>")
    assert (b6.line_number, b6.end_line) == (13, 14)
    assert b6.value.endswith("invented, modelled on a real field | invented>")
    assert (b7.line_number, b7.end_line) == (15, 16)
    assert b7.value.endswith("nothing beyond the question>")


def test_every_prompt_in_the_template_file_is_one_the_reader_knows():
    # A prompt left beside an answer makes the line partly blank only when the reader knows the prompt's words
    # (`template.all_prompt_segments`), so the file and the catalogue must say the same.
    text = TEMPLATE.read_text(encoding="utf-8")
    segments = {" ".join(s.lower().split()) for s in re.findall(r"<([^<>]*)>", text)}
    assert segments and segments <= all_prompt_segments(), segments - all_prompt_segments()


def test_the_one_experiment_prompt_names_the_specimen_and_the_assay():
    # The Science Sandboxes preprint's words for the two parts of an experiment, each explained in plain words. The
    # label itself is unchanged, so every specification already written still reads.
    a5 = read_specification(TEMPLATE).line("A5")
    assert a5.label == "One experiment" and a5.blank and (a5.line_number, a5.end_line) == (25, 26)
    assert "the specimen (what the agent chooses to test, such as a compound at a dose or a change to the system)" \
        in a5.value
    assert "the assay (the measurement that comes back)" in a5.value
    prompt = a5.value
    answered = TEMPLATE.read_text(encoding="utf-8").replace(
        "One experiment: <", "One experiment: one compound at one dose; back come three wells. <", 1)
    partly = read_specification_text(answered).line("A5")
    assert partly.value == "one compound at one dose; back come three wells. " + prompt
    assert partly.partly_blank and not partly.blank
    assert any(p.line == "A5" for p in completeness_problems(read_specification_text(answered)))


def test_blank_template_fails_h1_with_one_message_per_line():
    spec = read_specification(TEMPLATE)
    problems = completeness_problems(spec)
    blank = [ln for ln in spec.lines if ln.id not in DEFAULT_LINES]
    assert len(problems) == len(blank) == 19
    assert sorted(p.line for p in problems) == sorted(ln.id for ln in blank)
    for p in problems:
        assert p.test == "H1" and p.severity == "hard_failure"
        ln = spec.line(p.line)
        assert p.line_number == ln.line_number
        assert f"Line {ln.line_number}" in p.message and p.label in p.message
        assert "still holds the template's prompt" in p.message
        assert p.expected
    oracle = next(p for p in problems if p.line == "B1")
    assert "recorded measurements; a predictive model" in oracle.message


def test_a_wrapped_answer_in_a_filled_specification():
    spec = edited_spec(RECORDED, "Oracle (where the feedback comes from): recorded measurements",
                       "Oracle (where the feedback comes from): recorded\nmeasurements")
    assert spec.line("B1").option_value == "replay"
    assert spec.problems == []


def test_bold_labels_extra_blank_lines_and_case():
    text = spec_text(RECORDED)
    text = text.replace("Budget: 60", "**Budget:** 60").replace("Question: From", "**question**:   From")
    text = text.replace("## 4. What should it submit?", "\n\n## 4. What should it submit?\n\n")
    text = text.replace("Final submission: a predicted", "\nFinal submission: a predicted")
    spec = read_specification_text(text)
    assert spec.problems == []
    assert spec.line("B3").number == 60
    assert spec.line("A2").value.startswith("From a limited")
    assert spec.line("A8").value.startswith("a predicted viability")


def test_a_missing_optional_line_means_its_default_and_is_no_problem():
    spec = edited_spec(RECORDED, "Hints given to the agent: none (default)\n", "")
    assert spec.line("A12") is None
    assert completeness_problems(spec) == []


def test_a_missing_required_line_is_named_with_the_line_to_add():
    spec = edited_spec(RECORDED, "Budget: 60\n", "")
    problems = completeness_problems(spec)
    assert [p.line for p in problems] == ["B3"]
    assert "`Budget` is missing" in problems[0].message
    assert "Budget: <how many experiments>" in problems[0].message
    assert "heading 3" in problems[0].message


def test_a_misspelled_label_is_read_and_reported_with_the_known_label():
    spec = edited_spec(RECORDED, "Question: From", "Questoin: From")
    assert spec.line("A2").value.startswith("From a limited")
    assert len(spec.problems) == 1
    p = spec.problems[0]
    assert p.line == "A2" and p.line_number == 6
    assert '"Questoin"' in p.message and 'Did you mean "Question"' in p.message


def test_an_unknown_option_names_the_line_and_the_options():
    spec = edited_spec(RECORDED, "Oracle (where the feedback comes from): recorded measurements",
                       "Oracle (where the feedback comes from): recorded measurments")
    assert spec.line("B1").option is None
    [p] = spec.problems
    assert p.line == "B1" and p.line_number == 14
    assert 'Did you mean "recorded measurements"' in p.message
    assert "a predictive model" in p.message and p.expected.startswith("one of:")


def test_longest_option_wins_and_comments_follow():
    spec = edited_spec(RECORDED, "The hidden system is: a real physical system (default)",
                       "The hidden system is: invented, modelled on a real field, as close to a screen as we could")
    ln = spec.line("B6")
    assert ln.option_value == "invented_modelled"
    assert ln.comment == "as close to a screen as we could"


def test_not_sure_takes_the_default_and_is_listed():
    spec = edited_spec(RECORDED, "Results before the final answer: yes, after each experiment (default)",
                       "Results before the final answer: Not sure")
    ln = spec.line("B2")
    assert ln.not_sure and ln.option_value == "yes"
    assert [x.id for x in spec.not_sure] == ["B2"]


def test_not_sure_on_a_choice_without_default_cannot_be_resolved():
    spec = edited_spec(RECORDED, "- Where else this exists: nowhere.", "- Where else this exists: not sure.")
    problems = completeness_problems(spec)
    assert [p.line for p in problems] == ["B8"]
    assert "has no default" in problems[0].message


def test_drafted_mark_is_ignored_and_listed():
    spec = edited_spec(RECORDED, "alive in each of the three replicate wells.",
                       "alive in each of the three replicate wells. (drafted by the assistant, confirmed)")
    ln = spec.line("A5")
    assert ln.drafted_mark and ln.value.endswith("replicate wells.")
    assert [x.id for x in spec.drafted] == ["A5"]


def test_a_line_written_for_one_variant():
    spec = edited_spec(RECORDED, "Budget: 60", "Budget: 60\nBudget (no_experiments): 0")
    assert spec.line("B3").number == 60
    assert spec.line("B3", "no_experiments").number == 0
    assert spec.line("B3", "other").number == 60
    assert spec.variants_named == ["no_experiments"]


def test_a_line_written_twice_is_reported():
    spec = edited_spec(RECORDED, "Budget: 60", "Budget: 60\nBudget: 70")
    assert any("written twice" in p.message and p.line == "B3" for p in spec.problems)


def test_a_partly_filled_prompt_is_reported():
    spec = edited_spec(RECORDED, "Held-out cases: told to the agent, 10 whole compounds",
                       "Held-out cases: told to the agent, <how many, and what is new about them>, 10 whole compounds")
    problems = completeness_problems(spec)
    assert any(p.line == "B4" and "part of the template's prompt" in p.message for p in problems)


def test_the_example_line_form_is_checked():
    spec = edited_spec(RECORDED, "| Compound 17, 1 uM | 0.40, 0.45, 0.43 |", "Compound 17 at 1 uM gives 0.4")
    [p] = spec.problems
    assert p.line == "A7" and "between bars" in p.message


def test_the_reader_never_raises(tmp_path):
    missing = read_specification(tmp_path / "nowhere")
    assert missing.lines == [] and "not found" in missing.problems[0].message
    bad = tmp_path / "SPECIFICATION.md"
    bad.write_bytes(b"\xff\xfe\x00garbage\x00")
    assert read_specification(bad).problems
    assert read_specification_text("").lines == []
    assert read_specification_text("Budget:\n:\n###\n- : x\n<<>>").problems is not None


def test_hidden_notes_read():
    notes = read_hidden_notes(RECORDED)
    assert notes.problems == []
    assert notes.line("A13").value.startswith("the table is invented")
    assert notes.line("A13.real").answered
