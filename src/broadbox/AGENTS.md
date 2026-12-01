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

## Slow experiments, pending experiments and GPUs (built 2026-12-01; decision D24)

Built for the hackathon's overnight runs (Kevin's go): contract 7.5 ("Slow experiments"), 7.11 (`wait_seconds`,
`running`), 7.1 (`finished`), 7.4 (`experiment_running`), 14.2 (`Pending`) and 13.7 (A14), with a GPU option
for the sandbox worker. Tests: `tests/server/test_server_slow_experiments.py`, `tests/runtime/test_runtime_worker.py`
and `test_runtime_docker.py` (GPU and worker modes), `tests/check/test_check_slow_experiments.py`,
`tests/mcp_server/test_serve_command.py` (the runner's files and flags).

- **The design.** Each reserved experiment is measured in its own thread (`server/experiments.py`, `_measure`).
  The call waits up to `reply_seconds` (30, `SLOW_REPLY_SECONDS`); a measurement still going then answers
  `state: "running"` with its number, keeps its quote reserved and holds its place against `experiment.limit`.
  The report is stored and charged when `oracle` returns, by write 2 as before, under the books lock
  (`_books`, then the job's lock, then the store's): only a stored, valid report is charged. The next result of
  any tool lists it once under `finished` (`_with_finished`), and `status` with `wait_seconds` (0 to 240) waits
  for it without holding the run's queue. Where order matters (`repeats: fresh`, a world that changes) the
  experiments are measured one at a time in reservation order (`MeasureLine`); otherwise side by side, with a
  report measured on a world state that has since changed measured again in order.
- **Pending (14.2).** `oracle` may return `Pending(reference)`: the row stays `running` with its reference (one is
  issued when none is given or it is taken). The host delivers the report with `BoxServer.deliver` or
  `broadbox deliver RUN_FOLDER --reference REF (--report FILE | --fault TEXT) [--cost N]`, which writes one file
  into `host/inbox/`; the box server polls it every second once a pending experiment exists. A delivery is
  checked like any report. The local test double is the inbox itself; no external job queue is built.
- **Endings that charge nothing.** The lock and the end of the run stop running experiments (`abandoned`); the
  lock receipt says how many (`stopped_running`). A report that arrives afterwards, or after the run's time ran
  out, is kept as `late_report` for the record and never charged. On a restart a slow row already answered
  `running` becomes `faulted` (announced under `finished`), a pending row stays `running`, any other row is
  abandoned as before.
- **GPUs.** `serve --gpus SPEC` (and `check --full --gpus`) gives the sandbox's code the host's GPUs: with
  `--backend docker` as `docker run --gpus SPEC` on the sandbox and evaluation containers, never the public one.
  A CUDA context does not survive a fork, so those channels then run each call inside the worker's own process
  (`--in-process`): one call at a time, memory kept between calls, and a call past its limit answered `timeout`
  before the worker exits and the backend starts a fresh one. Without GPUs the worker forks one child per call
  and runs calls side by side.
- **For a runner.** `serve --connection-file`, `--stop-reason-file`, the state file `host/state.json` and
  `--backend docker`: exact flags and formats in `mcp_server/AGENTS.md`, "For a runner".

Still to do:

- Waking an agent that ended its turn while experiments run (12.4). The state file gives the runner what it
  needs (`running`, `finished`, `wake_message`); the runner is the PR #30 harness (Sarah's) and is not edited here.
- For the runner: each agent program's tool timeout at 300 seconds; the stdio bridge returning a JSON-RPC error on
  its own timeout and forwarding messages concurrently (12.3; the analysis repo's
  `sandbox-interface/runner-plan.md`).
- A real GPU run: CUDA in `--in-process` mode, `docker run --gpus` with the NVIDIA container toolkit, CUDA wheels
  on arm64 (the DGX Sparks). Nothing here has touched a GPU.
- The docker backend under `serve` on a real host (GCP or a Spark), including an agent container running as
  another user. `docker run` gets no `--cpus` or `--memory`, so a contract-sized container (4 CPUs, 8 GB) is not
  enforced.
- An external queue for pending jobs (a cluster or a lab); only the inbox exists.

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

- **No `Public release` line and no `release.public_review` (2026-11-30).** Contract line B5 and its entry are
  removed: the template has 22 lines, the helper no longer asks it, the review sheet no longer lists it, and a
  `release` entry in `sandbox.json` is an unknown entry like any other. Kevin: publishing is out of scope for
  the hackathon; promising teams are contacted individually. It may return with the path for publishing boxes.
  The same day the participant files dropped the permission question on hidden files, the retention and
  deletion placeholder in `SETUP.md` and the "ask what is sensitive before reading any value" rule: data is
  open by default, and truly sensitive data is discussed with the team in person. What protects the benchmark
  stays (hidden files never reach the agent, coded names, the leak tests, `local/`). `pack` no longer waits
  for the scientist's yes before the private archive is uploaded (contract 15.8's data-permission line is
  gone), and its closing line points to the form, whose link is now in `SETUP.md`. The form also takes a
  GitHub repository instead of the public archive; the creator's assistant pushes only when the scientist
  asks (root `AGENTS.md`, rules 15 and 18). On 2026-12-01 the remaining up-front question, whether anything in the data should
  stay off the screen, was removed too (root `AGENTS.md` rule 5, `HELPER.md`): the assistant reads and
  summarizes the data as it needs to and respects what the scientist volunteers. Kevin: in a Devin walkthrough
  that day the assistant opened by apologizing for printing rows before asking, friction with no benefit when
  data are open by default.

- **Slow and pending experiments (2026-12-01).** Built after contract 7.5 and 14.2 with these choices:
  - A number is given when the experiment is answered (its `running` reply, or its report), not at reservation
    as 14.2 says: a fast call that is refused or faults still takes no number (7.3). A slow experiment keeps its
    number when it ends uncharged, so the charged numbers can have a gap; `experiments_run` counts charged ones.
  - Under `repeats: same`, a request identical to one still running answers `running` with `repeat_of`, free,
    instead of measuring it twice.
  - `status` adds `not_charged`: the slow experiments that ended faulted or refused, so an agent that missed the
    `finished` line can still learn why. `status` with `experiment` shows a running, stopped or faulted one.
  - The run's time limit stops an experiment answered `running` when its report arrives after the limit
    (uncharged, `late_report`); one whose call is still waiting is charged as before.
  - With GPUs the sandbox worker keeps memory between calls (`--in-process`), where contract 6 and the forking
    worker start each call from the state after import. Needed for CUDA; recorded in `runtime/AGENTS.md`.
  - The host interfaces a runner reads and writes (the connection file, the state file, the inbox and
    `broadbox deliver`, the stop-reason file) are this starter's own; the contract leaves them to the runner (12.1).

- **Fresh agents on tools that cannot restrict them (2026-12-01).** Root `AGENTS.md` (trial agent; rules 12
  and 13) lets a coding assistant whose fresh agents always have a shell and the web, such as Devin (a second
  Devin on the same machine), start the trial agent, the no-experiments model and the reviewer anyway, with
  the limits asked for in their instructions instead of enforced. Kevin: a Devin walkthrough on 2026-12-01
  skipped all three because no Devin can be made read-only or web-free, and that is acceptable. A
  no-experiments answer given with the web reachable says so in its `description`.

- **A sandbox's own code may reach the network (2026-12-01).** Contract 6.1 and 12.1 run creator functions in a
  container with no network. A sandbox that writes `sandbox_network: {"reason": "..."}` (top level; a variant
  cannot change it) runs its `sandbox` and `evaluation` containers on Docker's default network, so `oracle` and
  `evaluate` can call an online model, database or service. The public-only container, test A1's probe and the
  agent's own container never get it. Kevin: blocking the network limits what teams can build, and agents never
  reach that container. `check` flags A15 (a test 13.7 does not have; the policy's `additions`) for the
  scientist, the review sheet lists it among the options changed, and the run record's `environment` holds it.
  Under the `worker` backend creator code runs as a local process, which has the host's network either way.

- **Real names by default (2026-12-01).** Contract 4 and 5 make coded names the default framing context for
  `replay` and `damp`. Here the default is `real_names` for `replay`, `damp` and `wet` (`config.reader`
  `CONTEXT_BY_KIND`, `spec.template` `FRAMING_CONTEXT_DEFAULT`); `dry` stays `abstract`. The creator's assistant
  no longer asks up front whether to code names: it raises coding only when the data or results are published
  or measured by others (line B8), or when the model's answer without experiments (rule 12, D5) shows the
  names give the answer away. Kevin: coding hides only name-keyed recall, not general knowledge, and costs
  realism; prior knowledge is measured directly by the no-experiments answer and D5. The examples that code on
  purpose (`recorded-measurements`, `small-model`, `wet-design`) and the `yeast-growth` fixture now write
  `framing.context: coded_names`.
- **Prices (2026-12-01).** `experiment.price` is built as contract 5.4 gives it, and `cost(request, public)` as
  6.7 gives it. The contract does not say where the words for a `cost` rule come from: here they are the
  docstring of `cost` (public code), read without running it (`runtime.facade.cost_rule`), shown in the budget
  line of the opening message, the tool description and `describe`; F2 fails a `cost` without one. The runtime's
  `derive` drops the fixed `price` from the effective configuration and adds `experiment.price_rule`, so the
  digest changes with the rule. A `cost` that returns anything but a finite number of 0 or more (a string,
  `True`, NaN) is a fault, free. The run record's timeline gives each charged experiment its `quote` beside its
  `cost` (7.6). `experiment.minimum` stays unbuilt (Kevin, 2026-12-01: not wanted).

- **Held-out resolutions and E7's near copies (2026-12-01).** `held_out.<set>.resolution` is built as 5.6 and 9.2
  give it. E7's `near_copy` half (a flag) probes each numeric `same_case` field of a listed case at the next
  grid value, or 1.5 resolutions out and at the allowed value nearest a refused one by bisection, calling
  `oracle` directly, three times for a noisy oracle; reports of fewer than four numbers are not testable. Not
  built: the probes for units that hold a list (one item dropped or added), E8's random requests as probes, and
  the secret sets' `nearest` audit (there is no overlap audit yet). E6 tests a text rule with a copy that
  changes up to `k` characters, using characters of the value itself so a `pattern` still admits it.

- **Stages (2026-12-01).** Built as 5.10 and 8.6 give them, with Kevin's go on 2026-12-01: contract 18.6 has
  Arya's PR #62 pilot come before the mechanism is called settled, and that pilot has not run. Choices the
  contract leaves open or that differ:
  - A whole answer is keyed `<stage>.<field>` wherever BroadBox holds it at once (the combined
    `final_submission`, the official `final` submission row, `check`'s scoring, `reads`); `evaluate` receives it
    nested by stage name (8.6 rule 7). `private/reference.json` and `examples/submission.json` hold it nested by
    stage name; both forms are accepted (`flatten_by_stage`).
  - Each locked stage keeps a `stage:<name>` submission row; the run table's `stage` column is the current stage.
  - Locking a stage that is not the last stops running experiments only when the next stage closes
    experiments (budget 0); otherwise they go on. The last stage's lock stops them, as the lock always did.
  - The notebook gate holds for the first `submit` only (8.6 rule 8).
  - The next stage is delivered in the receipt's `next` (`stage`, `instructions`, `answer_format`,
    `evaluation`, `files`), in `describe`, and in `lab/stage-<N>/`; `host/state.json` gives a runner `stage`,
    `stages` and `stage_message` (`mcp_server/AGENTS.md`, "For a runner").
  - BroadBox's own callers (`check`, scripted strategies) may hand in the whole answer at once:
    `BoxServer.stage_parts` splits it and each remaining stage is locked in turn.
  - Not built: `stages[].reveals` (the per-stage give-away list of E10), `stages[].results_to_agent` (the stage
    evaluation shown between stages), `stage_inputs`, and tests G5 and E9's stage parts. F2 counts later stages'
    generated texts as shown.

Record each further one here with its reason.
