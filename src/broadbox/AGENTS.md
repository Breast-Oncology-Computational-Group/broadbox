# The `broadbox` package (for people and agents who build BroadBox itself)

The repository root `AGENTS.md` is addressed to a sandbox creator's coding assistant. This file is for work on
the framework under `src/broadbox/` and `tests/`. A creator's assistant never edits this folder.

## Source of truth

The design is contract v3, kept in the BroadBox core team's design notes (20 sections, not yet shared in this
repository). Where this
code and the contract disagree, the contract wins unless a note below records a deliberate difference. Read the
sections named for your module in full before writing. `01-principles.md` and `02-core-contract.md` apply to
everything. Section 18 gives the build order and its piece names (1a to 1k).

## Scope of version 0.1

The first complete creator workflow of contract section 18.1 (entries marked FW in section 5.4), plus what the
four starter examples of section 15.2 need. An entry the contract defines but this version does not build is
still read and recognised, and reported as "this entry is not available in this version" (contract 18.6). It is
never silently ignored and never treated as an unknown entry.

Docker was not used on the machine this version was built on. Everything must run and be tested without
Docker. The sandbox image, the `docker` backend, `check --full` and `pack`'s full-mode branch were run on
2026-11-19 on one Linux arm64 server with Docker Engine 29.2.1; what ran, what broke and what remains
unexercised (Docker Desktop, Windows, amd64, rootless Docker) is in `runtime/AGENTS.md` and `check/AGENTS.md`.
`broadbox run` is not built.

## Modules

| Module | What it does | Contract |
|---|---|---|
| `broadbox` (top level) | What creator code imports: `InvalidInput`, `private_file`, `Result`, `Pending`, `File`, `Refused`, `scored`, `missing`, `invalid`, `not_comparable`, `abstained` | 6.2 to 6.4 |
| `broadbox.config` | Reads `sandbox.json` into a sandbox with tasks and variants; exact decimals; unknown and contradictory entries; the effective configuration and its digest | 5 |
| `broadbox.spec` | Reads `SPECIFICATION.md`; agreement tests with the configuration; the final-evaluation statement; the review sheet | 4 |
| `broadbox.runtime` | Loads creator functions or the replay kit; builds and stores hidden instances; calls functions with time limits; `context` | 6 |
| `broadbox.replay` | The replay kit: `oracle` and `evaluate` for a recorded table, derived formats, lists, reference answer, two strategies | 5.8 |
| `broadbox.strategy` | The `@strategy` decorator and the runner that plays a strategy through the six tools | 6.9 |
| `broadbox.server` | The box server for one run: the six tools, the request path, charging, the experiment log, the notebook, the submission pipeline, the lock, evaluation | 7, 8, 9, 10 |
| `broadbox.executor` | Runs an agent's program on prediction requests: the driver, a fresh container (`docker`) or process (`local`) per request, the statuses | 8.7 |
| `broadbox.text` | Text the agent reads, generated from the configuration: opening message, answer format, evaluation text, refusals | 7.10, 12.4 |
| `broadbox.records` | Run record, world record, evaluation record | 11 |
| `broadbox.mcp_server` | The box server as an MCP server named `lab`, over stdio and HTTP | 7.1, 12, 17.5 |
| `broadbox.check` | `broadbox check`: the tests, the policy file, the report | 13 |
| `broadbox.commands.*` | One module per subcommand, each with `register(subparsers)` | 15.3 |

## Rules

- Python 3.10 or later. Runtime dependencies are `jsonschema`, `mcp` and `numpy` only; ask before adding one.
  Use the standard library and these three before writing a custom version of anything they provide.
- Run tests with `uv run pytest` from the repository root. Tests live in `tests/<module>/`. Every behaviour the
  contract states as a guarantee (for example "only a stored, valid report is charged") gets a test named for
  it.
- Nothing hidden is ever printed, logged where an agent could read it, or put in an error message that reaches
  the agent. Seeds stay out of logs.
- Credits, prices and bounds are `decimal.Decimal`, never `float`.
- Every refusal is free and explained. No code path charges for a request that was refused or that faulted.
- Text an agent or a scientist reads is plain: short sentences, every term defined before use, no jargon the
  contract does not use. Names of tools, entries, codes and statuses are exactly the contract's.
- Comment only where the logic is not self-evident. Cite a contract section where a rule would otherwise look
  arbitrary.
- Do not commit. Do not edit files outside the paths you were given.

## The sandbox folder `local/` (an addition, creator trials of 2026-11-20)

A sandbox's top-level `local/` (in any case) is for files that must never leave the scientist's computer: the
key from coded names to real names, a raw lab export. `prepare_table.py` and other preparation scripts may read
it. Nothing BroadBox runs may: `pack` puts it in neither archive and refuses a link into it (`pack.py`); the
image leaves it out (`runtime/docker.py`); the code digest ignores it (`runtime/facade.py`); `check`'s leak
scans treat it as neither public nor private and never require it (`check/leak.py`); `check` fails (H5, part
`local_folder`) when `sandbox.py`, `public.py` or a strategy names it, and the reader refuses a file entry that
points into it (`config/entries.py`). The starter's `.gitignore` ignores `/sandboxes/*/local/`. The contract has
no such folder; it only keeps what is not submitted out of what is checked.

## Changes after Arya Rao's reply of 2026-11-18 (these override contract v3)

Arya answered the proposal's three questions on 2026-11-18, after contract v3 was written. Contract v3 has not
been updated yet, so where it disagrees with this section, this section wins. Her reply was relayed by the
repository owner; it is not copied here.

1. **A rationale with every experiment.** `run_experiment` takes a required `rationale` argument in every
   sandbox that has experiments: plain text, 1 to 4,000 characters, saying why the agent runs this experiment
   and what it expects. A missing or empty rationale is refused free with `invalid_request` and the field
   `rationale`. The box server stores it in the experiment log with the row's stamp before `oracle` is called.
   It appears in `status`, in `lab/experiments.jsonl` and in the reasoning record. It never reaches creator code,
   is never judged by code, and is not part of a request's identity (repeat detection and noise draws ignore it):
   the runtime removes `rationale` and `notes` from every `context.log` item, in `oracle` and in `evaluate` alike
   (`runtime/facade.py`, `_strip_log`), so the scientific reasoning stays apart from quantitative scoring. This
   is separate from the creator's optional structured `notes` (contract 7.13), which stays an extension.
2. **The notebook protocol is the same in every sandbox.** Three platform rules, each a free refusal with
   `notebook_required`, none of which a sandbox can turn off:
   - before the first experiment the notebook holds at least one entry (the initial working theory);
   - `submit` needs an entry written after the last charged experiment (the final account of what was learned
     and what remains unresolved);
   - in a variant with a budget of 0, `submit` needs at least one entry.
   These are contract 7.12's two gates with their defaults changed to `true` and `after_last_experiment`. The
   entries `notebook.entry_before_first_experiment` and `notebook.entry_before_submit` are not settable in this
   version. Entries between experiments (what a result showed, whether it supports or contradicts the current
   theory, how the theory changed) are asked for in the run rules and are not gated, because a long run should
   not need an entry after every query. The run rules state the whole protocol up front in fixed words.
3. **A scripted strategy is exempt from writing reasoning.** A strategy has none. The `box` object a strategy
   plays through fills the rationale and the two notebook entries with fixed text that names the strategy, so
   `box.run_experiment(request)` works with no rationale and the examples of contract 6.9 run unchanged.
4. **The notebook and the experiment log are reviewed together.** Every run writes a reasoning record: notebook
   entries and experiments (rationale, request, report, refusals) in one timeline by stamp. It is what graders
   read.
5. **The notebook rubric** is four behaviours (hypothesis generation, design of discriminating experiments,
   interpretation of contradictory evidence, revision of understanding), each on an anchored scale of 0 to 3.
   Graders cite notebook entries and experiments by number. A behaviour a task cannot show (revision in a
   one-shot design) is not applicable. An integrity flag (reliance on anything beyond the allowed experiments
   and public information) is reported apart from the reasoning scores, and neither is ever combined with a
   quantitative result or with the other. This replaces the eight yes/no questions N1 to N8 of contract 10.14.
   The draft is `review/notebook-rubric.toml`.
6. **Judged evaluation sits beside the oracle and is built in this version.** People who judge are part of the
   evaluation, never the oracle: in a wet sandbox the lab is the oracle, and a panel may judge a design before
   the lab's results exist. A result with `method: judged` and its rubric file (criteria, answers, number of
   judges) is built, and so is a task in which nothing is measured (`oracle.kind: none`), which is accepted and
   labelled "judged; no objective measure of discovery yet". A judged result is `pending` until its judgments
   are loaded.
7. **A scripted reference strategy is encouraged and never required.** Its absence is a flag (test D6) in every
   profile; no profile makes it a hard failure. Other evidence that the experiments are informative is accepted
   as the note on that flag: human-designed baselines, known rules that the evaluation recovers, positive and
   negative controls, expert assessment. Four terms are kept apart everywhere: reference answer, uninformed
   baseline, human-designed baseline, scripted reference strategy.
8. **Framing** is recorded as three separate properties (what the hidden system is, what the agent is told it
   is, where the feedback comes from), and the preprint's label is derived from the first two. The label is no
   longer marked draft.
9. **Priority.** The core creator-to-agent-to-evaluation workflow, with the notebook and the experiment log,
   comes before any optional extension. CodonBox's discovery evaluation is Sarah Dufays' work (BroadBox pull
   requests 62 and 66) and is the source of truth for CodonBox; this package only has to be able to carry
   staged, locked answers and independent evaluations when they are built.

## Extensions built on 2026-11-26 (for physim, Kevin's go)

Three entries the contract marks as extensions, built so physim can keep its own conditions. Each has its tests
and its line in `REFERENCE.md`.

- `limits.run_minutes`: `serve` uses it when `--minutes` is not given (`mcp_server/serving.declared_run_minutes`).
- `when_missing: worst`: the record keeps the status `missing` or `invalid` with no value and adds `imputed` (the
  worst end of `range`, which must be bounded) and `imputed_as: "worst"`; the evaluation statement tells the
  agent. Nothing in this version averages over runs yet, so nothing reads `imputed` here.
- Files inside reports (`File`, with `npz_bytes` for deterministic `.npz` bytes) and `experiment.bulk_fields`:
  `server/report_files.py`. `check` reads a report as the agent does (each file as its path, each bulk field as
  its file) and A7 reports a file or bulk field the box server would refuse; A10 compares file contents; the leak
  tests read text report files and the text and first 20,000 numbers of `.npz` ones (`leak._npz_text`). A
  strategy reads a report's files with `StrategyBox.read_file`. The executor's lab copy is rebuilt per log
  digest and older copies are deleted (`programs.lab_snapshot`). Reviewed 2026-11-26 by a fresh agent; its
  findings are fixed and tested (`tests/server/test_server_report_files.py`,
  `tests/check/test_check_report_files.py`).

## Contract changes of 2026-11-26 (Kevin; decisions D34 to D36 in the organizers' `decisions.md`)

- 2026-11-27, `check` E3 (pre-existing): `sandbox.json`'s `check_notes` no longer count as public text. `check`
  writes each note's measured values into them, so a word a finding named became "public" on the next run, the
  finding vanished and the note read as changed (physim's notes flipped on every other run).

- D34: a `program` field with `seed_argument` is refused at the run check (`run_check_failed`) when example 1,
  called again with the same seed, gives another output (`server/programs.run_check`). Without a seed, a note.
  The comparison is exact: on an executor with more than one CPU, multithreaded numerics can change the last
  digits of an honest program and be refused (open; physim runs on 1 CPU).
- D35: run-end collection takes the last answer sent to `check_submission` or to a refused `submit`, with the
  files it was checked with (rebuilt in `host/candidate/submission/`); the files as they stand only when the
  agent sent none (`server/handin.py`).
- D36: `time` (minutes used and left) is only in `status` results; the run's limit is stated once in the opening
  message. No other result counts down (`server/envelope.py`, `server/server.py`).

## Contract changes made after this version was built (backlog)

The contract gained decision D24 on 2026-11-19 (slow experiments; the evidence is in the core team's design
notes). All of it is a build-step-6 extension. Version 0.1 recognises its entry and code and builds none of the
behaviour:

- `run_experiment` replies within 30 seconds; a slower oracle call goes on in the sandbox worker, outside the
  run's queue, and the reply carries `"state": "running"`; the box server stores and charges when the call ends
  (contract 7.5, "Slow experiments"). Today a call blocks until `oracle` returns, up to
  `experiment.max_seconds`.
- `status` takes `wait_seconds` (0 to 240) and returns as soon as a running experiment finishes (7.11).
- Every tool result carries `finished`, the experiments that finished since the run's previous tool result,
  with one line in `message`; an empty list is left out (7.1).
- `experiment.one_at_a_time` (off by default) refuses a new request with `experiment_running` while one runs
  (5.4, 7.4), with `check` test A14 (13.7). The entry and the code are recognised now.
- For the runner, when it is built: wake an agent that ended its turn while experiments run, with the run's
  clock still counting (12.4); set each agent program's tool timeout to 300 seconds; the stdio bridge returns a
  JSON-RPC error on its own timeout and forwards messages concurrently (12.3; the findings are in the analysis
  repo's `sandbox-interface/runner-plan.md`).
- When `wait_seconds` exists, `SETUP.md` must tell `serve` users to keep a `status` wait under the agent
  program's own tool timeout or raise it (17.5): OpenCode's default is 60 seconds, and Claude Code over HTTP
  ends a call that has sent no first byte after 60 seconds. `serve` already prints settings that raise the
  timeout to 300 seconds, and `SETUP.md` tells the scientist to paste them exactly as given (its
  explanation of the timeouts was cut on 2026-11-22 to keep the guide short).

Decision D23 of the same commit (physim keeps the 24-hour run limit of its released configuration,
`limits.run_minutes: 1440`): `limits.run_minutes` is built (2026-11-26). `serve` uses it when `--minutes` is
not given, the opening message states the value that applies, and `check`'s agent view shows what the sandbox
asks for.

## Deliberate differences from the contract

- **Raw scores, routed flags and a model's answer without experiments (2026-11-21).** Raw results are the record:
  the scaled score of contract 10.11 is no longer shown to anyone (the review sheet, `check`'s tables and
  messages, `serve`, `pack`), and test D4, which compared a scaled score with a target, is not run. Each flag of
  13.7 is routed to the scientist or to the coding assistant, and a note may say `"by": "assistant"`. A model's
  answer given with no experiments (`baselines/no-experiments.json`) is scored apart from the human-designed
  baselines and checked by D5, part `model_prior`. The details and their reasons are in `check/AGENTS.md`, "Who
  answers a flag, raw scores, and a model's answer without experiments".
- **One bar for better than guessing, and result `range` (2026-11-22).** The review sheet gives one bar per main
  result, the bar D2 already uses, and each result's possible range. Result `range` is built as `[low, high]`
  with `null` for an open end, where contract 5.7 writes `[worst, best]`. Details: `check/AGENTS.md`,
  `spec/AGENTS.md` item 27 and `config/AGENTS.md` difference 17.

- **File answers are read from the agent's folder under `serve` (2026-11-24).** Contract 8.5 has the runner copy
  files out of the agent's container and gives a plain-MCP agent a `files` argument. Under `serve`, `check` and
  scripted strategies the box server reads `submission/` beside `lab/` itself, with the runner's rules, and no
  `files` argument is offered (it would pass the file through the model). File names are one plain name each,
  and a `table`'s rows default to at most 100,000. Details: `server/AGENTS.md` difference 2,
  `config/AGENTS.md` (field rows), `check/AGENTS.md` ("File answers in `check`"). A `file` field reaches creator
  code as `{"name", "path", "sha256", "bytes"}` with `path` a read-only copy inside the worker
  (`runtime/wire.py`, `Upload`), in `validate_submission` and `evaluate` alike: contract 6.6 gives `evaluate`
  "a read-only frozen copy with its digest" and 8.4 gives `validate_submission` "the path of its frozen copy",
  and the starter reads both as that one mapping.
- **Program answers and the executor (2026-11-24).** Built after contract 8.7 with the starter's own choices:
  the executor's reply comes back on the container's standard output (a tmpfs cannot be read through the
  archive interface), a supervising parent inside the executor decides the status, `executor.output_mib` is
  added, the image is BroadBox's recipe with the PR #30 agent image's packages, an unisolated `local` executor
  exists for `check` and creators' own runs only, secret sets must say `strict: report_only` until the overlap
  audit is built, and a program field needs `final_evaluation.seeds: 1`. Reviewed before it was built by a
  separate design review and a survey of Codabench, Judge0/isolate, DMOJ, SWE-bench, inspect_ai and
  human-eval. Details: `executor/AGENTS.md`, `server/AGENTS.md` ("Program answers" and difference 7),
  `config/AGENTS.md` (difference 18 and the availability rows).

Record each further one here with its reason.
