"""The box server as the MCP server named `lab` (contract 7.1, 7.2, 7.8, 12.1, 17.5). See `AGENTS.md` here.

    from broadbox.mcp_server import RunTable, HttpServer, serve_stdio, connect
"""

from .client import CREDENTIAL_ENV, URL_ENV, CredentialRefused, call_raw, connect, result_text
from .http import MCP_PATH, CredentialGate, HttpServer, RunTable, http_app, new_credential
from .lab import SERVER_NAME, Target, build_server, tool_list, tool_result
from .stdio import bridge_server, serve_bridge, serve_stdio

__all__ = [
    "CREDENTIAL_ENV", "MCP_PATH", "SERVER_NAME", "URL_ENV", "CredentialGate", "CredentialRefused", "HttpServer",
    "RunTable", "Target", "bridge_server", "build_server", "call_raw", "connect", "http_app", "new_credential",
    "result_text", "serve_bridge", "serve_stdio", "tool_list", "tool_result",
]
