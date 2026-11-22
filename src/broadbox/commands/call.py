"""`broadbox call`: call one tool of a served box over MCP and print its JSON result (contract 7.14). With
`--bridge`, the stdio bridge of 12.1 instead. See `broadbox/mcp_server/AGENTS.md`."""

from __future__ import annotations

import argparse
import json
import os
import sys


def register(subparsers) -> None:
    p = subparsers.add_parser(
        "call", help="Call one tool of a box served by broadbox serve, and print the result.",
        description="Call one tool of a served box over MCP and print its JSON result. The exit code is 1 when the "
                    "box refused the call or failed, 0 when it did what was asked, and 2 when the box could not "
                    "be reached. This is a tool for you, the sandbox's creator: for smoke tests, and for playing "
                    "a sandbox from a terminal or a script. BroadBox never gives it to an agent.")
    p.add_argument("tool", nargs="?", help="describe, run_experiment, status, write_notebook, check_submission or "
                                           "submit.")
    p.add_argument("arguments", nargs="?", default=None,
                   help="The tool's arguments as JSON text, such as '{\"entry\": \"...\"}'; - reads them from "
                        "standard input. Default: no arguments.")
    p.add_argument("--url", default=None, help="The address broadbox serve printed. Default: $BROADBOX_URL.")
    p.add_argument("--credential", default=None,
                   help="The run credential broadbox serve printed. Default: $BROADBOX_CREDENTIAL.")
    p.add_argument("--list-tools", action="store_true", help="Print the tools the box offers, then stop.")
    p.add_argument("--bridge", action="store_true",
                   help="Do not call a tool: speak MCP on standard input and output and forward every call to "
                        "the box, for an agent program that can only start a local server process.")
    p.set_defaults(func=run)


def run(args: argparse.Namespace) -> int:
    import anyio

    from broadbox.mcp_server.client import CREDENTIAL_ENV, URL_ENV, CredentialRefused, call_raw, connect, result_text

    url = args.url or os.environ.get(URL_ENV)
    credential = args.credential or os.environ.get(CREDENTIAL_ENV)
    if args.bridge and not url and not credential:
        # A trial helper's bridge is started from a fixed definition, so it finds the run in the file that
        # `serve --for-helper` writes. Plain calls never do: they could spend the helper's budget by mistake.
        from broadbox.mcp_server.serving import read_helper_file

        url, credential = read_helper_file() or (None, None)
    if not url:
        print(f"Give the box's address with --url or the environment variable {URL_ENV}"
              + (", or start broadbox serve --for-helper." if args.bridge else "."), file=sys.stderr)
        return 2
    if args.bridge:
        from broadbox.mcp_server.stdio import serve_bridge

        try:
            anyio.run(serve_bridge, url, credential)
        except Exception as e:  # noqa: BLE001 - the agent program shows this line; one plain sentence
            refused = _find(e, CredentialRefused)
            print("The bridge stopped: " + ("the box refused the credential." if refused else _reason(e)),
                  file=sys.stderr)
            return 2
        return 0
    if not args.list_tools and not args.tool:
        print("Name the tool to call, or use --list-tools.", file=sys.stderr)
        return 2
    arguments = None
    if args.arguments is not None:
        text = sys.stdin.read() if args.arguments == "-" else args.arguments
        try:
            arguments = json.loads(text)
        except ValueError as e:
            print(f"The arguments are not JSON: {e}.", file=sys.stderr)
            return 2

    async def main():
        async with connect(url, credential) as client:
            if args.list_tools:
                listing = await client.list_tools()
                return None, [t.name for t in listing.tools]
            return await call_raw(client, args.tool, arguments), None

    try:
        result, names = anyio.run(main)
    except CredentialRefused:
        print("The box refused the credential. Use the one broadbox serve printed for this run.", file=sys.stderr)
        return 2
    except Exception as e:  # noqa: BLE001 - one plain sentence instead of a traceback
        print(f"The box could not be reached at {url}, or it ended the call: {_reason(e)}", file=sys.stderr)
        return 2
    if names is not None:
        print("\n".join(names))
        return 0
    print(result_text(result))
    return 1 if result.is_error else 0


def _find(error: BaseException, kind):
    if isinstance(error, kind):
        return error
    for inner in getattr(error, "exceptions", ()):
        found = _find(inner, kind)
        if found is not None:
            return found
    return None


def _reason(error: BaseException) -> str:
    while getattr(error, "exceptions", None):
        error = error.exceptions[0]
    return str(error) or type(error).__name__
