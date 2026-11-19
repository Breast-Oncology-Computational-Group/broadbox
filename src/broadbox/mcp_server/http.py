"""`lab` over streamable HTTP (contract 7.1, 7.2, 12.1, 17.5).

The run credential arrives as `Authorization: Bearer <credential>` and selects the run; an unknown or missing
credential is an HTTP 401 before any MCP message is read (7.2: "the one exception"). The SDK serves the protocol
statelessly with plain JSON replies, so no run is ever keyed on an MCP session and a client that sends no
`Mcp-Session-Id` (the pull request #30 stdio bridge) is served like any other.
"""

from __future__ import annotations

import hmac
import json
import secrets
import socket
import threading
import time

import anyio
import uvicorn
from mcp.server.transport_security import TransportSecuritySettings

from .lab import Target, build_server, client_name

MCP_PATH = "/mcp"
LOOPBACK = ("127.0.0.1", "localhost", "::1")
_BOX = "broadbox.box"
_DELIVERY = "broadbox.delivery"


def new_credential() -> str:
    """A run credential: 192 random bits (12.2 asks for at least 128)."""
    return "bbx_" + secrets.token_urlsafe(24)


class RunTable:
    """Run credentials and the box servers they select. Safe to change while the app serves."""

    def __init__(self):
        self._runs: dict[str, object] = {}
        self._lock = threading.Lock()

    def add(self, box, credential: str | None = None) -> str:
        credential = credential or new_credential()
        with self._lock:
            self._runs[credential] = box
        return credential

    def remove(self, credential: str) -> None:
        with self._lock:
            self._runs.pop(credential, None)

    def lookup(self, credential: str | None):
        if not credential:
            return None
        found = None
        with self._lock:
            items = list(self._runs.items())
        for known, box in items:  # compare every one, in constant time each
            if hmac.compare_digest(known.encode(), credential.encode()):
                found = box
        return found


def _header(scope, name: bytes) -> str | None:
    for key, value in scope.get("headers") or []:
        if key.lower() == name:
            return value.decode("latin-1")
    return None


def bearer(scope) -> str | None:
    value = _header(scope, b"authorization")
    if value is None:
        return None
    kind, _, token = value.strip().partition(" ")
    return token.strip() if kind.lower() == "bearer" and token.strip() else None


class _Delivery:
    """Whether the client was still there when a request's reply went out (7.8, case 3).

    The client can leave at two moments. While the call is still running: `client_gone` is set at once, and the
    box server, which asks `gone_at_delivery()` at step 13 while it still holds the run's queue, records the
    result as undelivered itself, before a retry waiting in that queue is looked at. After the call returned and
    before the reply was written: `undelivered()` tells the box server then. Never both for one result, or a
    result the retry has already collected would be marked undelivered a second time."""

    def __init__(self, box):
        self.box = box
        self.charged: list[int] = []
        self.client_gone = False
        self.recorded_by_box = False

    def gone_at_delivery(self) -> bool:
        """Called by the box server from its worker thread, once per call, inside the run's queue."""
        if self.client_gone:
            self.recorded_by_box = True
        return self.client_gone

    def undelivered(self) -> None:
        if self.recorded_by_box:
            self.charged = []
            return
        for number in self.charged:
            try:
                self.box.mark_undelivered(number)
            except Exception:  # noqa: BLE001 - never let bookkeeping break the transport
                pass
        self.charged = []


async def _unauthorized(send) -> None:
    body = json.dumps({"error": "unknown_credential",
                       "message": "This address needs the run credential as the header "
                                  "'Authorization: Bearer <credential>'. The one sent is missing or unknown."}).encode()
    await send({"type": "http.response.start", "status": 401,
                "headers": [(b"content-type", b"application/json"), (b"www-authenticate", b'Bearer realm="lab"'),
                            (b"content-length", str(len(body)).encode())]})
    await send({"type": "http.response.body", "body": body})


class CredentialGate:
    """ASGI middleware in front of the SDK's app: the credential check, and the watch on the client connection
    that tells the box server when a charged experiment's reply could not be delivered."""

    def __init__(self, app, runs: RunTable):
        self.app = app
        self.runs = runs

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope.get("path", "").rstrip("/") != MCP_PATH:
            await self.app(scope, receive, send)
            return
        box = self.runs.lookup(bearer(scope))
        if box is None:
            await _unauthorized(send)
            return
        delivery = _Delivery(box)
        scope[_BOX] = box
        scope[_DELIVERY] = delivery
        body_read = anyio.Event()

        async def watched_receive():
            message = await receive()
            if message["type"] == "http.request" and not message.get("more_body", False):
                body_read.set()
            elif message["type"] == "http.disconnect":
                delivery.client_gone = True
            return message

        async def watch_client():
            # After the body, the server's next ASGI message is the disconnect, if the client goes away.
            await body_read.wait()
            while (await receive())["type"] != "http.disconnect":
                pass
            delivery.client_gone = True

        async def watched_send(message):
            final = message["type"] == "http.response.body" and not message.get("more_body", False)
            if final and delivery.client_gone:
                delivery.undelivered()
            try:
                await send(message)
            except OSError:
                delivery.undelivered()
                raise

        async with anyio.create_task_group() as tg:
            tg.start_soon(watch_client)
            await self.app(scope, watched_receive, watched_send)
            tg.cancel_scope.cancel()


def _resolve(ctx) -> Target:
    scope = ctx.request.scope
    box, delivery = scope[_BOX], scope[_DELIVERY]
    client = {"transport": "http", "user_agent": _header(scope, b"user-agent"),
              "connection": ":".join(str(p) for p in scope.get("client") or ()) or None, **client_name(ctx)}
    return Target(box=box, client={k: v for k, v in client.items() if v is not None},
                  on_charged=delivery.charged.append, client_gone=delivery.gone_at_delivery)


def http_app(runs: RunTable, *, host: str = "127.0.0.1"):
    """The ASGI app serving `lab` at `/mcp` for every run in `runs`. Starlette lifespan included."""
    server = build_server(_resolve)
    security = None if host in LOOPBACK else TransportSecuritySettings(enable_dns_rebinding_protection=False)
    app = server.streamable_http_app(streamable_http_path=MCP_PATH, stateless_http=True, json_response=True,
                                     host=host, transport_security=security)
    return CredentialGate(app, runs), app


class HttpServer:
    """`lab` over HTTP in a background thread, bound to `host` (127.0.0.1 by default) and `port` (0: any free
    port). `url` is the address to give a client."""

    def __init__(self, runs: RunTable, *, host: str = "127.0.0.1", port: int = 0):
        self.runs = runs
        self.host = host
        family = socket.AF_INET6 if ":" in host else socket.AF_INET
        self._socket = socket.socket(family, socket.SOCK_STREAM)
        self._socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._socket.bind((host, port))
        self.port = self._socket.getsockname()[1]
        app, _ = http_app(runs, host=host)
        config = uvicorn.Config(app, log_level="warning", access_log=False, lifespan="on",
                                timeout_graceful_shutdown=10)
        self._server = uvicorn.Server(config)
        self._thread: threading.Thread | None = None

    @property
    def url(self) -> str:
        host = f"[{self.host}]" if ":" in self.host else self.host
        return f"http://{host}:{self.port}{MCP_PATH}"

    def start(self, timeout: float = 20.0) -> HttpServer:
        self._thread = threading.Thread(target=self._server.run, kwargs={"sockets": [self._socket]},
                                        name="broadbox-lab-http", daemon=True)
        self._thread.start()
        deadline = time.monotonic() + timeout
        while not self._server.started:
            if not self._thread.is_alive() or time.monotonic() > deadline:
                raise RuntimeError(f"The MCP server could not start on {self.host}:{self.port}.")
            time.sleep(0.02)
        return self

    def stop(self, timeout: float = 15.0) -> None:
        self._server.should_exit = True
        if self._thread is not None:
            self._thread.join(timeout)
        try:
            self._socket.close()
        except OSError:
            pass

    def __enter__(self):
        return self.start()

    def __exit__(self, *exc):
        self.stop()
