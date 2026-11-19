"""Variables in every piece of creator text the agent reads (contract 5.1), filled in one place and the same
everywhere: the opening message, `describe`, the tool descriptions, refusals and the final-evaluation statement."""

import json
import shutil

from broadbox.config import canonical_json, read_rubric
from broadbox.server import ManualClock, open_run
from broadbox.spec import final_evaluation_statement
from broadbox.text import RunLimits, compose_opening_message, describe_sections, evaluation_text
from broadbox.text.creator import fill_creator_text
from text_testdata import PUBLIC_LISTS, RECORDED, ROOT, recorded_raw, recorded_spec, recorded_variant

DESCRIPTION = "Predicted viability for each held-out compound at each dose, after your {{budget}} experiments."
MEANING = "How well the predictions rank the held-out compounds, given {{budget}} experiments."
DOSE = "Dose in micromolar; you have {{budget}} experiments to spend."


def raw_with_variables(**extra):
    raw = recorded_raw()
    raw["final_submission"]["fields"]["predictions"]["description"] = DESCRIPTION
    raw["final_submission"]["fields"]["predictions"]["used_for"] = "Read with your {{budget}} experiments in mind."
    raw["results"][0]["meaning"] = MEANING
    raw["oracle"]["replay"]["descriptions"]["dose"] = DOSE
    for key, value in extra.items():
        raw[key] = value
    return raw


def test_description_and_meaning_are_filled_and_the_configuration_is_not():
    v = recorded_variant(raw_with_variables())
    agent = fill_creator_text(v)
    assert agent.problems == []
    filled = agent.variant
    assert filled.final_submission.fields["predictions"].description.endswith("after your 60 experiments.")
    assert filled.result("potency_rank_correlation").meaning.endswith("given 60 experiments.")
    assert filled.final_submission.fields["predictions"].declaration["used_for"] == \
        "Read with your 60 experiments in mind."
    assert filled.effective == v.effective and filled.config_digest == v.config_digest
    assert "{{budget}}" in json.dumps(filled.effective["results"])
    assert fill_creator_text(filled).variant.final_submission.fields["predictions"].description == \
        filled.final_submission.fields["predictions"].description


def test_no_braces_in_the_opening_message_statement_or_describe():
    v = recorded_variant(raw_with_variables())
    message = compose_opening_message(v, spec=recorded_spec(), public_lists=PUBLIC_LISTS,
                                      limits=RunLimits(180, 4, "7 GB", "8 GB", "no GPU", 25))
    assert message.problems == []
    assert "{{" not in message.text
    assert "after your 60 experiments." in message.parts["Answer format"]
    assert "given 60 experiments." in message.parts["How your final submission is evaluated"]
    assert "predictions is scored: read with your 60 experiments in mind." in message.parts["How your final submission is evaluated"]
    statement = " ".join(final_evaluation_statement(v))
    assert "{{" not in statement and "given 60 experiments." in statement
    sections = describe_sections(v, spec=recorded_spec(), public_lists=PUBLIC_LISTS, limits=RunLimits(180))
    assert all("{{" not in text for text in sections.values())
    raw = raw_with_variables(budget=75)
    assert "after your 75 experiments." in compose_opening_message(
        recorded_variant(raw), spec=recorded_spec()).parts["Answer format"]


def test_an_unknown_variable_in_a_description_is_b6_with_its_place():
    raw = raw_with_variables()
    raw["final_submission"]["fields"]["predictions"]["description"] = "After {{budjet}} experiments."
    raw["results"][1]["meaning"] = "Mean error over {{experiment.limitt}} cases."
    message = compose_opening_message(recorded_variant(raw), spec=recorded_spec())
    places = {p.where: p for p in message.problems}
    assert set(places) == {"sandbox.json: final_submission.fields.predictions.description",
                           "sandbox.json: results[1].meaning"}
    p = places["sandbox.json: final_submission.fields.predictions.description"]
    assert (p.test, p.severity, p.suggestion) == ("B6", "hard_failure", "budget")
    assert "{{budjet}}" in p.message and "final_submission.fields.predictions.description" in p.message


def test_rubric_questions_shown_to_the_agent_are_filled():
    wet = ROOT / "examples" / "wet-design"
    from broadbox.config import read_sandbox
    variant = read_sandbox(wet).sandbox.variants[0]
    rubric, _ = read_rubric("rubrics/wet-panel.json", wet)
    view = dict(rubric.raw)
    view["questions"] = [dict(q) for q in view["questions"]]
    view["questions"][0]["text"] = "Could the lab plate {{final_submission.fields.design.k}} treatments together?"
    view["questions"][1]["text"] = "Is {{nope}} readable?"
    rubrics = {"panel_feasibility": view, "panel_scientific_quality": view}
    text = evaluation_text(variant, rubrics=rubrics)
    assert "Could the lab plate 3 treatments together?" in text and "{{final_submission" not in text
    problems = fill_creator_text(variant, rubrics=rubrics).problems
    assert [p.value for p in problems] == ["{{nope}}"] and problems[0].test == "B6"


def test_the_box_server_uses_the_filled_text(tmp_path):
    folder = tmp_path / "recorded"
    shutil.copytree(RECORDED, folder)
    (folder / "sandbox.json").write_text(canonical_json(raw_with_variables()), encoding="utf-8")
    server = open_run(folder, backend="inline", clock=ManualClock(), limits=RunLimits(run_minutes=180),
                      run_dir=tmp_path / "run")
    try:
        assert server.write_notebook({"entry": "Working theory: one curve per class."}).content["ok"]
        refused = server.run_experiment({"request": {"compound": "Compound 17", "dose": "high"},
                                         "rationale": "Test the middle dose."}).content
        [problem] = refused["problems"]
        assert problem["field"] == "request.dose" and problem["about"] == "Dose in micromolar; you have 60 experiments to spend."
        answer = {"predictions": {}, "claims": "None yet."}
        abouts = [p["about"] for p in server.check_submission({"answer": answer}).content["problems"]]
        assert "Predicted viability for each held-out compound at each dose, after your 60 experiments." in abouts
        described = json.dumps(server.describe({}).content, default=str)
        assert "{{" not in described and "you have 60 experiments to spend" in described
        tools = json.dumps(server.tool_definitions(), default=str)
        assert "{{" not in tools and "you have 60 experiments to spend" in tools
    finally:
        server.shutdown()
