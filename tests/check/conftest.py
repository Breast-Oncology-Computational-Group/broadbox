"""Fixtures for the tests of `broadbox check`. The helpers are in `check_helpers.py`."""

from __future__ import annotations

from pathlib import Path

import pytest
from check_helpers import copy_sandbox


@pytest.fixture
def sandbox(tmp_path):
    """`sandbox("gene-network")` returns the path of a fresh temporary copy of an example or a fixture."""

    def make(name: str) -> Path:
        return copy_sandbox(name, tmp_path)

    return make
