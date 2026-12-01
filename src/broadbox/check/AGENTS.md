# `broadbox.check` and `broadbox.pack`: `broadbox check` and `broadbox pack`

Contract v3 sections 13.1 to 13.10 (validation), 15.3, 15.4, 15.7, 15.8 (the creator's path, the ready status,
`pack`), 4.8 to 4.10, 9.6 (the leak suite), 10.11 and 10.13, and the changes of 2026-11-18 in
`src/broadbox/AGENTS.md`, which win where they differ. Tests: `uv run pytest -o addopts="" -q tests/check
tests/pack`. Every test works on a temporary copy of an example or fixture, because `check` writes into the folder
it checks.

`check` is technical validation with no AI model. It finds broken interfaces, scoring errors and leaks, and
shows the two gates: a sensible approach that uses the allowed experiments gets somewhere, and an answer made
with no knowledge of the system does not. Its report opens with the review sheet, which the scientist confirms.

## Commands

| Command | What it does | Exit status |
|---|---|---|
| `broadbox check [folder]` | Quick mode: imports the creator's functions and runs the real box server in this process, on the public check seeds, for every task and variant | 0 no hard failure and no error; 1 a hard failure, also one with an exception request (below); 2 an `error` and no hard failure (13.1 rule 8) |
| `broadbox check --full [folder]` | Full mode through the sandbox's image. Without Docker it prints one sentence and tests nothing | 3 when Docker is not available |
| `broadbox check --full --backend worker [folder]` | For maintainers: full mode's test set through the runtime's `worker` backend. Labelled "worker process, no container" | as quick mode |
| `--json`, `--no-write` | Print the JSON report; write nothing into the folder | |
| `broadbox pack [folder] [--out DIR] [--full [--gpus G]]` | Runs `check` (quick; full mode only with `--full`, since 2026-12-01: the full test was never run on a laptop, takes 20 minutes or more, and BroadBox reruns it on intake; and says which), stops with the report on a hard failure that has no exception request, writes the two archives, prints digests, the ready status and the lines for the form | 1 when not packed; 0 when packed, also with exception requests; 2 when packed beside an `error` |

## Files

| File | What it holds |
|---|---|
| `check-policy.json`, `policy.py` | The policy file of 13.3: one entry for each of the 77 tests of 13.7, sampling, thresholds, and who answers each flag (`answered_by`) |
| `engine.py` | `run_check`: the order of the tests, the guard that turns a failure of `check` itself into an `error`, full mode's image build and, for a program answer, the executor image (`build_executor_image`) |
| `outcome.py` | `Finding`, the statuses, `Recorder` (`passed`, `fail`, `info`, `skipped`, `unchecked`, `error`) |
| `context.py` | `Run`, `VariantRun`, `CheckWorld`, `Examples`; `fix_noise` |
| `static.py` | H1, H3 to H5, B5, B6, B8, B10, F1 to F3, G4, A13, E10 (hints, empty list), E16, E17 |
| `functional.py` | A2 to A8, A10, A11, B1, B2, B4, C7, D1, E2, E5, E6, E8 (its hard half), E12, G3, H2 |
| `programs.py` | B11, and scoring a program answer through the box server's two phases (`program_run`, `predictions_for`); see "Program answers in `check`" below |
| `semantic.py` | The baseline tables, C1 to C5, C8 to C12, D2, D3, D5 to D7, the two gates, `baselines/` (human-designed baselines and a model's answer without experiments) |
| `uninformed.py`, `generate.py`, `scoring.py` | Uninformed answers per field type; values from a JSON Schema; scoring, the floor, "above uninformed" and its bar (`bar_of`), the scaled score (read only for D5's `measured`) |
| `leak.py` | The agent-visible surface, E1, E3, E10 (words), E15 |
| `drafts.py`, `jsonedit.py`, `notes.py` | What `check` writes: drafts, and the `measured` values of notes. `notes.attach` attaches notes to flags and, as exception requests, to hard failures, and says when a note by the assistant answers nothing |
| `sheet.py`, `report.py` | The facts of the review sheet; the JSON report and the readable report |
| `../pack.py`, `../commands/check.py`, `../commands/pack.py` | The archives; the two commands |

## How a run goes

1. Draft `experiment.report_schema` if it is absent (below), then read `sandbox.json`. Reader problems are H5, H4,
   B6 or G4 by the id each carries. A configuration with any reader problem is only half read, so every test that
   needs it is `skipped` with "the configuration does not load (see H5)"; the specification's lines are still
   checked.
2. Open one runtime per task and variant (backend `inline`, `worker` or `docker`) and build the check worlds (A2):
   the public check seeds of the policy file with `instances` (3 in quick mode, 5 in full mode), else the one
   fixed world. A variant whose runtime has problems, or whose world cannot be built, is `blocked`: its remaining
   tests are `skipped` with the reason.
3. Sandbox-level tests (G4, H1, H3), then the instruction drafts, then for each variant: the static tests, the
   functional tests, the strategies (D1), the semantic tests, the held-out tests, the crash paths, the surface
   and the leak tests.
4. Attach `check_notes` to flags and hard failures, write `measured`, give every test of the policy a status
   (`_fill`), build the review sheets and the two reports.

Each group of tests runs inside `_guard`. An exception there is `check`'s own failure: the tests of the group
end as `error`, the traceback goes to `.broadbox/check-faults.log`, and the report says it is BroadBox's problem.

## Rules of this module

- **Nothing hidden is printed.** A message about failing creator code holds the function, the kind of failure and
  the file and line (`scoring.fault_summary`), never the exception's message, which may quote hidden values. The
  full traceback is in `.broadbox/check-faults.log`. The review sheet quotes the repository's example request and
  report (invented numbers), never a real report. Hidden data appears only as scores, counts and the table
  summary of 15.3.
- **The same sandbox and policy give the same report** (13.1 rule 1). Every random choice is seeded from the
  policy seeds. The runtime keys a world's noise to its random id, so `fix_noise` gives each check world a noise
  key derived from the sandbox name, task, variant and check seed. Only timings differ between two runs.
- **Every hard failure and flag carries `message` (what was found, with the measured values), `fix` (one
  sentence on what to change), `where` (file and entry) and `measured`.** A flag also carries its fixed question
  for the scientist, from the policy file, and `answered_by`, who answers it (2026-11-21, below). Messages from
  lower layers are split at their first sentence (`static.split_fix`).
- **A flag about the science is worked through with the scientist** (Kevin, 2026-11-24). Its `fix` names a bug
  to look for first in the code or the strategies, which are the assistant's; then it says to tell the scientist,
  suggest changes when the finding shows a real problem and make the one they choose, or record their reason as
  the note. It ends with `semantic.WITH_THE_SCIENTIST`: the question, the hidden system, what is held out, the
  results and the budget change only with the scientist's agreement, never just to clear the flag.
  `test_check_policy` checks that the old imperative fixes, which changed the science outright, stay gone.
- **A guarantee the box server enforces is a self-test.** `Recorder.fail` turns a failed part marked
  `by_construction` in the policy file into an `error`.
- **Four terms stay apart** in every printed row and sentence: reference answer, uninformed baseline,
  human-designed baseline, scripted reference strategy.
- **Tests work on copies.** `check` writes `.broadbox/`, drafts and `measured`. A test that runs it on the
  repository's own examples would change them.

## What `check` writes

| What | Where | When | Never |
|---|---|---|---|
| The reports | `.broadbox/check-report.json`, `.broadbox/check-report.txt`; `.broadbox/check-faults.log` when creator code or `check` failed | Every run | |
| `experiment.report_schema` (5.4: "`check` drafts it from the example report ... and writes it into the file") | `sandbox.json`, one member added to the top-level `experiment` object by `jsonedit.insert_member`; the rest of the file keeps its text | The entry is absent for every variant that needs it, and the example report gives one form for all | Changes an entry that exists. With variants that need different formats nothing is written, and a sentence says so |
| The instruction file (5.4, 12.4, 15.3 step 3, 15.4 rule 9) | The path of each variant's `instructions` entry, from `text.default_instructions` | The file is absent and every variant that names it gets the same text; or the file still is `check`'s own draft and the specification now gives another text | Touches a file a creator wrote or changed. Variants that share an absent file and need different text get drafts in `.broadbox/drafts/instructions-<variant>.md` |
| The example final submission (an addition, below) | `examples/submission.json` (the inline fields; not written when every field is a file); `examples/<variant>/submission.json` for each variant when their answers have other keys; the files of fields handed in as files under `examples/submission/` (2026-11-24, `draft_submission_files`) | The file is absent, and placeholder values pass the box server's submission checks on every check world | Touches a file a creator wrote or changed, or rewrites a drafted example file. A type it cannot fill in (`json`, `table`, `file`, `program`) leaves the file absent, and a note and B1 say why. Never writes a program: a missing example program is B1's hard failure |
| `measured` of a note (13.8) | `sandbox.json`, one member added to the note | The first time the note stands beside its flag or hard failure | Rewrites `measured` |
| What the agent will read (an addition, below) | `.broadbox/agent-view/<variant>/opening-message.txt` and `describe.txt`, every section in full | Every run that writes | Leaves a runner's value as a raw variable: each is `[set by the runner: <name>]`. Shortens a section |

`.broadbox/drafts.json` holds the digest of each instruction file and each example final submission as `check`
wrote it. A file that still is that draft is written again when what it was drafted from changes; once anyone
changes the file it is the creator's and is never rewritten.

- An instruction file that still is the draft is written again when the specification gives another text
  ("Wrote `instructions.md` again because the specification changed; show the new text to the scientist."). It
  used to be reported and left alone; a stale variable in it then blocked as B6 until someone deleted the file.
  With `--no-write` a notice says what a run that writes would do. F2 never flags a number in an unedited draft.
- An example final submission that still is the draft is written again when the answer format or a public list
  it is keyed by changes (a renamed sandbox draws other held-out cases). It holds placeholders only. A file
  whose text equals the fresh draft is recorded as the draft, so a clone without `.broadbox/` still knows it.

## Statuses, counts and the ready status

- Hackathon scientific advisories are selected per test or part in `check-policy.json` (`advisory_flags`):
  `true` for every flag of a test, a list of parts, or parts mapped to the kinds of reference answer under which
  they are advisory (Arya Rao's PR #1, 2026-11-24, with two changes by Kevin: A10 stays required, since it
  catches an oracle that ignores its input; C12 `cannot_separate` is advisory only against a best-known answer or
  sample results, since against the true answer it means the scoring cannot tell right from wrong).
  They keep their original `flag` status, measured values and optional notes; JSON findings add `advisory: true`.
  Every flag count without "advisory" in its name (`flags`, `flags_without_note`, `flags_for_*`) counts only
  flags that need a note, and drives the status and `pack`'s instructions; `advisory_flags` and
  `advisory_flags_without_note` count the advisories apart, so the counts line, the status and the JSON agree.
  `counts.flag` stays the number of tests whose status is `flag`, advisories included. No hard
  failure or leakage flag is downgraded. D5 model-prior findings are reported independently of the evidence
  that a scripted experimental strategy works. The organizer-side controls of Arya's PR are in contract 16.5
  (decided) and 16.11 (the random-experiment arm, open); `review/EXPERIMENTAL-CONTROLS.md` keeps only what a
  creator needs (decision D28).

- Statuses are 13.2's, plus `not_run` for a test this version does not build (an addition). Under its own
  heading, "Not run in this version of BroadBox", one line gives their number and ids, says they never count as
  a pass, and points at `not_run_in_this_version` in the JSON report for their names.
- **The unit of every count is a test.** A test's status is the worst status among its findings over every
  variant, so the counts sum to the number of tests in the policy file (77), as in 13.8's worked example. `readiness.flags` is the number of tests whose
  status is `flag`; such a test is answered when every one of its flag findings has an answered note. Since
  2026-11-21 `readiness` and `counts` also split the flags by who answers them ("Who answers a flag", below).
- A note matches a flag by `test` and by `variant` (`null` covers every variant), and, where a test has a note
  of each kind, by who may answer it (`notes._pick`; a note by the assistant answers only an assistant's flag).
  A noted flag whose measured
  values moved by more than 2% of their size (`notes.TOLERANCE`) is "changed": it is printed with its old note,
  counts as without a note, and the report says to ask again and delete the note's `measured`. A note on a hard
  failure is an exception request (next section).
- A flag's `measured` holds only values that are the same in quick and in full mode: the numbers of the first
  check world that shows the flag, and no count that grows with the number of check worlds. A note written
  after a quick run must still answer the flag in BroadBox's full run, which builds 5 worlds.
- A test that runs only in full mode is `skipped` in quick mode with that reason.
- `readiness.full_mode` is true only for a run with Docker. A worker-backend run prints the status of a run
  without Docker (`spec.ready.ONCE_FULL`) like quick mode: "Ready for review once BroadBox's full test passes on
  the submitted version: after you submit, BroadBox itself runs these checks again inside a sealed copy of the
  sandbox."
- That is the contract's sentence plus one clause on what the full test is and who runs it (creator trials of
  2026-11-20; `spec/AGENTS.md` item 21). It names no command: the assistant reads it out.
- **Every status is followed by one "In plain words" line** (`spec.ready.plain_status`, `readiness.plain`, never
  None), which `check` and `pack` both print under it, and the assistant relays (rehearsals of 2026-11-20; see
  "Plain words" below). Above the status, one counts line in words a scientist knows (`report.counts_line`,
  printed by `check` and `pack`): "Problems that block submission (hard failures): 0. Questions for you (flags):
  2, both answered. Lines you answered "not sure", left at BroadBox's standard setting: 0." The status keeps
  15.7's counts and wording. These lines are longer than the report's width, so the readable report wraps them;
  compare flattened text in tests.
- **With any `error` the status never says ready.** `broadbox.spec.ready_status` knows no errors, so
  `report.build_report` rewrites its line: "Not ready for review: ...; 1 test failed inside BroadBox itself
  (A5). That is BroadBox's to fix, and nothing in the sandbox causes it. Send `.broadbox/check-report.json` to
  BroadBox."
- **`unchecked` may carry `fix`**: what to do, printed under the reason in part 4. It is used where nothing is
  wrong with the sandbox and `check` could not measure (a coarse result, a built-in strategy that does not
  apply).
- **A line never points at a test that is not printed.** A gate's line carries the reason of the test behind
  it. `report._pointed_at` prints every skipped test that some line names with "see", with its reason, in
  part 4.
- A sentence names its check world in brackets, "(seed 2)". The one fixed world's label is `fixed`, which in
  brackets read as "already fixed"; `outcome.name_world` leaves it out of every message and reason.

## Exception requests on hard failures (decision of 2026-11-20)

`check` is code that reasons over nothing, so at the hackathon it may fail a sound sandbox that is outside what
it foresaw. Losing a submission costs more than collecting one the core team then rejects. So every hard failure
may carry an exception request, and two hard failures became flags. Contract 13.7 and 15.8 ("stops on a hard
failure") say otherwise; this section wins. Tests: `tests/check/test_check_exception_requests.py`,
`test_ready_status_with_exception_requests` in `tests/spec/test_spec_statement_review.py`, and the exception
tests at the end of `tests/pack/test_pack_archives.py`.

- **What a request is.** A note in `check_notes` whose `test` (and `variant`) matches a hard failure: the
  scientist and their assistant hold that `check` is wrong for this sandbox, or met a case it did not foresee.
  `notes.attach` attaches it as it attaches a note to a flag (`Finding.note`, `note_state`). One note covers every
  hard failure and flag of its test in its variant. A note with no words is the reader's own H5 failure, so it
  never reaches `attach`. Notes on reviewer questions (`V` plus digits) stay skipped. A note matching no flag
  and no hard failure is listed as unused: "The note on A3 matches no flag or hard failure of this run."
- **Its `measured` is the failure's part and place**, `{"part": ..., "where": ...}` with line numbers taken out
  (`notes._measured`), never the hard failure's measured values: many are counts that grow with the number of
  check worlds (A3's `worlds`, H2's `worlds_with_another_form`, C3's `answers_better`) or timings (A11's
  `slowest_s`), and a request confirmed after a quick run must still hold when `pack --full` or BroadBox's intake runs full
  mode with Docker. A request whose hard failures move to another place or part, or gain or lose one, is "changed": it is
  printed with its note and "This hard failure changed since the request was written, so the request counts as
  none", and it counts as no request until the note's `measured` is deleted and `check` writes it again. Where a
  note covers several findings with the same variant and part (H1 often has several), each keeps its own value,
  in report order.
- **`sandbox.json` that does not load holds no request** (`run.config_broken`, or no `sandbox.json`): its
  `check_notes` are not read. Part 1 then says so (`report.NOT_LOADED_LEAD`) and prints no request lines.
- **Part 1** is headed "1. Hard failures: fix each one, or ask the core team for an exception"
  (`report.PART_1`). With a hard failure it opens with `report.HARD_FAILURES_LEAD`: fix it if you can; if
  `check` is wrong for this sandbox or did not foresee it, draft a note that says why, show it to the scientist,
  record it only once they confirm it (with the JSON form); the core team then decides, before it reviews the
  sandbox. Under each hard failure: `Exception requested: "<note>"`, the changed sentence, or "No exception
  requested." (with the JSON form when the request must name one variant).
- **Counts.** `counts.hard_failures_with_request`, `counts.hard_failures_without_request`, and the same two in
  `readiness`. The unit is a test: a test whose status is `hard_failure` has a request when every one of its
  hard-failure findings, and every flag finding it also raised, has a note that still holds. Each hard-failure
  finding in the JSON carries `exception_request` (true or false). The counts line says "Problems that block
  submission (hard failures): 2, 1 with a request for an exception."
- **The ready status** (`spec.ready_status(..., hard_failures_without_request=...)`). A hard failure without a
  request keeps "Not ready for review": "1 hard failure" while none has a request, "1 hard failure without an
  exception request" once some do. When every hard failure has a request and nothing else is missing, the status
  is `spec.ready.WAITING` plus the usual counts, in quick and in full mode: "Waiting for the core team: 1 hard
  failure with an exception request; 1 flag, with a note; 0 defaults taken without a decision." Its plain line
  (`spec.ready.plain_status`, `readiness.plain`) says the problem would normally block submission, that it has
  the scientist's request for an exception, that they can submit and the core team decides first; in a run
  without Docker it adds that BroadBox also repeats the checks after submission. An `error` still turns the
  status into "Not ready for review".
- **Exit status.** `check` exits with 1 whenever a hard failure exists, requested or not: only the core team can
  accept a request. `pack` refuses only while a hard failure has no request ("Not packed: 1 hard failure. Fix
  what part 1 lists. Where `check` is wrong for this sandbox or did not foresee its case, record an exception
  request as part 1 says, once the scientist has confirmed it. Then run `broadbox pack` again."). With requests
  on all of them it writes the archives and exits with 0 (2 beside an `error`), since its 1 means "not packed".
  `pack`'s own refusals (a link or a copy of a private file, `pack.collect`) have no exception.
- **E16 and B8 part `consent_field` are flags** (policy `additions`). Whether the agent gets web access is the
  sandbox designer's decision, so E16 asks whether the agent may look results up. B8 matches field names by
  words such as `release`, so `drug_release` matched; its fix now says to keep a field that means something else
  and record that in the note, and its question asks whether the part means something else.

## Who answers a flag, raw scores, and a model's answer without experiments (2026-11-21)

An interface agreed with the documentation of the same day (root `AGENTS.md`, `HELPER.md`, `REFERENCE.md`).
Tests: `tests/check/test_check_raw_scores_and_routing.py`, the routing tests at the end of
`tests/check/test_check_policy.py`, `test_a_note_may_say_the_assistant_answered_it_and_nothing_else` in
`tests/config/test_config_malformed.py`, and the plain-line test at the end of
`tests/spec/test_spec_statement_review.py`.

1. **Notes say who answered.** A `check_notes` entry may carry `"by": "assistant"` (the reader accepts that value
   only, `config.entries.NoteBy`): the coding assistant answered a technical flag itself and the scientist never
   saw the note. Without `by` the scientist confirmed it. `Finding.note_by` and the JSON's `note_by` are
   `assistant` or `scientist`; the readable report labels a note `report.NOTE_BY_SCIENTIST` or
   `report.NOTE_BY_ASSISTANT`.
2. **Flags are routed.** Every flag test or part in the policy has `answered_by`, `scientist` or `assistant`
   (`CheckEntry.answered_by_for`, keyed like `severity_for`; a part the mapping does not name takes its one value,
   else the scientist). `Recorder` stores it on every flag finding (`Finding.answered_by`, JSON `answered_by`).
   For the scientist: C3 (`best_known`), C4, C12 `cannot_separate`, D2, D4 `unreached_part`, D5 (both parts), D6,
   E10 `empty_list`, E16, E17, H3 `not_sure`; every other flag is the assistant's. In part 2 a scientist's flag
   starts "Ask the scientist: <question>"; an assistant's starts "For the assistant: <fix> Fix it if you can. If
   it is intended, record a note that says why, with "by": "assistant"." (`report.FOR_ASSISTANT`), and ends with
   "If the answer turns on the science, ask the scientist instead: <question>" and the JSON form of a note with
   `"by": "assistant"`. Fix texts of assistant flags that used to say "Ask the scientist" now say what to do and
   when to ask (C2 `no_range`, C10, H1 `placeholder`, H3 `shortcut`).
   - A note by the assistant answers only an assistant flag. On a scientist flag, and on a hard failure, it is
     attached with `note_state: "needs_scientist"` and answers nothing: part 2 says `report.NEEDS_SCIENTIST`,
     part 1 says it is no exception request, and `exception_request` stays false. `notes._pick` lets one test
     carry a note of each kind: a finding the scientist must answer prefers a note the scientist confirmed, an
     assistant's finding prefers the assistant's note, and then a variant's own note before one for every
     variant. A note left over that way is listed as "not used: another note on the same test stands beside its
     findings".
   - Counts (`report._routed_counts`, in `counts` and `readiness`): `flags_for_scientist`, `flags_for_assistant`,
     `flags_without_note_for_scientist`, `flags_without_note_for_assistant`, `flags_answered_by_assistant`. The
     unit is a test once per person who answers part of it, so C12 with a flag of each kind counts once in each.
     `flags` and `flags_without_note` stay per test and feed the status, which keeps 15.7's wording. The counts
     line adds "Technical flags your assistant answers: 1, answered." when there is one; `plain_status` takes
     the split (`spec/AGENTS.md`), and `pack`'s closing line names the technical flags apart.
3. **Questions for the scientist name only what a scientist knows**: their data, their answer, their experiments,
   "a guess", "an answer that gives every case the average", "a short program that runs the experiments
   sensibly". `test_a_question_for_the_scientist_names_only_what_a_scientist_knows` forbids shuffled or permuted
   values, random answers, percentiles, the floor, tie widths, the scale, uninformed answers, check worlds and
   seeds in them. Those stay in the messages, which the assistant reads.
4. **Raw scores everywhere people read.** The scaled score is gone from part 3's tables (one "score" column), the
   other worlds' lines, "How to read the tables", the review sheet's score block (`spec/AGENTS.md` item 26), the
   flag messages, `serve`'s summary and `pack` (which prints the report). `baselines` in the JSON has no `scaled`
   or `scaled_median`, and `pooled.strategies` no `scaled`. `facts.best_reference_strategy` is `{"name", "score"}`
   (the mean raw score over the check worlds); `facts.top_of_scale_reached` stays `null`.
   - **D5 keeps its rule, computed in raw numbers** (`semantic._d5`, `_too_much`): above uninformed answers, and a
     gain over the floor (the best guess) of more than `shortcut.max_scaled_share` of the best reference
     strategy's gain on that world (of the reference answer's where no reference strategy runs; any gain where
     there is neither). With a reference answer above the floor this is the same as the scaled comparison it
     replaces; where the reference answer is within the tie width of the floor, the scaled rule flagged every
     shortcut above guessing and the raw rule compares gains. The message: "On the check world of seed 1, the
     shortcut scores 0.80 and the sensible program `pin_and_regress` 0.88, against 0.00 for the best guess: the
     shortcut gets 0.80 of the 0.88 that experimenting adds." (`semantic._comparison`).
   - **D5's `measured` on a flag keeps `scaled` and `best_reference_strategy_scaled`.** They are the fingerprint
     that confirmed D5 notes are compared with (`gene-network`'s note holds them); renaming or dropping them would
     mark every such note as changed. They are in the JSON report and `sandbox.json` only, never printed. D5's
     pass finding and the new part's findings are raw.
   - **D4 is not run.** Its `reach` part compared the best reference strategy's scaled score with
     `reach.top_scaled` (0.90) or the strategy's `expect`; it is removed, and `unreached_part` was never built,
     so the policy marks D4 `"built": false` and every report lists it under "Not run in this version".
     `reach.top_scaled` stays in the policy as contract 13.3 names it, unread; `@strategy(expect=)` is accepted
     and unread.
   - **C12 `cannot_separate`** is worded in raw numbers: "On `x`, the true answer scores 0.000 and the best answer
     made with no knowledge 0.000: they score the same, so the result cannot tell a good answer from a guess".
5. **A model's answer without experiments** (`semantic.read_baselines`, `MODEL_KIND`). A subagent that sees only
   `.broadbox/agent-view/<variant>/opening-message.txt` and `describe.txt` hands in an answer; the assistant saves
   it as `baselines/no-experiments.json`, or `baselines/no-experiments-<variant>.json`, in the format of a
   human-designed baseline plus `"kind": "model_without_experiments"` and `"model"`. Rules: `model` is required
   with that kind; another `kind` is a problem; a file named `no-experiments*` with no `kind` is shown as the
   model's answer with the problem that it lacks the kind; a file named `no-experiments-<variant>.json` with no
   `variant` answers that variant. It is scored like any baseline and kept apart from the human-designed ones
   everywhere: `WorldTable.model`, the JSON's `model_without_experiments` (per world, with `model`, and in
   `pooled`), part 3's rows "a model's answer without experiments  <name>" ("Five kinds of row" when present),
   `_who`, the review sheet's line, and never D6's `human_designed_baselines`.
   - **D5, part `model_prior`** (flag, for the scientist): the same rule as a shortcut, with the reference
     answer's gain where no reference strategy runs; the part reports, through `vr.not_tested`, why it could not
     compare when there is neither. Its question fills `{model_score}`, `{compare_score}` and `{compare}` ("a
     short program that runs the experiments", or "the true answer"). Its `measured` is raw (`model`, `file`,
     `score`, `best_guess`, `compare`, `compare_score`; on a coarse result no average). It does not run where D5
     does not (a budget of 0, a failed D1, a coarse result that cannot separate). Without the file the part is
     skipped: one line in part 4 (`semantic.NO_MODEL`), no finding, so D5's status is the shortcut part's. With
     a model's answer and no shortcut strategy, D5 shows the model part alone. The shortcut part's findings keep
     no part name, so notes written before still match their measured values.
6. **C12, part `exact_ties` (information).** For each primary result that states no `ties_within` and whose tie
   width computes to 0 on the first check world, one line in part 3: "`x`: the scoring is exact, so only an
   exact tie counts as "cannot separate"; state the smallest difference that counts with `ties_within`." It never
   changes C12's status, and C12's logic is unchanged.

## Tests built in this version (62 of 78)

A1 (Docker only), A2, A3, A4, A5, A6, A7, A8, A10, A11 (full mode), A13, A14 (full mode), A15, B1, B2, B4, B5, B6, B8, B10, B11, C1, C2,
C3, C4, C5, C7, C8, C9, C10, C11, C12, D1, D2, D3, D5, D6, D7, E1, E2, E3, E5, E6, E7 (the spelling half, and the numeric near-copy probe since 2026-12-01), E8
(its hard half only), E10, E12, E15 (full mode), E16, E17, E18, F1, F2, F3, F4, G3, G4, H1, H2, H3, H4, H5.

Not built (`"built": false` in the policy file): A9, B3, B7, B9, D4, E4, E9, E11, E13, E14, E19, F5, G1, G2,
G5, G6. A15 is the starter's own test (2026-12-01, the policy's `additions`): a flag for the scientist when the
sandbox declares `sandbox_network`, skipped otherwise (`static.declaration_tests`). A1's probe keeps `--network
none` for every sandbox. A14 (decision D24, slow experiments) is built since 2026-12-01, in full mode only
(`functional.one_at_a_time`): with `experiment.one_at_a_time` it opens a run with `reply_seconds=0`, holds the
first example request's measurement with the box server's `_measure_gate`, and passes when a second request is
refused free with `experiment_running` and accepted once the first is stored; skipped when the entry is off or
the variant sends no experiments. A3 counts an `oracle` that returns `Pending` as measured elsewhere
(`measured.pending`), not as a failure. `check --full --gpus SPEC` passes GPUs to the backend
(`Run.gpus`, `runtime_options()`); tests: `tests/check/test_check_slow_experiments.py`.
D4 was built as its `reach` part only, which was removed on 2026-11-21 (below); its `unreached_part` flag was
never built, so D4 is `not_run`.
No count is written as a literal in the code: the report prints `len(policy.tests)`. B7, E9, E13, G1, G5 and G6 test entries the reader reports as not available. B3 and E19 need
`public.py` and private-file tracking, which no example exercises. A9, B9, E4, E11, E14, F5, G2 and D4's
`unreached_part` are next: each needs only what exists.

**E7 is half built.** Its numeric-neighbour half (contract 9.3 rule 5: a numeric field moved 1.5 resolutions or
to the next grid value, an item dropped from or added to a list, bisection to the edge of the same-case rule) is
not built: `"parts_not_built": ["near_copy"]` in the policy file, and the report's part 4 says so for every
sandbox with a listed set.

**E8 is built as its hard half** (contract 9.4 item 3, part `runs_like_any_other`): `functional.secret_cases`
sends every case input of each `mode: secret` set through the real box server's `run_experiment` on a probe run
(a fresh probe when the budget runs out) and requires that it runs, is charged and is reported. A case that does
not is a hard failure naming the set and the case id, never the input, which is hidden; `_why_not_run` says which
rule it broke (the request format's rule, `validate_request`, a listed set's same-case rule, `cost`, `oracle`, the
report format) by calling the runtime directly. `reveal_inputs` (it waits for stages) and the uninformed overlap
rate are not built: `"parts_not_built": ["reveal_inputs", "overlap_rate"]`, and part 4 says so for every
sandbox with a secret set (`functional.E8_NOT_BUILT`). A set whose cases are units of a request (`unit`) is not
sent, and part 4 says that too. E8 is `skipped` in a variant with no experiments (13.7's note) and runs in quick
mode (13.7 gives full mode only).

## Additions to contract v3

1. **`baselines/`: human-designed baselines** (change 7 of 2026-11-18). An optional folder of files
   `{"name", "made_by", "description", "answer"}`, with an optional `"variant"` naming the one variant the
   answer is for. `check` passes each `answer` through the box server's submission checks, scores it, and prints
   it in the baseline table and on the review sheet as a human-designed baseline. It never changes a test's
   outcome. A file that cannot be read or is refused is printed with the reason. The names of the scored ones
   are in D6's measured values, since they are the other evidence D6 asks for. A file with `"kind":
   "model_without_experiments"` is a model's answer without experiments instead (2026-11-21, below).
2. **Example files per variant.** `examples/<variant>/request.json`, `report.json`, `submission.json` and
   `refused/` replace the files directly under `examples/` for that variant only
   (`broadbox.runtime.examples.example_path`). The runtime's `example_requests` and the box server's `describe`
   follow the same rule. A variant cannot be named `refused`.
3. **A drafted example final submission** (`drafts.draft_submissions`, `uninformed.Sampler.draft`): the middle
   of each declared range, the first items of a list, the smallest text, the example request for a `request`
   field. It is announced under "Written by check" with a sentence asking for a realistic example if the
   scientist has one. The baseline table labels it "the example final submission (check's draft)", the JSON has
   `example_submission.drafted_by_check`, and C3 does not count it among the answers it tries (the same values
   are already there as fixed answers). With `--no-write` nothing is drafted and B1 says how to get the draft.
4. **B1's hint for keys that left a list** (`functional.key_mismatches`). When the example answer names items a
   public list no longer holds, the fix sentence names the field and the list. For a set that BroadBox picks it
   adds that the pick follows the sandbox's `name`, so the list changed when the name changed.
5. **The status `not_run`**, and the JSON fields `backend`, `not_run_in_this_version`, `written_by_check`,
   `notices`, `unused_notes`, `seconds`, and per test `name`, `level`, `where`, `question`, `answered_by`,
   `note_by`, `note_state`, `findings`; per hard failure `exception_request`; `counts` and `readiness`
   `hard_failures_with_request` and `hard_failures_without_request` (exception requests, above) and the flag
   counts by who answers them (2026-11-21).
6. **Policy keys** beside 13.3's: `sampling.minimum_draws`, `generated_requests`, `draw_seconds`; thresholds
   `program.run_check_seconds` (B11's 200 seconds), `scan.min_plain_number_run`, `answer.typed_limit_bytes`, `tool.max_description_chars`,
   `request.max_schema_bytes`, `report.inline_limit_chars`, `coarse.max_values`; per test `built`, `question`
   (a sentence, or one per part; `{reference}`, `{label}`, `{took}`, `{field}`, and D5's `{model_score}`,
   `{compare_score}` and `{compare}` are filled in by `Recorder.question`), `answered_by`, `severity_by`,
   `by_construction`, `parts_not_built`; and `additions`, the list of what this file adds to 13.7. The version
   stays `1.0`, the one the contract names for the hackathon.
7. **What the agent will read** (`drafts.write_agent_view`): for each variant, the composed opening message
   and each section of `describe`, in `.broadbox/agent-view/<variant>/`. The scientist approves that text, and
   two of three trial assistants started `broadbox serve` only to show it. The files are named under "Written
   by check" on every run and listed in the JSON as `agent_view`; `written_by_check` keeps to drafts.
8. **H1, part `placeholder` (flag)**: text that looks like a placeholder in the public description and its
   lists, in an answer of the specification, or in the creator's own text for the agent
   (`static.placeholders`, `placeholder_in`). In any case, these count anywhere: "TBD", "TBC", "TBA", "TODO",
   "FIXME", "xxx", "lorem ipsum", "not yet supplied/provided/filled in/entered/written/specified", "to be
   supplied (by the lab) later/before submission", "placeholder:", and capitals such as "NOT YET ..." or "TO BE
   ..." (`_SHOUTED`, case-sensitive: an editor's mark, never a sentence). These count only as a value of at most
   80 characters: "to be supplied/provided/determined/decided/confirmed/filled in" (not "... by the agent"),
   "to be added" alone or before "later", "by" or "before submission" (so "four supplements, to be added
   together" stays a sentence), "not yet added/decided/chosen", "placeholder", "fill in" as the whole value,
   "none yet", "to come", a lone "?" or "...". A real answer stays out: "not known" and "not yet known" (a valid
   hidden mechanism), "not yet measured", "not yet available". The trial of 2026-11-20 showed why the list is
   broad: the ready status rests on it, and "NOT YET SUPPLIED: the lab adds this before submission" passed as an
   answer. Both directions are tested (`tests/check/test_check_creator_trials.py`). Each place is named, and the
   same text in many places is said once.
9. **C2, part `no_range` (flag)**: a scored `number` or `values` field with no `min` or no `max`. No random
   uninformed answer can be drawn for it, so the gates stay unmeasured; it used to be one line under "Not
   tested". The question asks the scientist for the lowest and highest sensible value.
10. **JSON fields** `agent_view`, `readiness.plain`, `sandbox.hidden_system` (for `pack`'s permission line) and,
    for a coarse result, `baselines.<result>.pooled`; since 2026-11-20 `facts.builtin_not_played`, a random
    family's `mean`, and the pooled entry's `chance_at_p95`, `chance_all_right`, `random_mean`, `yes_no` and
    `needed`; since 2026-11-22 `baselines.<result>.range`, each world's `bar` and the pooled entry's `bar`.
11. **E3, parts `in_code` and `example_values` (flags, 2026-11-20).** Both can match by chance, so both ask and
    never block. Tests: `tests/check/test_check_e3_code_and_examples.py`.
    - **`in_code`.** `leak._public_files` reads the Python files outside `private/` and `local/` too (public
      code: `sandbox.py`, `public.py`, `prepare_table.py`, `strategies/`, which counts as visible to the agent)
      and marks them `code`. In code E3 looks for runs of numbers of every class, text values of the reference
      answer and the held-out truths, and sentences of private text files. A finding there is part `in_code`
      with the file, line and source, never `never_shown` or `bought`. Text values of the rest of the hidden
      state and of private data files are not looked for in code, as in prose: code names the categories the
      data holds in order to read or filter it (`wet-design`'s comment quotes a combination that is a cell of
      its sample results; the yeast trial's `prepare_table.py` drops rows whose notes say "blank control"). A
      public `.py` that is a link to, or a whole copy of, a private file stays a hard failure (`_private_copies`,
      part `never_shown`). A single constant (a noise level, a range) is no run and is not looked for.
    - **`example_values`** (`leak.example_values`). In a sandbox with one fixed hidden system, each number of the
      example report and of the report cell of the specification's Example line is compared, at E3's
      significant digits, with the real report of the example request: `oracle`'s on the fixed world in the
      mode H2 calls it; also in final mode where the evaluation is the oracle's report on a request (a model may
      report there without the run's noise); and, for a recorded table, every replicate row of the condition
      (`repeats: fresh` reads one at a time). Numbers of the request (and of the Example line's request cell),
      of the public description and of the declared public lists (`declared_public`), and 0 and 1, are left
      out. The finding says how many numbers match and where, never which. A file (or the Example line) that
      another E3 finding of the variant already names is left out. Skipped with `instances`: an example cannot
      show a hidden system drawn per run. An in-run reading of a noisy oracle is a draw of `check`'s own world,
      so a noisy reading copied from another run is not found; a number the oracle reports without noise is.
12. **BroadBox's own words, and words a sandbox shares with its hidden data (Kevin, 2026-11-24, after physim).**
    physim failed E3 because its private `manifest.json` holds the word "evaluation", which BroadBox's
    evaluation statement uses, and E10 because physim's forbidden-word list holds "field", which BroadBox uses
    for a part of an answer. Two changes, in `leak.py`:
    - **`sandbox_material(run, vr)`** is every piece of text the sandbox itself puts into what the agent reads:
      `static.creator_texts`, every string of `sandbox.json` but `giveaway_words` and `check_notes`, the variant's
      settings, each check world's public description, the example files, the oracle's reports as the lab folder
      holds them (`lab/experiments/*/report.json`; a tool result or `status` wraps them in BroadBox's words, so
      those are left out) and what `validate_request` says of the refused examples. In what BroadBox generates
      (the surface, not public files), E3 and E10 look only for text and words this material also holds: a word
      that reaches the agent only through BroadBox's own sentences cannot carry the sandbox's secret.
    - **E3, part `shared_text` (flag, the assistant answers).** A text value of a private data file or of the
      wider hidden state found in what the agent reads, or in a public data file, used to be `never_shown`, a
      hard failure. Some words belong in both places (physim's "apparatus", the name of its instrument), so it is
      now a flag that names the text (it already stands where the agent can read it) and its source. Text values
      of the reference answer and the held-out truths, runs of numbers, sentences of private text files and
      copies of private files stay `never_shown`.
    - **E10, part `giveaway_word`, is a flag the assistant answers.** A listed word may be used in another sense
      in the sandbox's own text; the fix says to note that, or remove the word.
    Tests: `tests/check/test_check_shared_words.py`. A run of numbers that matches by chance (physim's round
    example values against its world files' round parameters) is still `never_shown`.

## Found by an adversarial review (2026-11-18), and what answers each

1. **Raw values of a recorded table in a public file.** The replay table used to be left out of E3 altogether,
   and E3 knew the held-out truths only as the reference answer holds them (means of replicates). `leak.table_runs`
   now reads the table itself: the rows of the held-out cases are never shown (a hard failure anywhere), the
   other rows are bought (a flag anywhere but in a report). Each class is looked for three ways: a row as the
   table writes it, a value column top to bottom (`leak.column_numbers` reads public table files by column, so a
   copy with other columns or another delimiter is still found), and the replicate values of one condition as
   one short run (`Runs.add_exact`: three wells pasted into a sentence are enough). The usual rules keep
   ordinary numbers out: the key columns' own values are public, and small whole numbers, repeated values and
   even steps never count.
2. **A copy with other line endings.** `pack.content_digest` sets line endings, trailing whitespace, a
   byte-order mark and blank lines at the end aside; `pack.collect` and E3 both use it. Content under 16
   characters is no copy of anything (two files may both hold `{}`).
3. **`Private/` on a disk that does not tell case apart.** `pack` treats a top-level folder named `private` in
   any case as the private folder and writes it as `private/` in the private archive. `check` reports the name
   as a hard failure (H5), because BroadBox's servers would find no private upload.
4. **A run folder inside the sandbox under another name.** `pack.is_run_folder` leaves out any folder with
   `host/box.sqlite`. `check` still reports its hidden files through E3, which matters for a sandbox submitted
   as a repository link.
5. **A listed held-out case reached by another spelling** (the spelling half of E7, `functional.spelling_variants`).
   For each listed case (up to `probes.cases_per_world`) and each text key that is no `enum`, other spellings
   that the request format still accepts go through the real box server: case, whitespace around and inside,
   a trailing newline, Unicode forms (full width, NFD, NFC, a non-breaking space), and what a tidy-minded
   program often reads as the same name (a hyphen, space or underscore between letters and digits, separators
   removed, a full stop, quotation marks, a zero-width space, a byte-order mark). A spelling that is run and
   answered with the case's own report is a **hard failure**, by the coordinator's decision: contract 13.7
   gives E7 the severity flag, and a spelling that the sandbox's own code reads as the held-out case is inside
   the same-case rule, where E6 is a hard failure. "The case's own report" is `functional.reproduces`: equal to
   what `oracle` returns for the exact case (`check` holds the hidden state and calls it directly); or
   correlated with it at `probes.reproduce_correlation` for reports of four numbers or more; or, for a noisy
   oracle and a shorter report, every number within a tenth. A spelling that runs and returns another report
   names another specimen and is no finding. The runtime's same-case rule already folds case, whitespace and
   NFKC; the probe stays, because a sandbox may tidy names further than the rule does.
6. **A10 with one usable request.** When the format is free text, no other valid request can be generated and
   only the example returns a report. A10 is then `unchecked`, with that reason, where it used to flag.

## Found by three usability trials (2026-11-18), and what answers each

A fresh coding assistant and a simulated scientist built three sandboxes from the starter repository alone. Two
are kept as fixtures in `tests/check/fixtures/`; the tests are in `tests/check/test_check_usability_trials.py`.

1. **A built-in strategy that does not apply was an `error`.** `rt.strategy_availability()` says which of the
   kit's strategies apply; one that does not, or that stops while it plays, is left out with its reason, in one
   line beside the score tables since 2026-11-20 (`report.builtin_left_out`; it used to be under "Not tested"),
   and its traceback in the fault log (`functional.strategies`, `builtin_gaps`). Where it was the
   only reference strategy, D2 is `unchecked` with that reason and D6 asks for other evidence.
   **Decision:** where the creator wrote a reference strategy, D2 judges that one. A built-in reference
   strategy that is not above uninformed answers is then information in part 3, never a flag: it is generic,
   and gate 1 asks whether a sensible approach gets somewhere.
2. **E3 misfired and gave no location.** Three changes in `leak.py`:
   - `Runs.add(sequence, source, hidden=mask)`. A hidden value often stands beside public numbers: a table row
     holds its key values and a replicate number, a listed held-out case holds its inputs. A run counts only
     when it holds two hidden values (two that are no small whole numbers, for a run of four). Before this, the
     run "0.8, 1, 0, 37" of a table's held-out rows matched a salt level, an id, a salt level and a temperature
     in the public description, and whether it did changed with the public lists.
   - The inputs of a listed held-out set are public by declaration (9.3), whatever file holds them:
     `_listed_inputs` adds them to the interface's vocabulary, and `truths_only` reads the set's case file and
     its part of the hidden state without them.
   - Every run and text remembers its source, and every finding gives "place: what, of which source": the file
     and line, or the tool and section, then the private file and column or the part of the hidden state. No
     value is printed. `tests/check/test_check_usability_trials.py` runs `check` in three processes with other
     hash seeds and compares the reports; only the timings (`seconds`, `slowest_experiment_s`) may differ.
3. **A result with few possible values** (below, silence 18).
4. **Ready beside an error**, 5. **the closing line**, 12. **"(fixed)"**: see "Statuses, counts and the ready
   status".
6. **F2.** Never flagged: the literals 0 and 1 ("day 0"), a number in an instruction file that still is
   `check`'s own draft, and a number inside the scientist's Question where creator text quotes it word for
   word (`static.text_tests`).
7. **F1.** A word with a slash is a path only when it ends like a file, ends with a slash, or starts with
   `lab/` or `submission/` (`static.names_a_path`). `uM/s` and `and/or` name nothing.
8. **A stale instruction draft** is written again (see "What `check` writes").
9. **One budget number.** `Budget: not sure` gives `broadbox.spec.not_sure_budget(possible_requests)`, the
   function H1 and the review sheet use. H3 prints that number and tells the assistant to write it on the
   Budget line once the scientist accepts it.
10. **H3 in two halves**, parts `shortcut` and `not_sure`, each with its own message and question. The
    `not_sure` question states what BroadBox used and asks whether that is wanted.
11. **Questions in plain words.** Every question in the policy file stands on its own: no "reference answer",
    "scripted reference strategy", "answer key", "held-out", "uninformed" or backticked name
    (`test_every_question_for_the_scientist_stands_on_its_own_in_plain_words`). C12 has one question per part.
13. to 15.: additions 7 to 9 above.
16. **E10's empty list.** Contract 13.7 flags it "under a concealed or no-meaning framing". The trials showed
    that this flags every invented sandbox, also one whose agent is told plainly what the system is. It is
    flagged only where the agent is told something other than the real thing: another real system, an abstract
    description, or nothing beyond the question.

`pack` asks "who permitted sharing the data with BroadBox" where the private upload holds a file other than
`HIDDEN.md` and `variants.json` (measurements, a model, a reference answer), and it ends with one sentence on
what to do with the archives (`commands.pack.what_to_do`), which follows the ready status. Not ready: do not
upload these archives, resolve what the status names (for each flag without a note, draft a note, show it to the
scientist, then change the sandbox or record the note they confirmed; for a test that failed inside BroadBox,
send the report to BroadBox), then run `pack` again, and upload only when its status starts with "Ready for
review" or "Waiting for the core team". Ready, or ready once the full test passes: upload (until 2026-11-30 a
private archive also waited for the scientist's yes; removed with the open-data default, see
`src/broadbox/AGENTS.md`). Waiting for the core team: the same, "as usual", then "The core team decides on the
exception request before it reviews the sandbox." Every upload sentence starts "nothing has been sent", names
the block "Lines to paste into the form" (to paste "if you can": the form's question for them is optional
since 2026-12-01, and a submission without them is accepted), and ends "The form's link is in `SETUP.md`." (the
form exists since 2026-11-30).

## Found by two confirmation trials (2026-11-19)

Both trials packaged with no hard failure and no error. What was still wrong, and what answers each (tests at
the end of `tests/check/test_check_usability_trials.py` and of `tests/pack/test_pack_archives.py`):

1. **`Budget: not sure` with no `budget` in `sandbox.json`**, which is how the helper tells assistants to write
   it. The reader needs a budget before anything runs, so `check` said "`budget` is required" and "BroadBox
   cannot count that here", and named the number only after the assistant had guessed one.
   `static.pending_budget` now counts the possible requests itself: it reads `sandbox.json` with a provisional
   `"budget": 1` in memory (`config.read_sandbox_text`), and, because the runtime reads its settings from a
   folder, opens the sandbox from a scratch copy that holds the provisional file. The copy is deleted; the
   sandbox's own file is never written. `pending_budget_finding` then reports one hard failure (H5, part
   `budget_not_sure`): "27 of the 106 possible requests", "Write `"budget": 27` in sandbox.json", and the Budget
   line once the scientist accepts it. The reader's "`budget` is required", H1's sentence and H3's flag about
   the Budget line are left out of that report, so the budget is said once. Where the requests cannot be
   counted (a request field takes a number from a range) the finding says so and asks the scientist for a
   number; where something else stops the count (other problems in the settings, a sandbox that does not run)
   it says to correct that first. The rest of the tests stay skipped until the budget is written.
2. **`describe.txt` was cut off.** One call of `describe` shortens long sections to fit a tool result and
   points the agent at `lab/description.json`. `drafts.write_agent_view` writes every section in full, from
   `BoxServer.description()`. A test compares each section with the box server's full text and allows no line
   that ends in an ellipsis unless that text holds the same line.
3. **Public key values in an undeclared private file.** `leak.declared_public` collects what the sandbox
   declares public as one set of numbers per list: each key column of a recorded table, each `enum` of the
   request, each public list, each input field of a public list of cases. `_private_material` sets aside a
   private CSV column whose values all belong to one of those sets (the export's `NaCl_M` is the table's key
   column), and marks those numbers as public in a private JSON file, where a run then needs two hidden
   numbers. A column that mixes two lists is no declared list and stays. A value column of the export copied
   into a public file still fails, naming the export and the column.
4. **A missing Python package.** `static.missing_package` reads "No module named 'x'" from a load failure of
   `sandbox.py`, `public.py` or a strategy file. The finding names the package (`sklearn` is `scikit-learn`;
   `PACKAGE_OF` holds the common renames), says to list it in `requirements.txt` in the sandbox's folder and to
   run `uv run --with-requirements requirements.txt broadbox check` from that folder. Where `requirements.txt`
   already names the package it says that the command was run without the file and that nothing in the sandbox
   needs to change. A module that is a file of the sandbox is left to the ordinary message.
5. **`pack` and consent.** Before the lines for the form, under "Before you upload": the private archive holds
   the hidden data and goes to BroadBox's core team; do not upload until the scientist has said yes; the name
   on the "who permitted sharing" line is the scientist's to give. Printed whenever there is a private archive.
   The earlier rule that left the "who permitted sharing" line out for an invented system is gone: an
   unpublished model of an invented system is still the scientist's to share.
6. **Two information lines in part 3.** C1: which code scored every row of the tables (the sandbox's own
   `evaluate`, the replay kit's measures, or `oracle`'s final-mode report), and that the built-in strategies'
   rows are scored by the same code (`semantic.scoring_code`). D1: where a built-in strategy ran fewer
   experiments than the budget, how many, and why (it measures every item that is not held out equally often,
   the budget divided by the number of items, rounded down; `replay/strategies.py`).

## Found by two creator trials (2026-11-20)

A yeast growth table with five carbon sources held out in a private list, and an organoid lab with a budget of
0 and judged results. Tests: `tests/check/test_check_creator_trials.py`, `tests/spec/test_spec_creator_trials.py`
and the end of `tests/pack/test_pack_archives.py`.

1. **A first scored draft before the Budget line is answered.** The interview asks for a scored draft before
   the Budget question; `check` said "`budget` is required" and "nothing to describe", and the assistant wrote
   `Budget: not sure` for the scientist. `static.pending_budget` now also takes a Budget line that is not
   answered (blank, partly blank or empty; no line holds a number) with no `budget` in `sandbox.json`
   (`PendingBudget.unanswered`). The one H5 finding, part `budget_provisional`, names the quarter rule's number
   as a provisional budget: "Write `"budget": 27` in sandbox.json and run `check` again. Leave the Budget line
   as it is until the scientist answers it". With that written, the sandbox loads and is described and scored;
   H1 still fails the blank line; the review sheet calls the number provisional and says nothing about "not
   sure" (`spec/AGENTS.md` item 21). A Budget line with a number and no `budget` stays the reader's finding.
2. **Facts the sheet was missing.** `sheet.facts_for` fills `held_out_counts` from the first check world's
   held-out record (`world.shareable()["held_out"][name]["count"]`, which the runtime read from the team's
   file), and `held_results` from E18 (`functional`, `vr.facts["held_results"]`: result name to cases, `{}`
   when nothing is held, absent when no example could be handed in).
3. **Placeholders** (addition 8) and **`pack`'s closing line** (above, after the usability findings).

## Found by the third round of creator trials (2026-11-20)

A yeast growth table with two answer tables and a key to real names that had to stay on the scientist's computer
(trial 8), and an enzyme drawn from written rules, copied from the `gene-network` example (trial 10). Tests:
`tests/check/test_check_creator_trials_3.py`, the end of `tests/spec/test_spec_creator_trials.py`, the end of
`tests/pack/test_pack_archives.py` and `tests/config/test_config_pointers.py`.

1. **`local/`** (the package `AGENTS.md`). `leak._public_files` and `leak._private_copies` skip it, so a file in
   it is never public text and never a private file a public one copies; E15 also requires it absent from the
   image's build context and files. `static.local_folder_uses` fails H5 (part `local_folder`) when `sandbox.py`,
   `public.py` or a strategy names it in code: a string that is a path inside `local/`, or `"local"` joined into
   a path with `/`, `join`, `joinpath` or `Path`. Comments and docstrings do not count, and `prepare_table.py` is
   not read. `pack` prints "Kept on this computer: local/ (N files), in neither archive."
2. **The built-in strategies left out of the tables** are named in one line beside the tables, with the reason
   (`report.builtin_left_out`; JSON `facts.builtin_not_played`). Their reason for two answer tables is plain:
   "they fill exactly one scored table of numbers (a `values` field), and this answer has 2 (`a` and `b`)".
3. **"Write `evaluate` in `sandbox.py` instead"** was printed to sandboxes that had one. A2 now gives the fix of
   the runtime's `WorldError` (`private/reference.json` with an own `evaluate`); see `runtime/AGENTS.md`.
4. **Scores a scientist can read.**
   - Part 3 opens with "How to read the tables" (`report.how_to_read`): the score, the floor, and what each kind
     of random answer present is (`uninformed.FAMILY_MEANING`). It explained a "scaled" column until 2026-11-21,
     when the tables became raw scores only. The floor counts each kind of random answer by its median, which is 0 on a
     yes-or-no result although some random answers are right, so each table's header gives "random answers
     average ..." and each random row its average (`scoring.Family.stats` has `mean`).
   - Where a main result had two kinds of random answer, the row the review sheet quoted said so. Since
     2026-11-22 the sheet gives one bar instead, and the row that sets it says so (below).
   - **"One time in twenty" was wrong for a coarse result.** On 3 check worlds with one random answer in four
     right, the 95th percentile of a random answer's average is 2 of 3, which happens about one time in 6, and
     3 of 3 about one time in 64. `Pooled` keeps each kind's exact distribution (`dists`) and the JSON pooled
     entry has `chance_at_p95`, `chance_all_right`, `random_mean`, `yes_no` and `needed` (on how many check
     worlds an answer must be right to be above every random and fixed answer). The gate lines and the pooled
     paragraph say "reaches 0.67 about one time in 6" (`semantic.reaches`).
   - For a yes-or-no main result (values 0 and 1, higher is better) one sentence says how often a random answer
     is right on most of the check worlds and on all, how many an answer needs, and in quick mode how many full
     mode uses (`semantic.few_worlds_sentence`), under the table and on the review sheet.
   - **E18** names what the few cases are: a held-out set's cases, or, for a result over no held-out set, the
     values the agent's answer gives about the hidden system (the box server's `case_count` counts the cells of
     the fields the result `reads`; trial 10's "4 cases" were `mechanism`, `vmax`, `km` and `ki`). In a sandbox
     with `instances` the key is the submission round's (contract 9.7, `per_world_set`), so it says the results
     are shown once that round ends; the review sheet says the same (`ReviewFacts.held_per_round`).
   - The ties paragraph of the final-evaluation statement is one plain sentence (`spec/AGENTS.md` item 22).

## One bar for better than guessing, and each result's range (rehearsal of 2026-11-22)

A simulated scientist met four numbers for chance on one result: the sheet's best answer made with no knowledge
(0.00), the table's floor (0.03), and the 95th percentile of each kind of random answer (0.33 and 0.34). The
sheet never gave the result's range. That was five of their seventeen complaints. Presentation only: no
threshold and no test's verdict changed. Tests: `test_the_bar_on_the_sheet_is_the_one_d2_compares_with_and_part_3_says_which_row_sets_it`
in `tests/check/test_check_raw_scores_and_routing.py`, the coarse case in
`test_quick_modes_few_worlds_are_said_in_one_sentence_with_the_true_chance` (`test_check_creator_trials_3.py`),
and `spec/AGENTS.md` item 27.

- **The bar** is what `above_uninformed` compares with: the best of every fixed uninformed answer's score
  (placeholders and the prior mean and median included, the example final submission not) and every random
  family's 95th percentile (`scoring.bar_of`, `semantic.Row.bar`). D2, D3, C5 and D5 call an answer "above
  uninformed" exactly when it is better than this bar, so the sheet's verdict and D2 agree. On a coarse result it
  is the best fixed average and random 95th percentile of an average (`Pooled.bar`), which is what `Pooled.above`
  and D2 compare there. `above_uninformed` itself is unchanged.
- **The review sheet** shows the bar in one line and no longer the best answer made with no knowledge or random
  answers' average and one-in-twenty values (`sheet.main_scores` reads `bar` from the JSON below; wording in
  `spec/AGENTS.md` item 27). `few_worlds`, the sentence on a yes-or-no result over few check worlds, stays.
- **Part 3 says which row sets it.** "How to read the tables" defines the bar and says it is what "above
  uninformed" means and the bar D2 uses. On the main result's table of the first check world, each row at the
  bar carries `report.BAR_SET_BY`, "sets the review sheet's bar for better than guessing" (a random row: "its 95th
  percentile sets ..."). A coarse main result says it in the paragraph under its table: "The review sheet's bar
  for better than guessing is 0.67, set by the 95th percentile of a random answer's average (uninformed, random
  valid answers)." (`report._pooled_bar`). The floor, random answers' averages and every 95th percentile stay in
  part 3, for the assistant. The remark "the review sheet quotes this one" is gone.
- **JSON.** `baselines.<result>.range` is `[low, high]` (`null` for an open end) or `null` when not stated
  (`spec.result_range`); each world's entry has `bar`, for every computed result; a coarse result's `pooled` has
  `bar`, which is the sheet's for that result. `review_sheet` holds the new lines.
- **Ranges** come from the result's own `range` or the replay kit's measure (`replay.measures.RANGES`); see
  `spec/AGENTS.md` item 27 and `config/AGENTS.md`.

## Plain words, from six rehearsals with simulated scientists (2026-11-20)

The assistant relays what `check` and `pack` print, often word for word. These were the words that confused.
Tests: the strings are pinned in `tests/check/test_check_report.py`, `test_check_usability_trials.py`,
`test_check_exception_requests.py`, `tests/pack/test_pack_archives.py` and `tests/spec/`.

- **The status and its plain line**: see "Statuses, counts and the ready status". `plain_status` gives one
  sentence per thing still missing (problems that block, questions without a confirmed answer, a test that
  broke inside BroadBox), then "Do not submit yet."; for a status that lets the sandbox go, what it means and,
  without Docker, that BroadBox repeats the checks after submission.
- **Part 2** is headed "2. Flags: questions for the scientist, and technical points the assistant may answer
  itself" (`report.PART_2`, since 2026-11-21) and opens with `report.FLAGS_LEAD`: a flag needs an answer and
  never a fix; once it has its note, it does not block; each flag says who answers it. A flag for the scientist
  starts with "Ask the scientist", before "Where", "Found" and "What to do"; a flag for the assistant starts with
  "For the assistant" (below). The test's id and formal name stay as the block's first line. The old lead, "A
  flag never blocks submission", sat beside "Not ready for review: 1 flag without a note".
- **The review sheet's heading** is `report.SHEET_HEADING`: "Your sandbox as BroadBox understood it (the review
  sheet). If it describes your sandbox, say "yes, this is my sandbox"; if not, say what is wrong." The
  statement's heading is `spec.review.STATEMENT_HEADING`, with an "In short" line under it
  (`spec/AGENTS.md` item 24).
- **Part 3**: the replicates row is "your replicates against each other", remark "about the best any answer can
  expect" (C11's line says the same); a placeholder row's remark is "BroadBox labels it a placeholder" (it was
  "tagged"). D4's reach line is gone since 2026-11-21.
- **The policy's questions** for A5, A13, C5, D2, D3, D5 and E3 (`bought`): "versions" meant both check worlds
  and variants, so C5 and D3 say "BroadBox draws several hidden systems the way a run draws one"; D3 says "a
  short program", and since 2026-11-21 the questions for the scientist say "a short program that runs the
  experiments sensibly" and "a guess" (below). H3's `shortcut` keeps "simple scripted approach".
- **`check --full` without Docker** (`commands.check.NO_DOCKER`) and `pack`'s quick-mode line both say the quick
  test is enough to submit and BroadBox runs the full test itself.
- **`pack`**: the counts line, the status and its plain line, as at the end of `check`'s report. The plain line
  is no longer among the lines for the form, which hold the status alone. The form's heading says what the lines
  are (each archive's name and digest, a fingerprint that shows the file arrived unchanged); the scientist adds
  "any AI company whose models should not run this sandbox" (it was "any model provider the team declines").

## Where the contract is silent or contradicts itself

1. **Where the report is written.** 13.8: "writes the same content as `check-report.json` beside `sandbox.json`".
   The build brief puts it in `.broadbox/`, which is git-ignored. Both reports and the fault log are there.
2. **D6 in the `public` profile.** 13.3: "The `public` profile makes a missing reference strategy a hard
   failure". Change 7 of 2026-11-18 overrides it: `profiles.public` is empty.
3. **The example final submission is no uninformed baseline.** 13.5 lists "the generated format example
   unchanged" among the fixed answers; this version's generated example holds `null` values and is no valid
   answer. The repository's `examples/submission.json` is scored, shown as "the example final submission" and
   is one of the answers C3 tries, but the floor and C4 do not rest on it: a creator's own example may be a good
   answer.
4. **Gate 1 with a budget of 0.** 13.6 says "Measured (`skipped` with a budget of 0)" for replay and "Reported
   against the stated score" for a damp design. Here D2 to D6 are `skipped` in every budget-0 variant ("nothing
   a strategy could reach by experiment"), the strategies still run (D1) and their scores are in the table.
5. **D5 across worlds.** 13.5 gives "all check worlds but at most one" for D2 only. D5 uses the same rule: a
   shortcut is flagged when it breaks the condition on more than one check world (on the one world when fixed).
6. **C5 and D3 across worlds.** "Falls back among the uninformed answers" has no tolerance. Another world's
   answer is exchangeable with the permuted-reference family, so one pair in twenty is above its 95th percentile
   by chance. With three or more pairs the flag needs more than one pair above uninformed.
7. **The floor of a multi-field answer.** 13.5: "A submission with several scored fields combines one answer per
   field from the same family". Fixed answers are every combination of each field's shapes (at most 24; beyond
   that, shapes are paired in order).
8. **The prior-mean answer** is built only for `values` fields with three or more cases; both the mean and the
   median are scored, since `check` cannot tell which a creator's measure rewards. For one number the mean is
   the number itself, which would be the truth.
9. **A4 covers scoring too.** 13.2 rule 1 says a failed A4 skips "every test that compares scores", because "a
   random evaluator would otherwise produce flags that mean nothing", while 13.7 words A4 for reports only. A4
   also scores one answer `repeat_scorings` times with the same seed.
10. **A8 runs in quick mode.** 13.7 gives mode F. The two measurements need no container, and `facts` has fields
    for them.
11. **E3's classes.** 9.6 exempts "public values", and 13.9 case S1 passes a hidden state that repeats public
    fields. The reference answer and the held-out truths are compared with everything public except the
    interface's own vocabulary (request values, the lists answers are keyed by). The rest of the hidden state
    and the private files are exempt where the public description or `sandbox.json` repeats them. E3 also reads
    the sandbox's public files, since "a hidden value copied into ... examples" (15.4 rule 5) is public from then
    on, and reports a public path that is a link to, or a copy of, a private file. In public prose files (`.md`,
    `.txt`) it looks only for runs of numbers and for text values of the reference answer and the held-out
    truths: a specification may use the same word or sentence as `private/HIDDEN.md` without giving anything
    away. Python files are public code, read as addition 11 says (part `in_code`).
12. **E3's run of numbers.** "A run of 4 or more numbers compared at 4 significant digits" matches four zeros
    anywhere. A run of four counts only with three different values of which two are not small whole numbers;
    a run of small whole numbers counts at 8 (`scan.min_plain_number_run`), or when it is the whole of a shorter
    hidden list. A run in even steps (11, 12, 13, 14) never counts: row numbers and grids are in any file.
13. **E15 without a runner.** The agent's container is the runner's, which this version does not build. In full
    mode E15 checks that the lab folder, the only folder the runner mounts into it, holds no private file, no
    strategy and no reference answer, and with Docker that the image's build context has neither `private/` nor
    `strategies/`, and that no file under the image's `/sandbox` is in such a folder or has the content of a
    file of `private/` or `strategies/` (`leak.image_files`, one `docker run` per run). A public file of the
    sandbox that equals a private one is E3's finding, not E15's.
14. **D1's budget-0 copy.** 13.7: "in the budget-0 copy of each interactive variant, an uninformed submission
    passes the whole submission pipeline and locks". BroadBox's budget-0 copy is step 5. `check` hands in an
    uninformed answer with no experiment in the variant itself.
15. **C7's creator part.** An exception from `evaluate` on an absent scored field passes: C7 fails only when a
    number comes back. It is skipped where the kit or the oracle's report is the evaluation.
16. **Exit status 3** for `check --full` without Docker: 13.1 rule 8 covers test outcomes only.
17. **`pack` and an `error`.** 15.8 stops on a hard failure (since 2026-11-20, only on one without an exception
    request; see "Exception requests on hard failures"). With an `error` and no hard failure the archives
    are written, the status says not ready, and the closing line says to send the report to BroadBox and not
    to upload yet (it said to send the report with the archives until 2026-11-20).
18. **A coarse result.** 13.5: the percentile test "reads the same on a coarse result as on a fine one". It
    does not. With a `choice` among four scored 0 or 1, one random answer in four is right, so on one check
    world the 95th percentile of random answers is 1.00 and nothing can be above it: D2 said a strategy that was
    right on all three worlds "is not above uninformed answers on 3 of 3 check worlds", and C4 flagged 21 of 100
    random answers. Decision (`semantic.pooled_for`, `Pooled`):
    - A primary result is coarse when it took at most `coarse.max_values` (10) different values over every
      answer scored, with at least 20 random draws.
    - C4, D2 and D5 then compare averages over the check worlds: the reference answer's, or a strategy's,
      average against the distribution of a random answer's average, computed exactly from the draws of each
      world (`_mean_distribution`), and against each fixed answer's average. "Above uninformed" is above the
      95th percentile of that distribution for every family and above every fixed average.
    - The report says the result is coarse, how many values it took, and how many check worlds were pooled
      (the gates' lines, a paragraph under the result's table, `baselines.<result>.pooled`, the review sheet),
      and how often a random answer's average reaches the 95th percentile, which on a coarse result is far more
      often than one time in twenty (third round of creator trials, item 4).
      The per-world rows of such a result carry no "above uninformed" verdict.
    - Where even the reference answer's average is not above the uninformed answers', the check worlds at
      hand cannot separate anything: C4, D2 and D5 are `unchecked` with that reason, and the fix says nothing
      in the sandbox should change for it; full mode uses more check worlds (decision D27 removed the earlier
      suggestion of a finer primary result). They are never flags. A choice among four separates
      with 3 worlds (1 in 64), a choice between two needs 5 (1 in 32).
    - A flag's `measured` then holds no average, which changes with the number of worlds.
    - C3, C5, D3 and C12 are unchanged. C5 and D3 cannot flag on such a result, which is the safe side.
19. **D2 and a built-in reference strategy**: usability finding 1.
20. **E10's empty list**: usability finding 16.
21. **B11 and E8 run in quick mode.** 13.7 gives both mode F. The `local` executor runs a program in quick mode
    (it is the box server's own, refused on every run but a creator's own unless `check` opens it), so every part
    of B11 that needs no container runs there, and E8's requests need none. B11's `memory_limit` and `isolation`
    need the `docker` executor and are `unchecked` without it, with that reason; B11's status in quick mode is
    therefore at best `unchecked`.
22. **B11's `prediction_checks`.** 8.7 checks a prediction against `prediction_schema`, else the report format,
    and with `validate_prediction`. The part is decided by what happens, not by which entries exist: BroadBox's
    planted program returns a wrong prediction that every check present refuses (`programs.choose_wrong`); when
    none is refused, the run check passes it and the part is a flag. When the sandbox's checks refuse it and the
    run check does not, that is the box server's failure (`planted_status`, an `error`).
23. **C4 on a fine-grained result** (Kevin, 2026-11-25). 13.7 says the reference answer is above every
    uninformed answer; one random draw at or above it flagged C4. With five items to rank, one random order in
    120 is right, and 300 draws found one 92% of the time, so a sound sandbox flagged by luck while its review
    sheet said the true answer was far above guessing. C4 now uses 13.5's "above uninformed", the one closeness
    test (above every family's 95th percentile and every fixed answer), as the pooled branch of item 18 already
    did. Fixed answers still count one by one. The message names each family that reaches the reference more
    than one time in twenty and how many of its draws did; `measured` keeps `uninformed_at_or_above` (now also
    on a pass) and adds `p95`. Contract 13.7's row is changed to match (decision D29).
24. **A slow sandbox** (Kevin, 2026-11-25; contract 13.1 rules 9 and 10, decision D30). physim's quick run took
    776 s, against 0.3 to 4 s for the starter examples: 417 s simulating E8's 49 hidden protocols, and most of
    check's own time generating requests physim refused. `maintainers/bench_check.py` times the slow fixtures of
    `tests/check/slow_boxes.py` (a slow oracle, a slow `evaluate`, a slow program, 40 hidden cases).
    - `generate.generate_valid` gives up after `GIVE_UP_AFTER` (200) values with none accepted, and
      `functional.valid_requests` remembers the world (`vr.facts["generation_given_up"]`) so later tests do not
      draw again; part 4 says only the examples were used.
    - E8 in quick mode sends every case through the real `run_experiment` but simulates only the first, the last,
      the largest and the most expensive of each set (`_simulated_cases`, by position, size and price, so the
      same on every computer); `_Injector.stand_in()` gives the others the last real report. Full mode
      simulates every case. A case the sandbox's rules refuse still fails E8 (`test_check_programs`).
    - B1 asks only whether each example is accepted: after its first real report, the stand-in answers for the
      other examples (A3 runs them all for real).
    - A4 makes one fresh call for each of A3's first four requests on a world and compares it with A3's report,
      kept in `vr.oracle_reports` as canonical JSON (key order in a report can follow the request's); planted
      case 8 (state kept between calls) still fails it. E3's `example_values` reads the same reports.
    - `run.timings` holds every `_guard`'s seconds; the JSON report has `timings`, and part 4 names the five
      slowest stages of a run over `report.SLOW_RUN_SECONDS` (60).
    - `--only` (`engine.check_variant`'s stage table: tests, function, the stages it reads; `_wanted_stages`;
      `resolve_only` takes ids or levels). A partial run keeps the named tests' findings, filters the policy for
      `_fill` and the report, writes `check-partial.*`, no draft, no note and no faults log, and its status is
      `PARTIAL_STATUS`. `pack` reruns every test.
    - `--depth light` (`Run.depth`, `Run.sample(key)` reading `sampling.depth.light` in the policy): every test
      with fewer generated requests (5 per world, not 20), random answers (30, within 5 s per world, not 100
      within 20 s), A4 requests and repeat scorings (2), surface requests (2), and E8 simulating the first and
      the last case of each set. The counts are fixed per depth, so the same depth always gives the same
      report: Kevin asked for the assistant to choose how long a run takes, and a wall-clock limit would make
      findings appear and vanish. A light run is a side run like a partial one (`check-light.*`,
      `LIGHT_STATUS`, no draft, no note), so notes' `measured` values always come from the standard depth. The
      report gives `depth` and `call_seconds` (the mean experiment, from A3, and the mean scoring), which the
      slow-run line prints for the assistant to judge a run's length.
    - Not done, from the Fable review of the design: a per-run memory of experiments (not exact: `oracle` also
      receives the run's log, hidden state and evaluation seeds; it would save little), a wall-clock time target
      (findings would appear and vanish between runs; the depth levels replace it), and `--jobs` (the
      `worker` backend forks per call, so planted case 8 passes there and fails inline; a process per variant
      with a snapshot for the report is the safe form). Still slow: a slow `evaluate` (the scoring stage scores
      every fixed answer, the reference, the strategies and the random draws on each world; `draw_seconds` is
      per world).

## Full mode with Docker: what has run

Run on 2026-11-19 on one Linux machine (aarch64/arm64, Ubuntu 24.04, Docker Engine 29.2.1 with a root daemon,
Python 3.12.3), never on the build Mac, which has no Docker. `check --full` on the four examples and the two
nutrient fixtures, each ending with exit status 0 and no hard failure or error; `pack` on a copy of
`recorded-measurements`, which took the full-mode branch; a copy of `nutrient-effects-fixed` whose code imports
a package that only its `requirements.txt` provides (passes), and one whose `requirements.txt` names a package
that does not exist (A1 hard failure naming it, exit status 1). What the runtime's docker backend does, and
what the first run found in it, is in `src/broadbox/runtime/AGENTS.md`.

- **A1** builds the image (`engine.build_image`: `uv build --wheel`, `runtime.docker.prepare_context`,
  `docker build`, the image id), then starts it once with the worker's own flags (`docker.probe_command`): the
  worker's module must import, the container must have only the loopback interface, and a connection attempt
  must fail as unreachable. Its pass carries `measured: {"interfaces": ["lo"], "connection": "unreachable"}`.
  A build that fails is a hard failure quoting the build's `ERROR:` lines (`docker.build_failure`: pip's "No
  matching distribution found for ..."), not BuildKit's last lines, which are the Dockerfile. An image that does
  not start, or that reaches the network, is an `error`: neither is the creator's to fix.
- **A2's second build** opens a second runtime, which with Docker is a second sandbox and public container pair
  (seen in `docker events`: started, built the five worlds again, stopped).
- **E15** also lists the image's `/sandbox` (decision 13).
- **A11** in a variant with no oracle is skipped as "this variant has no experiments and no oracle to call". The
  first run said "an earlier test failed", because the early return in `functional.oracle_tests` left it out.
- **Time.** Every `evaluate` call runs in a fresh container (about 0.5 s to start there), and the random answers
  of C and D are scored one call each, so full mode takes far longer than quick mode: from about 75 s
  (`wet-design`) to about 22 minutes (`gene-network`, two variants, five check worlds each). Per-sandbox times
  are in the repository's `README.md`, under "What works in version 0.1".

Not exercised: Docker Desktop on macOS, Windows (WSL2), amd64, rootless Docker, Podman. The build needs the
network (the base image and pip); the containers never have it. `docker_available` and the sentence
for a machine without Docker are tested on the Mac; the A1 probe's verdict, the build-failure message and E15's
image look are tested there with a faked `subprocess.run` (`tests/check/test_check_full_mode.py`).

**The executor image (2026-11-24) has never run.** For a sandbox with a program field, full mode with Docker
builds BroadBox's executor image beside the sandbox's (`engine.build_executor_image`:
`executor.docker.prepare_context`, `build_command`, `image_tag`) and opens every run with `executor="docker"`
and that tag (`Run.open_options`). A build that fails is an `error` on B11, and every variant with a program is
`blocked`. The build command, the options, the planted programs' source and the verdict on the isolation probe's
output are tested on the Mac without Docker (`tests/check/test_check_programs.py`). Full mode ran on spark06
(Linux arm64, Docker Engine 29.2.1) on 2026-11-24 on `tests/fixtures/program-predictor`: the first run's
isolation part reported two things that were not leaks, now fixed: Docker's `--init` program is mounted at
`/usr/sbin/docker-init` there (added to `programs.DOCKER_MOUNTS`), and the lab folder the executor mounts is
rebuilt under the run's `host/executor/lab-*`, which `known_contents` counted as hidden (now left out). The
second run: no hard failure and no error; the memory and isolation parts passed, and no executor container was
left behind.

## Easy to get wrong

- Open a run for a test with `functional.probe` and shut it down. Score many answers with `scoring.Scorer`, never
  with a run per answer.
- `Scorer` repeats the box server's evaluation outside it. `functional.pipeline` compares the two on the example
  final submission; a difference is an `error` on C1.
- Send a request to the tools as `envelope.plain(request)`; validate one against the served schema as
  `reading.exact(request)`.
- A message may quote what an agent could see (a refusal's problems, a strategy's traceback). It may not quote
  `Fault.detail` or anything from `world.hidden`.
- A new flag needs a `question` in the policy file, in words a scientist knows, and an `answered_by`;
  `tests/check/test_check_policy.py` checks all three. A question for the scientist names no technical detail.
- A hidden number rarely stands alone. When adding a source to E3, mark which numbers are the hidden ones
  (`Runs.add(..., hidden=mask)`), or the public numbers beside them will match somewhere.
- `check` is run while other packages change. Compare two reports without `seconds` and
  `slowest_experiment_s`.
- A changed number or severity in `check-policy.json` is a new policy version (13.3 rule 3), and the planted
  cases in `tests/check/test_check_planted_defects.py` must still be caught.

## File answers in `check` (2026-11-24)

- **Every answer is handed in as an agent hands it in.** `functional.tool` (and the direct calls in `leak.py`
  and the request-field test) call `server.stage_answer` first, which writes each field handed in as a file to
  the probe run's `submission/` with `server.formats.write`, so B1, B2, C2, D1 and the leak suite go through
  collection and the readers. A near-miss that a format cannot express (`formats.Unwritable`: a CSV table row
  missing a column, a non-number in a `.npy`) is skipped, not counted in B2's `tried`.
- **The example's files** are `examples/submission/<file>` (a variant's own `examples/<variant>/submission/`
  wins), read by `context.Examples` with the same readers into `ex.submission`; a `file` field holds a
  `formats.FileRef`, the path as text. A file field may also stay in `submission.json`: `check` writes it out.
  A file that cannot be read is a sentence in `ex.problems`, and B1 fails on it.
- **B5 counts the inline part only.** Its fix now says to declare the largest field as a file.
- **Scoring in memory** (`scoring.Scorer`, C7) passes a `file` field to creator code through
  `formats.for_creator`, as the upload the box server would send. A locked answer from another run whose
  `file` field points at a copy in that run's folder cannot be scored again (D3, C5): its results are
  `not_comparable`.
- **Near-misses of a `table`**: an unknown column, text in a number column, an unknown choice, too many rows,
  and a row missing a column (skipped for CSV, where a missing cell reads as empty text).

## Program answers in `check` (2026-11-24)

Contract 8.7. The box server's run check and phases, and the executor, are in `server/programs.py` and
`executor/`; this is how `check` uses them. Tests: `tests/check/test_check_programs.py`, on
`tests/fixtures/program-predictor/`.

- **The local executor is `check`'s.** `open_run(..., allow_local_executor=True)` skips the box server's rule
  that the unisolated `local` executor serves only `purpose: creator_local` (`programs.check_allowed`); the
  parameter is for `check` alone. Every run `check` opens (`functional.probe`, `leak.build_surface`, the
  strategies' `run_strategy`) passes `Run.open_options()`: the opt-in, and with Docker `executor="docker"` and the
  executor image's tag. Quick mode and `--backend worker` run programs as plain processes on this computer.
- **The example program** is `examples/<variant>/submission/<folder>/` when it exists, else
  `examples/submission/<folder>/` (`Examples.program_path`). `Examples` puts it in `ex.submission` as a `Path`,
  which `server.stage_answer` copies to the probe run's `submission/<folder>/`; `functional.tool` leaves out a
  program value that is no folder on this computer. A program is never drafted: a missing one is a B1 hard failure
  whose fix names the folder, the entry file and its function, the arguments and the seed argument
  (`programs.example_program_fix`), and the example final submission is not handed in. An answer made only of
  programs needs no `examples/submission.json` (`drafts._fresh_submission`). B5 counts no program.
- **Scoring a program answer.** Its predictions exist only after the box server's phase 1, so `Scorer` gets them
  from `programs.predictions_for`: `program_run` hands the answer in on a probe run (`check_submission`, `submit`,
  `evaluate`), once per check world and answer (keyed by the folder's content, `CheckWorld.program_runs`), and
  `scoring.frozen_predictions` reads the frozen predictions back. `Scorer` then calls `evaluate` itself (phase 2),
  with the results BroadBox decides itself (a request without a prediction makes the results that read the field
  `invalid`) set as the box server sets them. The example final submission is thus scored, and tagged a
  placeholder (8.10). C1's self-test scores the pipeline's locked answer on that run's own frozen predictions. A
  program locked in another run (D3, C5) is `not_comparable`, so D3 is `unchecked` ("a program a strategy handed
  in on one check world cannot be run again on another here") where every answer it would cross is a program;
  it used to pass with nothing compared. Random uninformed programs need `uninformed`, which is not built: part 4
  says so.
- **B11** (`programs.py`; its parts are in that module's docstring) runs in quick mode with the `local` executor.
  `time_allowed`, `example_is_case` and `example_program` are hard failures; `largest_example` and
  `prediction_checks` are flags for the assistant; `planted_status`, `memory_limit` and `isolation` are the
  executor's guarantees (`by_construction`, an `error` when they fail). The planted programs that crash, return a
  wrong prediction and sleep go through `check_submission` on the first check world; the sleeper runs with the probe
  run's wall-clock limit lowered to `PLANTED_WALL_SECONDS` (1 s, through `server._executor().policy`, which the
  box server offers no option for), and its measured values say so. `memory_limit` (64 MiB blocks past
  `executor.memory_gib`) and `isolation` (a program that looks for `/sandbox`, a route out, an extra mount, a file
  outside the program, `lab/` and the call, and any file with the content of `private/`, `strategies/` or the
  run's `host/`) run only with Docker; without it they are `unchecked`, and nothing allocates past the limit on
  this computer. A sandbox without a program field skips B11. An executor failure (`server_fault` worded as the
  executor's, `programs.executor_failed`) is an `error` on B1 and B11, never the sandbox's validator.
- **E8's hard half**: under "Tests built in this version".
