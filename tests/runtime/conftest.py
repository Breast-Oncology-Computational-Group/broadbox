import json
import shutil
import textwrap

import pytest
from runtime_paths import NUTRIENT_FIXED


@pytest.fixture
def make_sandbox(tmp_path):
    """A copy of the fixed nutrient fixture with `sandbox.py` (and optionally `public.py`, settings changes and
    private files) replaced."""
    counter = [0]

    def make(sandbox_py=None, *, public_py=None, config=None, private=None, base=NUTRIENT_FIXED):
        counter[0] += 1
        folder = tmp_path / f"box{counter[0]}"
        shutil.copytree(base, folder, ignore=shutil.ignore_patterns("strategies", "__pycache__"))
        if sandbox_py is not None:
            (folder / "sandbox.py").write_text(textwrap.dedent(sandbox_py), encoding="utf-8")
        if public_py is not None:
            (folder / "public.py").write_text(textwrap.dedent(public_py), encoding="utf-8")
        if config:
            data = json.loads((folder / "sandbox.json").read_text())
            data.update(config)
            (folder / "sandbox.json").write_text(json.dumps(data), encoding="utf-8")
        for rel, content in (private or {}).items():
            path = folder / "private" / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content if isinstance(content, str) else json.dumps(content), encoding="utf-8")
        return folder

    return make
