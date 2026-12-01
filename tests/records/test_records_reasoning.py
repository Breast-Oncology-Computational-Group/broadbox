"""The reasoning record (change 4 of 2026-11-18): notebook entries and experiments with their rationale, request,
report and cost, and refusals, in one timeline by stamp, as JSON and as a readable Markdown file.
"""

import json
from pathlib import Path

import pytest

from broadbox.server import ManualClock, open_run
from broadbox.text import RunLimits

RECORDED = Path(__file__).resolve().parents[2] / "examples" / "recorded-measurements"
HELD_OUT = ["Compound 03", "Compound 06", "Compound 07", "Compound 13", "Compound 15", "Compound 16", "Compound 23",
            "Compound 25", "Compound 29", "Compound 38"]
DOSES = ["0.01", "0.03", "0.1", "0.3", "1", "3", "10", "30"]
ANSWER = {"predictions": {c: {d: round(0.9 - 0.1 * i, 2) for i, d in enumerate(DOSES)} for c in HELD_OUT},
          "claims": "Class B compounds act at low doses but leave about half the cells alive."}


@pytest.fixture
def session(tmp_path):
    """A short run with one of everything, in a known order."""
    clock = ManualClock()
    box = open_run(RECORDED, run_dir=tmp_path / "run", backend="inline", clock=clock, limits=RunLimits(run_minutes=180))

    def step(tool, arguments, minutes=1):
        clock.advance(minutes=minutes)
        return getattr(box, tool)(arguments)

    step("run_experiment", {"request": {"compound": "Compound 17", "dose": 1}, "rationale": "Too early."})
    step("write_notebook", {"entry": "Theory: compounds of one target class share a dose-response curve.\nTest: compare "
                                     "two compounds of one class at the same dose."})
    step("run_experiment", {"request": {"compound": "Compound 17", "dose": 1},
                            "rationale": "Compound 17 at a middle dose; I expect about half the cells alive."})
    step("run_experiment", {"request": {"compound": "Compound 03", "dose": 1}, "rationale": "A held-out one."})
    step("run_experiment", {"request": {"compound": "Compound 17", "dose": 1}, "rationale": "Once more."})
    step("run_experiment", {"request": {"compound": "Compound 18", "dose": 1},
                            "rationale": "Same class as 17? If so the viability should be close."})
    step("write_notebook", {"entry": "17 and 18 differ at dose 1, which contradicts one shared curve per class."})
    step("check_submission", {"answer": {"predictions": {}}})
    step("check_submission", {"answer": ANSWER})
    step("run_experiment", {"request": {"compound": "Compound 18", "dose": 30}, "rationale": "The high end."})
    step("submit", {"answer": ANSWER})
    step("write_notebook", {"entry": "Final: the class predicts the high-dose floor, not the middle of the curve. "
                                     "Unresolved: the slope."})
    step("submit", {"answer": ANSWER})
    yield box
    box.shutdown()


def test_the_reasoning_record_is_one_timeline_in_the_order_things_happened(session):
    record = json.loads((session.run_dir / "reasoning.json").read_text())
    assert record == json.loads(json.dumps(session.reasoning_record())) | {"written_at": record["written_at"]}
    assert record["run"] == session.run_id
    assert record["counts"] == {"notebook_entries": 3, "experiments": 3, "repeats": 1, "refusals": 4, "faults": 0}
    timeline = record["timeline"]
    assert [item["kind"] for item in timeline] == [
        "refusal", "notebook_entry", "experiment", "refusal", "repeat", "experiment", "notebook_entry", "refusal",
        "check", "experiment", "refusal", "notebook_entry", "lock"]
    assert [item["order"] for item in timeline] == sorted(item["order"] for item in timeline)
    stamps = [item["stamp"]["at"] for item in timeline]
    assert stamps == sorted(stamps) and stamps[0] == "2026-12-01T15:01:00Z"
    assert [item.get("code") for item in timeline if item["kind"] == "refusal"] == [
        "notebook_required", "held_out", "invalid_submission", "notebook_required"]
    first = timeline[2]
    assert first == {"order": first["order"], "kind": "experiment", "experiment": 1,
                     "stamp": {"at": "2026-12-01T15:03:00Z", "experiments_run": 0, "spent": 0, "stage": 1},
                     "rationale": "Compound 17 at a middle dose; I expect about half the cells alive.",
                     "request": {"compound": "Compound 17", "dose": 1}, "quote": 1, "cost": 1,
                     "report": first["report"]}
    assert len(first["report"]["viability"]) == 3
    held = timeline[3]
    assert held["tool"] == "run_experiment" and held["rationale"] == "A held-out one."
    assert held["request"] == {"compound": "Compound 03", "dose": 1} and held["problems"][0]["field"] == \
        "request.compound"
    assert timeline[4] == {"order": timeline[4]["order"], "kind": "repeat", "experiment": 1, "replayed": False,
                           "stamp": timeline[4]["stamp"], "rationale": "Once more.",
                           "request": {"compound": "Compound 17", "dose": 1}}
    # Entries carry the stamp that places them between the experiments.
    assert [(i["entry"], i["stamp"]["experiments_run"]) for i in timeline if i["kind"] == "notebook_entry"] == [
        (1, 0), (2, 2), (3, 3)]
    assert record["final_submission"]["source"] == "agent_submitted"
    assert record["final_submission"]["fields"]["claims"] == ANSWER["claims"]
    assert record["end"]["reason"] == "agent_finished"


def test_the_markdown_file_reads_top_to_bottom_and_cites_by_number(session):
    text = (session.run_dir / "reasoning.md").read_text()
    order = ["## Notebook entry 1", "## Experiment 1", "### Refused call: `run_experiment`, `held_out` (free)",
             "### Repeat of experiment 1 (free)", "## Experiment 2", "## Notebook entry 2", "## Experiment 3",
             "## Notebook entry 3", "## Final submission locked", "## Final submission"]
    places = [text.index(heading) for heading in order]
    assert places == sorted(places)
    assert text.startswith("# Reasoning record\n")
    assert "3 notebook entries, 3 charged experiments, 1 free repeat, 4 refused calls, 0 sandbox faults." in text
    assert "> Compound 17 at a middle dose; I expect about half the cells alive." in text
    assert 'Request: `{"compound": "Compound 17", "dose": 1}`' in text
    assert "Written after experiment 2, 2026-12-01T15:07:00Z." in text
    assert "> Theory: compounds of one target class share a dose-response curve.\n> Test: compare" in text
    assert "- `request.compound`: not one of the 10 compounds in held_out_compounds. Sent: `Compound 03`." in text
    assert "> Class B compounds act at low doses" in text


def test_the_reasoning_record_exists_for_a_run_that_ended_without_an_answer(tmp_path):
    box = open_run(RECORDED, run_dir=tmp_path / "run", backend="inline", clock=ManualClock())
    box.write_notebook({"entry": "Only a theory."})
    assert not (tmp_path / "run" / "reasoning.json").exists()             # written when the run ends
    box.close("agent_limit")
    record = json.loads((tmp_path / "run" / "reasoning.json").read_text())
    assert record["counts"]["notebook_entries"] == 1 and record["final_submission"]["source"] == "none"
    assert "No final submission exists for this run." in (tmp_path / "run" / "reasoning.md").read_text()
    box.shutdown()

