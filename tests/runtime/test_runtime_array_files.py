"""Frozen numpy arrays across the boundary (contract 8.7): `wire.ArrayFile`, `Call.files_dir`, and what `evaluate`
and a final-mode `oracle` receive with the `inline` and `worker` backends."""

import hashlib
import io

import numpy as np
import pytest

from broadbox.runtime import Call, Fault, open_runtime, wire

SANDBOX = """
import numpy as np

def oracle(request, hidden, context):
    array = request.get("trajectory")
    return {"growth": int(array.sum()) if isinstance(array, np.ndarray) else -1}

def evaluate(hidden, submission, context):
    array = submission["effects"]["A"]
    if not isinstance(array, np.ndarray):
        return {"effect_error": -1.0, "per_case": {"received": array}}
    try:
        array[0] = 0
        wrote = True
    except ValueError:
        wrote = False
    return {"effect_error": float(array.mean()), "per_case": {
        "memmap": isinstance(array, np.memmap), "writeable": bool(array.flags.writeable), "wrote": wrote,
        "shape": list(array.shape), "dtype": str(array.dtype), "filename": array.filename}}
"""

BACKENDS = ["inline", "worker"]


def freeze(array, folder, *, allow_pickle=False):
    """Save `array` as `<sha256 hex of its bytes>.npy` in `folder`, as the executor does."""
    folder.mkdir(parents=True, exist_ok=True)
    buffer = io.BytesIO()
    np.save(buffer, array, allow_pickle=allow_pickle)
    data = buffer.getvalue()
    name = hashlib.sha256(data).hexdigest() + ".npy"
    (folder / name).write_bytes(data)
    return name


@pytest.fixture
def runtime(make_sandbox):
    opened = []

    def open_(backend):
        rt = open_runtime(make_sandbox(SANDBOX), backend=backend)
        opened.append(rt)
        return rt, rt.build_world()

    yield open_
    for rt in opened:
        rt.close()


def test_array_file_travels_as_its_name_and_is_left_as_it_is_without_a_files_folder():
    name = "a" * 64 + ".npy"
    marker = wire.to_plain({"x": [wire.ArrayFile(name)]})
    assert marker == {"x": [{"__broadbox_array_file__": {"name": name}}]}
    assert wire.restore(wire.through_wire(marker)) == marker


def test_call_carries_its_files_folder(tmp_path):
    call = Call(mode="final", files_dir=tmp_path)
    assert call.to_dict()["files_dir"] == str(tmp_path)
    assert Call.from_dict(call.to_dict()).files_dir == str(tmp_path)
    assert Call().to_dict()["files_dir"] is None and Call.from_dict({}).files_dir is None


@pytest.mark.parametrize("backend", BACKENDS)
def test_evaluate_receives_a_read_only_memory_mapped_array_and_computes_on_it(runtime, tmp_path, backend):
    rt, world = runtime(backend)
    files = tmp_path / "frozen"
    array = np.linspace(0.0, 1.0, 1001)
    name = freeze(array, files)
    out = rt.evaluate(world, {"effects": {"A": wire.ArrayFile(name)}}, Call(mode="final", files_dir=str(files)))
    result = out.results["effect_error"]
    assert result.status == "scored" and result.value == pytest.approx(0.5)
    assert out.per_case == {"memmap": True, "writeable": False, "wrote": False, "shape": [1001],
                            "dtype": "float64", "filename": str((files / name).resolve())}
    assert np.array_equal(np.load(files / name), array)


@pytest.mark.parametrize("backend", BACKENDS)
def test_final_mode_oracle_receives_the_array_and_experiment_mode_ignores_the_files_folder(runtime, tmp_path,
                                                                                         backend):
    rt, world = runtime(backend)
    files = tmp_path / "frozen"
    request = {"nutrients": [], "trajectory": wire.ArrayFile(freeze(np.arange(10), files))}
    assert rt.oracle(world, request, Call(mode="final", files_dir=str(files))).report == {"growth": 45}
    assert rt.oracle(world, request, Call(files_dir=str(files))).report == {"growth": -1}


@pytest.mark.parametrize("backend", BACKENDS)
def test_without_a_files_folder_creator_code_receives_the_marker(runtime, tmp_path, backend):
    rt, world = runtime(backend)
    name = freeze(np.ones(3), tmp_path / "frozen")
    out = rt.evaluate(world, {"effects": {"A": wire.ArrayFile(name)}})
    assert out.per_case == {"received": {"__broadbox_array_file__": {"name": name}}}


def _bad_names(tmp_path):
    """Names that would reach a real `.npy` file outside the folder, or a file inside a subfolder, if they were
    joined to the folder's path."""
    files = tmp_path / "frozen"
    outside = freeze(np.ones(3), tmp_path / "outside")
    inside = freeze(np.ones(3), files / "sub")
    freeze(np.ones(3), files)
    return files, {
        "dot-dot": f"../outside/{outside}",
        "slash": f"sub/{inside}",
        "absolute": str(tmp_path / "outside" / outside),
        "upper case": inside.upper().replace(".NPY", ".npy"),
        "trailing newline": inside + "\n",
        "not text": 7,
    }


@pytest.mark.parametrize("backend", BACKENDS)
def test_an_array_file_whose_name_is_not_a_digest_is_a_bad_call_and_nothing_is_opened(runtime, tmp_path, backend):
    rt, world = runtime(backend)
    files, names = _bad_names(tmp_path)
    call = Call(mode="final", files_dir=str(files))
    for label, name in names.items():
        out = rt.evaluate(world, {"effects": {"A": wire.ArrayFile(name)}}, call)
        assert isinstance(out, Fault) and out.reason == "bad_return", label
        assert "sha256 hex" in out.detail, label


@pytest.mark.parametrize("backend", BACKENDS)
def test_a_marker_written_as_data_reaches_creator_code_as_data(runtime, tmp_path, backend):
    # A value an agent wrote can never be read as a marker: nothing is opened, whatever the name.
    rt, world = runtime(backend)
    files, names = _bad_names(tmp_path)
    for label, name in names.items():
        raw = {"__broadbox_array_file__": {"name": name}}
        out = rt.evaluate(world, {"effects": {"A": raw}}, Call(mode="final", files_dir=str(files)))
        assert out.per_case == {"received": raw}, label


def test_an_array_file_with_a_bad_name_is_refused_on_the_host_before_any_call(runtime, tmp_path):
    rt, world = runtime("inline")
    files, names = _bad_names(tmp_path)
    for label in ("dot-dot", "slash"):
        out = rt.evaluate(world, {"effects": {"A": wire.ArrayFile(names[label])}},
                          Call(mode="final", files_dir=str(files)))
        assert isinstance(out, Fault) and out.reason == "bad_return" and "sha256 hex" in out.detail, label


@pytest.mark.parametrize("backend", BACKENDS)
def test_a_missing_or_pickled_array_file_is_a_bad_call(runtime, tmp_path, backend):
    rt, world = runtime(backend)
    files = tmp_path / "frozen"
    pickled = freeze(np.array([{"a": 1}], dtype=object), files, allow_pickle=True)
    call = Call(mode="final", files_dir=str(files))
    for name, said in ((pickled, "cannot be opened"), ("0" * 64 + ".npy", "cannot be opened")):
        out = rt.evaluate(world, {"effects": {"A": wire.ArrayFile(name)}}, call)
        assert isinstance(out, Fault) and out.reason == "bad_return" and said in out.detail, name
