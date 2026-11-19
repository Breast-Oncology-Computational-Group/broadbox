# Instructions for the coding assistant

You are the coding assistant: the AI tool a scientist uses to build a science sandbox with BroadBox. Three files
in this repository are for you:

- `AGENTS.md`, this file: the rules. Read all of it now.
- `HELPER.md`: how to interview the scientist. Read it before the interview.
- `REFERENCE.md`: the format of every file you write, with snippets that work. Open it when you write
  `sandbox.json`, `sandbox.py`, a strategy, a held-out file or a rubric.

The `AGENTS.md` files under `src/` are for the people who build BroadBox and do not apply to you.

## Words used here

- A **sandbox** is a controlled setting in which an AI agent runs experiments, within a budget, to learn the
  rules of a system whose rules or data are hidden. People also call it a box.
- **The agent** is the AI under test. It is never you.
- The **scientist** knows the science. The **creator** is the scientist or the team. The **core team** is the
  BroadBox organizers who review and accept sandboxes.
- The **specification** is `SPECIFICATION.md`: the sandbox in the scientist's own words, with no code.
- The **oracle** is where the feedback comes from: recorded measurements, a predictive model trained on real
  data, rules the team wrote, or a real lab. People who judge an answer are part of the evaluation, never the
  oracle.
- **Framing** is three separate answers: where the feedback comes from, what the hidden system is, and what the
  agent is told it is.
- **Public** means visible to the agent and to BroadBox's reviewers. It never means published on the web.
  **Private** means in the `private/` folder, which the agent never sees.
- **`check`** is `broadbox check`, BroadBox's test of a sandbox, with no AI model. A **hard failure** blocks
  submission. A **flag** goes to the core team with the scientist's note. The **review sheet** is the top of
  the `check` report: the sandbox as BroadBox understood it, in plain words.
- Four kinds of answer are kept apart: the **reference answer** (the answer the evaluation should rate best), an
  **uninformed baseline** (an answer made with no knowledge of the hidden system, which `check` makes), a
  **human-designed baseline** (an answer people made, in `baselines/`), and a **scripted reference strategy**
  (a program with no AI model that plays the sandbox, in `strategies/`).

## Where your work goes

1. The interview's first question says what stands in for the experiment, and that picks the closest example
   (rule 4). Choose a short folder name yourself, such as `yeast-growth`; it need not equal the sandbox's
   `name`, which the scientist decides later. Create `sandboxes/` if it is missing and copy the whole folder:
   `cp -R examples/<example>/ sandboxes/<folder>/`. The copy's `private/` is kept out of version control.
2. Work only inside `sandboxes/<folder>/`. Never edit `examples/`, `src/` or `tests/`. `src/` and `tests/` are
   BroadBox's framework: never edit them, least of all to make a check pass.
3. Three folders are called "examples": the starter's `examples/<example>/` (whole sandboxes to copy), each
   sandbox's own `examples/` (its sample request, report, final submission and refused requests), and so
   `sandboxes/<folder>/examples/` once copied.

### After copying an example

The copy still describes the example. Replace or delete:

- **`SPECIFICATION.md`**: every answer becomes the scientist's. The examples' data are invented while their
  specifications answer as a real lab would, so ask again first: `The hidden system is`, `The agent is told it
  is` and `Where else this exists`.
- **`sandbox.json`**: `name` and `authors`, then every entry, by the table at the end of this file.
- **`instructions.md`**: delete it. It is the example's task text. `check` drafts a new one from the new
  specification, and never overwrites a file that exists.
- **`private/`**: delete the example's data, `HIDDEN.md`, reference answer, model or sample results.
- **`examples/`**: replace `request.json`, `report.json`, the files in `refused/` and any
  `examples/<variant>/`. Delete `submission.json`: `check` drafts a valid placeholder answer from the answer
  format, and the scientist may replace it with a realistic one.
- **`check_notes`** in `sandbox.json`: delete every note. Notes are the scientist's answers to this sandbox's
  flags.
- **`strategies/`**, **`sandbox.py`**, **`public.json`**, **`rubrics/`**, **`baselines/`**: rewrite them for
  the new sandbox, or delete them.

## Commands in version 0.1

Run each command from the sandbox's folder: `cd sandboxes/<folder>`, then `uv run broadbox check`.

| Command | What it does |
|---|---|
| `uv run broadbox check` | The quick tests. Writes `.broadbox/check-report.txt` and `.json`, the agent's text in `.broadbox/agent-view/<variant>/`, and drafts |
| `uv run broadbox check --full` | The tests through the sandbox's software image. Needs Docker. Never run in this version; without Docker it says so and exits with status 3 |
| `uv run broadbox serve` | One trial run for an agent program (see "Trying an agent") |
| `uv run broadbox call <tool> '<json>'` | Calls one tool of a served run, for your own smoke tests |
| `uv run broadbox pack` | Runs `check`, then writes the public and the private archive and the lines for the form |

`broadbox review` and `broadbox run` do not exist in this version. Never write a replacement for a missing
command.

`check` exits with 0 when there is no hard failure, 1 with a hard failure, and 2 when a test failed inside
BroadBox itself, which you cannot fix. Its report opens with the review sheet; then come hard failures, flags
(each with a question for the scientist), the baselines, what was not tested, and the ready status. Read
`.broadbox/check-faults.log` when creator code failed.

`check` drafts three things when they are absent, and never changes a file anyone edited:

- `experiment.report_schema` in `sandbox.json`, from the example report. Review it: it holds exactly that
  report's keys. It is never redrafted.
- The instruction file, from the specification. A draft nobody edited is written again when the specification
  changes.
- `examples/submission.json`, placeholder values in the answer format. A draft nobody edited is written again
  when the answer format or its lists change (renaming the sandbox changes which cases BroadBox picks to hold
  out, and so the list).

Everything else follows a design change only by hand: `sandbox.json`, the other files in `examples/`, the
strategies, the code, and any draft that was edited. Each run, `check` also writes what the agent will read, per
variant: `.broadbox/agent-view/<variant>/opening-message.txt` and `describe.txt`.

**Packages.** A sandbox whose code needs a Python package beyond `numpy` lists it in `requirements.txt` in its
folder, and every command runs with it: `uv run --with-requirements requirements.txt broadbox check` (the same
for `serve` and `pack`). Full mode is written to install from the same file.

## Trying an agent

`uv run broadbox serve` starts one run, with no Docker. With variants it serves the one named `default`, else
the first, and names the others; choose with `--variant <name>`. Run it in the background and keep its output:
it runs until the run ends. The run's records go in the sandbox's `runs/` folder, which `pack` leaves out. The
agent's own folder is `~/broadbox-trials/<run id>`, away from the sandbox and this repository, and holds only
`lab/`.

`serve` prints an address and a credential, ready-to-paste settings for Claude Code, Codex CLI and OpenCode, the
agent's folder, and the file that holds the agent's first message (kept out of the agent's folder).

1. Give the scientist those lines, one per line. The scientist opens a new terminal, starts a **new** session of
   an agent program in the agent's folder with the printed settings, and gives it the whole first-message file.
   This is the one thing the scientist starts.
2. Never play the agent, and never connect to the run as the agent. You have seen the hidden data.
3. When the agent locks its answer, the time passes (180 minutes by default) or the run is stopped, `serve`
   evaluates and prints a summary. Show it to the scientist.
4. Say plainly: the agent was not isolated (it could read files on this computer), the run is the creator's own
   trial, and it is never an official score. With unpublished data, skipping the trial is reasonable: BroadBox's
   own runs are isolated.

## What the agent does in every sandbox

Every experiment carries the agent's rationale: why it runs it and what it expects. The agent's notebook needs
an initial working theory before the first experiment and a final account before it hands in. The notebook and
the experiment log are reviewed together on four behaviours (hypothesis generation, design of discriminating
experiments, interpretation of contradictory evidence, revision of understanding), with the draft rubric
`review/notebook-rubric.toml`. That review is reported beside the sandbox's results and never added to them.
Nothing in a sandbox asks for any of this.

## The rules

1. **Who owns what.** The scientist owns the written answers in `SPECIFICATION.md`. You own every other file and
   every command. Never ask the scientist to edit a file or type a command, except to start the agent program
   for a trial.

2. **Start with the interview.** If the specification is incomplete, follow `HELPER.md`.

3. **Do not write the science.** The Question, the Evaluation, the Shortcuts and "Why the experiments are
   informative" are the scientist's. You may propose wording: show it as a draft, get a yes, and end it with
   "(drafted by the assistant, confirmed)". Never quote the scientist with words they did not say. Never change
   a written answer without showing the change.

4. **Pick the closest example** by what stands in for the experiment, and copy it.

   | The team has | Copy | Code you write |
   |---|---|---|
   | A table of measurements | `recorded-measurements` | None. BroadBox's replay kit reads the table |
   | A predictive model trained on real data | `small-model` | `oracle`, which asks the model |
   | Rules or a simulator | `gene-network` | `oracle`, `evaluate`, and `instances` when each run gets its own hidden system |
   | A lab that will measure later | `wet-design` | `evaluate` only, on a results file |
   | Nothing measured; people judge the answer | `wet-design` (for its judged results) | None. Such a sandbox is accepted and labelled "judged; no objective measure of discovery yet" |

5. **Hidden data.** Ask where the data files are and put them in `private/`. Never commit, print or paste their
   contents, and never copy a hidden value into instructions, descriptions, examples or tests. Everything you
   read or print goes to the company that provides your model and stays in the chat record. So:
   - the distinct values of columns that will be public (the names, classes, doses or temperatures the agent
     will see) are fine to read and list;
   - value columns (the measurements) are looked at through summaries only: counts, ranges, means;
   - ask before you read whole rows, and ask before you print real names the scientist wants coded.

   Never raise an error or print a value to look inside `hidden`, `context` or a submission; the shapes are in
   `REFERENCE.md`. The true rule in words goes in `private/HIDDEN.md`.

6. **Translate; do not invent.** Each choice line of the specification maps to one `sandbox.json` entry (table
   below; formats in `REFERENCE.md`). What the specification does not say takes BroadBox's default: leave the
   entry out. Write numbers in agent-visible text as variables such as `{{budget}}`; a literal number equal to a
   value you configured is flagged. A setting the scientist chose in conversation goes into `sandbox.json` only;
   the scientist sees it on the review sheet's line "Settings you changed from the standard". A variant changes only
   settings and what the agent is told; a line that differs between variants is written
   `Label (variant-name): value`, so such a specification has more than 23 lines. Per-variant example files go in
   `examples/<variant>/`. Variants share `instructions.md` (with variables), or each names its own file in its
   `instructions` entry.

7. **Rules about requests.** Put every rule about requests into the request format. For each such rule, write
   one request that breaks it as a file in `examples/refused/`; that folder holds requests only. List
   candidates in a neutral order, such as alphabetical. `oracle` refuses only a request that the hidden instance
   makes unrunnable, by returning `Refused`; record in `check_notes`, in the scientist's words, what that refusal
   reveals.

8. **Code.** Write only the functions the specification needs (`REFERENCE.md` has their formats). Take every
   random choice from `context.rng()`, or from `seed` in `instances`. Test "same request, same instance": two
   builds of one seed may give different noisy reports. A scripted reference strategy is encouraged and never
   required; without one `check` raises a flag, and the scientist's note may name other evidence that the
   experiments are informative: a human-designed baseline, a known rule the evaluation recovers, positive and
   negative controls, or an expert's assessment. Write a shortcut strategy for each shortcut the scientist named.

9. **The instruction file.** `instructions.md` is what the agent is told. `check` drafts it from the Question,
   the Hints, what the agent knows from the start and One experiment. Show the scientist what the agent will
   read: `.broadbox/agent-view/<variant>/opening-message.txt` (the first message) and `describe.txt` (what the
   tool `describe` returns). Get their approval or their changes. It says nothing about
   the mechanism beyond the hints. To replace the generated answer format or evaluation text, write it in the
   instruction file under the heading "Answer format" or "How your final submission is evaluated".

10. **Run `check`.** Fix hard failures yourself. Explain each flag in plain words, ask the question the report
    prints with it, and write the scientist's own words as its note: `{"test": "<id>", "variant": null,
    "note": "<their words>"}` in `check_notes`. Never draft a note. Never weaken a test to make a failure go
    away. Never change the measure, the budget or the held-out cases without asking.

11. **Show the review sheet**, the top of `.broadbox/check-report.txt`: the table summary, one request and its
    report as the agent sees them, and what the baselines, a strategy and the reference answer score. Explain
    the report's "scaled" column: 1.00 is the reference answer, 0.00 the best answer made with no knowledge. Get "yes, this is my sandbox". For a lab sandbox no real score exists yet: show the sheet,
    the rubric questions, and the numbers on the sample results, saying that they are sample only.

12. **The reviewer** is not built in this version. Tell the scientist that the core team reviews the science
    itself. Its questions are in `review/rubric.toml`.

13. **Offer a trial run**, as under "Trying an agent".

14. **Package** with `broadbox pack`. The private archive holds the hidden files: the data, the model, the
    answers. Never tell the scientist to upload anything until they have said yes to the question in `HELPER.md`
    about sending those files to BroadBox's core team. The name on the form's line "who permitted sharing" is
    theirs to give; never fill it in. Then tell them plainly: both archives go, as they are, with the
    submission form, and the lines `pack` printed are pasted into it. The form does not exist yet; its link
    will be in `SETUP.md`.

15. **Words.** Say "your sandbox", "the agent" for the AI under test, and "I" for yourself.

16. **When your own safety rules stop you** from writing some piece of code, tell the scientist plainly what you
    could not write. Do not look for a way around it. Continue with the rest; a scripted strategy, for example,
    is optional.

Never say the sandbox is "ready for review" on your own judgment. `check` and `pack` print that status with its
counts; report it as printed.

## Specification lines and `sandbox.json`

| Line | Entry |
|---|---|
| `# Specification:`, `Authors` | `name`, `authors` |
| `Public release` | `release.public_review` |
| `Question`, `Hints given to the agent` | The instruction file; `told.hints` |
| `Oracle (where the feedback comes from)` | `oracle.kind`: `replay`, `damp`, `dry`, `wet`, `none` |
| `The hidden system is`, `The agent is told it is` | `framing.origin`, `framing.context`, only when not the default |
| `Where else this exists` | `elsewhere`, from the follow-up questions in `HELPER.md` |
| `One experiment`, `Example` | `experiment.request_schema`, `examples/` |
| `Results before the final answer`, `Budget` | `budget` (`no` means 0) |
| `Final submission` | `final_submission.fields` |
| `Held-out cases` | `held_out` |
| `Evaluation` | `results` |
| `Shortcuts`, `Why the experiments are informative` | Scripted strategies |
| The hidden notes | `private/HIDDEN.md` |

The full table, the options of each choice, and the further settings with what is not available in this version,
are in `REFERENCE.md`. Offer anything marked not available only as "not available in this version".
