"""A client of a served `lab`, on the SDK's `Client`: for `broadbox call`, the stdio bridge and the tests.

Contract 7.14: BroadBox ships no helper program that an agent is given or told about. This client is the
creator's: `broadbox serve` never mentions it to the agent, and the opening message does not either.
"""

from __future__ import annotations

import contextlib
import warnings

import httpx2
import mcp.types as types
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from broadbox import __version__

URL_ENV = "BROADBOX_URL"
CREDENTIAL_ENV = "BROADBOX_CREDENTIAL"
CLIENT_NAME = "broadbox-call"
TIMEOUT = httpx2.Timeout(30.0, read=300.0)  # the read timeout is the 300-second tool timeout of 7.16


class CredentialRefused(RuntimeError):
    """The served box answered HTTP 401: the credential is missing or belongs to no run there."""


@contextlib.asynccontextmanager
async def connect(url: str, credential: str | None, *, mode: str = "auto", name: str = CLIENT_NAME):
    """An open SDK `Client` on `url`, sending `Authorization: Bearer <credential>` with every request.
    Raises `CredentialRefused` when the box answers 401."""
    headers = {"Authorization": f"Bearer {credential}"} if credential else {}
    refused = []

    async def note_status(response):
        if response.status_code == 401:
            refused.append(True)

    try:
        async with httpx2.AsyncClient(headers=headers, timeout=TIMEOUT,
                                      event_hooks={"response": [note_status]}) as http:
            transport = streamable_http_client(url, http_client=http, terminate_on_close=False)
            async with Client(transport, mode=mode, client_info=types.Implementation(name=name, version=__version__),
                              cache=None) as client:
                yield client
    except BaseException:
        if refused:
            raise CredentialRefused("The box refused the credential (HTTP 401).") from None
        raise


async def call_raw(client: Client, name: str, arguments) -> types.CallToolResult:
    """`tools/call` with `arguments` exactly as given, an object or not. `Client.call_tool` takes only an
    object; a value of any other JSON type is sent through the session's own request path unchanged."""
    if arguments is None or isinstance(arguments, dict):
        return await client.call_tool(name, arguments)
    params = types.CallToolRequestParams.model_construct(name=name, arguments=arguments)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)  # pydantic notes that `arguments` is not an object
        return await client.session.send_request(types.CallToolRequest(params=params), types.CallToolResult)


def result_text(result: types.CallToolResult) -> str:
    return "\n".join(block.text for block in result.content if isinstance(block, types.TextContent))
