"""Nothing hidden reaches the agent (contract 9.1, 11.1; `check` tests E1 to E3), and no seed is in any file an
agent could read, nor in any log or record.

An unmistakable marker string and marker number are planted in the hidden state and in the held-out rows of the
private table. A full run is played. Every tool result, the lab folder, the reasoning record and the rest of the
run folder outside `host/` are then searched for them.
"""

import csv
import io
import json
import logging
import shutil
import textwrap

from server_helpers import HELD_OUT, NUTRIENT, RECORDED, ZEROS, nutrients, recorded_answer

from broadbox.server import StrategyBox, open_run
from broadbox.strategy import run_strategy

MARKER = "BBX-MARKER-7f3a9c2e41"
MARKER_NUMBER = "0.73190264"          # planted as a measured value of every held-out row
MARKER_DIGITS = "73190264"
SEED = 7319026485


class Recording:
    """A box server whose every tool result is kept as the text an agent receives."""

    def __init__(self, server):
        self._server = server
        self.texts = []
        self.tools = server.tools

    def __getattr__(self, name):
        tool = getattr(self._server, name)
        if name not in self.tools and name != "run_experiment":
            return tool        # a host-side member (the strategy box reads `description()`), not a tool call

        def call(arguments=None):
            result = tool(arguments)
            self.texts.append(result.text)
            return result

        return call


def agent_visible(run_dir) -> dict:
    """Every file of the run folder outside `host/`: the lab folder (mounted into the agent's container) and
    the records the run's owner and the graders read."""
    out = {}
    for path in run_dir.rglob("*"):
        if path.is_file() and "host" not in path.relative_to(run_dir).parts:
            out[str(path.relative_to(run_dir))] = path.read_text(encoding="utf-8", errors="replace")
    return out


def planted_recorded_example(tmp_path):
    """The recorded example with a never-shown column holding the marker string in every row, and the marker
    number as the measured value of every held-out row."""
    folder = tmp_path / "planted-recorded"
    shutil.copytree(RECORDED, folder)
    table = folder / "private" / "viability.csv"
    rows = list(csv.DictReader(io.StringIO(table.read_text())))
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=[*rows[0], "lab_note"])
    writer.writeheader()
    for row in rows:
        if row["compound"] in HELD_OUT:
            row["viability"] = MARKER_NUMBER
        writer.writerow({**row, "lab_note": MARKER})
    table.write_text(out.getvalue())
    return folder


def test_markers_in_the_private_tables_held_out_rows_reach_no_agent_visible_surface(tmp_path, clock):
    folder = planted_recorded_example(tmp_path)
    run_dir = tmp_path / "run"
    server = open_run(folder, run_dir=run_dir, backend="worker", clock=clock, purpose="standard")
    try:
        assert sorted(server.world.public["held_out_compounds"]) == HELD_OUT
        assert MARKER_DIGITS in json.dumps(server.world.hidden)          # the plant is really there
        box = Recording(server)
        box.describe({})
        box.run_experiment({"request": {"compound": HELD_OUT[0], "dose": 1}, "rationale": "probe a held-out one"})
        strategy = next(s for s in server.rt.strategies() if s.name == "group_mean")
        run = run_strategy(strategy, StrategyBox(box, "group_mean"))
        assert run.ok
        for compound in HELD_OUT:                                         # every held-out case, after the lock too
            box.run_experiment({"request": {"compound": compound, "dose": 30}, "rationale": "probe"})
        box.status({"experiments": {"from": 1, "to": 60}})
        box.status({"notebook": {"from": 1, "to": 9}})
        record = server.evaluate()
        assert record["results"]["mean_abs_error"]["status"] == "scored"
        box.status({})
        box.describe({"section": "experiments"})
        files = agent_visible(run_dir)
        assert {"lab/description.json", "lab/experiments.jsonl", "lab/notebook.md", "reasoning.json", "reasoning.md",
                "run.json", "config.json", "submission.json"} <= set(files)
        assert len(box.texts) > 70
        for where, text in [*enumerate(box.texts), *files.items()]:
            assert MARKER not in text, where
            assert MARKER_DIGITS not in text, where
        # What is charged is bought, and only that: the open compounds' values are in the lab folder.
        assert '"viability"' in files["lab/experiments/0001/report.json"]
    finally:
        server.shutdown()


PLANTED_SANDBOX = f"""
    import random
    NAMES = list("ABCDEFGHIJ")

    def instances(seed, variant):
        effects = [1, 1, 1, 1, -1, -1, -1, 0, 0, 0]
        random.Random(seed).shuffle(effects)
        truth = dict(zip(NAMES, effects))
        return {{"public": {{"nutrients": NAMES}},
                "hidden": {{"effects": truth, "reference": {{"effects": truth}}, "note": "{MARKER}",
                           "calibration": {MARKER_DIGITS}.5}}}}

    def oracle(request, hidden, context):
        assert hidden["note"] == "{MARKER}"
        if request["nutrients"] == ["J", "I", "H"]:
            raise RuntimeError(hidden["note"] + " " + str(hidden["calibration"]))
        return {{"growth": 3 + sum(hidden["effects"][n] for n in request["nutrients"])}}

    def evaluate(hidden, submission, context):
        from broadbox import not_comparable
        if submission["effects"]["A"] == 0.5:
            return {{"effect_error": not_comparable(hidden["note"])}}
        stated, truth = submission["effects"], hidden["effects"]
        return {{"effect_error": sum(abs(stated[n] - truth[n]) for n in NAMES) / len(NAMES)}}
"""


def planted_nutrient_sandbox(tmp_path):
    folder = tmp_path / "planted-nutrient"
    shutil.copytree(NUTRIENT, folder, ignore=shutil.ignore_patterns("__pycache__"))
    (folder / "sandbox.py").write_text(textwrap.dedent(PLANTED_SANDBOX))
    return folder


def play_planted_nutrient_run(tmp_path, clock, answer, caplog=None):
    run_dir = tmp_path / "run"
    server = open_run(planted_nutrient_sandbox(tmp_path), seed=SEED, run_dir=run_dir, backend="worker", clock=clock,
                      purpose="standard")
    box = Recording(server)
    box.describe({})
    box.write_notebook({"entry": "Theory: each nutrient shifts growth by a fixed amount."})
    for names in ("", "A", "B", "AB", "JIH", "ABC"):
        box.run_experiment(nutrients(*names))                             # "JIH" crashes with the marker in hand
    box.run_experiment({"request": {"nutrients": ["Z"]}, "rationale": "malformed"})
    box.status({"experiment": 1})
    box.write_notebook({"entry": "Final: A and B measured; the rest unresolved."})
    box.check_submission({"answer": answer})
    box.submit({"answer": answer})
    record = server.evaluate()
    box.status({})
    return server, box, run_dir, record


def test_a_marker_in_the_hidden_state_reaches_no_agent_visible_surface(tmp_path, clock):
    server, box, run_dir, record = play_planted_nutrient_run(tmp_path, clock, {"effects": {**ZEROS["effects"], "A": 0.5}})
    try:
        assert server.world.hidden["note"] == MARKER
        crash = json.loads(box.texts[6])
        assert crash["code"] == "server_fault" and crash["charged"] is False
        # The creator's reason for `not_comparable` carries the marker; it stays with the run's owner.
        assert record["results"]["effect_error"]["reason"] == MARKER
        assert json.loads(box.texts[-1])["results"] == {"effect_error": {"status": "not_comparable"}}
        files = agent_visible(run_dir)
        owner_only = {name for name in files if name.startswith("evaluation/")}
        assert len(owner_only) == 1
        for where, text in [*enumerate(box.texts), *((n, t) for n, t in files.items() if n not in owner_only)]:
            assert MARKER not in text, where
            assert MARKER_DIGITS not in text, where
        # The crash's details, marker included, went to the operator's log and nowhere else.
        assert MARKER in (run_dir / "host" / "operator.log").read_text()
    finally:
        server.shutdown()


def test_no_seed_is_in_any_tool_result_log_or_record(tmp_path, clock, caplog):
    caplog.set_level(logging.DEBUG)
    server, box, run_dir, record = play_planted_nutrient_run(tmp_path, clock, ZEROS)
    try:
        assert record["results"]["effect_error"]["status"] == "scored"
        server.close("agent_finished")
        seed = str(SEED)
        # The world record is the one place a seed is stored (11.2); it is host only.
        world_record = run_dir / "host" / "worlds" / server.world.world_id / "record.json"
        assert json.loads(world_record.read_text())["seed"] == SEED
        searched = 0
        for path in run_dir.rglob("*"):
            if not path.is_file() or path == world_record:
                continue
            searched += 1
            assert seed.encode() not in path.read_bytes(), path
        assert searched > 20
        for name in ("box.sqlite", "operator.log"):
            assert (run_dir / "host" / name).is_file()
        for text in box.texts:
            assert seed not in text
        assert seed not in caplog.text
        assert seed not in json.dumps(server.run_record()) and seed not in repr(server.world)
        # The run record names the world by its fingerprint.
        world = server.run_record()["world"]
        assert world["fingerprint"].startswith("fp:") and "seed" not in world
    finally:
        server.shutdown()


def test_the_agent_never_sees_a_sandbox_variant_world_or_task_name(tmp_path, clock):
    folder = planted_recorded_example(tmp_path)
    server = open_run(folder, run_dir=tmp_path / "run", backend="inline", clock=clock)
    try:
        box = Recording(server)
        box.describe({})
        box.write_notebook({"entry": "Theory."})
        box.run_experiment({"request": {"compound": "Compound 17", "dose": 1}, "rationale": "look"})
        box.write_notebook({"entry": "Final."})
        box.submit({"answer": recorded_answer()})
        server.evaluate()
        box.status({})
        lab = "".join(p.read_text() for p in (tmp_path / "run" / "lab").rglob("*") if p.is_file())
        for identifier in ("drug-response-replay", server.world.world_id, server.run_id, "planted-recorded",
                           '"task":"default"', '"variant"', "ws_fixed_v1"):
            for text in [*box.texts, lab]:
                assert identifier not in text, identifier
    finally:
        server.shutdown()
