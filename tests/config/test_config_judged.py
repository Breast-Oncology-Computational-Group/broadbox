"""Judged results and their rubric files (contract 5.7, 10.14, test G4), `oracle.kind: none`, and the notebook
gates as platform rules (package AGENTS.md, changes of 2026-11-18)."""

import json
import random

import pytest
from config_testdata import find, nutrient

from broadbox.config import (
    NOT_AVAILABLE,
    function_problems,
    read_rubric,
    read_sandbox,
    required_functions,
    rubric_problems,
)

# Contract 10.14, the rubric as printed.
WET_PANEL = {"judges": {"who": "people", "per_submission": 2},
             "shown_to_agent": True,
             "reads": ["design", "predicted_outcome", "rationale"],
             "answers": {"no": 0, "partly": 1, "yes": 2},
             "truth_shown_to_judges": False,
             "questions": [
                 {"id": "runnable", "result": "panel_feasibility",
                  "text": "Could the lab run this design as written, with the listed materials and doses?"},
                 {"id": "fits", "result": "panel_feasibility",
                  "text": "Does it fit the stated plate capacity and time?"}]}

PANEL_RESULT = {"name": "panel_feasibility", "method": "judged", "direction": "higher", "truth": "none",
                "meaning": "Whether the lab could run the design as written.", "rubric": "rubrics/wet-panel.json"}


def wet(results=None, **extra):
    data = {
        "name": "wet-design", "authors": ["a"], "oracle": {"kind": "wet"}, "budget": 0,
        "final_submission": {"fields": {
            "design": {"type": "selection", "from": "public:candidates", "k": 3, "description": "d"},
            "predicted_outcome": {"type": "number", "description": "d"},
            "rationale": {"type": "text", "role": "reviewed", "description": "d"}}},
        "results": results if results is not None else [
            {"name": "hit_rate", "direction": "higher", "meaning": "m"}, dict(PANEL_RESULT)],
    }
    data.update(extra)
    return data


def proposal(**extra):
    data = {
        "name": "proposal", "authors": ["a"], "oracle": {"kind": "none"}, "budget": 0,
        "final_submission": {"fields": {"proposal": {"type": "text", "description": "Your research proposal."}}},
        "results": [{"name": "proposal_quality", "method": "judged", "direction": "higher",
                     "meaning": "How strong the proposal is.", "rubric": "private:proposal-rubric.json"}],
    }
    data.update(extra)
    return data


@pytest.fixture
def sandbox_dir(tmp_path):
    def make(config, files=None):
        folder = tmp_path / f"s{len(list(tmp_path.iterdir()))}"
        folder.mkdir()
        (folder / "sandbox.json").write_text(json.dumps(config))
        for rel, content in (files or {}).items():
            path = folder / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content if isinstance(content, str) else json.dumps(content))
        return folder
    return make


# --- Judged results in sandbox.json --------------------------------------------------------------------------

def test_judged_result_reads_clean_with_its_defaults(write_sandbox):
    result = write_sandbox(wet())
    assert result.problems == ()
    variant = result.sandbox.task().variant("default")
    panel = variant.result("panel_feasibility")
    assert (panel.method, panel.truth, panel.role, panel.over) == ("judged", "none", "supporting", None)
    assert panel.declaration["rubric"] == "rubrics/wet-panel.json"
    assert variant.result("hit_rate").truth == "measured"
    assert required_functions(result.sandbox) == {"evaluate": required_functions(result.sandbox)["evaluate"]}


def test_truth_of_a_judged_result_defaults_to_none(write_sandbox):
    panel = dict(PANEL_RESULT)
    del panel["truth"]
    result = write_sandbox(wet([{"name": "hit_rate", "direction": "higher", "meaning": "m"}, panel]))
    assert result.problems == ()
    assert result.sandbox.task().variant("default").result("panel_feasibility").truth == "none"


def test_reasoning_role_is_built_for_a_judged_result(write_sandbox):
    review = dict(PANEL_RESULT, name="reasoning_review", role="reasoning", rubric="private:review.json")
    result = write_sandbox(wet([{"name": "hit_rate", "direction": "higher", "meaning": "m"}, review]))
    assert result.problems == ()
    assert result.sandbox.task().variant("default").result("reasoning_review").role == "reasoning"


@pytest.mark.parametrize("change, kind, path", [
    ({"truth": "measured"}, "contradiction", "results[1].truth"),
    ({"rubric": None}, "missing_entry", "results[1].rubric"),
    ({"measure": "rmse"}, "contradiction", "results[1].measure"),
    ({"rubric": "/etc/rubric.json"}, "invalid_value", "results[1].rubric"),
    ({"rubric": "../outside.json"}, "invalid_value", "results[1].rubric"),
    ({"rubric": "private/rubric.json"}, "invalid_value", "results[1].rubric"),
    ({"method": "judgd"}, "unknown_value", "results[1].method"),
])
def test_judged_result_rules(write_sandbox, change, kind, path):
    panel = dict(PANEL_RESULT)
    for key, value in change.items():
        if value is None:
            del panel[key]
        else:
            panel[key] = value
    result = write_sandbox(wet([{"name": "hit_rate", "direction": "higher", "meaning": "m"}, panel]))
    assert find(result, kind, path), [p.to_dict() for p in result.problems]


def test_rubric_or_reasoning_on_a_computed_result_contradicts(write_sandbox):
    results = [{"name": "hit_rate", "direction": "higher", "meaning": "m", "rubric": "rubrics/x.json"},
               {"name": "other", "direction": "higher", "meaning": "m", "role": "reasoning"}]
    found = {p.path for p in find(write_sandbox(wet(results)), "contradiction")}
    assert found == {"results[0].rubric", "results[1].role"}


# --- oracle.kind: none --------------------------------------------------------------------------------------

def test_a_task_with_judged_results_only_reads_clean(write_sandbox):
    result = write_sandbox(proposal())
    assert result.problems == ()
    variant = result.sandbox.task().variant("default")
    assert variant.oracle.kind == "none" and variant.results[0].truth == "none"
    assert required_functions(result.sandbox) == {}
    assert function_problems(result.sandbox, set()) == []


@pytest.mark.parametrize("change, path", [
    (lambda d: d.update(budget=5), "budget"),
    (lambda d: d["results"].append({"name": "length", "direction": "none", "meaning": "m"}), "results[1]"),
    (lambda d: d["oracle"].update(model={"trained_on": "t", "heldout_accuracy": "x", "heldout_in_training": "no"}),
     "oracle.model"),
])
def test_kind_none_contradictions_are_enforced(write_sandbox, change, path):
    data = proposal()
    change(data)
    assert find(write_sandbox(data), "contradiction", path)


def test_kind_none_with_a_function_contradicts(write_sandbox):
    sandbox = write_sandbox(proposal()).sandbox
    [p] = function_problems(sandbox, {"evaluate"})
    assert p.kind == "contradiction" and "writes no function" in p.message


# --- Notebook gates ------------------------------------------------------------------------------------------

def test_effective_configuration_carries_the_platform_notebook_gates(write_sandbox):
    data = nutrient()
    data["variants"] = [{"name": "experiments"}, {"name": "one_shot", "budget": 0}]
    result = write_sandbox(data)
    experiments, one_shot = result.sandbox.task().variants
    assert experiments.effective["notebook"] == {"entry_before_first_experiment": True,
                                                 "entry_before_submit": "after_last_experiment"}
    assert one_shot.effective["notebook"] == {"entry_before_first_experiment": False,
                                              "entry_before_submit": "any"}
    assert "rationale" not in experiments.effective


@pytest.mark.parametrize("notebook", [{"entry_before_first_experiment": True},
                                      {"entry_before_first_experiment": False},
                                      {"entry_before_submit": "any"},
                                      {"entry_before_submit": "after_last_experiment"}])
def test_notebook_gates_are_not_settable(write_sandbox, notebook):
    data = nutrient()
    data["notebook"] = notebook
    result = write_sandbox(data)
    [p] = result.problems
    assert p.kind == "not_available" and NOT_AVAILABLE in p.message
    assert result.sandbox.task().variant("default").effective["notebook"]["entry_before_submit"] == \
        "after_last_experiment"


def test_rationale_is_not_an_entry(write_sandbox):
    data = nutrient()
    data["experiment"]["rationale"] = True
    assert find(write_sandbox(data), "unknown_entry", "experiment.rationale")


# --- The rubric file -----------------------------------------------------------------------------------------

def test_read_rubric_of_section_10_14(sandbox_dir):
    folder = sandbox_dir(wet(), {"rubrics/wet-panel.json": WET_PANEL})
    rubric, problems = read_rubric("rubrics/wet-panel.json", folder, "default")
    assert problems == []
    assert (rubric.judges_who, rubric.judges_per_submission, rubric.shown_to_agent) == ("people", 2, True)
    assert rubric.reads == ("design", "predicted_outcome", "rationale")
    assert rubric.answers == {"no": 0, "partly": 1, "yes": 2}
    assert [q.id for q in rubric.questions] == ["runnable", "fits"]
    assert rubric.private is False and rubric.digest.startswith("sha256:")
    sandbox = read_sandbox(folder).sandbox
    assert rubric_problems(sandbox) == []


def test_private_rubric_with_variant_path(sandbox_dir):
    review = dict(WET_PANEL, shown_to_agent=False)
    config = wet([{"name": "hit_rate", "direction": "higher", "meaning": "m"},
                  dict(PANEL_RESULT, rubric="private:{variant}/panel.json")],
                 variants=[{"name": "a"}, {"name": "b"}])
    folder = sandbox_dir(config, {"private/a/panel.json": review, "private/b/panel.json": review})
    rubric, problems = read_rubric("private:{variant}/panel.json", folder, "b")
    assert problems == [] and rubric.private and rubric.path == (folder / "private/b/panel.json").resolve()
    assert rubric_problems(read_sandbox(folder).sandbox) == []


@pytest.mark.parametrize("mutate, kind, entry, suggestion", [
    (lambda r: r.update(shown_to_agnet=r.pop("shown_to_agent")), "unknown_entry", "shown_to_agnet",
     "shown_to_agent"),
    (lambda r: r["judges"].update(who="peple"), "unknown_value", "judges.who", "people"),
    (lambda r: r["questions"][0].update(txt="t"), "unknown_entry", "questions[0].txt", "text"),
    (lambda r: r["judges"].update(per_submission=0), "invalid_value", "judges.per_submission", None),
    (lambda r: r.update(answers={}), "invalid_value", "answers", None),
    (lambda r: r.pop("answers"), "missing_entry", "answers", None),
    (lambda r: r["questions"].append(dict(r["questions"][0])), "invalid_value", "questions[2].id", None),
    (lambda r: r.update(shown_to_agent="yes"), "wrong_type", "shown_to_agent", None),
])
def test_rubric_defects_are_structured_problems(sandbox_dir, mutate, kind, entry, suggestion):
    rubric = json.loads(json.dumps(WET_PANEL))
    mutate(rubric)
    folder = sandbox_dir(wet(), {"rubrics/wet-panel.json": rubric})
    _, problems = read_rubric("rubrics/wet-panel.json", folder)
    match = [p for p in problems if p.kind == kind and p.path == f"rubrics/wet-panel.json#{entry}"]
    assert match, [p.to_dict() for p in problems]
    assert match[0].test == "G4" and match[0].severity == "hard_failure"
    assert match[0].suggestion == suggestion


def test_knowledge_questions_are_not_available(sandbox_dir):
    rubric = dict(WET_PANEL, shown_to_agent=False, truth_shown_to_judges=True)
    folder = sandbox_dir(wet(), {"private/panel.json": rubric})
    _, problems = read_rubric("private:panel.json", folder)
    [p] = problems
    assert p.kind == "not_available" and NOT_AVAILABLE in p.message


@pytest.mark.parametrize("pointer, file, shown, entry", [
    ("private:panel.json", "private/panel.json", True, "shown_to_agent"),
    ("rubrics/panel.json", "rubrics/panel.json", False, "shown_to_agent"),
])
def test_where_a_rubric_lives(sandbox_dir, pointer, file, shown, entry):
    folder = sandbox_dir(wet(), {file: dict(WET_PANEL, shown_to_agent=shown)})
    _, problems = read_rubric(pointer, folder)
    [p] = problems
    assert p.kind == "contradiction" and p.path.endswith(f"#{entry}")


@pytest.mark.parametrize("content, kind", [
    (None, "unreadable"), ("{", "malformed_json"), ("[1]", "invalid_value"), ('{"answers": NaN}', "malformed_json"),
])
def test_unreadable_rubrics(sandbox_dir, content, kind):
    folder = sandbox_dir(wet(), {} if content is None else {"rubrics/wet-panel.json": content})
    rubric, problems = read_rubric("rubrics/wet-panel.json", folder)
    assert rubric is None and [p.kind for p in problems] == [kind] and problems[0].test == "G4"


@pytest.mark.parametrize("pointer", ["../x.json", "/etc/passwd", "private:../x.json", "private/panel.json", "", 3])
def test_rubric_paths_that_escape_or_hide_are_refused(sandbox_dir, pointer):
    folder = sandbox_dir(wet())
    rubric, problems = read_rubric(pointer, folder)
    assert rubric is None and problems[0].kind == "invalid_value"


def test_read_rubric_never_raises(sandbox_dir):
    rng = random.Random(3)
    junk = [None, True, -1, 0, "x", [], {}, [None], {"": 1}]
    folder = sandbox_dir(wet())
    for i in range(300):
        rubric = json.loads(json.dumps(WET_PANEL))
        node = rubric
        key = rng.choice(list(node))
        if isinstance(node[key], dict) and rng.random() < 0.5:
            node = node[key]
            key = rng.choice(list(node) or ["x"])
        node[key] = rng.choice(junk)
        (folder / "rubrics").mkdir(exist_ok=True)
        (folder / "rubrics" / "wet-panel.json").write_text(json.dumps(rubric))
        _, problems = read_rubric("rubrics/wet-panel.json", folder)
        assert all(p.message and p.test == "G4" for p in problems)


# --- Test G4 -------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("mutate, entry, words", [
    (lambda r: r.pop("shown_to_agent"), "shown_to_agent", "`shown_to_agent` is required"),
    (lambda r: r["judges"].pop("per_submission"), "judges.per_submission", "how many judges"),
    (lambda r: r.pop("judges"), "judges.who", "`people` or `model`"),
    (lambda r: r.update(questions=[]), "questions", "at least one question"),
    (lambda r: r["questions"][1].update(result="panel_fesibility"), "questions[1].result",
     "not a judged result"),
    (lambda r: r.update(reads=["design", "notes"]), "reads", "`notes`"),
])
def test_g4_checks(sandbox_dir, mutate, entry, words):
    rubric = json.loads(json.dumps(WET_PANEL))
    mutate(rubric)
    folder = sandbox_dir(wet(), {"rubrics/wet-panel.json": rubric})
    problems = rubric_problems(read_sandbox(folder).sandbox)
    match = [p for p in problems if p.path == f"rubrics/wet-panel.json#{entry}" and words in p.message]
    assert match, [p.to_dict() for p in problems]
    assert all(p.test == "G4" for p in problems)


def test_g4_missing_rubric_and_judged_result_without_question(sandbox_dir):
    second = dict(PANEL_RESULT, name="panel_importance", meaning="Is the question important?")
    config = wet([{"name": "hit_rate", "direction": "higher", "meaning": "m"}, dict(PANEL_RESULT), second,
                  dict(PANEL_RESULT, name="elsewhere_judged", rubric="rubrics/missing.json")])
    folder = sandbox_dir(config, {"rubrics/wet-panel.json": WET_PANEL})
    problems = rubric_problems(read_sandbox(folder).sandbox)
    assert any(p.path == "rubrics/missing.json" and p.kind == "unreadable" for p in problems)
    assert any("`panel_importance` has no question" in p.message for p in problems)
    assert all(p.test == "G4" for p in problems)


def test_a_model_judged_result_is_never_primary(sandbox_dir):
    rubric = dict(WET_PANEL, judges={"who": "model", "per_submission": 2})
    config = wet([dict(PANEL_RESULT)], budget=0)
    folder = sandbox_dir(config, {"rubrics/wet-panel.json": rubric})
    problems = rubric_problems(read_sandbox(folder).sandbox)
    [p] = problems
    assert p.kind == "contradiction" and "never primary" in p.message
