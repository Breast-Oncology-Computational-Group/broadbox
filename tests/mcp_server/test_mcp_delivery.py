"""An undelivered reply (contract 7.8, case 3): when the client is gone before a charged experiment's reply goes
out, the box server is told, and the next identical request gets the stored result, replayed and free.

Driven at the ASGI level, because only there can a test make the client vanish at a chosen moment."""

import json

import anyio
from mcp_helpers import EXPERIMENT, THEORY

from broadbox.mcp_server import RunTable, http_app


def _scope(credential):
    return {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "POST", "scheme": "http",
            "path": "/mcp", "raw_path": b"/mcp", "query_string": b"", "root_path": "",
            "client": ("127.0.0.1", 50000), "server": ("127.0.0.1", 8000),
            "headers": [(b"host", b"127.0.0.1:8000"), (b"authorization", f"Bearer {credential}".encode()),
                        (b"content-type", b"application/json"), (b"accept", b"application/json, text/event-stream"),
                        (b"mcp-protocol-version", b"2025-11-25")]}


def _exchange(runs, credential, message, *, client_leaves: bool):
    """One POST through the credential gate and the SDK app. With `client_leaves`, the client disconnects as soon
    as its request body is read. Returns the ASGI messages the app sent."""
    gate, app = http_app(runs)
    body = json.dumps(message).encode()
    sent = []

    async def main():
        delivered = [False]

        async def receive():
            if not delivered[0]:
                delivered[0] = True
                return {"type": "http.request", "body": body, "more_body": False}
            if client_leaves:
                return {"type": "http.disconnect"}
            await anyio.sleep_forever()

        async def send(event):
            sent.append(event)

        async with app.router.lifespan_context(app):
            await gate(_scope(credential), receive, send)

    anyio.run(main)
    return sent


def _call(name, arguments, i=1):
    return {"jsonrpc": "2.0", "id": i, "method": "tools/call", "params": {"name": name, "arguments": arguments}}


def test_a_reply_the_client_never_got_is_marked_undelivered_and_replayed_free(open_box):
    box = open_box()
    runs = RunTable()
    credential = runs.add(box)
    box.write_notebook(THEORY)
    _exchange(runs, credential, _call("run_experiment", EXPERIMENT), client_leaves=True)
    assert box.run_record()["experiments"]["charged"] == 1
    assert box.run_record()["experiments"]["undelivered"] == 1
    again = box.run_experiment(EXPERIMENT).content
    assert again["ok"] is True and again["replayed"] is True and again["experiment"] == 1
    assert box.run_record()["experiments"]["charged"] == 1 and again["budget"]["experiments_run"] == 1


def test_a_reply_the_client_got_stays_delivered(open_box):
    box = open_box()
    runs = RunTable()
    credential = runs.add(box)
    box.write_notebook(THEORY)
    sent = _exchange(runs, credential, _call("run_experiment", EXPERIMENT), client_leaves=False)
    assert sent[0]["status"] == 200
    reply = json.loads(b"".join(e.get("body", b"") for e in sent[1:]))
    assert json.loads(reply["result"]["content"][0]["text"])["experiment"] == 1
    assert box.run_record()["experiments"]["undelivered"] == 0
    assert "replayed" not in box.run_experiment(EXPERIMENT).content


def test_a_refusal_or_a_free_repeat_is_never_marked(open_box):
    box = open_box()
    runs = RunTable()
    credential = runs.add(box)
    box.write_notebook(THEORY)
    box.run_experiment(EXPERIMENT)
    _exchange(runs, credential, _call("run_experiment", EXPERIMENT), client_leaves=True)          # a free repeat
    _exchange(runs, credential, _call("run_experiment", {"request": {}}), client_leaves=True)     # a refusal
    assert box.run_record()["experiments"]["undelivered"] == 0
