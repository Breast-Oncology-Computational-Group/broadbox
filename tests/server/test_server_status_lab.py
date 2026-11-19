"""`describe`, `status`, the lab folder and the inline rule (contract 7.1, 7.11, 7.15), tolerant reading (7.1),
and the run's records and reopening (7.5, 11.4).
"""

import json

import pytest
from server_helpers import (
    HELD_OUT,
    NUTRIENT_FIXED,
    RECORDED,
    ZEROS,
    assert_books_balance,
    experiment,
    is_free_refusal,
    nutrients,
    recorded_answer,
)

from broadbox.runtime import open_runtime
from broadbox.server import RunOpenError, open_run, reopen_run
from broadbox.server.platform import INLINE_LIMIT
from broadbox.text import RUN_RULES_VERSION, RunLimits, compose_opening_message


def test_describe_returns_the_four_sections_and_the_public_description(recorded_box):
    box = recorded_box()
    result = box.describe({})
    content = result.content
    assert list(content) == ["ok", "task", "experiments", "final_submission", "limits", "public", "files", "budget",
                             "time"]
    assert len(result.text) <= INLINE_LIMIT
    assert "can the agent learn how this cell line responds" in content["task"]
    assert "- `dose` (required): one of 0.01, 0.03, 0.1, 0.3, 1, 3, 10, 30. Dose in micromolar." in content["experiments"]
    assert "- `rationale` (required): text of 1 to 4000 characters." in content["experiments"]
    assert "Held out for evaluation: the cases in the list `held_out_compounds`." in content["experiments"]
    assert "Answer format" in content["final_submission"] and "How your final submission is evaluated" in \
        content["final_submission"]
    assert "Experiment budget: 60 experiments." in content["limits"] and "180 minutes" in content["limits"]
    assert sorted(content["public"]) == ["compound", "dose", "held_out_compounds", "target_class"]
    assert content["public"]["held_out_compounds"] == HELD_OUT and content["public"]["dose"][0] == 0.01
    assert content["budget"] == {"experiments_run": 0, "experiments_left": 60}
    # One section at a time.
    limits = box.describe({"section": "limits"}).content
    assert list(limits) == ["ok", "limits", "files", "budget", "time"] and limits["limits"] == content["limits"]
    assert "public" in box.describe({"section": "experiments"}).content
    # The same content is a file in the lab folder.
    on_disk = json.loads((box.run_dir / "lab" / "description.json").read_text())
    assert on_disk == {k: content[k] for k in ("task", "experiments", "final_submission", "limits", "public")}
    assert json.loads((box.run_dir / "lab" / "public" / "held_out_compounds.json").read_text()) == HELD_OUT


def test_a_description_over_the_inline_limit_is_cut_and_points_to_its_file(nutrient_box):
    names = [f"Nutrient with a long descriptive name, number {i:04d}" for i in range(400)]
    schema = {"type": "object", "properties": {"nutrients": {"type": "array", "items": {"enum": names},
                                                             "description": "The nutrients."}},
              "required": ["nutrients"], "additionalProperties": False}
    box = nutrient_box(config={"experiment": {"request_schema": schema}})
    result = box.describe({})
    assert len(result.text) <= INLINE_LIMIT and "lab/description.json" in result.content["message"]
    full = json.loads((box.run_dir / "lab" / "description.json").read_text())
    assert names[-1] in full["experiments"] and names[-1] not in result.text


def test_status_shows_the_state_of_the_run(recorded_box, clock):
    box = recorded_box()
    for dose in (0.01, 0.03, 0.1, 0.3, 1, 3, 10):
        box.run_experiment(experiment(dose=dose, rationale=f"Dose {dose}."))
    box.run_experiment(experiment(dose="high"))
    box.check_submission({"answer": recorded_answer()})
    clock.advance(minutes=43)
    content = box.status({}).content
    assert list(content) == ["ok", "stage", "stages", "stage_locked", "refused_calls", "checks", "refused_submits",
                             "notebook_entries", "running", "recent", "files", "budget", "time"]
    assert (content["stage"], content["stages"], content["stage_locked"]) == (1, 1, False)
    assert (content["refused_calls"], content["checks"], content["refused_submits"], content["notebook_entries"]) == \
        (1, 1, 0, 1)
    assert content["running"] == [] and [e["experiment"] for e in content["recent"]] == [3, 4, 5, 6, 7]
    last = content["recent"][-1]
    assert list(last) == ["experiment", "request", "rationale", "cost", "report"]
    assert last["request"] == {"compound": "Compound 17", "dose": 10} and last["cost"] == 1
    assert content["files"] == {"experiments": "lab/experiments.jsonl", "notebook": "lab/notebook.md"}
    assert content["budget"] == {"experiments_run": 7, "experiments_left": 53}
    assert content["time"] == {"used_min": 43, "left_min": 137}


def test_status_pages_by_number_and_says_which_range_it_returned(recorded_box):
    box = recorded_box()
    for dose in (0.01, 0.03, 0.1, 0.3, 1, 3, 10, 30):
        box.run_experiment(experiment(dose=dose))
    page = box.status({"experiments": {"from": 2, "to": 4}}).content
    assert [e["experiment"] for e in page["experiments"]] == [2, 3, 4]
    assert page["range"] == {"experiments": {"from": 2, "to": 4, "of": 8}}
    beyond = box.status({"experiments": {"from": 20, "to": 40}}).content
    assert beyond["experiments"] == [] and "No experiments in that range; there are 8." in beyond["message"]
    one = box.status({"experiment": 5}).content["experiment"]
    assert one["experiment"] == 5 and one["request"]["dose"] == 1 and one["files"] == [
        "lab/experiments/0005/report.json"]
    assert json.loads((box.run_dir / "lab" / "experiments" / "0005" / "report.json").read_text()) == one["report"]
    assert box.status({"experiment": 99}).content["experiment"] is None
    is_free_refusal(box.status({"experiments": {"from": 0, "to": 3}}), "invalid_request")
    is_free_refusal(box.status({"offset": 10}), "invalid_request")


BIG = """
def oracle(request, hidden, context):
    n = len(request["nutrients"])
    return {"growth": n, "trace": [i * 0.5 for i in range(6000 * n)], "label": "plate-" + str(n)}
def evaluate(hidden, submission, context):
    return {"effect_error": 0.0}
"""
BIG_SCHEMA = {"type": "object", "properties": {"growth": {"type": "integer"}, "label": {"type": "string"},
                                               "trace": {"type": "array", "items": {"type": "number"}}},
              "required": ["growth"], "additionalProperties": False}


def test_a_report_over_the_inline_limit_comes_back_as_a_summary_with_its_file(nutrient_box):
    box = nutrient_box(BIG, config={"experiment": {"report_schema": BIG_SCHEMA}})
    small = box.run_experiment(nutrients())
    assert small.content["report"] == {"growth": 0, "trace": [], "label": "plate-0"}
    big = box.run_experiment(nutrients("A"))
    assert big.is_error is False and len(big.text) <= INLINE_LIMIT
    report = big.content["report"]
    assert report["too_large_to_show"] is True and report["file"] == "lab/experiments/0002/report.json"
    assert report["summary"] == {
        "growth": {"value": 1}, "label": {"value": "plate-1"},
        "trace": {"kind": "list", "length": 6000, "first": [0.0, 0.5, 1.0], "smallest": 0.0, "largest": 2999.5}}
    assert big.content["cost"] == 1 and big.content["budget"] == {"experiments_run": 2, "experiments_left": 6}
    # Every report is a file, whole, whatever its size; a large one is charged like any other.
    on_disk = json.loads((box.run_dir / "lab" / "experiments" / "0002" / "report.json").read_text())
    assert len(on_disk["trace"]) == 6000
    lines = [json.loads(x) for x in (box.run_dir / "lab" / "experiments.jsonl").read_text().splitlines()]
    assert "report" in lines[0] and lines[1]["report_file"] == "lab/experiments/0002/report.json"
    # `status` never returns more than the inline limit either, and pages through the report by offset.
    status = box.status({})
    assert len(status.text) <= INLINE_LIMIT and status.content["recent"][1]["report_file"] == report["file"]
    text, offset = "", 0
    while offset is not None:
        page = box.status({"experiment": 2, "offset": offset})
        assert len(page.text) <= INLINE_LIMIT
        text += page.content["experiment"]["report_text"]
        offset = page.content["experiment"]["next_offset"]
    assert json.loads(text) == on_disk and page.content["experiment"]["report_characters"] == len(text)
    # A repeat of the large request is free and summarised the same way.
    again = box.run_experiment(nutrients("A")).content
    assert again["repeat_of"] == 2 and again["report"]["summary"] == report["summary"]
    assert len(box.status({"experiments": {"from": 1, "to": 2}}).text) <= INLINE_LIMIT
    assert_books_balance(box)


def test_no_tool_result_is_ever_larger_than_the_inline_limit(nutrient_box):
    box = nutrient_box(BIG, config={"experiment": {"report_schema": BIG_SCHEMA}})
    for i in range(1, 7):
        box.run_experiment(nutrients(*"ABCDEF"[:i]))
        box.write_notebook({"entry": "A long entry. " * 1400})
    calls = [box.describe({}), box.status({}), box.status({"experiments": {"from": 1, "to": 6}}),
             box.status({"notebook": {"from": 1, "to": 7}}), box.status({"experiment": 6}),
             box.status({"experiment": 6, "offset": 50000}), box.run_experiment(nutrients("A", "B", "C"))]
    for result in calls:
        assert len(result.text) <= INLINE_LIMIT and result.is_error is False
    page = calls[3].content
    assert page["range"]["notebook"]["of"] == 7 and len(page["notebook"]) < 7 and "Returned notebook entries" in \
        page["message"]


@pytest.mark.parametrize("arguments, note", [
    ({"request": '{"compound": "Compound 17", "dose": 1}', "rationale": "r"}, "request_as_text"),
    ({"compound": "Compound 17", "dose": 1, "rationale": "r"}, "request_at_top_level"),
    ({"request": {"compound": "Compound 17", "dose": "1"}, "rationale": "r"}, "number_as_text"),
    ({"request": {"compound": "Compound 17", "dose": 1.0}, "rationale": "r"}, None),
    ({"request": {"dose": 1e0, "compound": "Compound 17"}, "rationale": "r"}, None)])
def test_the_three_near_misses_of_a_request_are_read_and_noted_in_the_log(recorded_box, arguments, note):
    box = recorded_box()
    first = box.run_experiment(experiment()).content
    again = box.run_experiment(arguments).content
    assert again["ok"] and again["repeat_of"] == first["experiment"]      # one canonical form, one experiment
    row = box._store.one("SELECT tolerated FROM experiments ORDER BY seq DESC LIMIT 1")
    assert json.loads(row["tolerated"]) == ([note] if note else [])


def test_anything_ambiguous_is_refused_free(recorded_box):
    box = recorded_box()
    for arguments in ({"request": '["Compound 17", 1]', "rationale": "r"},
                      {"request": {"compound": 17, "dose": 1}, "rationale": "r"},          # a number for a name
                      {"request": {"compound": "Compound 17", "dose": "1 uM"}, "rationale": "r"},
                      {"nothing": "like a request", "rationale": "r"}):
        is_free_refusal(box.run_experiment(arguments), "invalid_request")
    assert_books_balance(box)


def test_the_tool_definitions_follow_the_variant(recorded_box, open_box, make_sandbox):
    tools = {t["name"]: t for t in recorded_box().tool_definitions()}
    assert list(tools) == ["describe", "run_experiment", "status", "write_notebook", "check_submission", "submit"]
    run = tools["run_experiment"]
    assert run["input_schema"]["required"] == ["request", "rationale"] and run["idempotent"] is True
    assert "Experiment budget: 60 experiments." in run["description"] and "one of 0.01, 0.03" in run["description"]
    assert len(run["description"]) <= 4000
    assert [n for n, t in tools.items() if t["read_only"]] == ["describe", "status", "check_submission"]
    assert tools["submit"]["input_schema"]["properties"]["answer"]["type"] == "object"   # generic; format is text
    fresh = open_box(make_sandbox(config={"repeats": "fresh"}))
    assert {t["name"]: t for t in fresh.tool_definitions()}["run_experiment"]["idempotent"] is False


def test_the_run_record_says_what_ran_on_which_world_and_how_it_ended(tmp_path, clock):
    rt = open_runtime(RECORDED)
    message = compose_opening_message(rt.variant, limits=RunLimits(run_minutes=180, cpus=4))
    box = open_run(rt, run_dir=tmp_path / "run", clock=clock, purpose="standard", opening_message=message,
                   limits=RunLimits(run_minutes=180, cpus=4, memory="7 GB"),
                   identity={"agent": {"program": "claude-code"}, "run_id": "not-yours", "outcome": "nor this"})
    record = json.loads((tmp_path / "run" / "run.json").read_text())
    assert record["run_id"] == box.run_id != "not-yours" and "outcome" not in record
    assert record["purpose"] == "standard" and record["agent"] == {"program": "claude-code"}
    assert record["sandbox"] == {"id": "drug-response-replay", "version": None, "scoring_version": 1,
                                 "contract_version": "3.0", "task": "default", "variant": "default",
                                 "config_digest": rt.variant.config_digest}
    assert record["agent_facing"]["opening_message_digest"] == message.opening_message_digest
    assert record["agent_facing"]["instructions_digest"] == message.instructions_digest
    assert record["agent_facing"]["run_rules_version"] == message.run_rules_version == RUN_RULES_VERSION
    assert record["world"]["entrant_view"] == "unknown_to_entrant" and record["world"]["key"] == {
        "status": "active", "disclosure": "private"}
    assert set(record["world"]["held_out"]["held_out_compounds"]) == {"mode", "version", "count", "fingerprint"}
    assert record["environment"]["limits"] == {"wall_clock_s": 10800, "cpus": 4, "memory": "7 GB", "disk": None,
                                               "gpu": None, "spend_cap_usd": None}
    # The effective configuration is stored in full beside the record, and its digest is the record's.
    from broadbox.config import digest, parse_json
    assert digest(parse_json((tmp_path / "run" / "config.json").read_text())) == record["sandbox"]["config_digest"]
    assert rt.store.load(box.world.world_id).record["first_run_at"] == "2026-12-01T15:00:00Z"
    box.write_notebook({"entry": "x"})
    box.submit({"answer": recorded_answer()})
    box.evaluate()
    final = json.loads((tmp_path / "run" / "run.json").read_text())
    assert {k: final[k] for k in record if k != "experiments"} == {k: record[k] for k in record if k != "experiments"}
    assert final["outcome"]["end"]["reason"] == "agent_finished" and final["outcome"]["evaluation"]["status"] == "scored"
    box.shutdown()


def test_a_run_reopens_from_its_folder_with_everything_it_had(tmp_path, clock):
    run_dir = tmp_path / "run"
    box = open_run(NUTRIENT_FIXED, run_dir=run_dir, backend="inline", clock=clock, limits=RunLimits(run_minutes=60))
    box.write_notebook({"entry": "Theory."})
    first = box.run_experiment(nutrients("A")).content
    box.check_submission({"answer": ZEROS})
    before = box.status({}).content
    box.shutdown()
    (run_dir / "lab" / "experiments.jsonl").unlink()                     # the lab folder is rebuilt from the log
    clock.advance(minutes=10)

    again = reopen_run(run_dir, backend="inline", clock=clock)
    try:
        assert again.run_id == box.run_id and again.world.world_id == box.world.world_id
        after = again.status({}).content
        assert after["time"] == {"used_min": 10, "left_min": 50}          # wall-clock time kept running
        assert {k: v for k, v in after.items() if k != "time"} == {k: v for k, v in before.items() if k != "time"}
        assert len((run_dir / "lab" / "experiments.jsonl").read_text().splitlines()) == 1
        repeat = again.run_experiment(nutrients("A")).content
        assert repeat["repeat_of"] == 1 and repeat["report"] == first["report"]
        clock.advance(minutes=60)
        assert again.status({}).content["stage_locked"] is True           # the time limit, and the collection
        assert again.run_record()["outcome"]["submission"]["final"]["source"] == "platform_collected"
    finally:
        again.shutdown()
    with pytest.raises(RunOpenError):
        open_run(NUTRIENT_FIXED, run_dir=run_dir, backend="inline")       # a run folder holds one run
    with pytest.raises(RunOpenError):
        reopen_run(tmp_path / "nothing-here")


def test_a_run_does_not_start_on_a_sandbox_with_problems_or_without_its_world(tmp_path, make_sandbox):
    broken = make_sandbox(config={"budget": -1})
    with pytest.raises(RunOpenError) as e:
        open_run(broken, run_dir=tmp_path / "a", backend="inline")
    assert e.value.problems and "budget" in str(e.value)
    with pytest.raises(RunOpenError):
        open_run(tmp_path / "no-such-sandbox", run_dir=tmp_path / "b", backend="inline")
    from server_helpers import NUTRIENT
    with pytest.raises(RunOpenError):
        open_run(NUTRIENT, run_dir=tmp_path / "c", backend="inline")       # built worlds need a seed
    assert not (tmp_path / "c" / "host" / "box.sqlite").exists()


def test_status_answers_while_an_experiment_is_running_and_shows_its_reservation(nutrient_box):
    import threading

    box = nutrient_box("""
        import time
        def oracle(request, hidden, context):
            time.sleep(0.5)
            return {"growth": 1}
        def evaluate(hidden, submission, context):
            return {"effect_error": 0.0}
    """)
    done = []
    thread = threading.Thread(target=lambda: done.append(box.run_experiment(nutrients("A"))))
    thread.start()
    while box._store.value("SELECT COUNT(*) FROM experiments WHERE status = 'running'") == 0:
        pass
    during = box.status({}).content                                      # does not wait behind the experiment
    assert not done and during["recent"] == []
    assert during["budget"] == {"experiments_run": 0, "experiments_left": 7}   # one credit is reserved
    assert box.describe({"section": "limits"}).content["ok"] and not done
    thread.join()
    assert done[0].content["budget"] == {"experiments_run": 1, "experiments_left": 7}
    assert_books_balance(box)


def test_optional_arguments_sent_as_null_mean_not_given(recorded_box):
    box = recorded_box()
    assert box.describe({"section": None}).content["ok"]
    assert box.status({"experiments": None, "notebook": None, "experiment": None, "offset": None}).content["ok"]
    assert box.run_experiment({**experiment(), "request_id": None, "notes": None}).content["experiment"] == 1
    # A required argument sent as null is still missing.
    is_free_refusal(box.run_experiment({"request": None, "rationale": "r"}), "invalid_request")
    is_free_refusal(box.write_notebook({"entry": None}), "invalid_request")
