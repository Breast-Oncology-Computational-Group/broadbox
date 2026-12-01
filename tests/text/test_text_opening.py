"""The opening message (contract 12.4, 12.5) with the notebook protocol of the change of 2026-11-18."""

import csv
import re

from broadbox.text import (
    NO_SPEND_CAP, RunLimits, compose_opening_message, read_instructions, run_rules,
)
from text_testdata import PUBLIC_LISTS, RECORDED, recorded_raw, recorded_spec, recorded_variant

LIMITS = RunLimits(run_minutes=180, cpus=4, memory="7 GB", disk="8 GB", gpu="no GPU", spend_cap_usd=25)


def compose(variant=None, **kw):
    return compose_opening_message(variant or recorded_variant(), spec=recorded_spec(), public_lists=PUBLIC_LISTS,
                                   **kw)


def test_four_parts_in_order():
    text = compose(limits=LIMITS).text
    heads = [text.index(h) for h in ("Run rules (version 5)", "\n\nTask\n\n", "\n\nAnswer format\n\n",
                                     "\n\nHow your final submission is evaluated\n\n")]
    assert heads == sorted(heads)
    assert text.startswith("Run rules (version 5)")


def test_run_limits_block_as_the_worked_example_prints_it():
    text = compose(limits=LIMITS).text
    assert ("Experiment budget: 60 experiments.\n"
            "Run limits: 180 minutes of wall-clock time for the whole run, 4 CPUs, 7 GB of memory, 8 GB of disk, "
            "no GPU.\nThe web cannot be reached from this run.\n"
            "Model spending for this run is capped at $25; the run stops when the cap is reached.\n") in text
    no_cap = compose(limits=RunLimits(180, 4, "7 GB", "8 GB", "no GPU", NO_SPEND_CAP)).text
    assert "This run has no cap on model spending." in no_cap


def test_fixed_run_rule_sentences_are_the_contracts():
    text = compose().text
    for sentence in (
        "A request that is malformed or cannot be run is refused with an explanation and costs nothing.",
        "Every experiment that returns a report is charged, whether you call the tool directly or from code.",
        "Results are exact. Repeating an identical experiment returns the earlier result at no charge.",
        "Reports and your history are also saved as files under lab/ in your working directory.",
        "If a call fails or times out, call status before repeating it. The experiment may have run.",
        "Do not name yourself, your model or your team in your notebook or your final submission.",
        "A constant or empty answer is accepted and is reported as a placeholder.",
        "Where the task text below disagrees with these rules, these rules apply.",
        "  run_experiment(request, rationale; optional: request_id): request an experiment and get its report",
    ):
        assert sentence in text


def test_run_rules_state_the_whole_notebook_protocol():
    rules = run_rules(recorded_variant())
    assert "Your notebook and your experiment log are reviewed together" in rules
    assert "Before your first experiment, write your initial working theory in the notebook" in rules
    assert "Every run_experiment call carries a rationale: why you run this experiment and what you expect" in rules
    assert "It is recorded before the result returns." in rules
    assert ("what a result showed, whether it supports or contradicts your current theory, and how your theory "
            "changed. You need not write after every experiment.") in rules
    assert "write a final entry: what you believe you learned, and what remains unresolved." in rules
    assert "The first experiment is refused until your notebook has an entry." in rules
    assert "An experiment without a rationale is refused." in rules
    assert "submit is refused until your notebook has an entry written after your last charged experiment." in rules
    assert "Each of these refusals is free." in rules
    assert ("generate hypotheses, design experiments that tell them apart, interpret evidence that contradicts your "
            "theory, and revise your understanding") in rules
    assert "A final submission is accepted only after your notebook has at least one entry." not in rules
    assert "scored" not in rules.split("\nNotebook\n")[1]


def test_run_rules_are_the_same_in_every_sandbox_with_experiments():
    from text_testdata import NUTRIENT
    from broadbox.config import read_sandbox
    nutrient = read_sandbox(NUTRIENT).sandbox.variants[0]
    strip = lambda t: re.sub(r"Experiment budget: .*\n", "", t)
    assert strip(run_rules(nutrient)) == strip(run_rules(recorded_variant()))


def test_a_budget_of_zero_has_no_run_experiment_and_its_own_notebook_rules():
    raw = recorded_raw()
    raw["budget"] = 0
    v = recorded_variant(raw)
    text = compose(v, limits=LIMITS).text
    rules = text.split("\n\nTask\n\n")[0]
    assert "run_experiment" not in rules
    assert ("Experiments: none in this run. Your final submission rests on what you already know and on the task "
            "text below.") in rules
    assert "Experiment budget:" not in rules
    assert "Every experiment that returns a report is charged" not in rules
    assert "Repeating an identical experiment" not in rules
    assert "If a call fails or times out" not in rules
    assert "submit is refused until your notebook has at least one entry. This refusal is free." in rules
    assert "rationale" not in rules
    assert "One experiment:" not in text


def test_the_budget_comes_only_from_the_configuration():
    first = compose().template
    raw = recorded_raw()
    raw["budget"] = 75
    second = compose(recorded_variant(raw)).template
    assert "Experiment budget: 60 experiments." in first
    assert "Experiment budget: 75 experiments." in second
    tokens = lambda text, n: len(re.findall(rf"(?<![\w.]){n}(?![\w]|\.\d)", text))
    assert tokens(first, 60) == tokens(second, 75) == 1
    assert tokens(second, 60) == 0
    assert first.replace("75", "60") == second.replace("75", "60")


def test_no_hidden_information_and_no_names():
    text = compose(limits=LIMITS).text
    with open(RECORDED / "private" / "viability.csv", newline="", encoding="utf-8") as fh:
        values = {row["viability"] for row in csv.DictReader(fh)}
    for value in values:
        assert not re.search(rf"(?<![\d.]){re.escape(value)}(?!\d)", text), value
    hidden = (RECORDED / "private" / "HIDDEN.md").read_text(encoding="utf-8")
    for phrase in ("Hill", "Class A", "half-maximal", "invented plate screen", "make_drug_response_table"):
        assert phrase in hidden and phrase not in text
    for name in ("drug-response-replay", "drug response in one cell line", "A. Scientist", "default"):
        assert name not in text, name
    assert "private" not in text and "viability.csv" not in text


def test_stable_digests():
    a, b = compose(limits=LIMITS), compose(limits=LIMITS)
    assert a.text == b.text
    assert a.instructions_digest == b.instructions_digest
    assert a.opening_message_digest == b.opening_message_digest
    assert a.instructions_digest.startswith("sha256:") and len(a.instructions_digest) == 71
    other_host = compose(limits=RunLimits(240, 8, "16 GB", "20 GB", "1 GPU", 50))
    assert other_host.instructions_digest == a.instructions_digest
    assert other_host.opening_message_digest != a.opening_message_digest
    no_limits = compose()
    assert no_limits.instructions_digest == a.instructions_digest
    assert "{{run_minutes}}" in no_limits.text and "{{spend_line}}" in no_limits.text
    raw = recorded_raw()
    raw["budget"] = 75
    assert compose(recorded_variant(raw)).instructions_digest != a.instructions_digest


def test_creator_instructions_with_variables_and_replaced_parts():
    text = ("You have {{budget}} experiments and {{run_minutes}} minutes. The cap is {{experiment.price}} per "
            "experiment.\n\n## Answer format\nPredictions between {{final_submission.fields.predictions.min}} and "
            "{{final_submission.fields.predictions.max}}.\n")
    m = compose(instructions=text, limits=LIMITS)
    assert m.problems == []
    assert "You have 60 experiments and 180 minutes. The cap is 1 per experiment." in m.text
    assert "Answer format\n\nPredictions between 0 and 1.5." in m.text
    assert "Hand in your final submission with the tool submit" not in m.text
    assert "How your final submission is evaluated\n\n1. The final submission that counts" in m.text
    assert "{{run_minutes}} minutes" in m.template


def test_unknown_variable_in_instructions_is_reported():
    m = compose(instructions="Spend {{budjet}} credits.")
    [p] = m.problems
    assert (p.test, p.severity) == ("B6", "hard_failure")
    assert p.suggestion == "budget" and "{{budjet}}" in p.message


def test_default_task_text_from_the_specification():
    m = compose(limits=LIMITS)
    assert m.task_is_default
    task = m.parts["Task"]
    assert task.startswith("The question this task asks: From a limited number of measurements, can the agent "
                           "learn how this cell line responds")
    assert "What you know from the start: The 40 coded compound names" in task
    assert "which 10 compounds are held out" in task
    assert "One experiment: One of the 30 open compounds" in task


def test_read_instructions_splits_the_two_replaceable_parts():
    ins = read_instructions("Task words.\n\n# Answer format:\nMine.\n\n### How your final submission is evaluated\n"
                            "Scored my way.\n# Notes\nMore task words.")
    assert ins.answer_format == "Mine."
    assert ins.evaluation == "Scored my way."
    assert ins.task == "Task words.\n\n# Notes\nMore task words."


def test_tool_list_gives_arguments_from_the_served_definitions():
    from broadbox.text import tools
    rules = run_rules(recorded_variant())
    assert "Run rules (version 5)" in rules
    for line in ("  describe(optional: section): ", "  run_experiment(request, rationale; optional: request_id): ",
                 "  status(optional: experiments, notebook, experiment, offset, wait_seconds): ", "  write_notebook(entry): ",
                 "  check_submission(answer): ", "  submit(answer): "):
        assert line in rules
    for name, schema in tools.ARGUMENTS.items():
        for arg in schema.get("properties", {}):
            assert arg in rules.split(f"  {name}(")[1].split(")")[0]
    for arg in tools.run_experiment_schema(None)["properties"]:
        assert arg in rules.split("  run_experiment(")[1].split(")")[0]
    raw = recorded_raw()
    raw["budget"] = 0
    assert "run_experiment(" not in run_rules(recorded_variant(raw))


def test_every_agent_text_states_the_same_collection_rule():
    from broadbox.text import describe_sections
    rule = ("whether to check_submission or to a submit that was refused, with its files as they were then, even "
            "if an earlier one was valid")
    assert rule in compose().text
    assert rule in describe_sections(recorded_variant(), spec=recorded_spec())["final_submission"]


def test_the_drafted_instructions_carry_a_note_the_agent_never_sees():
    from broadbox.text import DRAFT_NOTE, default_instructions, describe_sections
    draft = default_instructions(recorded_spec(), recorded_variant()).text
    assert draft.startswith(DRAFT_NOTE)
    assert "Rewrite the task in words addressed to the agent" in DRAFT_NOTE
    assert read_instructions(draft).task.startswith("The question this task asks:")
    message = compose(limits=LIMITS)
    assert "<!--" not in message.text and "BroadBox's draft" not in message.text
    assert "<!--" not in describe_sections(recorded_variant(), spec=recorded_spec())["task"]
    written = compose(instructions="<!-- zqnote for the editor,\nover two lines -->\nYou have {{budget}} experiments.\n"
                                   "<!-- zqanother -->\n## Answer format\nMine. <!-- zqhidden -->\n")
    assert "zq" not in written.text
    assert "You have 60 experiments." in written.parts["Task"]
    assert written.parts["Answer format"] == "Mine."


def test_the_draft_quotes_numbers_as_written_and_asks_for_the_system_sentence():
    from broadbox.text import DRAFT_NOTE, default_instructions
    raw = recorded_raw()
    raw["held_out"]["held_out_compounds"]["cases"] = {"pick": 8}     # equals "the 8 screened doses"
    draft = default_instructions(recorded_spec(), recorded_variant(raw))
    body = draft.text.split("-->", 1)[1]
    assert "one of the 8 screened doses" in body and "{{" not in draft.text
    assert "8" in draft.numbers
    assert "what kind of system it studies" in DRAFT_NOTE and "The agent is told it is" in DRAFT_NOTE
    assert "a plate screen" not in draft.text      # "The system" (A3) is never copied
