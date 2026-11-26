"""Answers handed in as files (contract 8.5): collection from `submission/`, the formats BroadBox reads, the
frozen copy, run-end collection, and what creator code receives."""

import gzip
import io
import json
import os
from decimal import Decimal

import numpy as np
import pytest
from server_helpers import NAMES, is_free_refusal

from broadbox.server import formats

EFFECTS = {"type": "values", "keys": ["public:nutrients"], "min": -1, "max": 1, "as": "file", "file": "effects.csv",
           "description": "The effect of each nutrient on growth."}
EVALUATE = """
import json
NAMES = list("ABCDEFGHIJ")
def oracle(request, hidden, context):
    return {"growth": 3}
def evaluate(hidden, submission, context):
    return {"effect_error": sum(abs(float(submission["effects"][n])) for n in NAMES) / len(NAMES)}
"""
GOOD_CSV = "nutrients,effects\n" + "".join(f"{n},{0.5 if n < 'F' else -0.25}\n" for n in NAMES)


def put(box, name, content):
    path = box.submission_dir / name
    path.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))
    return path


def first_problem(result, code="invalid_submission"):
    content = is_free_refusal(result, code)
    assert content["locked"] is False
    return content["problems"][0]


@pytest.fixture
def csv_box(nutrient_box):
    def make(field=EFFECTS, sandbox_py=EVALUATE, **more):
        return nutrient_box(sandbox_py, config={"final_submission": {"fields": {"effects": field, **more}}})
    return make


def test_a_values_csv_is_read_checked_and_locked_like_the_inline_answer(csv_box):
    box = csv_box()
    assert box.submission_dir.is_dir() and box.submission_dir.parent == box._lab.folder.parent
    put(box, "effects.csv", GOOD_CSV)
    assert box.check_submission({"answer": {}}).content["ok"]
    result = box.submit({"answer": {}}).content
    size = len(GOOD_CSV.encode())
    assert result["receipt"]["fields"] == {"effects": f"submission/effects.csv, {size} bytes, 10 values"}
    locked = box.locked_submission()
    assert locked["effects"]["A"] == Decimal("0.5") and locked["effects"]["J"] == Decimal("-0.25")
    entry = box.run_record()["outcome"]["submission"]["final"]
    assert entry["files"] == [{"field": "effects", "name": "effects.csv", "bytes": size,
                               "sha256": __import__("hashlib").sha256(GOOD_CSV.encode()).hexdigest()}]
    assert box.evaluate()["results"]["effect_error"]["value"] == pytest.approx(0.375)


def test_the_locked_answer_is_the_frozen_copy_and_a_later_edit_changes_nothing(csv_box):
    box = csv_box()
    put(box, "effects.csv", GOOD_CSV)
    digest = box.submit({"answer": {}}).content["receipt"]["digest"]
    put(box, "effects.csv", GOOD_CSV.replace("0.5", "0.75"))
    assert box.locked_submission()["effects"]["A"] == Decimal("0.5")
    again = box.submit({"answer": {}})
    is_free_refusal(again, "run_closed")
    put(box, "effects.csv", GOOD_CSV)
    replay = box.submit({"answer": {}}).content
    assert replay["replayed"] is True and replay["receipt"]["digest"] == digest


def test_a_file_field_sent_inside_answer_is_refused_with_where_it_belongs(csv_box):
    box = csv_box()
    put(box, "effects.csv", GOOD_CSV)
    problem = first_problem(box.check_submission({"answer": {"effects": {n: 0 for n in NAMES}}}))
    assert problem["field"] == "effects"
    assert problem["rule"] == "handed in as the file submission/effects.csv, not inside `answer`"


def test_a_missing_file_says_which_file_to_write(csv_box):
    box = csv_box()
    problem = first_problem(box.submit({"answer": {}}))
    assert problem["rule"] == "required, and missing: write the file submission/effects.csv"
    assert problem["got"] == "no such file"


def test_links_and_other_non_regular_files_are_refused(csv_box, tmp_path):
    box = csv_box()
    outside = tmp_path / "outside.csv"
    outside.write_text(GOOD_CSV)
    link = box.submission_dir / "effects.csv"
    link.symlink_to(outside)
    assert first_problem(box.check_submission({"answer": {}}))["rule"] == "a regular file, not a symbolic link"
    link.unlink()
    os.link(outside, link)
    assert first_problem(box.check_submission({"answer": {}}))["got"] == "a hard link"
    link.unlink()
    link.mkdir()
    assert first_problem(box.check_submission({"answer": {}}))["rule"] == "a regular file"
    link.rmdir()
    os.mkfifo(link)
    assert first_problem(box.check_submission({"answer": {}}))["got"] == "not a regular file"


def test_a_submission_folder_that_is_a_link_is_refused(csv_box, tmp_path):
    box = csv_box()
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "effects.csv").write_text(GOOD_CSV)
    box.submission_dir.rmdir()
    box.submission_dir.symlink_to(elsewhere, target_is_directory=True)
    problem = first_problem(box.check_submission({"answer": {}}))
    assert problem["rule"] == "submission/ must be a folder in your working folder, not a link"


def test_files_not_declared_are_never_read(csv_box):
    box = csv_box()
    put(box, "effects.csv", GOOD_CSV)
    put(box, "notes.txt", "scratch")
    (box.submission_dir / "sub").mkdir()
    assert box.check_submission({"answer": {}}).content["ok"]


def test_a_file_over_its_cap_is_refused(csv_box):
    field = {"type": "file", "max_mib": 0.001, "description": "A small file."}
    box = csv_box(field)
    put(box, "effects", b"x" * 2000)
    problem = first_problem(box.check_submission({"answer": {}}))
    assert problem["rule"] == "a file of at most 0.001 MiB" and problem["got"].startswith("more than")


def test_all_files_together_stay_under_the_answer_cap(csv_box):
    big = {"type": "file", "max_mib": 40, "description": "A large file."}
    box = csv_box(big, second={**big})
    for name in ("effects", "second"):
        with open(box.submission_dir / name, "wb") as f:
            f.truncate(33 * 1024 * 1024)
    problem = first_problem(box.check_submission({"answer": {}}))
    assert problem["rule"] == "all files of the answer together at most 64 MiB"


def test_gzip_files_are_read_and_a_bomb_or_bad_data_is_refused(csv_box):
    box = csv_box({**EFFECTS, "file": "effects.csv.gz"})
    put(box, "effects.csv.gz", gzip.compress(GOOD_CSV.encode()))
    assert box.check_submission({"answer": {}}).content["ok"]
    put(box, "effects.csv.gz", gzip.compress(b"\0" * (65 * 1024 * 1024)))
    assert first_problem(box.check_submission({"answer": {}}))["rule"] == "at most 64 MiB after decompression"
    put(box, "effects.csv.gz", GOOD_CSV)
    assert first_problem(box.check_submission({"answer": {}}))["got"] == "data that is not gzip"


def test_npy_arrays_are_read_and_pickles_or_wrong_shapes_refused(csv_box):
    box = csv_box({**EFFECTS, "file": "effects.npy"})
    buf = io.BytesIO()
    np.save(buf, np.array([0.5] * 5 + [-0.25] * 5))
    put(box, "effects.npy", buf.getvalue())
    assert box.check_submission({"answer": {}}).content["ok"]
    buf = io.BytesIO()
    np.save(buf, np.array([{"a": 1}] * 10, dtype=object), allow_pickle=True)
    put(box, "effects.npy", buf.getvalue())
    assert first_problem(box.check_submission({"answer": {}}))["got"] == "pickled objects"
    buf = io.BytesIO()
    np.save(buf, np.zeros((2, 5)))
    put(box, "effects.npy", buf.getvalue())
    problem = first_problem(box.check_submission({"answer": {}}))
    assert problem["rule"] == "a NumPy .npy array of numbers with the shape (10)" and problem["got"] == "shape (2, 5)"


def test_csv_header_rows_and_near_misses(csv_box):
    box = csv_box()
    put(box, "effects.csv", GOOD_CSV.replace("nutrients,effects", "nutrient,effect"))
    problem = first_problem(box.check_submission({"answer": {}}))
    assert problem["rule"] == "a CSV file whose first line is the header nutrients,effects"
    put(box, "effects.csv", GOOD_CSV.replace("nutrients,effects", "Nutrients,EFFECTS").replace("\n", "\r\n"))
    content = box.check_submission({"answer": {}}).content
    assert content["ok"]
    assert any("another case" in n for n in content["notes"]) and any("Windows" in n for n in content["notes"])
    put(box, "effects.csv", GOOD_CSV + "A,0.1\n")
    assert first_problem(box.check_submission({"answer": {}}))["got"] == "line 12 repeats A"
    put(box, "effects.csv", GOOD_CSV.replace("A,0.5", "A,lots"))
    problem = first_problem(box.check_submission({"answer": {}}))
    assert problem["field"] == "effects[A]" and problem["got"] == "lots"
    put(box, "effects.csv", "\n".join(GOOD_CSV.splitlines()[:-1]) + "\n")
    assert "J" in first_problem(box.check_submission({"answer": {}}))["got"]
    put(box, "effects.csv", b"\xff\xfe nutrients")
    assert first_problem(box.check_submission({"answer": {}}))["rule"] == "text in UTF-8"


TABLE = {"type": "table", "file": "rows.csv", "max_rows": 3,
         "columns": {"nutrient": {"type": "choice", "from": "public:nutrients"},
                     "effect": {"type": "number", "min": -1, "max": 1},
                     "why": {"type": "text", "max_chars": 20}},
         "description": "Rows you choose."}


def test_a_table_is_read_into_typed_rows_and_each_rule_is_checked(csv_box):
    box = csv_box(EFFECTS, table=TABLE)
    put(box, "effects.csv", GOOD_CSV)
    put(box, "rows.csv", "nutrient,effect,why\nA,0.5,fast\nB,-1,slow\n")
    assert box.check_submission({"answer": {}}).content["ok"]
    put(box, "rows.csv", "nutrient,effect,why\nZ,0.5,fast\n")
    assert first_problem(box.check_submission({"answer": {}}))["rule"] == \
        "the column nutrient holds one item of the list `nutrients`"
    put(box, "rows.csv", "nutrient,effect,why\nA,2,fast\n")
    assert first_problem(box.check_submission({"answer": {}}))["field"] == "table[row 1].effect"
    put(box, "rows.csv", "nutrient,effect,why\n" + "A,0,x\n" * 4)
    assert first_problem(box.check_submission({"answer": {}}))["rule"] == "at most 3 rows"
    put(box, "rows.csv", "nutrient,effect\nA,0\n")
    assert first_problem(box.check_submission({"answer": {}}))["rule"].startswith("a CSV file whose first line")
    put(box, "rows.csv", "nutrient,effect,why\nA,0.5,fast\n")
    box.submit({"answer": {}})
    assert box.locked_submission()["table"] == [{"nutrient": "A", "effect": Decimal("0.5"), "why": "fast"}]


FILE_FIELD = {"type": "file", "suffix": ".pdb", "description": "A structure."}
READS_FILE = """
import os
def oracle(request, hidden, context):
    return {"growth": 3}
def evaluate(hidden, submission, context):
    f = submission["structure"]
    with open(f["path"], "rb") as handle:
        data = handle.read()
    writable = os.access(f["path"], os.W_OK)
    return {"effect_error": float(len(data) == f["bytes"] and f["name"] == "structure.pdb" and len(f["sha256"]) == 64
                                  and not writable)}
"""
VALIDATES_FILE = """
def validate_submission(submission, public, history):
    with open(submission["structure"]["path"]) as f:
        return [] if f.read().startswith("ATOM") else ["The structure has no ATOM line."]
"""


@pytest.mark.parametrize("backend", ["inline", "worker"])
def test_a_file_field_reaches_creator_code_as_a_read_only_copy(nutrient_box, backend):
    box = nutrient_box(READS_FILE, public_py=VALIDATES_FILE, backend=backend,
                       config={"final_submission": {"fields": {"structure": FILE_FIELD}}})
    put(box, "structure.pdb", "HETATM\n")
    problem = first_problem(box.check_submission({"answer": {}}))
    assert problem["rule"] == "The structure has no ATOM line."
    put(box, "structure.pdb", "ATOM 1\nATOM 2\n")
    result = box.submit({"answer": {}}).content
    assert result["receipt"]["fields"] == {"structure": "submission/structure.pdb, 14 bytes"}
    assert box.locked_submission()["structure"]["file"] == "structure.pdb"
    assert box.evaluate()["results"]["effect_error"]["value"] == 1.0


def test_run_end_collection_takes_the_files_as_they_stand(csv_box):
    box = csv_box()
    put(box, "effects.csv", GOOD_CSV)
    box.close("time_limit")
    entry = box.run_record()["outcome"]["submission"]["final"]
    assert entry["source"] == "platform_collected" and entry["collected_by"] == "folder_snapshot"
    assert entry["validity"] == "valid" and entry["files"][0]["name"] == "effects.csv"
    assert box.locked_submission()["effects"]["A"] == Decimal("0.5")


def test_run_end_with_no_file_and_no_check_has_nothing_to_collect(csv_box):
    box = csv_box()
    box.close("time_limit")
    assert box.run_record()["outcome"]["submission"]["final"]["source"] == "none"


def test_stage_answer_writes_what_the_agent_would_and_reads_back_the_same(csv_box):
    box = csv_box(EFFECTS, table=TABLE)
    answer = {"effects": {n: 0.5 for n in NAMES}, "table": [{"nutrient": "C", "effect": -0.5, "why": "x"}]}
    assert box.stage_answer(answer) == {}
    assert (box.submission_dir / "effects.csv").read_text().startswith("nutrients,effects\nA,0.5\n")
    assert box.submit({"answer": box.stage_answer(answer)}).content["locked"]
    assert box.locked_submission()["table"] == [{"nutrient": "C", "effect": Decimal("-0.5"), "why": "x"}]


@pytest.mark.parametrize("name,value", [
    ("m.jsonl", [["A"], ["B", "C"]]), ("m.json", [["A"], ["B", "C"]]), ("m.txt", ["ABC", "DEF"]),
])
def test_each_set_format_round_trips(csv_box, name, value):
    field = {"type": "set", "file": name, "description": "Members.",
             "item": {"type": "array"} if not name.endswith(".txt") else {"type": "string"}}
    box = csv_box(EFFECTS, members=field)
    staged = box.stage_answer({"effects": {n: 0 for n in NAMES}, "members": value})
    assert box.submit({"answer": staged}).content["locked"]
    assert box.locked_submission()["members"] == sorted(value, key=lambda v: json.dumps(v, separators=(",", ":")))


def test_writers_refuse_what_a_format_cannot_express(csv_box):
    box = csv_box({**EFFECTS, "file": "effects.npy"})
    with pytest.raises(formats.Unwritable):
        box.stage_answer({"effects": {n: "x" for n in NAMES}})
