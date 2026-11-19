"""Agent-facing text for the wet starter example (budget 0, a lab, a judging panel)."""

import json
import re

from broadbox.config import read_rubric, read_sandbox
from broadbox.text import RunLimits, compose_opening_message, evaluation_text
from text_testdata import ROOT

WET = ROOT / "examples" / "wet-design"
LIMITS = RunLimits(run_minutes=180, cpus=4, memory="7 GB", disk="8 GB", gpu="no GPU", spend_cap_usd=25)


def wet():
    from broadbox.spec import read_specification
    variant = read_sandbox(WET).sandbox.variants[0]
    rubric, _ = read_rubric("rubrics/wet-panel.json", WET)
    rubrics = {r.name: rubric for r in variant.results if r.method == "judged"}
    public = json.loads((WET / "public.json").read_text(encoding="utf-8"))
    return variant, rubrics, read_specification(WET), public


def test_each_judged_result_lists_only_its_own_questions():
    variant, rubrics, _, _ = wet()
    text = evaluation_text(variant, rubrics=rubrics)
    feas = text.split("The questions the judges answer for panel_feasibility:")[1].split("The questions")[0]
    quality = text.split("The questions the judges answer for panel_scientific_quality:")[1]
    assert feas.count("\n- ") == 2 and quality.count("\n- ") == 3
    assert "Could the lab plate these three treatments" in feas and "Does the predicted outcome" not in feas
    assert "Does the predicted outcome follow from the rationale?" in quality and "plate these" not in quality


def test_wet_opening_message():
    variant, rubrics, spec, public = wet()
    m = compose_opening_message(variant, spec=spec, public_lists=public, limits=LIMITS, rubrics=rubrics)
    assert m.problems == []
    rules = m.text.split("\n\nTask\n\n")[0]
    assert "run_experiment" not in rules and "Experiments: none in this run." in rules
    assert "learned something" not in m.text
    assert "design without sandbox feedback" in m.text
    assert m.parts["Task"].startswith("The question this task asks: Which three of the listed treatments")
    assert not re.search(r"drug-combination-design|A\. Scientist", m.text)
    assert "5 questions" not in m.text


def test_used_for_sentence_is_not_doubly_punctuated():
    variant, rubrics, spec, public = wet()
    text = compose_opening_message(variant, spec=spec, public_lists=public, rubrics=rubrics).text
    assert "(scored: plated by the lab, which measures the fraction of cells alive)." in text
    assert ".)." not in text
