"""Files inside a report (contract 6.3 `File`, 7.15), built 2026-11-26: the box server keeps each file by digest,
writes it beside the report in the lab folder and in the lab a program sees, and puts its path in the report."""

import io
import json

import numpy as np
from server_helpers import nutrients

from broadbox.server import programs, report_files

TRACE = '''
import numpy as np
from broadbox import File, npz_bytes

def oracle(request, hidden, context):
    n = len(request["nutrients"])
    return {"growth": n, "trace": File("trace.npz", npz_bytes({"growth": np.arange(n + 3, dtype=float)}),
                                       "application/x-npz")}

def evaluate(hidden, submission, context):
    return {"effect_error": 0.5}
'''

SCHEMA = {"type": "object", "properties": {"growth": {"type": "integer"},
                                           "trace": {"type": "string", "description": "The trace's file."}},
          "required": ["growth", "trace"], "additionalProperties": False}


def _box(nutrient_box, sandbox_py=TRACE, schema=SCHEMA):
    return nutrient_box(sandbox_py, config={"experiment": {"report_schema": schema}})


def test_a_file_lands_beside_its_report_and_the_report_holds_its_path(nutrient_box):
    box = _box(nutrient_box)
    out = box.run_experiment(nutrients("A", "B")).content
    assert out["ok"], out
    path = "lab/experiments/0001/trace.npz"
    assert out["report"] == {"growth": 2, "trace": path}
    assert out["files"] == ["lab/experiments/0001/report.json", path]
    lab = box._lab.folder
    with np.load(lab / "experiments" / "0001" / "trace.npz", allow_pickle=False) as z:
        assert list(z["growth"]) == [0, 1, 2, 3, 4]
    assert json.loads((lab / "experiments" / "0001" / "report.json").read_text())["trace"] == path
    line = json.loads((lab / "experiments.jsonl").read_text().splitlines()[0])
    assert line["files"] == [path] and line["report"]["trace"] == path
    shown = box.status({"experiment": 1}).content["experiment"]
    assert shown["files"] == ["lab/experiments/0001/report.json", path]


def test_a_program_sees_the_files_in_the_lab_rebuilt_from_the_log_and_the_digest_covers_them(nutrient_box):
    box = _box(nutrient_box)
    box.run_experiment(nutrients("A"))
    snapshot = programs.lab_snapshot(box)
    data = (snapshot / "experiments" / "0001" / "trace.npz").read_bytes()
    assert list(np.load(io.BytesIO(data), allow_pickle=False)["growth"]) == [0, 1, 2, 3]
    row = box._store.one("SELECT report, report_digest, files FROM experiments WHERE number = 1")
    rows = json.loads(row["files"])
    assert rows[0]["sha256"] == report_files.sha256(data) and rows[0]["bytes"] == len(data)
    assert row["report_digest"] == report_files.report_digest(row["report"], rows)
    assert row["report_digest"] != report_files.report_digest(row["report"], None)


def test_a_file_the_box_server_cannot_keep_is_a_free_fault(nutrient_box, monkeypatch):
    cases = {
        "two files of one name": TRACE.replace('"trace": File("trace.npz"', '"trace": [File("a.npz", b"1"), '
                                               'File("a.npz", b"2")], "x": File("trace.npz"'),
        "a name the folder already holds": TRACE.replace('File("trace.npz"', 'File("report.json"'),
    }
    schema = {**SCHEMA, "properties": {**SCHEMA["properties"], "trace": {}, "x": {}}, "required": ["growth"]}
    for what, code in cases.items():
        box = _box(nutrient_box, code, schema)
        out = box.run_experiment(nutrients("A")).content
        assert not out["ok"] and out["code"] == "server_fault", (what, out)
        assert box.status({}).content["budget"]["experiments_run"] == 0, what
    monkeypatch.setattr(report_files, "FILE_BYTES", 10)
    box = _box(nutrient_box)
    out = box.run_experiment(nutrients("A")).content
    assert out["code"] == "server_fault"
    detail = (box.run_dir / "host" / "operator.log").read_text()
    assert "they hold at most 10 in all" in detail


def test_the_report_schema_sees_the_path_never_the_bytes(nutrient_box):
    schema = {**SCHEMA, "properties": {**SCHEMA["properties"], "trace": {"type": "integer"}}}
    box = _box(nutrient_box, schema=schema)
    out = box.run_experiment(nutrients("A")).content
    assert out["code"] == "server_fault"
    assert "report.trace" in (box.run_dir / "host" / "operator.log").read_text()


BULK = '''
def oracle(request, hidden, context):
    n = len(request["nutrients"])
    return {"growth": n, "readings": [[[1.0, 2.0]] * (n + 1), [3.0, 4.0, 5.0]],
            "table": [{"nutrient": x, "dose": 1} for x in request["nutrients"]] or [{"nutrient": "none", "dose": 0}],
            "notes": {"seen": n}}

def evaluate(hidden, submission, context):
    return {"effect_error": 0.5}
'''

BULK_SCHEMA = {"type": "object", "properties": {"growth": {"type": "integer"}, "readings": {"type": "array"},
                                                "table": {"type": "array"}, "notes": {"type": "object"}},
               "required": ["growth"], "additionalProperties": False}
DECLARED = [{"field": "readings", "format": "npz"}, {"field": "table", "format": "csv"},
            {"field": "notes", "format": "json"}]


def test_bulk_fields_are_always_files_with_their_shape_inline(nutrient_box):
    box = nutrient_box(BULK, config={"experiment": {"report_schema": BULK_SCHEMA, "bulk_fields": DECLARED}})
    out = box.run_experiment(nutrients("A", "B")).content
    assert out["ok"], out
    folder = "lab/experiments/0001"
    readings, table, notes = out["report"]["readings"], out["report"]["table"], out["report"]["notes"]
    assert readings == {"file": f"{folder}/readings.npz", "format": "npz",
                        "arrays": {"0": {"shape": [3, 2], "dtype": "float64"},
                                   "1": {"shape": [3], "dtype": "float64"}}}
    assert table == {"file": f"{folder}/table.csv", "format": "csv", "rows": 2, "columns": ["nutrient", "dose"]}
    assert notes["file"] == f"{folder}/notes.json" and notes["format"] == "json"
    lab = box._lab.folder / "experiments" / "0001"
    with np.load(lab / "readings.npz", allow_pickle=False) as z:
        assert z["1"].tolist() == [3.0, 4.0, 5.0]
    assert (lab / "table.csv").read_text() == "nutrient,dose\nA,1\nB,1\n"
    assert json.loads((lab / "notes.json").read_text()) == {"seen": 2}
    assert out["files"] == [f"{folder}/report.json", f"{folder}/readings.npz", f"{folder}/table.csv",
                            f"{folder}/notes.json"]
    described = box.describe({"section": "experiments"}).content["experiments"]
    assert "`readings` is always delivered as a file, `readings.npz`" in described
    assert "`table` is always delivered as a file, `table.csv`" in described


def test_a_bulk_value_its_format_cannot_hold_is_a_free_fault(nutrient_box):
    code = BULK.replace('"readings": [[[1.0, 2.0]] * (n + 1), [3.0, 4.0, 5.0]]', '"readings": ["a", "b"]')
    box = nutrient_box(code, config={"experiment": {"report_schema": BULK_SCHEMA, "bulk_fields": DECLARED}})
    out = box.run_experiment(nutrients("A")).content
    assert out["code"] == "server_fault"
    assert "a bulk field cannot be written as its format says" in \
        (box.run_dir / "host" / "operator.log").read_text()


def test_a_bulk_field_names_one_field_of_the_report_once(make_sandbox):
    from broadbox.config import read_sandbox

    folder = make_sandbox(BULK, config={"experiment": {"report_schema": BULK_SCHEMA, "bulk_fields": [
        {"field": "readings", "format": "npz"}, {"field": "readings", "format": "csv"},
        {"field": "absent", "format": "json"}]}})
    problems = [(p.kind, p.path) for p in read_sandbox(folder).problems]
    assert ("contradiction", "experiment.bulk_fields[1].field") in problems
    assert ("invalid_value", "experiment.bulk_fields[2].field") in problems


def test_names_that_differ_only_in_case_or_look_like_a_temporary_name_are_refused_or_safe(nutrient_box):
    # Review 2026-11-26: a Mac's disk ignores case, and the lab writer's temporary names start with ".".
    schema = {**SCHEMA, "properties": {**SCHEMA["properties"], "x": {}, "y": {}}, "required": ["growth"]}
    code = TRACE.replace('"trace": File("trace.npz"', '"x": File("Request.json", b"1"), "trace": File("trace.npz"')
    out = _box(nutrient_box, code, schema).run_experiment(nutrients("A")).content
    assert out["code"] == "server_fault"
    code = TRACE.replace('"trace": File("trace.npz"', '"x": File("TRACE.npz", b"1"), "trace": File("trace.npz"')
    out = _box(nutrient_box, code, schema).run_experiment(nutrients("A")).content
    assert out["code"] == "server_fault"
    code = TRACE.replace('"trace": File("trace.npz"', '"x": File("report.json.tmp", b"1"), "trace": File("trace.npz"')
    box = _box(nutrient_box, code, schema)
    out = box.run_experiment(nutrients("A")).content
    assert out["ok"], out
    folder = box._lab.folder / "experiments" / "0001"
    assert (folder / "report.json.tmp").read_bytes() == b"1"
    assert json.loads((folder / "report.json").read_text())["x"] == "lab/experiments/0001/report.json.tmp"


def test_an_example_report_with_decimals_opens_with_a_json_bulk_field(nutrient_box):
    # Review 2026-11-26: the example report is read as exact decimals; `describe` shows it as delivered.
    box = nutrient_box(BULK, config={"experiment": {"report_schema": BULK_SCHEMA, "bulk_fields": DECLARED}},
                       files={"examples/report.json": json.dumps(
                           {"growth": 2, "readings": [[1.5, 2.5]], "notes": {"x": 1.5}})})
    shown = box.describe({"section": "experiments"}).content["experiments"]
    assert '"notes":{"file":"lab/experiments/0001/notes.json"' in shown.replace(" ", "")


def test_a_bulk_field_whose_file_name_is_taken_or_not_plain_is_refused_by_the_reader(make_sandbox):
    from broadbox.config import read_sandbox

    schema = {**BULK_SCHEMA, "properties": {**BULK_SCHEMA["properties"], "report": {}, "_x": {}}}
    folder = make_sandbox(BULK, config={"experiment": {"report_schema": schema, "bulk_fields": [
        {"field": "report", "format": "json"}, {"field": "_x", "format": "npz"}]}})
    problems = [(p.kind, p.path) for p in read_sandbox(folder).problems]
    assert ("invalid_value", "experiment.bulk_fields[0].field") in problems
    assert ("invalid_value", "experiment.bulk_fields[1].field") in problems


def test_a_strategy_reads_the_files_its_reports_name(nutrient_box):
    from broadbox.server import StrategyBox

    box = _box(nutrient_box)
    strategy = StrategyBox(box, "reader")
    out = strategy.run_experiment({"nutrients": ["A"]})
    data = strategy.read_file(out["report"]["trace"])
    assert list(np.load(io.BytesIO(data), allow_pickle=False)["growth"]) == [0, 1, 2, 3]
    for bad in ("lab/notebook.md", "lab/experiments/../description.json", "/etc/passwd"):
        try:
            strategy.read_file(bad)
        except ValueError:
            continue
        raise AssertionError(bad)


def test_only_the_current_lab_snapshot_is_kept(nutrient_box):
    box = _box(nutrient_box)
    box.run_experiment(nutrients("A"))
    first = programs.lab_snapshot(box)
    box.run_experiment(nutrients("B"))
    second = programs.lab_snapshot(box)
    assert second != first and second.is_dir() and not first.exists()
