"""`limits.run_minutes` (built 2026-11-26 for physim, decision D23): a variant asks for its run's wall-clock
minutes; `serve` uses that value unless `--minutes` names one, and the agent is told the value that applies."""

import json
import shutil

from mcp_helpers import RECORDED

from broadbox.mcp_server import serving


def _asking_for(minutes, tmp_path):
    folder = tmp_path / "sandbox"
    shutil.copytree(RECORDED, folder, ignore=shutil.ignore_patterns("runs", ".broadbox"))
    data = json.loads((folder / "sandbox.json").read_text())
    data["limits"] = {"run_minutes": minutes}
    (folder / "sandbox.json").write_text(json.dumps(data))
    return folder


def _served_minutes(folder, tmp_path, name, **kw):
    served = serving.start_run(folder, runs_dir=tmp_path / name / "runs", agent_dir=tmp_path / name / "agent",
                               backend="inline", **kw)
    try:
        return served.box.status({}).content["time"]["left_min"], served.opening_path.read_text()
    finally:
        served.box.shutdown()
        served.runtime.close()


def test_serve_gives_a_run_the_minutes_its_sandbox_asks_for(tmp_path):
    folder = _asking_for(1440, tmp_path)
    left, opening = _served_minutes(folder, tmp_path, "declared")
    assert left == 1440 and "1440 minutes of wall-clock time" in opening


def test_the_command_line_overrides_the_sandbox_and_a_sandbox_that_asks_nothing_gets_the_default(tmp_path):
    left, opening = _served_minutes(_asking_for(1440, tmp_path), tmp_path, "override", run_minutes=30)
    assert left == 30 and "30 minutes of wall-clock time" in opening
    left, _ = _served_minutes(RECORDED, tmp_path, "default")
    assert left == serving.DEFAULT_RUN_MINUTES
