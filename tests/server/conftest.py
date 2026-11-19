import json
import shutil
import textwrap

import pytest
from server_helpers import NUTRIENT_FIXED, RECORDED

from broadbox.server import ManualClock, open_run
from broadbox.text import RunLimits


@pytest.fixture
def clock():
    return ManualClock()


@pytest.fixture
def open_box(tmp_path, clock):
    """Open a run on a sandbox folder (or an open runtime) with the inline backend, a clock that only moves
    when told to, and a limit of 180 minutes. Every box server is shut down after the test."""
    opened, counter = [], [0]

    def make(sandbox=RECORDED, **options):
        counter[0] += 1
        options.setdefault("run_dir", tmp_path / f"run{counter[0]}")
        options.setdefault("backend", "inline")
        options.setdefault("clock", clock)
        options.setdefault("limits", RunLimits(run_minutes=180))
        server = open_run(sandbox, **options)
        opened.append(server)
        return server

    yield make
    for server in opened:
        try:
            server.shutdown()
        except Exception:  # noqa: BLE001
            pass


@pytest.fixture
def make_sandbox(tmp_path):
    """A copy of a sandbox folder with `sandbox.py` (and optionally `public.py`, entries of `sandbox.json` and
    private files) replaced. By default the fixed nutrient fixture."""
    counter = [0]

    def make(sandbox_py=None, *, public_py=None, config=None, private=None, files=None, base=NUTRIENT_FIXED,
             drop=()):
        counter[0] += 1
        folder = tmp_path / f"sandbox{counter[0]}"
        shutil.copytree(base, folder, ignore=shutil.ignore_patterns("__pycache__"))
        if sandbox_py is not None:
            (folder / "sandbox.py").write_text(textwrap.dedent(sandbox_py), encoding="utf-8")
        if public_py is not None:
            (folder / "public.py").write_text(textwrap.dedent(public_py), encoding="utf-8")
        if config or drop:
            data = json.loads((folder / "sandbox.json").read_text())
            for key in drop:
                data.pop(key, None)
            for key, value in (config or {}).items():
                if isinstance(value, dict) and isinstance(data.get(key), dict) and key in ("experiment", "oracle"):
                    data[key] = {**data[key], **value}
                else:
                    data[key] = value
            (folder / "sandbox.json").write_text(json.dumps(data), encoding="utf-8")
        for rel, content in {**(private and {f"private/{k}": v for k, v in private.items()} or {}),
                             **(files or {})}.items():
            path = folder / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content if isinstance(content, str) else json.dumps(content), encoding="utf-8")
        return folder

    return make


@pytest.fixture
def nutrient_box(open_box, make_sandbox):
    """A run on the fixed nutrient world (budget 8) with the first notebook entry already written."""
    def make(sandbox_py=None, **options):
        sandbox_options = {k: options.pop(k) for k in ("public_py", "config", "private", "files") if k in options}
        folder = make_sandbox(sandbox_py, **sandbox_options) if (sandbox_py or sandbox_options) else NUTRIENT_FIXED
        server = open_box(folder, **options)
        assert server.write_notebook({"entry": "Working theory: each nutrient adds or removes a fixed amount."}).content["ok"]
        return server

    return make


@pytest.fixture
def recorded_box(open_box):
    """A run on the recorded example (budget 60) with the first notebook entry already written."""
    def make(**options):
        server = open_box(RECORDED, **options)
        assert server.write_notebook({"entry": "Working theory: compounds of one class share a curve."}).content["ok"]
        return server

    return make
