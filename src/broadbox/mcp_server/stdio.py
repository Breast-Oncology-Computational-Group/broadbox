"""`lab` over stdio, for agent programs that start a local server process (contract 7.1, 12.1).

Two forms, both on the SDK's stdio transport:

- `serve_stdio(box)`: one process owns one run and serves it directly. For a host that holds the run itself.
- `serve_bridge(url, credential)`: the stdio bridge of 12.1. It owns no run: every message is forwarded over
  HTTP to a served box with `Authorization: Bearer <credential>`, so the credential selects the run, as under
  the runner. This is what `broadbox call --bridge` runs.
"""

from __future__ import annotations

import contextlib

import mcp.types as types
from mcp.server import Server
from mcp.server.stdio import stdio_server

from broadbox import __version__

from .client import call_raw, connect
from .lab import SERVER_NAME, Target, _keep_raw_arguments, build_server, client_name, raw_arguments


async def serve_stdio(box) -> None:
    """Serve one run over this process's standard input and output until the client closes them."""

    def resolve(ctx) -> Target:
        return Target(box=box, client={"transport": "stdio", **client_name(ctx)})

    server = build_server(resolve)
    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())


def bridge_server(url: str, credential: str | None) -> Server:
    """A `lab` server whose two handlers forward to the box at `url`. Results come back unchanged, so the
    agent program sees exactly what an HTTP client would."""

    @contextlib.asynccontextmanager
    async def upstream(_server):
        async with connect(url, credential, name="broadbox-bridge") as client:
            yield {"client": client}

    async def list_tools(ctx, params) -> types.ListToolsResult:
        return await ctx.lifespan_context["client"].list_tools()

    async def call_tool(ctx, params: types.CallToolRequestParams) -> types.CallToolResult:
        return await call_raw(ctx.lifespan_context["client"], params.name, raw_arguments(params))

    server = Server(SERVER_NAME, version=__version__, lifespan=upstream, on_list_tools=list_tools,
                    on_call_tool=call_tool, get_tool_input_schema=lambda name: None)
    server.middleware.append(_keep_raw_arguments)
    return server


async def serve_bridge(url: str, credential: str | None) -> None:
    server = bridge_server(url, credential)
    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())
