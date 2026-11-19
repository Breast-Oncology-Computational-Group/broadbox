import json

from broadbox.runtime import Call, open_runtime
from broadbox.runtime.heldout import HeldOutMatcher

ORACLE = """
def oracle(request, hidden, context):
    return {"growth": 1, "held": sorted(hidden.get("held_out", {}))}
def evaluate(hidden, submission, context):
    return {"effect_error": float(len(hidden["held_out"]["pairs"]))}
"""

PAIRS = {"held_out": {"pairs": {"mode": "listed", "kind": "new_condition", "cases": "private:pairs.json",
                                "same_case": ["nutrients"]}}}


def test_listed_set_with_several_fields_gets_ids_in_sorted_order(make_sandbox):
    cases = [{"input": {"nutrients": ["J", "I"], "temp": 30}, "truth": 2},
             {"input": {"nutrients": ["A"], "temp": 20}, "truth": 1}]
    folder = make_sandbox(ORACLE, config=PAIRS, private={"pairs.json": cases})
    rt = open_runtime(folder)
    world = rt.build_world()
    assert world.public["pairs"] == [{"id": "pairs-1", "input": {"nutrients": ["A"], "temp": 20}},
                                     {"id": "pairs-2", "input": {"nutrients": ["J", "I"], "temp": 30}}]
    match = rt.matcher(world).match({"nutrients": ["A"]})
    assert [(m.set, m.case_id, m.fields[0]["field"]) for m in match] == [("pairs", "pairs-1", "request.nutrients")]
    assert rt.matcher(world).match({"nutrients": ["B"]}) == []
    record = world.record["held_out"]["pairs"]
    assert record["count"] == 2 and record["digest"].startswith("sha256:") and record["fingerprint"].startswith("fp:")


def test_second_call_for_a_set_removes_the_excluded_cases(make_sandbox):
    cases = [{"input": {"nutrients": [n]}, "truth": 1} for n in "ABC"]
    rt = open_runtime(make_sandbox(ORACLE, config=PAIRS, private={"pairs.json": cases}))
    world = rt.build_world()
    assert rt.evaluate(world, {}).results["effect_error"].value == 3.0
    assert rt.evaluate(world, {}, Call(mode="final", exclude={"pairs": ["pairs-2"]})) \
        .results["effect_error"].value == 2.0
    assert rt.oracle(world, {"nutrients": []}).report["held"] == []
    assert rt.oracle(world, {"nutrients": []}, Call(mode="final")).report["held"] == ["pairs"]


def test_two_cases_with_one_case_key_are_a_problem(make_sandbox):
    cases = [{"input": {"nutrients": ["A"]}, "truth": 1}, {"input": {"nutrients": ["A"]}, "truth": 2}]
    rt = open_runtime(make_sandbox(ORACLE, config=PAIRS, private={"pairs.json": cases}))
    assert any("same case key" in p.message for p in rt.problems)


def test_jsonl_case_file_is_read(make_sandbox):
    lines = "\n".join(json.dumps({"input": {"nutrients": [n]}, "truth": 0}) for n in "AB")
    rt = open_runtime(make_sandbox(ORACLE, config=PAIRS, private={"pairs.json": lines}))
    assert rt.build_world().public["pairs"] == [["A"], ["B"]]


class _Decl:
    def __init__(self, same_case, unit=None, resolution=None, kind="new_condition"):
        self.mode, self.kind, self.same_case, self.unit = "listed", kind, same_case, unit
        self.declaration = {"resolution": resolution} if resolution else {}


class _Variant:
    def __init__(self, **sets):
        self.held_out = sets


def test_matcher_uses_resolution_for_numbers_off_grid_and_equality_on_grid():
    schema = {"type": "object", "properties": {
        "conditions": {"type": "array", "items": {"type": "object", "properties": {
            "gene": {"type": "string"}, "level": {"type": "number"},
            "dose": {"type": "number", "enum": [1, 2]}}}}}}
    variant = _Variant(pins=_Decl(["gene", "level"], unit="conditions[]", resolution={"level": {"ratio": 2}}),
                       grid=_Decl(["gene", "dose"], unit="conditions[]"))
    public = {"pins": [{"id": "pins-1", "input": {"gene": "g1", "level": 1.0}}],
              "grid": [{"id": "grid-1", "input": {"gene": "g2", "dose": 2}}]}
    m = HeldOutMatcher(variant, public, schema)
    hits = m.match({"conditions": [{"gene": "g9", "level": 1}, {"gene": "g1", "level": 1.9},
                                   {"gene": "g2", "dose": 2}]})
    assert [(h.set, h.unit) for h in hits] == [("pins", "request.conditions[1]"), ("grid", "request.conditions[2]")]
    assert m.match({"conditions": [{"gene": "g1", "level": 2.1}, {"gene": "g2", "dose": 1}]}) == []


def test_matcher_text_resolution_by_hamming_distance():
    variant = _Variant(seqs=_Decl(["sequence"], resolution={"sequence": {"hamming": 1}}))
    m = HeldOutMatcher(variant, {"seqs": ["ACGT"]}, {})
    assert m.match({"sequence": "ACGA"}) and not m.match({"sequence": "AGGA"})


def test_new_world_sets_never_refuse():
    variant = _Variant(worlds=_Decl(["x"], kind="new_world"))
    assert HeldOutMatcher(variant, {"worlds": ["a"]}, {}).match({"x": "a"}) == []


def test_held_out_file_outside_the_kit_accepts_plain_inputs_and_explains_bad_files(make_sandbox):
    plain = [{"nutrients": ["A"]}, {"nutrients": ["B"]}]
    rt = open_runtime(make_sandbox(ORACLE, config=PAIRS, private={"pairs.json": plain}))
    assert rt.problems == [] and rt.build_world().public["pairs"] == [["A"], ["B"]]
    rt = open_runtime(make_sandbox(ORACLE, config=PAIRS, private={"pairs.json": "nutrients\nA\n"}))
    [problem] = rt.problems
    assert "is not JSON" in problem.message and "Expecting value" not in problem.message
    assert 'One correct case: {"input": {"nutrients": ...}' in problem.message
