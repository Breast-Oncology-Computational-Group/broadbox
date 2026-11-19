import pytest
from mcp_helpers import RECORDED

from broadbox.mcp_server import HttpServer, RunTable
from broadbox.server import ManualClock, open_run
from broadbox.text import RunLimits


@pytest.fixture
def clock():
    return ManualClock()


@pytest.fixture
def open_box(tmp_path, clock):
    """Open a run (inline backend, a clock that moves only when told, 180 minutes). Shut down after the test."""
    opened = []

    def make(sandbox=RECORDED, **options):
        options.setdefault("run_dir", tmp_path / f"run{len(opened) + 1}")
        options.setdefault("backend", "inline")
        options.setdefault("clock", clock)
        options.setdefault("limits", RunLimits(run_minutes=180))
        box = open_run(sandbox, **options)
        opened.append(box)
        return box

    yield make
    for box in opened:
        try:
            box.shutdown()
        except Exception:  # noqa: BLE001
            pass


@pytest.fixture
def lab():
    """`lab` over real HTTP on a free local port, with an empty run table."""
    runs = RunTable()
    server = HttpServer(runs).start()
    yield server
    server.stop()
