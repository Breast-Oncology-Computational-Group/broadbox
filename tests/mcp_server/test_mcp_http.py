"""`lab` over real HTTP, through the SDK's own client: the tool list, results equal to the plain box server,
refusals as tool results, the credential, and one run per credential (contract 7.1, 7.2, 7.8)."""

import json

import httpx2
import pytest
from mcp_helpers import EXPERIMENT, FINAL, MODES, THEORY, WET, answer, call, session, without_time

from broadbox.mcp_server import CredentialRefused, connect
from broadbox.server.envelope import plain


@pytest.mark.parametrize("mode", MODES)
def test_the_tool_list_is_the_box_servers_six_tools_as_defined(open_box, lab, mode):
    box = open_box()
    credential = lab.runs.add(box)

    async def body(client):
        listing = await client.list_tools()
        session_ = client.session
        return listing, session_.server_info, session_.server_capabilities, session_.instructions, \
            session_.protocol_version

    listing, info, capabilities, instructions, version = session(lab.url, credential, body, mode=mode)
    assert version == ("2025-11-25" if mode == "legacy" else "2026-07-28")
    assert info.name == "lab"
    assert [t.name for t in listing.tools] == list(box.tools) == [
        "describe", "run_experiment", "status", "write_notebook", "check_submission", "submit"]
    for tool, definition in zip(listing.tools, box.tool_definitions()):
        assert tool.description == definition["description"]
        assert tool.input_schema == plain(definition["input_schema"])
        assert tool.output_schema is None
        hints = tool.annotations
        assert bool(hints and hints.read_only_hint) == definition["read_only"]
        assert bool(hints and hints.idempotent_hint) == definition["idempotent"]
    # 7.1: no resources, prompts or server-level instruction text.
    assert capabilities.tools is not None and capabilities.resources is None and capabilities.prompts is None
    assert not instructions


def test_a_budget_0_sandbox_lists_five_tools_and_no_run_experiment(open_box, lab):
    box = open_box(WET)
    credential = lab.runs.add(box)

    async def body(client):
        return [t.name for t in (await client.list_tools()).tools]

    names = session(lab.url, credential, body)
    assert names == list(box.tools) == ["describe", "status", "write_notebook", "check_submission", "submit"]


@pytest.mark.parametrize("mode", MODES)
def test_each_tool_called_over_mcp_returns_what_the_plain_box_server_returns(open_box, lab, mode):
    served, plain_box = open_box(), open_box()
    credential = lab.runs.add(served)
    steps = [("describe", {"section": "limits"}), ("write_notebook", THEORY), ("run_experiment", EXPERIMENT),
             ("status", {}), ("write_notebook", FINAL), ("check_submission", answer()), ("submit", answer())]

    async def body(client):
        return [await call(client, name, arguments) for name, arguments in steps]

    over_mcp = session(lab.url, credential, body, mode=mode)
    for (name, arguments), (content, is_error, result) in zip(steps, over_mcp):
        direct = getattr(plain_box, name)(arguments)
        assert is_error is direct.is_error is False, (name, content)
        assert without_time(content) == without_time(direct.content), name
        assert result.structured_content is None
    assert served.state == plain_box.state == "locked"


BAD_ARGUMENTS = [
    ("describe", {"section": 5}),                                  # a value of the wrong JSON type
    ("run_experiment", {"rationale": "No request at all."}),       # `request` missing
    ("run_experiment", {"request": "not an object", "rationale": "x"}),
    ("status", {"experiments": "all"}),
    ("describe", {"section": "task", "colour": "blue"}),           # an argument the tool does not take
    ("write_notebook", {"entry": "Fine.", "page": 2}),
    ("write_notebook", ["a", "list"]),                             # arguments that are not an object at all
    ("submit", "a string"),
    ("check_submission", 42),
    ("status", True),
]


@pytest.mark.parametrize("mode", MODES)
def test_a_bad_argument_is_a_free_refusal_as_a_tool_result_never_a_protocol_error(open_box, lab, mode):
    box = open_box()
    credential = lab.runs.add(box)
    box.write_notebook(THEORY)

    async def body(client):
        return [await call(client, name, arguments) for name, arguments in BAD_ARGUMENTS]

    results = session(lab.url, credential, body, mode=mode)
    for (name, arguments), (content, is_error, result) in zip(BAD_ARGUMENTS, results):
        assert is_error is True, (name, arguments)
        assert content["ok"] is False and content["charged"] is False, (name, arguments)
        assert content["message"].startswith("Refused, not charged."), (name, arguments)
        assert content["problems"], (name, arguments)
        assert result.structured_content is None
        assert without_time(content) == without_time(getattr(box, name)(arguments).content)
    assert box.run_record()["experiments"]["charged"] == 0


def _post(url, credential, message, *, accept="application/json, text/event-stream", version="2025-11-25"):
    headers = {"Content-Type": "application/json", "Accept": accept, "MCP-Protocol-Version": version}
    if credential:
        headers["Authorization"] = f"Bearer {credential}"
    elif credential == "":
        headers["Authorization"] = "Bearer"
    return httpx2.post(url, content=json.dumps(message), headers=headers, timeout=30)


def test_no_result_carries_structured_content_or_anything_but_one_text_block(open_box, lab):
    """Read on the wire, without the SDK client in between. The request is the pull request #30 bridge's: plain
    JSON, `Accept: application/json` only, no session id and no initialize before it."""
    box = open_box()
    credential = lab.runs.add(box)
    calls = [("describe", {}), ("status", {"bogus": 1}), ("write_notebook", THEORY), ("run_experiment", EXPERIMENT),
             ("submit", [1])]
    for i, (name, arguments) in enumerate(calls):
        response = _post(lab.url, credential, {"jsonrpc": "2.0", "id": i, "method": "tools/call",
                                               "params": {"name": name, "arguments": arguments}},
                         accept="application/json")
        assert response.status_code == 200 and "mcp-session-id" not in response.headers
        message = response.json()
        assert "error" not in message, message
        result = message["result"]
        assert set(result) <= {"content", "isError", "resultType"}, result
        assert len(result["content"]) == 1 and result["content"][0]["type"] == "text"
        assert json.loads(result["content"][0]["text"])["ok"] is (not result["isError"])
    listing = _post(lab.url, credential, {"jsonrpc": "2.0", "id": 9, "method": "tools/list"}).json()["result"]
    assert all("outputSchema" not in tool for tool in listing["tools"])


def test_an_unknown_or_missing_credential_is_an_http_error(open_box, lab):
    box = open_box()
    lab.runs.add(box)
    message = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "status", "arguments": {}}}
    for credential in ("bbx_not_a_run", None, ""):
        response = _post(lab.url, credential, message)
        assert response.status_code == 401
        assert response.headers["www-authenticate"].startswith("Bearer")
        assert "result" not in response.json()
    with pytest.raises(CredentialRefused):
        session(lab.url, "bbx_not_a_run", lambda client: client.list_tools())
    assert box.run_record()["experiments"]["charged"] == 0


def test_two_clients_with_one_credential_play_one_run_and_two_credentials_two_runs(open_box, lab):
    first, second = open_box(), open_box()
    one, two = lab.runs.add(first), lab.runs.add(second)

    async def write(client):
        await call(client, "write_notebook", THEORY)
        return await call(client, "run_experiment", EXPERIMENT)

    async def look(client):
        return (await call(client, "status", {}))[0]

    content, is_error, _ = session(lab.url, one, write)
    assert not is_error and content["experiment"] == 1
    seen = session(lab.url, one, look, mode="auto")       # another client, another protocol revision
    assert seen["budget"]["experiments_run"] == 1 and seen["notebook_entries"] == 1
    other = session(lab.url, two, look)
    assert other["budget"]["experiments_run"] == 0 and other["notebook_entries"] == 0
    assert first.run_record()["experiments"]["charged"] == 1 and second.run_record()["experiments"]["charged"] == 0


def test_the_client_facts_are_stored_with_each_call(open_box, lab):
    box = open_box()
    credential = lab.runs.add(box)
    session(lab.url, credential, lambda client: call(client, "describe", {}), mode="auto")
    row = box._store.one("SELECT client FROM calls ORDER BY ord DESC LIMIT 1")
    facts = json.loads(row["client"])
    assert facts["transport"] == "http" and facts["connection"].startswith("127.0.0.1:")
    assert facts["mcp_client"]["name"] == "broadbox-call" and "user_agent" in facts


def test_a_short_session_then_close_and_evaluate_leaves_a_complete_run_folder(open_box, lab, tmp_path):
    run_dir = tmp_path / "session"
    box = open_box(run_dir=run_dir, purpose="creator_local")
    credential = lab.runs.add(box)

    async def body(client):
        out = [await call(client, "write_notebook", THEORY), await call(client, "run_experiment", EXPERIMENT),
               await call(client, "write_notebook", FINAL), await call(client, "check_submission", answer()),
               await call(client, "submit", answer())]
        return [(c, e) for c, e, _ in out]

    results = session(lab.url, credential, body)
    assert [e for _, e in results] == [False] * 5
    assert results[3][0]["locked"] is False and results[4][0]["locked"] is True
    record = box.close("agent_finished")
    evaluation = box.evaluate()
    box.write_records()
    assert record["outcome"]["submission"]["final"]["source"] == "agent_submitted"
    assert {r["status"] for r in evaluation["results"].values()} == {"scored"}
    for name in ("run.json", "config.json", "submission.json", "reasoning.json", "reasoning.md",
                 f"evaluation/{evaluation['id']}.json", "lab/description.json", "lab/notebook.md",
                 "lab/experiments.jsonl", "lab/experiments/0001/request.json", "lab/experiments/0001/report.json",
                 "host/box.sqlite"):
        assert (run_dir / name).is_file(), name
    stored = json.loads((run_dir / "run.json").read_text())
    assert stored["outcome"]["evaluation"]["status"] == "scored"
    assert stored["experiments"]["charged"] == 1 and stored["experiments"]["notebook_entries"] == 2
    assert "Compound 17" in (run_dir / "reasoning.md").read_text()


def test_tools_list_and_status_answer_while_an_experiment_runs(open_box, lab, tmp_path):
    import shutil
    import time

    import anyio

    from mcp_helpers import NUTRIENT_FIXED

    slow = tmp_path / "slow"
    shutil.copytree(NUTRIENT_FIXED, slow, ignore=shutil.ignore_patterns("__pycache__"))
    code = (slow / "sandbox.py").read_text()
    (slow / "sandbox.py").write_text("import time\n" + code.replace(
        "def oracle(request, hidden, context):", "def oracle(request, hidden, context):\n    time.sleep(2)", 1))
    box = open_box(slow)
    credential = lab.runs.add(box)
    box.write_notebook({"entry": "Working theory: each nutrient adds a fixed amount."})
    timings = {}

    async def experiment():
        async with connect(lab.url, credential) as client:
            timings["experiment"] = await call(client, "run_experiment",
                                               {"request": {"nutrients": ["A"]}, "rationale": "What A does."})
            timings["experiment_done"] = time.monotonic()

    async def meanwhile():
        await anyio.sleep(0.5)
        async with connect(lab.url, credential) as client:
            await client.list_tools()
            await call(client, "status", {})
            timings["others_done"] = time.monotonic()

    async def both():
        async with anyio.create_task_group() as tg:
            tg.start_soon(experiment)
            tg.start_soon(meanwhile)

    anyio.run(both)
    assert timings["experiment"][0]["ok"] is True
    assert timings["others_done"] < timings["experiment_done"] - 0.5
