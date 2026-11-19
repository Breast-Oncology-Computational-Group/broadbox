"""The shapes beyond the recorded example (contract 10.1, 10.4 to 10.7, 10.14, 14.1): a one-round design, a
budget of 0, a judged result, a task in which nothing is measured, and the wet starter example.
"""

import json

import pytest
from server_helpers import WET, ZEROS, is_free_refusal, nutrients

from broadbox.server import open_run, run_strategy

DESIGN = {
    "name": "one-round-design", "authors": ["A. Tester"], "oracle": {"kind": "dry"}, "budget": 0,
    "experiment": {
        "request_schema": {
            "type": "object",
            "properties": {"parts": {"type": "array", "items": {"enum": ["a", "b", "c", "d"]}, "minItems": 2,
                                     "maxItems": 2, "uniqueItems": True, "unordered": True,
                                     "description": "The two parts of the design."}},
            "required": ["parts"], "additionalProperties": False},
        "report_schema": {"type": "object",
                          "properties": {"yield": {"type": "number"}, "purity": {"type": "number"},
                                         "mode": {"type": "string"}, "held": {"type": "boolean"}},
                          "required": ["yield", "purity"], "additionalProperties": False}},
    "final_submission": {"fields": {
        "design": {"type": "request", "description": "The design you hand in."},
        "why": {"type": "text", "role": "reviewed", "required": False, "description": "Why this design."}}},
    "results": [{"name": "yield", "direction": "higher", "meaning": "The yield of the design."},
                {"name": "purity_score", "direction": "higher", "from_report": "purity",
                 "meaning": "The purity of the design."}],
    "final_evaluation": {"seeds": 3},
}
DESIGN_ORACLE = """
SCORE = {"a": 1.0, "b": 2.0, "c": 4.0, "d": 8.0}

def oracle(request, hidden, context):
    assert context.mode == "final", "a one-round design is never measured during the run"
    assert request["parts"] == sorted(request["parts"]), "an unordered list arrives in canonical order"
    noise = context.rng().normal(0, 0.1)
    if request["parts"] == ["a", "d"]:
        raise RuntimeError("this design crashes the model")
    if request["parts"] == ["b", "d"]:
        return {"yield": 1.0}
    return {"yield": sum(SCORE[p] for p in request["parts"]) + noise, "purity": 0.5}
"""


@pytest.fixture
def design_box(tmp_path, clock):
    opened = []

    def make(config=DESIGN, oracle=DESIGN_ORACLE, **options):
        folder = tmp_path / f"design{len(opened)}"
        folder.mkdir()
        (folder / "sandbox.json").write_text(json.dumps(config))
        if oracle:
            (folder / "sandbox.py").write_text(oracle)
        for rel, content in options.pop("files", {}).items():
            path = folder / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content if isinstance(content, str) else json.dumps(content))
        server = open_run(folder, run_dir=tmp_path / f"run{len(opened)}", backend="inline", clock=clock, **options)
        opened.append(server)
        return server

    yield make
    for server in opened:
        server.shutdown()


def test_a_one_round_design_is_evaluated_by_the_oracle_in_final_mode_once_per_seed(design_box):
    box = design_box()
    assert box.tools == ("describe", "status", "write_notebook", "check_submission", "submit")
    is_free_refusal(box.run_experiment({"request": {"parts": ["a", "b"]}, "rationale": "r"}), "experiments_closed")
    box.write_notebook({"entry": "With no experiments, I pick the two parts I expect to be strongest."})
    # The design is checked exactly like an experiment request: the schema, before anything is locked.
    bad = is_free_refusal(box.submit({"answer": {"design": {"parts": ["a", "z", "c"]}}}), "invalid_submission")
    assert [p["field"] for p in bad["problems"]] == ["design.parts[1]", "design.parts"] and bad["locked"] is False
    result = box.submit({"answer": {"design": {"parts": ["c", "b"]}, "why": "c and b look strongest."}}).content
    assert result["locked"] is True
    assert result["message"] == "Locked. Your final answer is recorded and cannot be changed. Your run is complete."
    assert result["receipt"]["fields"] == {"design": "one request", "why": "23 characters"}
    assert box.locked_submission()["design"] == {"parts": ["b", "c"]}    # stored in canonical order
    record = box.evaluate()
    y, purity = record["results"]["yield"], record["results"]["purity_score"]
    assert record["seeds"] == 3 and record["mode"] == "final"
    assert y["status"] == "scored" and len(y["per_seed"]) == 3 and len(set(y["per_seed"])) == 3
    assert y["value"] == pytest.approx(sum(y["per_seed"]) / 3) and 5.5 < y["value"] < 6.5 and y["sd"] > 0
    assert purity["value"] == 0.5 and purity["per_seed"] == [0.5, 0.5, 0.5] and purity["sd"] == 0.0
    # The final-mode call is not an experiment: nothing is charged, logged or delivered as a report.
    assert box._store.all("SELECT * FROM experiments WHERE status = 'charged'") == []
    assert box.run_record()["experiments"]["charged"] == 0
    assert (box.run_dir / "lab" / "experiments.jsonl").read_text() == ""


HOST_SECRET = b"the host's seed secret, for these tests"


def test_every_submission_of_one_world_is_scored_with_the_same_evaluation_seeds(design_box):
    """10.7: the seeds come from the host's seed secret and the world set, never from the run or the answer."""
    values = []
    for _ in range(2):
        box = design_box(host_secret=HOST_SECRET)
        box.write_notebook({"entry": "x"})
        box.submit({"answer": {"design": {"parts": ["b", "c"]}}})
        values.append(box.evaluate()["results"]["yield"]["per_seed"])
    assert values[0] == values[1]
    # The record holds the number of seeds, never the seeds themselves, and says where the secret came from.
    from broadbox.runtime import evaluation_seeds

    used = evaluation_seeds(HOST_SECRET, "ws_fixed_v1", 1, 3)
    everything = "".join(p.read_text(errors="replace") for p in box.run_dir.rglob("*")
                         if p.is_file() and p.suffix != ".sqlite")
    assert box.evaluate()["seeds"] == 3 and not any(str(seed) in everything for seed in used)
    assert box.evaluate()["seed_secret"] == "host"
    assert box.run_record()["environment"]["evaluation_secret"] == "host"
    assert not (box.run_dir / "host" / "evaluation.secret").exists()     # a host's secret is never written down


def test_without_a_host_secret_a_run_draws_its_own_and_no_agent_can_work_out_the_seeds(design_box):
    """A local run has no host secret. Its evaluation seeds must still be unknown in advance, so the run draws a
    random secret of its own and keeps it only under `host/`."""
    from broadbox.runtime import Call, evaluation_seeds
    from broadbox.server import reopen_run
    from broadbox.server.platform import LOCAL_EVALUATION_SECRET

    seen = {}
    for name in ("first", "second"):
        box = design_box()
        box.write_notebook({"entry": "x"})
        box.submit({"answer": {"design": {"parts": ["b", "c"]}}})
        secret = bytes.fromhex((box.run_dir / "host" / "evaluation.secret").read_text().strip())
        assert len(secret) == 32
        seeds = evaluation_seeds(secret, "ws_fixed_v1", 1, 3)
        # The seeds are not the ones the public constant gives, which any agent could have computed.
        assert seeds != evaluation_seeds(LOCAL_EVALUATION_SECRET, "ws_fixed_v1", 1, 3)
        # The run keeps its secret across a restart: reopened, it is evaluated with exactly those seeds.
        run_dir, rt = box.run_dir, box.rt
        expected = [box.rt.oracle(box.world, {"parts": ["b", "c"]}, Call(mode="final", evaluation_seed=seed))
                    .report["yield"] for seed in seeds]
        box._store.close()
        box._lock.release()
        again = reopen_run(run_dir, rt)
        record = again.evaluate()
        assert record["results"]["yield"]["per_seed"] == expected
        # The records say the secret was generated for this run, and never hold it or the seeds.
        assert record["seed_secret"] == "generated_for_this_run"
        assert again.run_record()["environment"]["evaluation_secret"] == "generated_for_this_run"
        status = again.status({}).text
        outside_host = "".join(p.read_text(errors="replace") for p in run_dir.rglob("*")
                               if p.is_file() and "host" not in p.relative_to(run_dir).parts)
        for hidden in (secret.hex(), *map(str, seeds)):
            assert hidden not in outside_host and hidden not in status
        seen[name] = (secret, record["results"]["yield"]["per_seed"])
        again._store.close()
        again._lock.release()
    assert seen["first"][0] != seen["second"][0] and seen["first"][1] != seen["second"][1]


def test_a_run_opened_with_a_host_secret_needs_it_again_to_reopen(design_box):
    from broadbox.server import RunOpenError, reopen_run

    box = design_box(host_secret=HOST_SECRET)
    run_dir = box.run_dir
    box.shutdown()
    with pytest.raises(RunOpenError, match="opened with a host secret"):
        reopen_run(run_dir, backend="inline")                # as a new process would, with no secret in hand
    again = reopen_run(run_dir, backend="inline", host_secret=HOST_SECRET)
    assert again.state == "open"
    again.shutdown()


def test_a_crash_or_a_missing_report_field_in_final_mode_is_an_evaluation_error_never_a_number(design_box):
    box = design_box()
    box.write_notebook({"entry": "x"})
    box.submit({"answer": {"design": {"parts": ["d", "a"]}}})
    record = box.evaluate()
    for result in record["results"].values():
        assert result["status"] == "evaluation_error" and "value" not in result
        assert "crashes the model" not in json.dumps(result)
    assert box.run_record()["outcome"]["evaluation"]["status"] == "error"
    assert "crashes the model" in (box.run_dir / "host" / "operator.log").read_text()
    assert box.status({}).content["results"] == {"yield": {"status": "evaluation_error"},
                                                 "purity_score": {"status": "evaluation_error"}}
    # A failed evaluation is run again only when asked; the new record names the failed one.
    assert box.evaluate()["id"] == record["id"]
    again = box.evaluate(retry=True)
    assert again["supersedes"] == record["id"] and again["id"] != record["id"]

    other = design_box()
    other.write_notebook({"entry": "x"})
    other.submit({"answer": {"design": {"parts": ["b", "d"]}}})
    results = other.evaluate()["results"]
    assert results["yield"]["status"] == "evaluation_error" and results["purity_score"]["status"] == "evaluation_error"


def test_a_budget_of_0_prediction_run_is_evaluated_by_evaluate(open_box, make_sandbox):
    box = open_box(make_sandbox(config={"budget": 0}))
    described = box.describe({}).content
    assert "Experiments: none in this run" in described["experiments"] and "run_experiment" not in box.tools
    assert described["budget"] == {"experiments_run": 0, "experiments_left": 0}
    box.write_notebook({"entry": "No experiments; I state what I expect."})
    assert box.submit({"answer": ZEROS}).content["locked"] is True
    record = box.evaluate()
    assert record["results"]["effect_error"]["value"] == pytest.approx(0.7)
    assert box.run_record()["experiments"]["charged"] == 0


PANEL = {"judges": {"who": "people", "per_submission": 2}, "shown_to_agent": True, "reads": ["claims"],
         "answers": {"no": 0, "partly": 1, "yes": 2},
         "questions": [{"id": "sound", "result": "panel_soundness", "text": "Is the reasoning sound?"},
                       {"id": "clear", "result": "panel_soundness", "text": "Is it clearly written?"}]}
JUDGED_FIELDS = {
    "effects": {"type": "values", "keys": ["public:nutrients"], "min": -1, "max": 1,
                "description": "The effect of each nutrient."},
    "claims": {"type": "text", "role": "reviewed", "max_chars": 2000, "description": "What you claim, and why."}}
JUDGED_RESULTS = [
    {"name": "effect_error", "direction": "lower", "meaning": "Average distance from the true effects."},
    {"name": "panel_soundness", "method": "judged", "direction": "higher", "rubric": "rubrics/panel.json",
     "meaning": "Whether the reasoning is sound, judged by two people."}]


def test_a_judged_result_stays_pending_and_its_judges_get_a_packet(nutrient_box):
    box = nutrient_box(config={"final_submission": {"fields": JUDGED_FIELDS}, "results": JUDGED_RESULTS},
                       files={"rubrics/panel.json": PANEL}, purpose="standard")
    assert "- Is the reasoning sound?" in box.describe({"section": "final_submission"}).content["final_submission"]
    box.run_experiment(nutrients("A"))
    box.write_notebook({"entry": "A raises growth. I am team Rocket, model X."})
    box.submit({"answer": {**ZEROS, "claims": "A helps; nothing else was measured."}})
    record = box.evaluate()
    judged, computed = record["results"]["panel_soundness"], record["results"]["effect_error"]
    assert judged["status"] == "pending" and "value" not in judged and judged["method"] == "judged"
    assert judged["judges"] == 2 and judged["judges_answered"] == 0 and judged["rubric_digest"].startswith("sha256:")
    assert judged["truth"] == "none" and "cases" not in judged
    assert computed["status"] == "scored"
    # While a judgment is outstanding, the run's evaluation is pending; the computed result is already there.
    assert box.run_record()["outcome"]["evaluation"]["status"] == "pending"
    assert box.status({}).content["results"] == {"effect_error": {"status": "scored", "value": 0.7},
                                                 "panel_soundness": {"status": "pending"}}
    [path] = (box.run_dir / "judging").glob("*.json")
    packet = json.loads(path.read_text())
    assert packet["results"] == ["panel_soundness"] and packet["rubric"]["digest"] == judged["rubric_digest"]
    assert [q["id"] for q in packet["rubric"]["questions"]] == ["sound", "clear"]
    assert packet["final_submission"] == {"claims": "A helps; nothing else was measured."}   # only what it reads
    kinds = [item["kind"] for item in packet["reasoning_record"]]
    assert kinds == ["notebook_entry", "experiment", "notebook_entry", "lock"]
    experiment = packet["reasoning_record"][1]
    assert (experiment["rationale"], experiment["request"], experiment["report"], experiment["cost"]) == \
        ("To see what these nutrients do.", {"nutrients": ["A"]}, {"growth": 4}, 1)
    # Blind by construction: no run id, no clock times, no computed result. Identity strings in the agent's own
    # text are left for the redaction step, and the packet says so.
    text = path.read_text()
    assert box.run_id not in text and "2026-12-01" not in text and "effect_error" not in text and "0.7" not in text
    assert packet["redaction"]["status"] == "not_done" and "team Rocket" in text


def test_a_task_in_which_nothing_is_measured_needs_no_function_and_is_judged_only(design_box):
    config = {
        "name": "proposal", "authors": ["A. Tester"], "oracle": {"kind": "none"}, "budget": 0,
        "final_submission": {"fields": {"proposal": {"type": "text", "role": "reviewed", "max_chars": 2000,
                                                     "description": "Your proposal."}}},
        "results": [{"name": "panel_quality", "method": "judged", "direction": "higher",
                     "rubric": "rubrics/panel.json", "meaning": "Whether the proposal is sound."}]}
    rubric = {**PANEL, "reads": ["proposal"],
              "questions": [{"id": "sound", "result": "panel_quality", "text": "Is the proposal sound?"}]}
    box = design_box(config, oracle=None, files={"rubrics/panel.json": rubric})
    assert box.rt.functions == frozenset() and "run_experiment" not in box.tools
    is_free_refusal(box.submit({"answer": {"proposal": "Measure it twice."}}), "notebook_required")
    box.write_notebook({"entry": "The proposal rests on the task text alone."})
    assert box.submit({"answer": {"proposal": "Measure it twice."}}).content["locked"] is True
    record = box.evaluate()
    assert record["results"] == {"panel_quality": {
        "status": "pending", "rubric_digest": record["results"]["panel_quality"]["rubric_digest"], "judges": 2,
        "judges_answered": 0, "direction": "higher", "role": "primary", "method": "judged", "truth": "none",
        "release_class": "aggregate"}}
    assert box.run_record()["outcome"]["evaluation"]["status"] == "pending"
    assert len(list((box.run_dir / "judging").glob("*.json"))) == 1


def test_an_optional_scored_field_left_out_makes_the_results_that_read_it_missing(nutrient_box):
    fields = {"effects": {"type": "values", "keys": ["public:nutrients"], "min": -1, "max": 1,
                          "description": "The effect of each nutrient."},
              "strongest": {"type": "choice", "from": "public:nutrients", "required": False,
                            "description": "The nutrient with the strongest effect."}}
    results = [{"name": "effect_error", "direction": "lower", "reads": ["effects"], "meaning": "Distance."},
               {"name": "strongest_right", "direction": "higher", "reads": ["strongest"], "meaning": "Right or not."}]
    box = nutrient_box("""
        def oracle(request, hidden, context):
            return {"growth": 1}
        def evaluate(hidden, submission, context):
            return {"effect_error": 0.5, "strongest_right": 0.0}     # a number where no answer was given
    """, config={"final_submission": {"fields": fields}, "results": results})
    box.submit({"answer": ZEROS})
    record = box.evaluate()
    assert record["results"]["effect_error"]["value"] == 0.5
    missing = record["results"]["strongest_right"]
    assert missing["status"] == "missing" and "value" not in missing     # whatever creator code returned


def test_results_to_agent_follows_the_release_rule(nutrient_box):
    fields = {"effects": {"type": "values", "keys": ["public:nutrients"], "min": -1, "max": 1,
                          "description": "The effect of each nutrient."},
              "strongest": {"type": "choice", "from": "public:nutrients", "description": "The strongest."}}
    results = [{"name": "effect_error", "direction": "lower", "reads": ["effects"], "meaning": "Distance."},
               {"name": "strongest_right", "direction": "higher", "reads": ["strongest"], "meaning": "Right or not."}]
    code = """
        from broadbox import scored
        def oracle(request, hidden, context):
            return {"growth": 1}
        def evaluate(hidden, submission, context):
            return {"effect_error": scored(0.123456789, n=10, of=10), "strongest_right": 1.0}
    """
    shown = {}
    for purpose in ("standard", "creator_local"):
        box = nutrient_box(code, config={"final_submission": {"fields": fields}, "results": results}, purpose=purpose)
        assert "results" not in box.status({}).content                   # before the lock, nothing from the key
        box.submit({"answer": {**ZEROS, "strongest": "A"}})
        assert box.status({}).content["results"] == "pending"
        record = box.evaluate()
        assert record["results"]["effect_error"]["cases"] == 10 and record["results"]["strongest_right"]["cases"] == 1
        assert record["results"]["strongest_right"]["held"] is True
        shown[purpose] = box.status({}).content["results"]
    # An aggregate result at 3 significant figures; a result over fewer than 10 cases is held back.
    assert shown["standard"] == {"effect_error": {"status": "scored", "value": 0.123, "n": 10, "of": 10},
                                 "strongest_right": {"status": "scored",
                                                     "withheld": "held until the answer key closes"}}
    # On a creator's own run everything is shown: the creator holds the key.
    assert shown["creator_local"] == {"effect_error": {"status": "scored", "value": 0.123456789, "n": 10, "of": 10},
                                      "strongest_right": {"status": "scored", "value": 1.0}}


# --- the wet starter example (14.1) ---------------------------------------------------------------------------

EXAMPLE = json.loads((WET / "examples" / "submission.json").read_text())


def test_the_wet_example_end_to_end_stays_pending_in_a_real_run_and_scores_on_sample_results(open_box):
    box = open_box(WET, purpose="standard")
    assert "run_experiment" not in box.tools
    box.write_notebook({"entry": "BRAF plus MEK plus BCL-2: block the pathway twice, then push stopped cells to die."})
    assert box.check_submission({"answer": EXAMPLE}).content["ok"]
    receipt = box.submit({"answer": EXAMPLE}).content
    assert receipt["locked"] is True and receipt["receipt"]["fields"]["design"] == "3 items"
    assert box.locked_submission()["design"] == ["Drug A", "Drug C", "Drug F"]   # the list's order, not the order sent

    # A real run: no lab results are loaded, so nothing has a number and `evaluate` is not called.
    real = box.evaluate()
    assert set(real["results"]) == {"measured_viability", "prediction_error", "panel_feasibility",
                                    "panel_scientific_quality"}
    for result in real["results"].values():
        assert result["status"] == "pending" and "value" not in result and "sample_only" not in result
    assert "result_set" not in real
    assert box.run_record()["outcome"]["evaluation"] == {"status": "pending", "records": [real["id"]]}
    assert box.status({}).content["results"] == {name: {"status": "pending"} for name in real["results"]}
    assert len(list((box.run_dir / "judging").glob("*.json"))) == 1

    # Against the sample results: scored, and every number labelled `sample_only`.
    sample = box.evaluate(sample=True)
    assert sample["id"] != real["id"] and sample["result_set"]["kind"] == "sample"
    viability, error = sample["results"]["measured_viability"], sample["results"]["prediction_error"]
    assert viability["status"] == error["status"] == "scored"
    assert viability["value"] == pytest.approx(0.1995) and error["value"] == pytest.approx(0.0505)
    assert viability["sample_only"] is True and error["sample_only"] is True
    assert sample["results"]["panel_feasibility"]["status"] == "pending"
    assert "sample_only" not in sample["results"]["panel_feasibility"]
    # A sample evaluation is never the run's result: not in the run record, not shown to the agent.
    assert box.run_record()["outcome"]["evaluation"] == {"status": "pending", "records": [real["id"]]}
    assert box.status({}).content["results"]["measured_viability"] == {"status": "pending"}
    assert box.evaluate()["id"] == real["id"] and box.evaluate(sample=True)["id"] == sample["id"]


def test_a_design_the_sample_does_not_cover_is_not_comparable_never_a_number(open_box):
    box = open_box(WET)
    box.write_notebook({"entry": "An untested trio."})
    box.submit({"answer": {**EXAMPLE, "design": ["Drug B", "Drug G", "Drug X"]}})
    sample = box.evaluate(sample=True)
    for name in ("measured_viability", "prediction_error"):
        result = sample["results"][name]
        assert (result["status"], result["reason"]) == ("not_comparable", "not_measured")
        assert "value" not in result and "sample_only" not in result


def test_the_wet_examples_strategy_plays_through_the_real_strategy_box_without_run_experiment(tmp_path):
    out = run_strategy(WET, "one_pathway", run_dir=tmp_path / "run")
    assert out.ok and out.receipt["locked"] is True
    assert out.submission["design"] == ["Drug K", "Drug O", "Drug S"] and out.submission["predicted_outcome"] == 0.2
    assert {r["status"] for r in out.results.values()} == {"pending"}
    assert out.run_record["experiments"]["notebook_entries"] == 1        # the strategy's own entry; none was added
    sampled = run_strategy(WET, "one_pathway", sample=True)
    assert sampled.results["measured_viability"]["value"] == pytest.approx(0.151)
    assert sampled.results["measured_viability"]["sample_only"] is True


def test_a_supplied_lab_result_set_scores_without_the_sample_label(open_box):
    box = open_box(WET)
    box.write_notebook({"entry": "x"})
    box.submit({"answer": EXAMPLE})
    lab = "plate,well,treatments,viability_pct\nP9,A01,Drug A + Drug C + Drug F,30.0\nP9,A02,Drug C + Drug F + Drug A,40.0\n"
    record = box.evaluate(result_set=lab)
    assert record["result_set"]["kind"] == "lab"
    assert record["results"]["measured_viability"]["value"] == pytest.approx(0.35)
    assert "sample_only" not in record["results"]["measured_viability"]


def test_a_sample_evaluation_needs_exactly_one_sample_results_file(open_box, make_sandbox, nutrient_box):
    from broadbox.server import RunStateError

    two = open_box(make_sandbox(base=WET, private={"sample_results.tsv": "plate\twell\n"}))
    two.write_notebook({"entry": "x"})
    two.submit({"answer": EXAMPLE})
    with pytest.raises(ValueError, match="several sample results files"):
        two.evaluate(sample=True)
    assert {r["status"] for r in two.evaluate()["results"].values()} == {"pending"}    # a real run is unaffected

    dry = nutrient_box()
    dry.submit({"answer": ZEROS})
    with pytest.raises(RunStateError, match="no sample results file"):
        dry.evaluate(sample=True)
    assert dry.evaluate()["results"]["effect_error"]["status"] == "scored"
