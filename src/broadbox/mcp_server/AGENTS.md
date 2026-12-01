# `broadbox.mcp_server`: the box server as the MCP server `lab`

Contract v3 sections 7.1, 7.2, 7.8, 7.14, 12.1 to 12.5, 12.8, 12.10, 17.5, 8.5 and 11.5, with the changes of
2026-11-18 in `src/broadbox/AGENTS.md`. Also `broadbox serve` (`commands/serve.py`) and `broadbox call`
(`commands/call.py`). Tests: `uv run pytest -o addopts="" -q tests/mcp_server` (plus
`tests/server/test_server_transport_hooks.py` for the three box-server members this module reads).

Everything the agent reads still comes from `BoxServer` and `broadbox.text`. This module adds no sentence an
agent sees. What `serve` and `call` print is for the creator, in plain words.

## Files

| File | What it holds |
|---|---|
| `lab.py` | `build_server(resolve)`: the SDK low-level `Server` named `lab` with `tools/list` and `tools/call` only; `tool_list`, `tool_result`; the middleware that keeps raw arguments |
| `http.py` | `RunTable` (credential to box server), `CredentialGate` (ASGI: the 401, the delivery watch), `http_app`, `HttpServer` (uvicorn in a thread), `new_credential` |
| `stdio.py` | `serve_stdio(box)` (a process that owns its run); `bridge_server`, `serve_bridge` (the stdio bridge to a served box) |
| `client.py` | `connect(url, credential, mode=)`, `call_raw`, `result_text`, `CredentialRefused`; env names `BROADBOX_URL`, `BROADBOX_CREDENTIAL` |
| `serving.py` | What `broadbox serve` does: `start_run`, `resume_run`, `list_runs`, `serve`, `finish`, `connection_text`, `summary_text` |

## API (import from `broadbox.mcp_server`)

```python
runs = RunTable(); credential = runs.add(box)          # or runs.add(box, credential)
with HttpServer(runs, host="127.0.0.1", port=0) as http:   # http.url == "http://127.0.0.1:<port>/mcp"
    ...
gate, sdk_app = http_app(runs, host="127.0.0.1")       # ASGI app (gate) and the SDK's Starlette app (lifespan)
await serve_stdio(box)                                 # one run over this process's stdin/stdout
await serve_bridge(url, credential)                    # stdio in, HTTP out with the credential
async with connect(url, credential, mode="auto") as client:   # SDK Client with the Bearer header
    result = await call_raw(client, "status", {})      # arguments may be any JSON value
```

- Every tool call goes to the `BoxServer` method of the same name with the raw arguments (any JSON value, or
  None when absent) and `client=` facts; the method's `ToolResult` becomes one `TextContent` block with
  `isError` set. No `structuredContent`, no `outputSchema` (7.2).
- `tools/list` is `box.tool_definitions()`: name, description, input schema (as `envelope.plain` writes it),
  `readOnlyHint: true` and `idempotentHint: true` only where the definition says so. Cached per box.
- A tool name outside the six is a protocol error (`-32602`): it is not an argument, and no run has such a tool.
  `run_experiment` on a budget-0 run is not listed but still answered by the box server (`experiments_closed`).
- Box-server calls run in a worker thread (`anyio.to_thread.run_sync`), so `tools/list` and `status` answer
  while an experiment runs. A cancelled request still waits for the thread: the experiment completes and is
  stored. The run's own queue (`BoxServer`) orders the calls.
- Client facts stored with each call (7.9): `transport` (`http` or `stdio`), `user_agent`, `connection`
  (address:port), and `mcp_client: {name, version}` when the request's connection knows it (see below).

## The transports and the credential rule

- **HTTP** (`http.py`): streamable HTTP at `/mcp`, bound to 127.0.0.1 unless `--host` says otherwise. The SDK
  app runs with `stateless_http=True, json_response=True`: no `Mcp-Session-Id`, every reply plain JSON, so no
  run is keyed on an MCP session (7.1) and the pull request #30 stdio bridge (POST with `Accept:
  application/json` only, no session id, no `initialize` first) is served too (tested on the wire).
- **The credential selects the run.** `CredentialGate` reads `Authorization: Bearer <credential>` before the
  SDK sees the request. Unknown, missing or empty: HTTP 401 with a JSON body and `WWW-Authenticate: Bearer
  realm="lab"` (7.2: "the one exception"). Comparison is constant-time per known credential. A credential is
  `bbx_` plus 192 random bits (12.2: at least 128). It is never in a tool argument or result, and on disk only
  with `serve --for-helper` (below). Two clients with one credential play one run; the box server's queue orders their calls.
- **stdio**: `serve_stdio(box)` binds a process to one run (no credential is needed: the process is the run).
  `broadbox call --bridge` is the stdio bridge of 12.1 for `serve`: it owns no run and forwards every message
  over HTTP with the credential from `BROADBOX_CREDENTIAL`, so the credential still selects the run.
- **Undelivered replies** (7.8 case 3). uvicorn drops a write to a closed connection silently, and the SDK tells
  a handler nothing, so `CredentialGate` watches the ASGI `receive` channel after the request body: an
  `http.disconnect` before the final response body means the reply did not arrive, and every charged
  experiment the request produced (not a repeat, not a refusal) goes to `box.mark_undelivered(n)`. An `OSError`
  from `send` does the same. HTTP only: over stdio the SDK gives no such signal; over the bridge, delivery to
  the bridge counts as delivered.
- **A client that leaves while its experiment is running.** Marking after the call returned was too late: the
  client's immediate retry was already waiting in the run's queue, and under `repeats: fresh` it was measured
  and charged a second time. So the disconnect raises a flag at once (`_Delivery.client_gone`), `Target`
  carries `client_gone`, `lab.py` passes it to `box.run_experiment(..., client_gone=...)`, and the box server
  asks it once at step 13 while it still holds the queue and records the result as undelivered itself. The
  retry behind it is then a replay, free. `_Delivery.recorded_by_box` stops the transport from marking the
  same result again afterwards (the retry may already have collected it). What is left to `mark_undelivered`
  is a client that goes between step 13 and the write of the reply. The flag is passed for `run_experiment`
  only; no other tool charges.

## How the SDK is used (`mcp` 2.3.0, with `mcp-types` 2.3.0, `httpx2`, `starlette` 1.x, `uvicorn`)

Version 2 differs from most public examples, which are 1.x. Read the installed source before changing this.

- **Low-level `mcp.server.Server`**, handlers given to the constructor (`on_list_tools=`, `on_call_tool=`),
  each `async (ctx: ServerRequestContext, params) -> result`. There are no decorators. `FastMCP` is now
  `MCPServer` (`mcp.server.mcpserver`); it is not used because it derives schemas from Python signatures and
  checks arguments itself, and our schemas and checks are the box server's.
- **Tools with a raw JSON schema**: `types.Tool(name=, description=, input_schema=<dict>, annotations=
  types.ToolAnnotations(read_only_hint=True))`. Pydantic field names are snake_case; the wire is camelCase. The
  2025-11-25 surface keeps extra schema keywords (`additionalProperties`, `enum`, ...); tested.
- **The low-level server never applies `inputSchema`** (official docs: "advertised to the client; it is never
  applied to `params.arguments`"). **But** the runner checks the shape of `tools/call` params before any
  handler (`mcp_types.methods.validate_client_request`), so `arguments` that are not an object are a JSON-RPC
  `-32602` there. `Server.middleware` (`async (ctx, call_next)`) runs before that check: `_keep_raw_arguments`
  puts the raw value in a context variable and shows the SDK `{}`. This is the answer to 7.16's "Not verified:
  whether the MCP library ... lets automatic argument checking be turned off": in 2.3.0 it is off for values
  and needs this middleware for the shape.
- **Results**: `types.CallToolResult(content=[types.TextContent(type="text", text=...)], is_error=...)`. An
  exception raised in a low-level handler becomes JSON-RPC `-32603` with a generic message, never a tool
  result, so the handler never raises for anything the agent sent (the box server never raises either).
- **Two protocol eras in one server.** A request with `MCP-Protocol-Version: 2026-07-28` goes to the SDK's
  per-request path (`server/discover`, client info in `_meta`, no `initialize`); anything else to the
  handshake path (2025-11-25 and older). `get_tool_input_schema=lambda name: None` keeps the 2026 path's
  `Mcp-Param-*` header check from calling `tools/list` per call; our schemas declare no header parameters.
- **HTTP**: `server.streamable_http_app(streamable_http_path="/mcp", stateless_http=True, json_response=True,
  host=..., transport_security=...)` returns a Starlette app whose lifespan runs the session manager. DNS-rebinding
  protection is switched on by the SDK for loopback hosts; for any other `--host` it is switched off here, and
  the credential still guards every request.
- **Request headers in a handler**: `ctx.request` is the Starlette `Request` (`ServerMessageMetadata.
  request_context`), sharing the ASGI `scope`; the gate puts the box server and the delivery watch in the scope.
  Over stdio `ctx.request` is None.
- **Client name**: `ctx.session.client_params.client_info`. Over stateless HTTP on 2025-11-25 the `initialize`
  that carries it is a separate request, so it is unknown there; on 2026-07-28 and over stdio it is known.
- **Bearer auth in the SDK** (`token_verifier` with `AuthSettings`) is built for OAuth and requires an issuer
  URL and protected-resource metadata. A static per-run credential is not that, so the gate is a small ASGI
  middleware (standard Starlette practice), outside the protocol.
- **Client**: `mcp.Client(transport, mode=...)`. A URL alone gives no way to set headers; pass
  `streamable_http_client(url, http_client=httpx2.AsyncClient(headers=...))` (the package is `httpx2`, not
  `httpx`). `mode="legacy"` is the 2025-11-25 handshake; `mode="auto"` probes `server/discover` and gets
  2026-07-28 here. `mode="2026-07-28"` adopts without a probe and synthesises a discover result
  (`server_info` is then None). `Client.call_tool` takes only an object; `call_raw` sends any other JSON value
  through `client.session.send_request(types.CallToolRequest(params=types.CallToolRequestParams.
  model_construct(...)), types.CallToolResult)`. A 401 surfaces as a generic error inside an exception group;
  `connect` notices it with an httpx2 response hook and raises `CredentialRefused`.
- **stdio**: `async with mcp.server.stdio.stdio_server() as (r, w): await server.run(r, w,
  server.create_initialization_options())`. The bridge's upstream client lives in `Server(lifespan=...)`.
- `Server.middleware` starts with the SDK's `OpenTelemetryMiddleware` (a no-op without an exporter); kept.

## `broadbox serve [folder]`

Options: `--task`, `--variant` (default: the one named `default`, else the first in the file; see `choose`),
`--seed` (sandboxes with `instances` only; default a
random seed that is never printed), `--minutes` (default: the variant's `limits.run_minutes`, else 180; a
value given here overrides it, either way), `--host` (127.0.0.1), `--port` (0: any free
port), `--runs-dir` (default `<folder>/runs`, ignored by git and left out by `pack`), `--agent-dir` (default
`~/broadbox-trials/<run_id>`), `--cpus`, `--memory`, `--disk`, `--gpu` (what
the run-limits block states; default this machine's CPUs, memory, free disk, "no GPU"), `--resume RUN_FOLDER`,
`--list`, and for a runner `--backend`, `--image`, `--gpus`, `--connection-file`, `--stop-reason-file` (see
"For a runner" below).

0. **Before anything else** (`choose`, `not_ready`): reads `sandbox.json`. With no `--task` or `--variant`,
   picks `default` when it exists, else the first in the file, and when there are several the first printed
   line ends with "This sandbox has several variants: serving `small`; the others are `large`; choose with
   --variant." (the same for tasks). A name that does not exist is refused with the list of those that do.
   A sandbox with any problem in its configuration or its functions (the runtime's `problems`: the reader's
   problems for the whole file, functions that fail to load, functions the configuration calls for and the code
   lacks) is not served: every problem is printed (at most 10, with the count of the rest), then "Run broadbox
   check for the full report". No run folder or agent folder is left behind. The `check` package offers no
   cheap entry point for its static tests alone (only `run_check`, which builds worlds), so `serve` uses the
   runtime's problems; this costs one opening of the runtime, under a second on the examples.
1. Opens the runtime on the `worker` backend (or `docker` with `--backend docker`; never `inline`) with the world
   store in `<run>/host/worlds`,
   builds the world, composes the opening message (`compose_opening_message`, no spending cap) and opens the
   run with `purpose="creator_local"` (so `world.entrant_view: creator`) and the identity
   `{"agent_identity_source": "self_reported", "launch": {"by": "broadbox serve", "transport": "mcp_http",
   "agent_isolated": false, "agent_dir": "<absolute path>"}}`.
2. Two folders, apart on purpose:
   - **The run folder** `<runs>/<run_id>/` (host side): the records, `host/` (the hidden world, the
     database), the evaluation, the reasoning record, and `opening-message.txt` (the agent's first prompt; 12.4:
     never a file the agent finds on disk).
   - **The agent's folder** (default `~/broadbox-trials/<run_id>/`, `--agent-dir` to choose): where the agent
     program is started. It holds only `lab/` (the run's lab folder), and `submission/` when the answer has
     files (the box server reads that folder itself: `server/AGENTS.md`, difference 2), so nothing of the sandbox is in it or
     above it. Inside the sandbox folder or the starter repository an agent program would walk up and load the
     repository's `AGENTS.md` (written for a creator's coding assistant), and `host/` and `private/` would be a
     parent-directory listing away. A folder that exists and is not empty, or that is, contains or sits in the
     run folder, is refused.
   - `placement_warning` prints one line when the chosen agent folder is under the sandbox folder, inside a git
     repository, or below an `AGENTS.md` or `CLAUDE.md` (the home folder's own excepted).
3. Prints, after the line that names the run, the scientist's five steps first (rehearsals of 2026-11-20: they
   were spread over 40 lines): open a new terminal window; paste `cd <agent's folder>`; start the agent program
   with its settings below; give it the whole opening-message file (the resume file for `--resume`); keep
   BroadBox running until the run ends. Then `NOT_ISOLATED`: the agent is not walled off and can open any file
   on the computer, the hidden answers included, so the trial is only a rough look and never an official score
   (the model-company sentence and "stop now with Ctrl-C" were cut on 2026-11-30, src/broadbox/AGENTS.md). Then
   the tools, address and credential ("a one-time password for this run"), the agent's folder
   with one sentence on why it is elsewhere (and the warning, if any), settings for Claude Code, Codex CLI,
   OpenCode and the stdio bridge, then the header they send the credential in, the opening-message file, the run
   folder, and, when the sandbox has no web access, that nothing enforces it. When
   `<sandbox>/.broadbox/agent-view/` exists (written by `broadbox check`), one line says the agent's text can be
   read there without starting a run. The last line starts "The run ends when"; tests wait for it.
4. Serves until `box.state` leaves `open` (the lock), `box.time_is_up()`, or SIGINT/SIGTERM (handlers set
   explicitly, so a background start with SIGINT ignored still stops on Ctrl-C). Then stops HTTP, `close()`
   with `agent_finished`, `time_limit` or `cancelled`, `evaluate()`, `write_records()`, and prints the summary:
   why it ended, "Experiments used: 12 of 60." (credits when prices vary), refused requests by tool and code,
   each code with its meaning (`CODE_WORDS`, from `box.refused_calls()`), whether the agent handed in its answer
   (with the local time and how often it checked it first), it was collected (8.12) or there is none, each
   result as a raw score or "no score (<status>: <reason>)" under "Results (raw scores; ...)" (no scaled score
   since 2026-11-21), where `reasoning.md` and `run.json` are, and that the trial's score proves little because
   the agent could read the scientist's files. The run record keeps the contract's labels (`self_reported`,
   `agent_isolated: false`); only the printed words are plain.
5. `--for-helper` (2026-11-22) also writes `{"url", "credential", "run_id"}` to `~/broadbox-trials/serving.json`
   (`serving.helper_file()`), mode 0600, after the connection text, and prints where; the file is removed when the
   run ends, only while it still names this run. `broadbox call --bridge` with no URL and no credential (no
   flags, no environment) reads it, so the starter's fixed `.claude/agents/broadbox-trial.md` reaches the run
   without either written into it (definition files written during a session were not picked up in a test).
   Plain calls never read it: they could spend the trial's budget. The summary's closing line then says the
   helper could not read the scientist's files. Tests: the last two in `tests/mcp_server/test_serve_command.py`.
6. `--list` lists run folders with their state and agent's folder (from `run.json`). `--resume RUN_FOLDER`
   reopens an interrupted run with `reopen_run` (experiments, budget and notebook kept, stale reservations
   released; the lab folder is the one the run started with), writes `resume-message.txt` into the run folder
   with 12.10's fixed message, and serves it with a new credential in the same agent's folder (from
   `launch.agent_dir`). A run that has ended is refused. So is a run that another `serve` is still serving:
   the box server holds an exclusive lock on the run folder for its lifetime (`server/lock.py`), `reopen_run`
   raises `RunOpenError`, and `serve --resume` prints "Another box server is serving the run in ... (process
   N on HOST, since ...). A run has one live box server at a time ..." and exits with code 1 before it binds
   an address or makes a credential. Two servers on one run could charge the same budget twice. The
   operating system drops the lock when a `serve` process dies, so a crashed run resumes without any cleanup.

## For a runner (overnight runs, built 2026-12-01)

What a program that starts agents on submitted sandboxes (the harness) uses. All of it is host-side; nothing
here is in the agent's folder. Tests: the runner tests at the end of `tests/mcp_server/test_serve_command.py`,
and `tests/server/test_server_slow_experiments.py` for the state file and `broadbox deliver`.

Flags of `broadbox serve` (a new run; `--resume` refuses `--backend`, `--image` and `--gpus`, because a resumed
run keeps where its code runs):

| Flag | Meaning |
|---|---|
| `--backend worker\|docker` | Where the sandbox's code runs. `worker` (default): a local process. `docker`: the sandbox's image (built by `broadbox check --full`), `--network none`, `private/` mounted only into the containers that need it. Any other value exits with code 2 |
| `--image TAG` | With `docker`: the image to run. Default: the tag `check --full` builds for this sandbox's code (`runtime.docker.image_tag`); the image must exist |
| `--gpus SPEC` | GPUs for the sandbox's code, as `docker run --gpus` names them (`all`, `1`, `device=0`). With `docker`, passed to the sandbox and evaluation containers (never the public one); with either backend those channels run calls in the worker's own process (`runtime/AGENTS.md`). Not what the agent is told: that is `--gpu` |
| `--minutes N` | The run's wall-clock limit (default `limits.run_minutes`, else 180). The run closes itself when it passes (`time_limit`): `serve` polls `time_is_up()` every half second |
| `--connection-file PATH` | Once listening, write the connection file (below) to PATH |
| `--stop-reason-file PATH` | On SIGTERM or SIGINT, if PATH's first line is an end reason of 11.6 other than `agent_finished`, the run ends with it; otherwise (missing, unreadable, anything else) `cancelled` |

Stopping: SIGTERM and SIGINT stop the HTTP server, then `close(reason)` (the end of 8.12: running experiments
stopped uncharged, the last checked answer collected), `evaluate()`, `write_records()`, and the state file is
written with `closed: true` before the process exits with code 0. Send one signal and wait for the exit: the
handlers are given back before the close, so a second SIGTERM kills the process part-way (the evaluation can
take as long as `final_evaluation.max_minutes`).

**The connection file** (`--connection-file`): one JSON object, written atomically with mode 600 after the server
listens (poll for the file; it never appears half written). `connection_version` 1. Fields:

| Field | Value |
|---|---|
| `url`, `credential` | The MCP address (`http://127.0.0.1:PORT/mcp`) and the run's credential (`Authorization: Bearer ...`) |
| `run_id`, `sandbox`, `task`, `variant` | Which run, of which sandbox (its `name`), task and variant |
| `web_access` | Whether the variant allows the web (`true` only with `web_access: {"reason": ...}`); nothing in `serve` enforces it |
| `backend`, `gpus` | `worker` or `docker`; the `--gpus` value or null |
| `run_dir`, `agent_dir`, `lab_dir` | Absolute paths: the run folder (host side), the agent's working folder, its `lab/` |
| `submission_dir` | The agent's `submission/` when the answer has files, else null |
| `wall_clock_s` | The run's limit in seconds (from the run record's `environment.limits`) |
| `first_message_file` | The file holding the agent's first message verbatim: `opening-message.txt`, or `resume-message.txt` for a resumed run |
| `resumed` | Whether this is `--resume` |
| `state_file` | `<run_dir>/host/state.json` |
| `tools` | The tool names offered (five at budget 0, else six) |
| `tool_timeout_s` | 300: set every agent program's tool timeout to this (7.16) |
| `pid` | The `serve` process, for SIGTERM |

**The state file** `<run_dir>/host/state.json`: written atomically (mode 600) at open and on every change a
runner acts on: an experiment answered `running`, one finishing, the lock, the end. Fields: `state_version` (2),
`run_id`, `state` (`open`, `locked`, `ended`), `closed` (not `open`), `handed_in` (the agent locked an answer),
`submission_source` (`agent_submitted`, `platform_collected` or null), `end_reason`, `started_at`, `ends_at`
(start plus the limit), `ended_at`, `time_is_up`, `experiments_run`, `running` (numbers of the experiments still
running, a list), `pending` (those of them waiting for a delivered report, each as `{"experiment", "reference"}`:
the reference to give `broadbox deliver`; version 1 listed numbers only), `finished` (every slow experiment
that ended, `[{"experiment", "outcome": "charged" | "refused" | "faulted", "at"}]` in finishing order),
`wake_message` (12.4's fixed text for the last finished one, or null), `serial` (rises with each write),
`written_at`. To wake an agent whose turn ended: when `finished` grows while the run is open, send
`wake_message` as the next user message.

**Stages** (5.10, 8.6, 12.1 step 7; built 2026-12-01). The state file also holds `stage` (the stage the agent's
next answer is for, 1-based; 1 without stages), `stages` (how many; 1 without stages) and `stage_message` (null
at stage 1, without stages and once the run is closed; from stage 2 on, the one new turn to deliver: the stage
line, the stage's own instructions, its answer format and its evaluation text, the same bytes in every run of the
variant, hashed under `agent_facing.stages` of the run record). Locking a stage that is not the last keeps
`state` `open`, raises `stage` and rewrites the file. The runner's rule: when the agent program exits while the
run is open, `stage` is above 1, no experiment is `running`, and this stage's message has not been delivered in
this run, continue the same session with `stage_message` as one user message, once per stage; a stage that ends
with no answer is collected at the end of the run like any other (8.12). The lock receipt of the stage before
already carried the same texts under `next`, and `lab/stage-<N>/` holds them as files.

**Docker and the agent's user.** With `--backend docker`, `serve` makes the agent's folder and `submission/`
mode 1777 (`share_agent_folder`), so an agent container running as another user (uid 1000) can work and hand in
files; `lab/` is always written 755 for folders and 644 for files whatever the umask (`server/lab.py`), owned by
the box server's user, so the agent reads it and changes nothing. The agent must leave its answer files readable
by others (umask 022).

**Pending deliveries.** `broadbox deliver RUN_FOLDER --reference REF (--report FILE | --fault TEXT) [--cost N]`
writes `host/inbox/<ns>-<hex>.json` (`{"reference", "at", "report" | "fault", "cost"?}`, mode 600, atomically);
the serving box server stores it within a second and moves it to `host/inbox/done/` with `outcome`
(`{"ok", "experiment", "status", "detail"}`).

## `broadbox call <tool> [json-arguments]`

`--url`/`BROADBOX_URL`, `--credential`/`BROADBOX_CREDENTIAL`; arguments as JSON text or `-` for stdin. Prints
the result's JSON text. Exit 0 when `isError` is false, 1 when true, 2 when the box cannot be reached, the
credential is refused (401) or the arguments are not JSON. `--list-tools` prints the tool names. `--bridge`
runs the stdio bridge instead. It sends any JSON value as `arguments`, so it can play every refusal case.

## Verified against real agent programs, and not

| Program | What was checked, at no model cost | Result |
|---|---|---|
| Claude Code 2.1.327 | In a scratch folder with `CLAUDE_CONFIG_DIR` pointing to a scratch directory (no global file touched): `claude mcp add-json lab '{"type":"http","url":...,"headers":{"Authorization":"Bearer ..."},"timeout":300000}'`, then `claude mcp list` and `claude mcp get lab`, with `--debug-file` | `✔ Connected`; the debug log shows protocol 2026-07-28 negotiated, `hasTools: true`, no prompts or resources, server name `lab`; `get` shows the header and `Timeout: 300000ms`. The tool list itself is fetched only in a model session, so the six tools were not seen through Claude Code |
| Claude Code 2.1.327, stdio | The same with `{"type":"stdio","command":"uv","args":["run","--project",<repo>,"broadbox","call","--bridge"],"env":{"BROADBOX_URL":...,"BROADBOX_CREDENTIAL":...}}` | `✔ Connected` through the bridge; 2026-07-28, `hasTools: true`, name `lab` |
| Claude Code 2.1.327, wrong credential | An HTTP entry with `Bearer bbx_wrong` | `✘ Failed to connect`: "Server rejected the configured Authorization header (HTTP 401)", with our JSON body; no OAuth attempt, since a header was set |
| Codex CLI 0.169.0 | `CODEX_HOME` in a scratch directory; `codex -c 'mcp_servers.lab.url="..."' -c 'mcp_servers.lab.http_headers={"Authorization"="Bearer ..."}' -c mcp_servers.lab.tool_timeout_sec=300 mcp get lab` | Parsed as `transport: streamable_http`, the header, `tool_timeout_sec: 300`. `codex mcp list` does not connect, so the connection was not checked through Codex |
| OpenCode | Not installed on the build Mac | Not checked. The printed form is the V2 one of the official docs (`mcp.servers.lab`, `type: remote`, `headers`, `timeout.execution` in ms) |

Formats were taken from the official documentation: code.claude.com/docs/en/mcp (`--transport http`,
`--header`, `add-json`, per-server `timeout` in ms, `.mcp.json` `type: http`, `claude mcp list` health
status); learn.chatgpt.com/docs/extend/mcp (Codex `url`, `http_headers`, `bearer_token_env_var`,
`tool_timeout_sec` default 60, project `.codex/config.toml` for trusted projects) and its config reference
(`web_search = "disabled"`); opencode.ai/v1/docs/mcp-servers and opencode.ai/v2/mcp-servers (V1 `mcp.<name>`
with a numeric `timeout`; V2 `mcp.servers.<name>` with a `timeout` object). `ENABLE_TOOL_SEARCH=false` and
`--disallowedTools WebSearch WebFetch` are contract 12.3's settings; the flag exists in Claude Code's `--help`.

## Deliberate differences from the contract, and where it is silent

1. **The opening message is written to a file** (`<run>/opening-message.txt`). 12.4: "It is never written to
   disk as an instruction file". It is not one: it sits in the run folder, outside the agent's folder, for the
   creator to paste, because under `serve` there is no runner to pass it as the prompt.
2. **The lab folder is `<agent's folder>/lab`**, not `<run>/lab`, and `serve` writes it. 7.15 has the runner
   mount it "at `lab/` in the agent's working directory"; 17.5 says that over plain MCP there are no report
   files. On the creator's own machine the box server can write them, and putting them in the folder the agent
   is started in makes the run rule "saved as files under lab/ in your working directory" true. The agent's
   folder is outside the sandbox and the repository by default (see `broadbox serve` above).
3. **The run-limits values describe the machine, and nothing enforces them.** 12.5: "The runner's
   configuration for the host class". There is no container under `serve`. The spending line says there is
   no cap. The wall-clock limit is the only one the box server enforces.
4. **180 minutes by default.** 12.5 names "the runner's standard limit" without a number; 180 is 12.4's worked
   example. A variant's `limits.run_minutes` replaces it (`serving.declared_run_minutes`). `--minutes` overrides
   both, higher or lower: 5.4 lets BroadBox only lower a declared value, but `serve` is the creator's own run.
5. **The web line is not enforced.** A sandbox without `web_access` tells the agent "The web cannot be
   reached from this run." Under `serve` the printed settings turn off each program's web tools (12.3), but
   the agent's shell can still reach the web; `serve` says so to the creator.
6. **Resume.** 12.10: "Wall-clock time counts only while the agent is running." The box server's clock runs
   from the run's start, so time passes while a run is not served, and `serve --resume` says so. A resumed
   run gets a new credential: the old one is never stored (12.2: it "dies with the run").
7. **The end reason when the creator stops `serve` is `cancelled`** (responsible: operator, 11.6). The
   contract does not say who stops a plain-MCP run.
8. **The run record gains a `launch` group** naming `broadbox serve`, the transport, `agent_isolated:
   false` and `agent_dir`. 11.4 has no field for the plain-MCP path; `purpose: creator_local`, `agent_identity_source:
   self_reported` and `world.entrant_view: creator` are the contract's own labels and are all set.
9. **`broadbox call` exists.** 7.14: "BroadBox ships no helper program for calling the tools, since that would
   change the condition for every agent." It is the creator's tool (smoke tests, a person or a script playing
   a sandbox): nothing the agent reads mentions it, and under the runner it is not in the agent's container.
   An agent connected through `serve` is not isolated and could find it, as it could write its own client.
10. **The stdio bridge is `broadbox call --bridge`**, built on the SDK, not the pull request #30
    `mcp_stdio_bridge.py` that 7.1 names for the runner. It serves `serve` only.
11. **The `files` argument** of `check_submission` and `submit` over plain MCP (8.5, 17.5) is not offered:
    under `serve` the box server reads the agent's `submission/` itself (`server/AGENTS.md`, difference 2).
12. **Older protocol revisions.** 7.1 names 2025-11-25 and 2026-07-28; the SDK also accepts the older
    handshake revisions, and they are not refused.
13. **Hints.** Only true hints are sent (`readOnlyHint` on `describe`, `status`, `check_submission`;
    `idempotentHint` on `run_experiment` when `repeats` is `same`). A false hint is left out, not sent as false.
14. **The 401** has a small JSON body (`error: unknown_credential`, a sentence) and `WWW-Authenticate: Bearer
    realm="lab"`. The contract fixes no form.
15. **No seed secret.** 12.9 has "a local secret made at install"; it is not built, so `serve` runs without
    `host_secret` and the box server draws a random secret for each run, kept in `<run>/host/evaluation.secret`
    and read again by `--resume` (`server/AGENTS.md`, silence 15). The run record says
    `environment.evaluation_secret: generated_for_this_run`.
16. **Three malformed inputs are answered by the SDK, not by the box server.** 7.2: every failure the agent
    causes is a tool result with `ok: false`. The SDK parses the HTTP body before any of our code runs, and its
    parser rejects three things with HTTP 400 and a JSON-RPC error `-32700` ("Parse error: ..."): values nested
    deeper than about 250 levels ("recursion limit exceeded"), an integer of 4,300 digits or more ("number out
    of range"), and a lone surrogate escape such as `"\ud800"` ("unexpected end of hex escape"). The agent gets
    a protocol error in place of a free refusal; nothing is charged, logged or counted, and the run goes on.
    This is a known limit: fixing it means reading the body ahead of the SDK. The same values sent to the
    plain `BoxServer`, or inside a `request` or `answer` sent as JSON text, are free refusals
    (`invalid_request`, `invalid_submission`), and everything smaller than those three limits that reaches the
    box server over MCP (NaN, Infinity, 2^70, `1e400`, nesting of 33 to about 250 levels) is too.

## Easy to get wrong

- Never let the SDK see non-object `arguments` without the middleware; never raise from a handler for
  anything the agent sent.
- Stateless HTTP is what keeps runs off MCP sessions; switching it off would key work on `Mcp-Session-Id`.
- `uvicorn.Server` runs in a thread with our own bound socket (port 0 works; `HttpServer.port` is the real
  one). It installs no signal handlers off the main thread; `serve` sets SIGINT and SIGTERM itself.
- Tests: `tests/mcp_server/` uses the inline backend for speed except `test_serve_command.py`, which runs the
  real command (worker backend). The undelivered-reply tests drive the ASGI app directly, since only there can
  a client vanish at a chosen moment. `test_mcp_review_fixes.py` holds the cases an adversarial review found
  (a dropped client's immediate retry, a second `serve` on one run, malformed arguments as raw JSON-RPC text,
  a stalling answer), over real HTTP.
- `gone_at_delivery` is called from the box server's worker thread while the event loop sets `client_gone`.
  Both are single attribute reads and writes; do not add state there that needs a lock.
