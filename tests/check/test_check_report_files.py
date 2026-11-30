"""`check` on sandboxes whose reports hold files (built 2026-11-26; review findings of the same day): bulk fields
are applied as the box server applies them (A7), reports that differ only inside their files differ (A10), and
the leak tests read inside a report's `.npz` file (E1)."""

import json

from check_helpers import by_id, check, copy_sandbox

FILE_ORACLE = '''
import random
from broadbox import File, npz_bytes
NAMES = list("ABCDEFGHIJ")

def instances(seed, variant):
    effects = [1, 1, 1, 1, -1, -1, -1, 0, 0, 0]
    random.Random(seed).shuffle(effects)
    truth = dict(zip(NAMES, effects))
    return {"public": {"nutrients": NAMES}, "hidden": {"effects": truth, "reference": {"effects": truth}}}

def oracle(request, hidden, context):
    growth = 3 + sum(hidden["effects"][n] for n in request["nutrients"])
    return {"obs": File("obs.npz", npz_bytes({"growth": [growth]%s}), "application/x-npz")}

def evaluate(hidden, submission, context):
    stated, truth = submission["effects"], hidden["effects"]
    return {"effect_error": sum(abs(stated[n] - truth[n]) for n in NAMES) / len(NAMES)}
'''


def _file_sandbox(tmp_path, extra=""):
    folder = copy_sandbox("nutrient-effects", tmp_path)
    (folder / "sandbox.py").write_text(FILE_ORACLE % extra)
    data = json.loads((folder / "sandbox.json").read_text())
    data["experiment"]["report_schema"] = {"type": "object", "properties": {"obs": {"type": "string"}},
                                           "required": ["obs"], "additionalProperties": False}
    (folder / "sandbox.json").write_text(json.dumps(data))
    (folder / "examples" / "report.json").write_text(json.dumps({"obs": "lab/experiments/0001/obs.npz"}))
    return folder


def test_reports_that_differ_only_inside_their_files_differ(tmp_path):
    tests = by_id(check(_file_sandbox(tmp_path), write=False))
    assert tests["A7"]["status"] == "pass"
    assert tests["A10"]["status"] != "hard_failure", tests["A10"]


def test_the_leak_tests_read_inside_a_reports_npz_file(tmp_path):
    tests = by_id(check(_file_sandbox(tmp_path, ', "hidden": __import__("json").dumps(hidden)'), write=False))
    assert tests["E1"]["status"] == "hard_failure", tests["E1"]


def test_a_bulk_field_its_format_cannot_hold_fails_a7(tmp_path):
    folder = copy_sandbox("nutrient-effects", tmp_path)
    data = json.loads((folder / "sandbox.json").read_text())
    data["experiment"]["bulk_fields"] = [{"field": "growth", "format": "csv"}]
    (folder / "sandbox.json").write_text(json.dumps(data))
    a7 = by_id(check(folder, write=False))["A7"]
    assert a7["status"] == "hard_failure" and "a bulk field cannot be written as its format says" in a7["message"]
