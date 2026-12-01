# `broadbox.server` and `broadbox.records`: the box server for one run

Contract v3 sections 7 (tools, request path, charging, log, notebook, lab folder), 8.1 to 8.4 and 8.8 to 8.14
(final submissions), 9.3 and 9.7 (listed held-out refusal, the release rule), 10.1 to 10.7 (evaluation), 11.2 to
11.6 (run-start lookup, run record, outcome), 14.1 (wet results), and the changes of 2026-11-18 in
`src/broadbox/AGENTS.md`, which win where they differ. Tests: `uv run pytest tests/server tests/records`.

The box server owns everything between the agent and the sandbox's code. Its guarantees are the product:
only a stored, valid report is charged; every refusal is free and explained; a refused answer never locks; a
missing answer gets no number, never 0; nothing hidden reaches the agent. Each has tests named for it.

Not here: transport (MCP, HTTP, the run credential), the agent's container, the runner. `BoxServer` is a plain
Python object; `broadbox.mcp_server` wraps it.

## Files

| File | What it holds |
|---|---|
| `opening.py` | `open_run`, `reopen_run`, `RunOpenError` |
| `server.py` | `BoxServer`: the six tools, the queue, budget and time, `describe`, `status`, the notebook, how a run ends; `finished`, `status` waits, the host's state file, pending deliveries and the inbox; `MeasureLine` |
| `experiments.py` | `ExperimentPath` (mixin): the thirteen steps of 7.5 and both database writes; each measurement in its own thread (`_measure`, `_conclude`, `_write_two`) |
| `handin.py` | `HandIn` (mixin): `check_submission` and `submit` as one pipeline, the lock, run-end collection |
| `submission.py` | The built-in checks per field type (a file field's value is what `formats.read` made of it), the canonical form, the placeholder tag. Pure functions |
| `collect.py` | File answers (8.5): `FolderCollector` reads the declared files of `submission/` safely; `FileStore` keeps frozen copies under the run folder's `files/` |
| `formats.py` | The file formats of 8.5 per type (`.csv`, `.json`, `.jsonl`, `.txt`, `.md`, `.npy`, each optionally `.gz`): readers that turn a file into the inline shape, and writers for in-memory answers |
| `programs.py` | Program answers (8.7): the run check, phase 1 (predict and freeze), the seeds, the prediction checks, the executor's identity, what `evaluate` receives |
| `evaluation.py` | The final evaluation (10.5) and what the agent may see after the lock (9.7) |
| `recording.py` | Builds and writes the run record, the reasoning record and the locked submission |
| `lab.py` | The lab folder, and the generic summary of a large report |
| `report_files.py` | Files inside a report (6.3 `File`, 7.15) and `experiment.bulk_fields`: the checks, paths in place of files, the host store by digest, the report digest that covers files, the conversion of bulk fields. Its docstring states the choices the contract leaves open |
| `store.py` | The SQLite database and its schema |
| `envelope.py` | `ToolResult`, and the form of every success, refusal and fault (7.2) |
| `reading.py` | Exact numbers, tolerant reading, the bounds on what an agent may send (`check_bounds`, `parse_text`, `preview`), `RunStateError` |
| `lock.py` | `RunLock`: the exclusive lock on `host/run.lock` that makes a run have one live box server |
| `queue.py`, `clock.py`, `platform.py` | The per-run queue; `SystemClock`, `ManualClock`; the platform numbers of 7.16 |
| `strategy_box.py` | `StrategyBox`, `StrategyOutcome`, `run_strategy` |
| `records/run_record.py` | Identity, end, rolled-up evaluation status, result class (11.4, 11.6) |
| `records/evaluation_record.py` | The evaluation key, seeds combined to one result, the record (10.5) |
| `records/reasoning.py` | The reasoning record as JSON and Markdown; the judges' packet (11.10) |

Every sentence an agent reads comes from `broadbox.text` (`text/results.py` for result messages and problem
words, `text/tools.py` for tool definitions and argument checks). Add sentences there, never here.

## API (import from `broadbox.server`)

```python
open_run(sandbox, *, run_dir, task="default", variant="default", world=None, seed=None, lab_dir=None,
         limits=None, clock=None, backend="worker", store=None, host_secret=None, purpose="creator_local",
         opening_message=None, identity=None, fault_limit=5, scoring_version=1, run_id=None, world_set=None,
         source="local", executor=None, executor_image=None, allow_local_executor=False,
         reply_seconds=30, gpus=None) -> BoxServer
reopen_run(run_dir, sandbox=None, *, clock=None, backend=None, store=None, host_secret=None) -> BoxServer
run_strategy(sandbox, strategy, *, task="default", variant="default", world=None, seed=None, run_dir=None,
             rng_seed=0, backend="inline", sample=False, **open_options) -> StrategyOutcome
```

- `sandbox`: a sandbox folder, or an open `Runtime` (then the caller closes it, and `task`, `variant`,
  `backend`, `store`, `host_secret` are the runtime's). `world` or `seed` picks the world; a fixed-world sandbox
  takes neither. A sandbox with any reader or runtime problem does not start (`RunOpenError.problems`).
- One live box server per run. `open_run` and `reopen_run` take an exclusive lock on `host/run.lock` before
  anything else and raise `RunOpenError` ("Another box server is serving the run in ...", with the holder's
  process id, host and start time) when another box server holds it, in this process or any other. The lock is
  held until `shutdown()`; the operating system releases it when the process dies. `broadbox serve --resume`
  prints that message and exits with code 1.
- `host_secret`: the secret the evaluation seeds are derived from (10.7). Given (or carried by the `Runtime`),
  it is used and never written anywhere; `reopen_run` must be given it again and refuses without it. Not given,
  `open_run` draws 32 random bytes for this run and keeps them in `host/evaluation.secret` (mode 600), which
  `reopen_run` reads. There is no fixed fallback: `platform.LOCAL_EVALUATION_SECRET` is `broadbox check`'s own
  public secret and a run never uses it unless a caller passes it. The run record says which case applied in
  `environment.evaluation_secret` (`host` or `generated_for_this_run`), and each evaluation record in
  `seed_secret`; neither holds the value.
- `limits`: `broadbox.text.RunLimits`, the six values of 12.5. `run_minutes` is the wall-clock limit.
- `clock`: any object with `now()` returning an aware UTC `datetime`. Tests use `ManualClock().advance(minutes=)`.
- `backend` defaults to `worker` for a run and to `inline` for `run_strategy`. Never play an agent on `inline`.
- `reply_seconds`: how long `run_experiment` waits for a measurement before it answers `running` (7.5; 30).
  `None` waits for every measurement (tests); `0` answers `running` at once unless it already ended.
- `gpus`: the GPUs the sandbox's code may use (`all`, `1`, `device=0`), passed to the backend (see
  `runtime/AGENTS.md`). Kept in the run's settings, so `reopen_run` uses it again; recorded as
  `environment.sandbox_gpus`.
- `purpose`: the run record's `purpose` (11.4). On `creator_local` the agent is shown every result after the lock.
- `opening_message`: a `broadbox.text.OpeningMessage`; its two digests and the run-rules version are recorded.
- `identity`: the runner's groups of the run record (`agent`, `launched_by`, ...). It cannot replace a group the
  box server writes.

### `BoxServer`

| Member | Meaning |
|---|---|
| `describe(arguments=None, *, client=None) -> ToolResult` | 7.11. `section` optional |
| `run_experiment(arguments=None, *, client=None, client_gone=None)` | 7.5. `request`, `rationale` (required), `request_id`. `client_gone`: a callable the transport passes; asked once at step 13, still inside the queue, and when it returns true the charged result is recorded as undelivered before the next call can start |
| `status(arguments=None, *, client=None)` | 7.11. `experiments: {from, to}`, `notebook: {from, to}`, `experiment`, `offset`, `wait_seconds` (0 to 240: return as soon as a running experiment finishes) |
| `write_notebook(arguments=None, *, client=None)` | 7.12. `entry` |
| `check_submission(arguments=None, *, client=None)` | 8.2. `answer`. Never locks |
| `submit(arguments=None, *, client=None)` | 8.2, 8.3. `answer` |
| `tools`, `tool_definitions()` | The tool names this run offers (no `run_experiment` at budget 0), and each tool's `name`, `description`, `input_schema`, `read_only`, `idempotent` |
| `mark_undelivered(experiment)` | The transport calls it when a charged experiment's reply could not be sent (7.8, case 3) and the client was still there at step 13 |
| `state`, `time_is_up()`, `refused_calls()` | For a host that serves the run (`broadbox serve`): `open`, `locked` or `ended`; whether the wall-clock limit has passed; every refused or faulted call counted as `[{tool, code, count}]` |
| `close(reason="agent_finished") -> dict` | Ends the run for an `end.reason` of 11.6; an open run gets the final collection first. Returns the run record. The first end stands |
| `evaluate(*, result_set=None, sample=False, retry=False) -> dict` | The final evaluation; returns the evaluation record. Raises `RunStateError` while the run is open |
| `released_results()` | What `status` adds as `results`, or None |
| `run_record()`, `reasoning_record()`, `locked_submission()`, `description()`, `write_records()` | The records as data; the locked submission in canonical form (exact decimals); `describe`'s content without budget and time |
| `recover() -> int` | What `reopen_run` runs, under the run lock and in the queue: abandons `running` rows and releases their reservations, rebuilds the lab folder and the records. The only place a stale reservation is released |
| `shutdown()` | Closes the database (and a runtime this object opened) and releases the run lock. The run's state is untouched; an experiment still measured stays `running` for `reopen_run` |
| `deliver(reference, report=None, *, cost=None, fault=None) -> dict` | 14.2 step 5, host only: the report (or why the job failed) of a pending experiment. Returns `{ok, experiment, status, detail}`. Checked like any report; charged once |
| `process_inbox() -> int` | Delivers every file in `host/inbox/` (written by `broadbox deliver`) and moves it to `host/inbox/done/` with its outcome; one that may still find its experiment (`retry`) stays and is tried again while the run is open. A thread calls it every second once a pending experiment exists |
| `state_snapshot()`, `publish_state()`, `state_path` | The host's state file `host/state.json` (see "Slow and pending experiments") |
| `rt`, `world`, `variant`, `run_dir`, `run_id`, `purpose` | What the run plays |

A tool method takes the raw arguments (any value at all) and returns `ToolResult(content, is_error)`:
`content` is one JSON-serialisable dict, `text` its compact JSON (the one text block of 7.2), `to_mcp()` the MCP
tool result. No exception escapes a tool method: a failure of the box server itself is a `server_fault` with a
fault id, its traceback in `host/operator.log` only. No argument makes a tool method take more than a bounded
time (see "What an agent may send"). `client` is an optional dict of client facts (7.9), stored
with the call. Host-side methods (`close`, `evaluate`, `open_run`) do raise on misuse.

Threads: `run_experiment`, `write_notebook`, `check_submission` and `submit` go through one queue per run,
one at a time in arrival order; a call that finds 32 already waiting gets `busy`. `describe` and `status` do
not wait in it, so `status` answers while an experiment runs, and a `status` that waits holds nothing. Each
measurement runs in its own thread and outlives its call when it is slow (next section). One `Runtime` may serve several runs, but not
several runs calling at the same moment unless its backend is safe for that.

### `StrategyBox(server, name)` and `run_strategy`

The box a scripted strategy plays through (6.9): `describe(section=None)`, `run_experiment(request,
rationale=None)`, `status(**paging)`, `write_notebook(entry)`, `check_submission(answer)`, `submit(answer)`, each
returning the result's `content`. It fills the rationale, writes the first notebook entry before the first
experiment and a final entry before `submit` unless the strategy wrote one after its last charged experiment.
The fixed text is in `text/results.py`. With a budget of 0 it writes only the final entry. `describe()` (and
`describe("experiments")`) always carries the whole public description under `public`, every list in full: an
agent's `describe` shortens a large one to a summary because the agent can read the lists in `lab/public/`, and a
strategy, which plays in the agent's position, has no lab folder. What `describe` returns over MCP is unchanged.

`run_strategy` opens a fresh run, plays, submits, evaluates and returns `StrategyOutcome`: `name`, `role`, `ok`,
`error`, `answer`, `receipt`, `submission` (the locked answer, plain JSON), `evaluation` (the record), `results`,
`run_record`, `experiments_charged`, `run_dir`. A strategy that crashes or is refused ends its run with
`agent_program_error`. `sample=True` evaluates a wet sandbox on its sample results.

## Slow and pending experiments (7.5, 7.11, 7.1, 14.2; built 2026-12-01)

- **Write 1, then a thread.** After write 1 the call starts `_measure` in a thread and waits on the job's event
  for `reply_seconds`. Ended by then: the call answers as before (report, refusal or fault). Not ended: the row
  gets its number and `slow = 1` (`_answer_running`, under the job's lock, so the measurement cannot conclude in
  between), and the call answers `{"experiment": N, "state": "running", "message": ...}`, free so far.
- **Write 2 from the thread.** `_conclude` takes the books lock (`_books`, an RLock), then the job's lock, then
  the store's: one order everywhere, never the run's queue (a thread that must end the run, after a fault limit,
  starts `_end_outside`, which waits for the queue like any host call). Write 2 is unchanged; a slow row keeps
  its number and gets `finish_ord`, the order it finished in. The lab folder is written before the job's event
  is set, so a report is on disk when the agent hears of it.
- **Order.** Every job joins `MeasureLine` at reservation, in the call's own thread. With `repeats: fresh` or a
  world that changes, a job waits for its turn there and measures alone, reading the noise counts and the hidden
  state its predecessors left; otherwise it leaves the line and measures at once. A report measured in parallel
  on a world state that another experiment changed meanwhile is measured again, in order: `_conclude` checks the
  state version under the books lock and returns False, so no change can land between the check and the charge
  (code review, 2026-12-01: the check used to run outside the lock and could lose the world's first change).
- **A retried stage lock.** `submit` repeating the stage just locked (the receipt never reached the agent) returns
  that stage's stored receipt and `next` again, marked `replayed` (`_replay_stage_lock`), instead of a refusal
  against the stage now open. Only an answer that the open stage refuses is tried this way.
- **`finished` (7.1).** `_call` wraps every tool result with `_with_finished`: the slow rows that ended since the
  previous result (`announced = 0`, `status` charged, refused or faulted), inserted before `budget`, one line
  each appended to `message`. `_announce` counts them and wakes `status` waits (`_finished`, a Condition).
- **Gates.** A running row holds a place against `experiment.limit` and its quote stays in `reserved`.
  `one_at_a_time` refuses with `experiment_running`. Step 7 replays a `running` reply for a `request_id` or an
  undelivered reply, and under `repeats: same` answers an identical request with `repeat_of`, free.
- **Endings.** The lock (`handin.py`) and the end of the run (`_end`) call `_abandon_rows()` first: running rows
  become `abandoned`, reservations released, the lock receipt gets `stopped_running`. A report arriving later,
  or after the time limit for a row already answered `running`, is stored in `late_report` and never charged.
  `recover()` after a restart: a row with a pending reference and a number stays `running`; a row answered
  `running` becomes `faulted` (new fault id, `announced = 0`); any other is `abandoned`.
- **Pending (14.2).** `oracle` returning `PendingReport` keeps the row `running` with `reference` (one issued as
  `p_<hex>` when missing; a reference another experiment of the run already has, or one over 200 characters,
  ends the experiment as a free `bad_return` fault, since no delivery could reach it) and answers `running` at
  once. The state file lists each pending row with its reference. `deliver` answers `retry: true` when no row
  has the reference yet or the call has not answered; `process_inbox` then leaves the file in the inbox and
  tries it again while the run is open (code review, 2026-12-01). `deliver` builds the job again when
  the thread is gone (after a restart) and runs write 2 with the delivered report as a `Report`, or a `Fault`
  (`delivered_fault`, or `bad_return` for a report that is not one JSON object or a cost that is not finite).
- **The state file** `host/state.json` (mode 600, written atomically by `publish_state` on every change a runner
  acts on: a `running` reply, a finish, the lock, the end). Fields: `state_version` (2), `run_id`, `state`,
  `closed`, `handed_in`, `submission_source`, `end_reason`, `started_at`, `ends_at`, `ended_at`, `time_is_up`,
  `experiments_run`, `running` (numbers), `pending` (`[{experiment, reference}]`, since version 2), `finished` (`[{experiment, outcome, at}]` in
  finishing order), `wake_message` (12.4's fixed text for the last one, or null), `serial`, `written_at`. It
  names no hidden value and is never in `lab/`.
- **`status`.** `running`: `[{experiment, request (short form), since, quote}]`. `not_charged`: slow rows that
  ended faulted (`fault_id`) or refused (`problems`). `experiment: N` shows a running, stopped or faulted one with
  its `state`.

## The run folder

`lab/` is the only part an agent may see: the runner mounts it read-only at `lab/` in the agent's working
directory. Everything else stays on the host. `host/` holds what even the run's owner does not get.

| Path | Written | Contents | Who may read |
|---|---|---|---|
| `lab/description.json` | At open | The four sections of `describe` and the public description | Agent |
| `lab/public/public.json`, `lab/public/<name>.json` | At open | The public description, and each of its parts | Agent |
| `lab/experiments/NNNN/request.json`, `report.json` | Each charged experiment | The request in canonical form; the whole report | Agent |
| `lab/experiments/NNNN/<name>` | Each charged experiment whose report holds files | Each file, by its name; the report holds its path | Agent |
| `lab/experiments.jsonl` | Each charged experiment | One line: `experiment`, `at`, `request`, `rationale`, `cost`, `files` (when the report holds files), and `report` or `report_file` | Agent |
| `lab/notebook.md` | Each entry | The read-only copy of the notebook | Agent |
| `run.json` | At open, at the end, after each evaluation | The run record (11.4, 11.6). No host-only field | Owner |
| `config.json` | At open | The effective configuration in canonical JSON; its digest is `sandbox.config_digest` | Owner |
| `submission.json` | At the lock or a valid collection | `digest`, `locked_at`, `source`, `canonical` (the RFC 8785 text that was hashed), `submission` | Owner |
| `reasoning.json`, `reasoning.md` | When the run ends, and after each evaluation | The reasoning record: what graders read | Owner, graders |
| `evaluation/<id>.json` | Each evaluation | One evaluation record. Reasons may mention hidden things (10.3) | Owner, within the release rule |
| `judging/<packet_id>.json` | Each official evaluation with judged results | One packet per rubric. Identity strings not yet redacted | Graders, after redaction |
| `host/box.sqlite` (+ `-wal`, `-shm`) | Always | The database below | Host |
| `host/run.lock` | At open and each reopen | The lock file. One JSON line: `pid`, `host`, `since` of the box server that holds it (a courtesy; the lock is the operating system's) | Host |
| `host/evaluation.secret` | At open, when no host secret was given | The run's own evaluation secret, as hex, mode 600 | Host only: with it and the world set, the evaluation seeds can be computed |
| `host/operator.log` | Each fault | JSON lines: `fault_id`, `tool`, `function`, `reason`, `detail` (tracebacks, creator messages) | Host |
| `host/worlds/<world_id>/` | At open, when the caller gave no store | The world store: `record.json` holds the seed | Host |
| `host/candidate/submission/` | Each `check_submission` and refused `submit` | The files of the last answer checked, in `submission/`'s layout: what run-end collection takes (D35) | Host |
| `host/files/<sha256 hex>` | Each charged experiment whose report holds files | Each file's bytes, named by digest; the `files` column of `experiments` says which experiment holds which | Host (the lab copy is the agent's) |
| `host/evaluation/<id>.detail.json` | When `evaluate` returned them | `per_case` values and the operator's problems | Host |
| `host/state.json` | At open and each change a runner acts on | The state file (see "Slow and pending experiments"), mode 600 | Host |
| `host/inbox/*.json`, `host/inbox/done/` | `broadbox deliver` | Deliveries of pending reports; each moved to `done/` with its `outcome` | Host |

No seed is in any of these except the world record; `host/evaluation.secret` is what the evaluation seeds
are derived from, and nothing else holds it (not the database, not a record, not a log). The lab folder and
the records are rebuilt from the database by `recover()`, so a crash between a database write and a file write
loses nothing.

## The database (`host/box.sqlite`)

SQLite in WAL mode. Every write is one `BEGIN IMMEDIATE` transaction, so a write is all or nothing. That alone
does not make the budget safe: the queue, the caches and the judgement of which `running` row is stale live in
one process, so the guarantee "never more than the budget" rests on the run lock (`lock.py`), which makes this
box server the database's only writer. Credits are exact decimals stored as text.

| Table | One row per | Columns that matter |
|---|---|---|
| `run` | The run | `run_id`, `world_id`, `task`, `variant`, `config_digest`, `settings` (JSON for `reopen_run`), `budget`, `spent`, `reserved`, `experiments_run`, `hidden_version`, `faults_in_a_row`, `started_at`, `state` (`open`, `locked`, `ended`), `end_reason`, `ended_at`, `next_ord`, `candidate` (the last answer sent to `check_submission` or a refused `submit`) |
| `experiments` | `run_experiment` call (the experiment log of 7.9) | `seq`, `ord`, `status` (`running`, `charged`, `refused`, `faulted`, `abandoned`, `repeat`), `number`, `code`, `problems`, `fault_id`, `fault_detail` (host only), `request` (canonical; a refused one as sent, up to 4 KB), `request_digest`, `rationale`, `request_id`, `tolerated`, `quote`, `cost`, `spent_before`, `spent_after`, `reserved_after`, `report`, `report_digest`, `report_path`, `repeat_of`, `replayed`, `noise` (host only: key ids and counts, never a seed), `hidden_version`, `stamp`, `arrived_at`, `finished_at`, `delivered`, `client`, `channel`, `slow` (answered `running`), `reference` (pending), `announced` (listed under `finished`), `finish_ord`, `late_report` |
| `calls` | Tool call, all six tools | `ord`, `at`, `tool`, `ok`, `code`, `ref`, `client` |
| `notebook` | Entry | `entry`, `ord`, `text`, `stamp` |
| `attempts` | `check_submission` or `submit` | `ord`, `at`, `tool`, `verdict` (`valid`, `locked`, `replayed`, `refused`, `fault`), `code`, `problems`, `digest`, `stamp` |
| `submission` | Stage (one, `final`) | `canonical`, `entry` (the `outcome.submission` entry of 8.14), `receipt` |
| `evaluations` | Evaluation | `id`, `key`, `official`, `at`, `record`, `detail` (host only) |
| `noise_counts` | Noise key | `key_id`, `draws` (added only in the store-and-charge write) |
| `hidden_states` | State version of a world that changes | `version`, `seq`, `state`, `digest` |

Write 1 (reserve): checks `spent + reserved + quote <= budget`, inserts the `running` row with the request, the
rationale, the quote and the stamp, adds the quote to `reserved`. Write 2: stores the report, adds the cost to
`spent`, releases the reservation, numbers the experiment, adds the noise draws, sets `charged`; or releases the
reservation as `refused` or `faulted`. Write 2 is defensive: inside its transaction it reads the row and the
books again and commits no charge unless this call's own row is still `running` and `spent + reserved <=
budget`; otherwise the call ends as a free `server_fault` ("write 2 refused" in the operator log).

A `running` row is judged stale, marked `abandoned` and its reservation released in one place only:
`recover()`, which `reopen_run` runs under the run lock. Never during normal operation, where a `running` row
is an experiment being measured; the lock and the end of the run stop running rows on purpose (14.2). A call that fails between its two writes gives back its own reservation
(`_give_back`) and nobody else's.

## Evaluation

`server.evaluate()` is called by the host after the lock or the end of the run; nothing starts it by itself.

- No submission: every declared result is `missing` with the end reason, and creator code is not called.
  A collected answer that failed the checks: every result `invalid`.
- Otherwise `rt.evaluate` once per evaluation seed, or `rt.oracle` in final mode when the scored field is a
  `request` (results read by `from_report`). Seeds come from `runtime.evaluation_seeds` and the run's
  secret (the host's, or the one drawn for this run); only their count and `seed_secret` (which of the two, not
  the value) are recorded. A fault makes every computed result `evaluation_error`, with the traceback in the
  operator log. The `Call.log` passed is the run's charged experiments with their rationales; the runtime
  removes `rationale` and `notes` before creator code reads `context.log`, so no score rests on the agent's
  reasoning (change 1).
- A result whose `reads` names an absent field is `missing`, whatever creator code returned.
- Judged results are `pending`, with one packet per rubric in `judging/`.
- A wet task with no result set: computed results with `truth: measured` are `pending` and `evaluate` is not
  asked for them. `evaluate(sample=True)` uses `rt.sample_result_set()`; every scored result then carries
  `sample_only: true`, the record is not official (not in `run.json`, never shown to the agent).
  `evaluate(result_set=text)` is a loaded lab result set.
- An evaluation that exists under the same key is returned as it is. `retry=True` reruns one that ended in
  `evaluation_error`; the new record names the old one in `supersedes`.

Each result holds `status`, and when scored `value`, `per_seed`, `sd`, `n`, `of`; then `reason`, `direction`,
`role`, `method`, `truth`, `release_class`, `cases`, `held`; a judged result `rubric_digest`, `judges`,
`judges_answered`. A result without a number has no `value` key.

## Program answers (8.7)

A `program` field is a folder, `submission/<folder>/`, collected like a file answer (`collect.collect_folder`):
regular files and folders only (a link, a hard link or a special file is a problem naming its path), Python's
caches left out, the caps of `executor.artifact_mib`, `executor.file_mib`, 10,000 files and 20 levels enforced
while reading, every file kept by SHA-256 in `files/` and a manifest kept the same way. The field's canonical
value is `{"folder", "manifest": "sha256:...", "files", "bytes"}`: the manifest's digest stands for the code. The
entry file must sit at the top of the folder (a free problem before anything runs).

- **The run check** (`programs.run_check`), step 4 of the pipeline for `check_submission`, `submit` and run-end
  collection: the program on every example request (`examples/request.json`) and the first one again with the
  same seed, under the scoring limits, in the run's executor. Any request not `ok` refuses the call with
  `run_check_failed` (free), each problem holding the status and the program's error tail. For a field with
  `seed_argument`, a second call that does not give the first one's output also refuses it (Kevin, 2026-11-26;
  contract 8.7 said "a note, never a refusal"); without a seed it stays a note. No extra call: the repeat was
  already made. An `executor_error`
  is a `server_fault` with a fault id instead. The verdict is kept under `host/executor/run_checks/` by the
  manifest, the log's digest, the examples and the executor's identity; the lock records that key and identity
  in the submission entry (`run_checks`). An answer equal to the sandbox's example program is a placeholder.
- **Phase 1** (`programs.phase_one`, from `evaluation._programs`): only when a computed result reads the field.
  The sandbox's example program runs on the first example request before and after (a failure is the platform's
  for every request); then the frozen program once per case input of the set it `predicts`, with the case's seed
  (HMAC of the run's evaluation secret, the world set, the scoring version and the case id, cut to 31 bits). Each
  `ok` prediction goes through `programs.prediction_problems`: `prediction_schema` (default: the report schema)
  with array parts skipped, then `validate_prediction` with each array as `{"shape", "dtype"}`; a problem makes
  it `invalid_output`. The freeze record (`host/predictions/freeze-<manifest>.json`) and the frozen predictions
  (`<sha256>.json`, `<sha256>.npy`) stay on the host with the statuses, the error tails and the executor's
  identity. It is written once: a later evaluation reads it, and `retry=True` runs again only the requests that
  ended `executor_error`. Phase 1 under an executor other than the run check's makes every request
  `executor_error`.
- **Phase 2**: `evaluate` receives the field as a list in set order of `{"id", "status", "prediction"?}`, each
  array a read-only numpy array opened from `host/predictions/` (`wire.ArrayFile`, `Call.files_dir`).
  `failed_request: invalid` (the only one built): a request not `ok` makes every result reading the field
  `invalid` ("4 of 5 requests answered") and creator code is not asked for it; a request still
  `executor_error` makes them `evaluation_error`. The evaluation record's `programs` holds only counts by status,
  the set, `frozen_at`, a fingerprint (HMAC of the predictions' digest with the run's secret) and where it ran.
- **Which executor**: `open_run(..., executor=None, executor_image=None)`: `docker` with the `docker` backend,
  else `local`. `local` is refused (`RunOpenError`) for any purpose other than `creator_local`: it runs the
  program without isolation (`programs.check_allowed`). `allow_local_executor=True` skips that rule, for
  `broadbox check`'s probe runs only (some open with `purpose: standard`); never for a run an agent plays.

## Deliberate differences from the contract

1. **The evaluation is started by the host.** 10.5: "The evaluation starts when the last stage locks or when the
   run ends, whichever comes first. It runs as a separate job". The box server has no job runner: the runner (or
   `run_strategy`) calls `evaluate()`. `submit` never waits for it either way.
2. **File answers are collected from the folder beside `lab/` (built 2026-11-24).** 8.5 has the runner copy the
   declared files out of the agent's container, and gives a plain-MCP agent a `files` argument because "an
   agent connected over plain MCP has no folder the runner can read". Under `broadbox serve`, in `check` and in
   scripted strategies that premise does not hold: the agent's folder is on the same computer, and `serve`
   created it. So the box server reads `<lab_dir>/../submission/` itself (`collect.FolderCollector`, recorded as
   `collected_by: "folder_snapshot"`, a value 8.12 does not list), with the runner's rules: declared names only,
   regular files only (no symbolic or hard links, devices, sockets or folders), caps while reading, a SHA-256 per
   file. The `files` argument is not offered: an agent program's tool call is written by the model, so it would
   carry the file through the model, which is what file answers avoid. The runner's archive collector plugs in
   beside `FolderCollector` when the runner exists. Collection runs at every `check_submission` and `submit`
   (step 1 of 8.2) and at run end (8.12, step 1). Each `check_submission` and refused `submit` also rebuilds the
   files it checked in `host/candidate/submission/`; run-end collection takes those with the last inline
   candidate, and the files as they stand only when the agent never sent one (decision D35, 2026-11-26).
   Frozen copies live in the run folder's `files/`, named by SHA-256; checks, the lock and `evaluate` read
   them. `stage_answer(answer)` is the in-process way to hand in a whole in-memory answer (it writes each file
   field with `formats.write`); `check` and `StrategyBox` use it. It is not a tool.
3. **`describe` leaves the task name out.** 7.1: "The agent never sees or sends a sandbox, variant, world or task
   name." 6.6 puts `task` in `public` for public-only functions, and `rt.public(world)` carries it. Validators
   receive `rt.public(world)`; `describe` and the lab folder show it without `task`.
4. **No `notebook_review` result.** 10.14 adds it to every task; the configuration reader does not, because its
   rubric is being redrawn (change 5). Every run still writes the reasoning record that review will read.
5. **`environment.limits` holds `memory` and `disk` as the runner's text**, not `memory_mb` and `disk_mb` (11.4):
   `RunLimits` carries them as text for the run-limits block.
6. **Numbers are given at the answer, not at reservation (2026-12-01).** 14.2 numbers an experiment when it is
   reserved. Here a number is given by the `running` reply or by write 2, so a fast call that is refused or
   faults still takes none (7.3). A slow experiment that ends uncharged keeps its number: charged numbers can
   then have a gap. Also new: `not_charged` in `status`, the identical-request repeat of a running experiment,
   the time-limit cutoff for answered rows, and the host's state file and inbox; the reasons are in
   `src/broadbox/AGENTS.md`, "Deliberate differences".
7. **Program answers (8.7), built 2026-11-24.** The run check also runs the first example a second time (the
   determinism note); a different output is a note, not a refusal (8.7 says the check "reports" it). Phase 1 runs
   once per case even with several evaluation seeds, so the reader refuses `final_evaluation.seeds` above 1
   with a program field. The sentinel run of the example program is skipped when the sandbox has none. The
   prediction checks skip array parts in the schema and give `validate_prediction` descriptors. A `submit` that
   arrives before the run's time limit locks even when its run check ends after it: 8.7 makes the run check a
   call the agent waits on, and the agent cannot shorten it. The `docker` executor's image must exist on the
   host (`check --full` builds it; `broadbox.executor.docker.build_command`); a missing image is an
   `executor_error`, which the agent sees as a `server_fault`. The executor's own differences are in
   `executor/AGENTS.md`.
8. **Not recorded:** `overlap`, `derived`, `scorer_image_digest` of the evaluation record; `key`'s
   `repeat_on_key`, `after_run`; `channels`; the flag for refused calls above ten times the charged ones (7.9).

## Where the contract is silent or contradicts itself

1. **`run_experiment` at a budget of 0.** 7.1: "A variant with a budget of 0 has no `run_experiment` in its tool
   list." The object still answers a call: a free refusal with `experiments_closed` (7.4: "That experiments are
   closed for the rest of the run").
2. **The lock ends the run.** 8.2's receipt says "Your run is complete." The outcome is written at the lock with
   `end.reason: agent_finished`; a later `close(reason)` does not change it. What ended the agent's session
   afterwards is the runner's to record.
3. **`sandbox_error`.** 6.10: "A run that cannot go on because of the sandbox's own code ends with the reason
   `sandbox_error`", with no threshold. Five sandbox faults in a row end the run (`fault_limit`); a charged
   experiment or a lock resets the count. Failures of the box server itself do not count.
4. **KB.** "8 KB of compact JSON" (8.5) is 8,000 bytes and "4 KB" (7.9) is 4,000, as the reader's 5 MB is
   5,000,000.
5. **No time limit.** 7.2: `time` is "against the run's limit". Without `run_minutes`, `left_min` is `null` and
   the run never ends on time.
6. **The hand-in gate with no charged experiment.** Change 2: "`submit` needs an entry written after the last
   charged experiment". With none charged, any entry meets it.
7. **A gate and a bad answer together.** 8.2 step 6: "Any problem in steps 0 to 4: Refuse, list every problem";
   8.2: "`submit` with the notebook gate unmet is refused with `notebook_required`". The code is
   `notebook_required`; `problems` holds the gate first, then every problem of the answer.
8. **`validate_submission` runs only on an answer the built-in checks passed.** 8.2 step 3: "on fields that
   passed step 2". A cross-field rule cannot be trusted on half an answer.
9. **A large report.** 7.1: "`report` (inline, or a summary with file paths)". The form is
   `"report": {"too_large_to_show": true, "characters": n, "file": "lab/experiments/NNNN/report.json",
   "summary": {...}}` plus a `message`. `status(experiment=n, offset=k)` returns `report_text`, `offset`,
   `next_offset`, `report_characters`.
10. **`status` beyond the worked example.** Each `recent` item also has `rationale` (change 1), and
    `report_file` in place of `report` when the reports do not fit. Paging adds `experiments`, `notebook`,
    `experiment`, `range: {<what>: {from, to, of}}` and a `message` when less was returned than asked.
11. **`results` in `status`.** 7.11: "the results the release rule allows ... or `"pending"`". The text
    `"pending"` until an evaluation record exists; then per result `{"status", "value", "n", "of"}`. An
    aggregate result is shown at 3 significant figures; one over fewer than 10 cases is
    `{"status": "scored", "withheld": "held until the answer key closes"}`. Reasons are never sent (10.3 rule
    8). On `purpose: creator_local` values are shown in full and nothing is withheld (9.7).
12. **Cases behind a mechanism result.** 9.7: "for a mechanism answer, the number of compared cells". Counted as
    the cells of the fields the result `reads`: every key of a `values` field, each item of a `ranking`, `k` of a
    `selection`, 1 for anything else.
13. **Placeholder shape of a `number`.** 8.10: "All zeros; any single constant". One number is always one
    constant, so only 0 is tagged. `choice` and `json` have no shape.
14. **`public_description_digest`.** 11.2: the run record "repeats" the world's public digest under that name;
    11.4: "Digest of the full `describe` result". `agent_facing.public_description_digest` is the digest of
    `description()`; the world's own is `world.public_digest`.
15. **Evaluation seeds on a host with no seed secret.** 10.7: "derives the seeds from the host's seed secret".
    Without `host_secret` the run draws its own random secret and keeps it under `host/` only, so no agent can
    work the seeds out from the published code. Every evaluation of that run repeats (the secret is stored);
    two local runs of one world do not share seeds. To compare runs on the same seeds, pass one `host_secret`
    to each, as `broadbox check` does with its public one.
16. **`committed_at` earlier than the run** (9.2) is not compared with the injected clock. A run starts only on
    a world that `rt.load_world` returns from the store, so its record was committed first.
17. **An undelivered reply.** 7.8: "The next call of that run with the identical request and notes gets the
    stored result". Any later call with the identical request gets it, while the row is still marked
    undelivered; the replay marks it delivered, unless that client has gone too. The mark is set in two places:
    at step 13 inside the queue when the transport's `client_gone` flag is up, which is what makes an immediate
    retry safe under `repeats: fresh`; and by `mark_undelivered` when the reply fails to send later. A client
    that leaves in the instant between step 13 and the write of the reply is covered only by the second, after
    the queue is free: a retry already waiting in the queue at that instant is measured and charged. A retry
    with the same `request_id` is replayed in every case.
18. **`request_id`** replays charged experiments only. A refused or faulted call stored no result.
19. **A box-server failure after the reserve write** leaves the row `abandoned`, not `faulted`: 7.3 gives that
    ending as "Fault, or no reply after a restart". When the failure is an exception the call gives its own
    reservation back at once; when the process dies the row stays `running` until the run is reopened.
20. **Optional arguments sent as `null`** are read as not given. 7.1 lists three near-misses of a request; this
    one is as unambiguous.
21. **The oracle receives the request as sent** (after tolerant reading); the log, the lab folder, `status` and
    `context.log` hold its canonical form.
22. **A sample evaluation is never official.** 14.1: "labelled `sample_only` and never enters a results table".
    Only results with `truth: measured` wait for the lab.
23. **`refused_calls`** in `status` counts refused `run_experiment` calls. Faults are counted in the run record.
24. **A validator that crashes at run-end collection.** 8.12: "Run the same pipeline". The built-in checks alone
    then decide, and the entry's `notes` say so: a sandbox failure is never the agent's.
25. **What is collected at run end.** 8.12: "the platform takes the answer as it stands". The candidate is the
    last answer sent to `check_submission` or to a refused `submit`, whichever came later, valid or not
    (`run.candidate`). So a valid `check_submission` followed by a refused `submit` of a broken answer collects
    the broken one, and every result is `invalid`: the agent's last word stands.
26. **The hand-in notebook gate does not apply to a collected answer.** The gate (change 2) is a condition for
    `submit` to lock. 8.12 collects whatever answer stands when the run ends, so an answer that `submit` refused
    with `notebook_required` is still collected, checked by the same pipeline and scored if valid. The entry
    has `source: platform_collected` and a note "unmet at collection: notebook_required (...)"; the collected
    label keeps it out of rankings (8.12, 8.14).
27. **Numbers an agent may send.** 7.1 and 8.1 put no limit on a number's size. One is needed (see "What an
    agent may send"); a number outside it is a problem of the request or the answer like any other, free and
    explained, with the code `invalid_request` or `invalid_submission`.

## What an agent may send

No argument, of any size or shape, makes a tool method take more than a bounded time or end as a
`server_fault`. `BoxServer._call` runs `reading.check_bounds` on the raw arguments before anything else reads
them, and the same check runs again on what a `request` or `answer` sent as JSON text held. The walk is
iterative and stops at the first limit it cannot go past. The limits are platform numbers (`platform.py`, in
`platform_numbers()`):

| Limit | Value | Refused as |
|---|---|---|
| Digits of one number | 40 | "a number written with at most 40 digits, and smaller in size than 1e400" |
| Size of one number | below 1e400 (exponent at most 400) | the same |
| NaN, Infinity | never | "a finite number" |
| Nesting | 32 levels | "values nested at most 32 levels deep", on the argument that holds it |
| Values in one call | 20,000 | one problem on the whole call |
| Characters in one call | 2,000,000 | one problem on the whole call |
| A lone surrogate, or a value JSON cannot hold | never | the text or value rule |
| `experiment`, `offset`, `from`, `to` of `status` | at most 1,000,000,000 (`text.tools.LARGEST_NUMBER`) | "a whole number from 1 to 1000000000" |

Behind the check:

- `reading.parse_text` reads JSON text with every number kept as an exact decimal, so `1e900000000` costs
  nothing to read. `envelope.plain_number` is the only place a decimal becomes an integer and refuses to past
  40 digits: `int(Decimal("1e1000000"))` is what froze the process.
- `reading.preview` builds the `got` of a problem and the request kept for the log by walking only as far as it
  needs, never by serialising the whole value.
- A refusal stores at most 100 problems (`envelope.stored_problems`) and every `field` is cut at 200
  characters, so one refused call writes a bounded amount to the database and the records.
- `text.schema_words.schema_problems` checks `uniqueItems` and `enum` with one canonical form per item:
  `jsonschema`'s own `uniqueItems` compares every pair when items cannot be sorted.
- `submission.py` looks list items up in dictionaries built once per field.

`tests/server/test_server_bounded_time.py` sends a batch of such inputs through every tool and asserts a
refusal within a second each. Add a case there for any new place an agent's value is converted, formatted,
hashed or echoed.

## Not built in this version

Stages; `per_batch` isolation and `failed_request: uninformed` for program answers; the runner's collection of
files from a container (`serve`,
`check` and strategies read the folder, difference 2); prices from `cost` and `experiment.minimum` (the code path calls `rt.cost` and handles its three outcomes, but
the reader reports both entries as not available); structured `notes` and `notes_feedback`; the lab
path (a lab's results arriving during a run; pending experiments are built); `request_file`; the overlap audit of secret held-out sets and the
second evaluation call (a secret set must say `strict: report_only`); `abstain`, `incomplete: accept`, `missing_cases`, `needs_experiments`; `at_release` and
`never` (the code shows nothing for them; the reader reports them as not available); judgments loaded into a
`pending` result, redaction of packets, the grading record; dispositions; the model-request ledger; channel
labels. (The run credential and MCP are `broadbox.mcp_server`'s.)

## Easy to get wrong

- Use `ManualClock` in tests; nothing here sleeps or reads the system time except `SystemClock`, the slow-
  experiment waits (`reply_seconds`, `wait_seconds`, which are real seconds) and the inbox poll.
- Slow-experiment tests hold a measurement with a wrapped `rt.oracle` and set `_reply_seconds = 0` for that call
  (`tests/server/test_server_slow_experiments.py`, `hold` and `running`); `_measure_gate` holds every
  measurement (check A14 uses it).
- Take the books lock before a job's lock, and never the run's queue from a measuring thread.
- Add `Report.draws` to the counts only in write 2. A refused or faulted call moves no count.
- A new sentence the agent reads goes in `broadbox.text`. A new code needs a row in 7.4 first.
- `locked_submission()` returns exact decimals; use `envelope.plain` before writing it as JSON.
- Never call `int()`, `float()`, `str()`, `json.dumps` or `canonical_json` on a value from the agent before
  `check_bounds` has passed it; inside a tool method the arguments have, outside one they have not.
- Never release a reservation that is not this call's own outside `recover()`. A `running` row is not stale
  while its box server lives, and only the run lock can say that it does not.
- A test that needs a box server "to have died" uses `server_helpers.kill` (closes the database and releases
  the lock, as the operating system would); `reopen_run` on a run whose server is alive is refused.
- Anything written under `lab/` reaches the agent. Reasons, tracebacks, `per_case`, the world record and the
  database never go there.
