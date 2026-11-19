import json

import pytest

from broadbox.config import read_sandbox


@pytest.fixture
def write_sandbox(tmp_path):
    """Write a sandbox folder with this sandbox.json (a dict, or text as is) and read it."""
    counter = [0]

    def write(content):
        counter[0] += 1
        folder = tmp_path / f"sandbox{counter[0]}"
        folder.mkdir()
        text = content if isinstance(content, str) else json.dumps(content)
        (folder / "sandbox.json").write_text(text, encoding="utf-8")
        return read_sandbox(folder)

    return write
