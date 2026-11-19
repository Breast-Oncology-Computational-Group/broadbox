import json

import pytest

from broadbox import private_file
from broadbox.runtime import Fault, PrivateFileError, open_runtime

PROBE = """
from broadbox import private_file

def _try(name):
    try:
        private_file(name)
        return "open"
    except Exception as e:
        return type(e).__name__

def oracle(request, hidden, context):
    return {"growth": 1, "seen": {n: _try(n) for n in request["names"]}}

def evaluate(hidden, submission, context):
    seen = {n: _try(n) for n in submission["effects"]}
    return {"effect_error": float(sum(v == "open" for v in seen.values()))}
"""

HELD_OUT_CONFIG = {"held_out": {"challenge": {"mode": "listed", "kind": "new_condition",
                                              "cases": "private:cases.json", "same_case": ["nutrients"]}}}
CASES = [{"input": {"nutrients": ["J"]}, "truth": 1}, {"input": {"nutrients": ["I"]}, "truth": "private:t/i.json"}]


@pytest.fixture
def probe(make_sandbox):
    folder = make_sandbox(PROBE, config=HELD_OUT_CONFIG,
                          private={"cases.json": CASES, "t/i.json": {"v": 1}, "data.csv": "a\n1\n"})
    return folder


@pytest.mark.parametrize("backend", ["inline", "worker"])
def test_private_file_in_experiment_mode_opens_data_and_closes_held_out_truth_and_reference(probe, backend):
    rt = open_runtime(probe, backend=backend)
    try:
        world = rt.build_world()
        seen = rt.oracle(world, {"names": ["data.csv", "world.json", "cases.json", "t/i.json",
                                           "reference.json", "../sandbox.json"]}).report["seen"]
    finally:
        rt.close()
    assert seen == {"data.csv": "open", "world.json": "open", "cases.json": "PrivateFileError",
                    "t/i.json": "PrivateFileError", "reference.json": "PrivateFileError",
                    "../sandbox.json": "PrivateFileError"}


@pytest.mark.parametrize("backend", ["inline", "worker"])
def test_private_file_in_evaluate_opens_held_out_and_reference(probe, backend):
    rt = open_runtime(probe, backend=backend)
    try:
        world = rt.build_world()
        out = rt.evaluate(world, {"effects": ["cases.json", "t/i.json", "reference.json"]})
    finally:
        rt.close()
    assert out.results["effect_error"].value == 3.0


@pytest.mark.parametrize("backend", ["inline", "worker"])
def test_private_file_raises_inside_a_public_only_function(make_sandbox, backend):
    folder = make_sandbox(public_py="""
        from broadbox import private_file
        def validate_request(request, public, history, notes=None):
            private_file("world.json")
            return []
    """)
    rt = open_runtime(folder, backend=backend)
    try:
        out = rt.validate_request({"nutrients": []}, rt.public(rt.build_world()))
    finally:
        rt.close()
    assert isinstance(out, Fault) and "PrivateFileError" in out.detail


def test_private_file_raises_when_public_py_reads_it_at_import(make_sandbox):
    folder = make_sandbox(public_py="from broadbox import private_file\nPATH = private_file('world.json')\n")
    rt = open_runtime(folder)
    assert any(p.path == "public.py" and "PrivateFileError" in p.message for p in rt.problems)


def test_private_file_works_at_import_of_sandbox_py(make_sandbox):
    folder = make_sandbox("""
        import json
        from broadbox import private_file
        WORLD = json.load(open(private_file("world.json")))
        def oracle(request, hidden, context):
            return {"growth": 3 + sum(WORLD["effects"][n] for n in request["nutrients"])}
        def evaluate(hidden, submission, context):
            return {"effect_error": 0.0}
    """)
    rt = open_runtime(folder)
    assert rt.problems == []
    assert rt.oracle(rt.build_world(), {"nutrients": ["A"]}).report == {"growth": 4}


def test_private_file_outside_any_call_raises():
    with pytest.raises(PrivateFileError):
        private_file("world.json")


def test_held_out_files_listed_by_a_set_never_reach_the_public_description(probe):
    world = open_runtime(probe).build_world()
    text = json.dumps(world.public, default=str)
    assert "truth" not in text and "private:t/i.json" not in text
    assert world.public["challenge"] == [["I"], ["J"]]  # one field per input: the list holds its values
