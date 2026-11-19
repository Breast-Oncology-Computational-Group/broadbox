"""`lab` over stdio, through the SDK's own client launching a server process: a process that owns its run, and
the stdio bridge (`broadbox call --bridge`), which forwards to a served box with the run credential."""

import json
import os
import sys
import textwrap
from pathlib import Path

import anyio
import pytest
from mcp import Client, StdioServerParameters
from mcp_helpers import EXPERIMENT, FINAL, RECORDED, THEORY, answer, call, without_time

BROADBOX = Path(sys.executable).with_name("broadbox")


def _play(params, steps):
    async def main():
        async with Client(params, mode="legacy") as client:
            names = [t.name for t in (await client.list_tools()).tools]
            info = client.session.server_info
            return names, info, [await call(client, name, arguments) for name, arguments in steps]
    return anyio.run(main)


def test_a_process_that_owns_its_run_serves_it_over_stdio(tmp_path, open_box):
    script = tmp_path / "serve_one_run.py"
    script.write_text(textwrap.dedent(f"""
        import anyio
        from broadbox.server import open_run
        from broadbox.mcp_server import serve_stdio
        box = open_run({str(RECORDED)!r}, run_dir={str(tmp_path / "stdio-run")!r}, backend="inline")
        try:
            anyio.run(serve_stdio, box)
        finally:
            box.shutdown()
    """))
    steps = [("write_notebook", THEORY), ("run_experiment", EXPERIMENT), ("status", "not an object"),
             ("describe", {"section": 5})]
    names, info, results = _play(StdioServerParameters(command=sys.executable, args=[str(script)]), steps)
    assert info.name == "lab" and len(names) == 6
    plain_box = open_box()
    for (name, arguments), (content, is_error, result) in zip(steps, results):
        direct = getattr(plain_box, name)(arguments)
        assert is_error is direct.is_error and result.structured_content is None
        assert without_time(content)["ok"] == direct.content["ok"]
    assert results[1][0]["experiment"] == 1
    assert [r[1] for r in results] == [False, False, True, True]
    log = (tmp_path / "stdio-run" / "lab" / "experiments.jsonl").read_text().splitlines()
    assert json.loads(log[0])["request"] == EXPERIMENT["request"]


def _bridge(url, credential):
    env = {**os.environ, "BROADBOX_URL": url}
    env.pop("BROADBOX_CREDENTIAL", None)
    if credential:
        env["BROADBOX_CREDENTIAL"] = credential
    return StdioServerParameters(command=str(BROADBOX), args=["call", "--bridge"], env=env)


def test_the_stdio_bridge_forwards_every_call_with_the_credential(open_box, lab):
    served, plain_box = open_box(), open_box()
    credential = lab.runs.add(served)
    steps = [("describe", {}), ("write_notebook", THEORY), ("run_experiment", EXPERIMENT), ("status", {}),
             ("run_experiment", {"rationale": "no request"}), ("submit", ["not", "an", "object"]),
             ("write_notebook", FINAL), ("check_submission", answer()), ("submit", answer())]
    names, info, results = _play(_bridge(lab.url, credential), steps)
    assert info.name == "lab" and names == list(served.tools)
    for (name, arguments), (content, is_error, result) in zip(steps, results):
        direct = getattr(plain_box, name)(arguments)
        assert is_error is direct.is_error, (name, content)
        assert without_time(content) == without_time(direct.content), name
        assert result.structured_content is None
    assert served.state == "locked"
    facts = json.loads(served._store.one("SELECT client FROM calls ORDER BY ord DESC LIMIT 1")["client"])
    assert facts["mcp_client"]["name"] == "broadbox-bridge"


def test_the_stdio_bridge_with_a_wrong_credential_reaches_no_run(open_box, lab):
    box = open_box()
    lab.runs.add(box)

    async def main():
        async with Client(_bridge(lab.url, "bbx_not_a_run"), mode="legacy") as client:
            await client.list_tools()

    with pytest.raises(Exception):  # noqa: B017 - the bridge stops; how the SDK reports that is its own
        anyio.run(main)
    assert box.run_record()["experiments"]["charged"] == 0
