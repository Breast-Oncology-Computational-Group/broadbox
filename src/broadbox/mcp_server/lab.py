"""The MCP server `lab` around box servers (contract 7.1, 7.2, 7.8), on the SDK's low-level `Server`.

Every tool call goes to a `BoxServer` tool method with the raw arguments, whatever they are, and its
`ToolResult` comes back as one text block with `isError` set. `resolve(ctx)` says which run a request belongs to;
the transports supply it (the run credential over HTTP, the one run of a stdio process).
"""

from __future__ import annotations

import contextvars
import dataclasses
import weakref
from collections.abc import Callable, Mapping
from functools import partial

import anyio
import mcp.types as types
from mcp.server import Server, ServerRequestContext
from mcp.shared.exceptions import MCPError

from broadbox import __version__
from broadbox.server.envelope import plain

SERVER_NAME = "lab"
TOOL_NAMES = ("describe", "run_experiment", "status", "write_notebook", "check_submission", "submit")

_NOT_SENT = object()
_RAW_ARGUMENTS: contextvars.ContextVar = contextvars.ContextVar("broadbox_raw_arguments", default=_NOT_SENT)


@dataclasses.dataclass
class Target:
    """What one request is served by: the run's box server, the client facts of 7.9 to store with the call,
    `on_charged(number)`, called with the number of a charged experiment whose reply is about to be sent, and
    `client_gone()`, which the box server asks once, at the moment it delivers an experiment's result and
    before the run's queue moves on: true when the transport already knows the client has left (7.8)."""

    box: object
    client: dict
    on_charged: Callable[[int], None] | None = None
    client_gone: Callable[[], bool] | None = None


def tool_list(box) -> list[types.Tool]:
    """The tools of one run as MCP tools: names, descriptions and input schemas from `tool_definitions()`, the
    read-only hint where it holds, the idempotent hint only where it holds (7.1), no output schema (7.2)."""
    tools = []
    for d in box.tool_definitions():
        hints = {}
        if d.get("read_only"):
            hints["read_only_hint"] = True
        if d.get("idempotent"):
            hints["idempotent_hint"] = True
        tools.append(types.Tool(name=d["name"], description=d["description"], input_schema=plain(d["input_schema"]),
                                annotations=types.ToolAnnotations(**hints) if hints else None))
    return tools


def tool_result(result) -> types.CallToolResult:
    """A `ToolResult` as the MCP result of 7.2: one text block of compact JSON, `isError`, nothing structured."""
    return types.CallToolResult(content=[types.TextContent(type="text", text=result.text)], is_error=result.is_error)


async def _keep_raw_arguments(ctx: ServerRequestContext, call_next):
    """Hand the box server the arguments exactly as sent. The SDK checks a `tools/call` request's shape before
    any handler runs, and `arguments` that are not an object would be a protocol error there (7.2: a bad
    argument must never become one). The raw value is kept for the handler and the SDK is shown `{}`."""
    if ctx.method != "tools/call" or not isinstance(ctx.params, Mapping):
        return await call_next(ctx)
    raw = ctx.params.get("arguments")
    token = _RAW_ARGUMENTS.set(raw)
    try:
        if raw is not None and not isinstance(raw, Mapping):
            ctx = dataclasses.replace(ctx, params={**ctx.params, "arguments": {}})
        return await call_next(ctx)
    finally:
        _RAW_ARGUMENTS.reset(token)


def raw_arguments(params: types.CallToolRequestParams):
    raw = _RAW_ARGUMENTS.get()
    return params.arguments if raw is _NOT_SENT else raw


def build_server(resolve: Callable[[ServerRequestContext], Target]) -> Server:
    """The low-level `Server` named `lab`: `tools/list` and `tools/call` only. No resources, prompts or
    instruction text (7.1). The SDK's low-level server never applies a tool's input schema to the arguments."""
    cache: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()

    async def list_tools(ctx: ServerRequestContext, params) -> types.ListToolsResult:
        box = resolve(ctx).box
        if box not in cache:
            cache[box] = tool_list(box)
        return types.ListToolsResult(tools=cache[box])

    async def call_tool(ctx: ServerRequestContext, params: types.CallToolRequestParams) -> types.CallToolResult:
        if params.name not in TOOL_NAMES:
            raise MCPError(code=types.INVALID_PARAMS, message=f"Unknown tool: {params.name}")
        target = resolve(ctx)
        method = getattr(target.box, params.name)
        # A box-server call can take minutes (an experiment); it runs in a worker thread so that `status` and
        # `tools/list` answer meanwhile. A cancelled request still waits for the thread: the experiment is
        # finished and stored either way (7.8).
        extra = {"client_gone": target.client_gone} if (params.name == "run_experiment"
                                                        and target.client_gone is not None) else {}
        result = await anyio.to_thread.run_sync(partial(method, raw_arguments(params), client=target.client, **extra))
        content = result.content
        if (params.name == "run_experiment" and not result.is_error and target.on_charged is not None
                and isinstance(content.get("experiment"), int) and "repeat_of" not in content):
            target.on_charged(content["experiment"])
        return tool_result(result)

    server = Server(SERVER_NAME, version=__version__, on_list_tools=list_tools, on_call_tool=call_tool,
                    get_tool_input_schema=lambda name: None)
    server.middleware.append(_keep_raw_arguments)
    return server


def client_name(ctx: ServerRequestContext) -> dict:
    """The MCP client's name and version, when this request's connection knows them."""
    try:
        params = ctx.session.client_params
    except Exception:  # noqa: BLE001 - client facts are best effort (7.9)
        return {}
    info = getattr(params, "client_info", None) if params is not None else None
    if info is None:
        return {}
    return {"mcp_client": {"name": info.name, "version": info.version}}
