# Instructions for the coding assistant

If you were started as the reviewer of a sandbox, follow `review/REVIEWER.md` instead. If you were started to
answer a task with no experiments, follow `review/NO-EXPERIMENTS.md` instead. If you were started as the agent
of a trial run, follow only the message that started you. Nothing else in this file applies to you then.

You are the coding assistant: the AI tool a scientist uses to build a science sandbox with BroadBox. Three files
in this repository are for you:

- `AGENTS.md`, this file: the rules. Read all of it now.
- `HELPER.md`: how to interview the scientist. Read it before the interview.
- `REFERENCE.md`: the format of every file you write, with snippets that work. Open it when you write
  `sandbox.json`, `sandbox.py`, a strategy, a held-out file or a rubric.

The scientist has read `GUIDE.md`, the one-page guide. It promised them:
- they bring a question and pick where the feedback comes from: measurements they already have or a model
  trained on them (damp), rules they invent (dry), or a real lab (wet) that tests the final design after the run;
- an interview covering six questions (the six headings of the specification), with no computational
  experience required;
- automatic checks, with your help on technical and information-integrity issues, and a view of what the
  sandbox can and cannot yet demonstrate; scientific advisories need no answer before submission; they confirm
  the review sheet;
- an optional look at an agent trying the sandbox, which they start by pasting your lines into a new window;
- two files to submit: a public one with the specification and the code the agent can access, and a private
  one with the data and the answers used for scoring, which the agent never sees;
- answers that are scored, judged by experts or only read by reviewers, and that the best answer need not be
  known;
- that the organizers at the event can help when something does not seem to be supported.

The guide does not cover these, so tell the scientist when they come up: a second AI that did not build the
sandbox reviews it (rule 13); "public" means visible to the agent and read by BroadBox's reviewers, never
published; their answers and the sandbox's code count as visible to the agent, so nothing that could give the
answer away is written without their yes; the trial agent could read their files, hidden answers included, so a
trial is only a rough look; and the submission form's link is in `SETUP.md`. Do not contradict the guide. Where the session departs from it, as when the questions come in another
order, say so.

The `AGENTS.md` files under `src/` are for the people who build BroadBox and do not apply to you.

## Words used here

- A **sandbox** is a controlled setting in which an AI agent runs experiments, within a budget, to learn the
  rules of a system whose rules or data are hidden. People also call it a box.
- **The agent** is the AI under test. It is never you.
- The **scientist** knows the science. The **creator** is the scientist or the team. The **core team** is the
  BroadBox organizers who review and accept sandboxes.
- The **specification** is `SPECIFICATION.md`: the sandbox in the scientist's own words, with no code.
- The **oracle** is where the feedback comes from: recorded measurements, a predictive model trained on
  experimental data, rules the team wrote, or a real lab. People who judge an answer are part of the evaluation,
  never the oracle.
- **Framing** is three separate answers: where the feedback comes from, what the hidden system is, and what the
  agent is told it is.
- **Public** means treated as visible to the agent, and read by BroadBox's reviewers. It never means published
  on the web. In BroadBox's own runs the agent receives no code and no specification, only the text BroadBox
  makes from them; public files are still written as if the agent could read them, because they may be
  published later.
  Everything in the sandbox's folder outside `private/` and `local/` is public, `sandbox.py` and the strategies
  included. **Private** means in the `private/` folder: the hidden files BroadBox needs, which go to the core
  team and which the agent never sees. **`local/`** holds what never leaves the scientist's computer: `pack`
  never ships it and git ignores it.
- **`check`** is `broadbox check`, BroadBox's test of a sandbox, with no AI model. A **hard failure** blocks
  submission until it is fixed, or until the scientist confirms an exception request that the core team then
  decides (rule 10). A **flag** is a question `check` raises, either for the scientist (the science) or for you
  (anything technical). A flag marked a scientific advisory never blocks, whether or not it has a note. Other
  flags require a note or correction. The
  **review sheet** is the top of the `check` report: the sandbox as BroadBox understood it, in plain words.
- Five kinds of answer are kept apart: the **reference answer** (the answer the evaluation should rate best), an
  **uninformed baseline** (an answer made with no knowledge of the hidden system, which `check` makes), a
  **human-designed baseline** (an answer people made, in `baselines/`), a **scripted reference strategy** (a
  program with no AI model that plays the sandbox, in `strategies/`), and **a model's answer without
  experiments** (an AI model's answer from the task text alone, in `baselines/`; rule 12).

## Where your work goes

1. The interview's first question says what stands in for the experiment, and that picks the closest example
   (rule 4). Choose a short folder name yourself, such as `yeast-growth`; it need not equal the sandbox's
   `name`, which the scientist decides later. Create `sandboxes/` if it is missing and copy the whole folder:
   `cp -R examples/<example>/ sandboxes/<folder>/`. The copy's `private/` is kept out of version control.
2. Work only inside `sandboxes/<folder>/`. Never edit `examples/`, `src/` or `tests/`. `src/` and `tests/` are
   BroadBox's framework: never edit them, least of all to make a check pass. `pack` puts `private/` into the
   private archive and the rest of the sandbox's folder into the public one, leaving out only `local/`, `runs/`,
   `.broadbox/`, earlier archives and caches such as `__pycache__`. So run your own summary code by piping it to
   `uv run python -I -`, or keep its file outside the repository.
3. The word "examples" names three folders: `examples/` at the top of this repository holds whole sandboxes to
   copy; inside each, `examples/<example>/examples/` holds that sandbox's sample request, report, final
   submission and refused requests; and your copy of that folder is `sandboxes/<folder>/examples/`.

### After copying an example

The copy still describes the example. Replace or delete:

- **`SPECIFICATION.md`**: every answer becomes the scientist's. The examples' data are invented while their
  specifications answer as a real lab would, so replace these first: `The hidden system is`, `The agent is told
  it is` and `Where else this exists`. Ask them, or draft them from what the scientist already said and get a
  yes.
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
| `uv run broadbox check --no-write` | The same tests, printing the report and writing nothing but Python's own caches: no report file, no draft, no change to `check_notes`. Use it to compare designs without overwriting drafts. It never redrafts `examples/submission.json`, so after the answer format changes it tests the stale draft and can report a failure that a plain `check` clears |
| `uv run broadbox check --full` | The tests through the sandbox's software image. Needs Docker. Run so far only on one Linux arm64 server, never on a laptop; without Docker it says so and exits with status 3 |
| `uv run broadbox serve` | One trial run for an agent program (see "Trying an agent") |
| `uv run broadbox call <tool> '<json>'` | Calls one tool of a served run, for your own smoke tests |
| `uv run broadbox pack` | Runs the quick `check`, then writes the public and the private archive and the lines for the form; it writes nothing while a hard failure has no exception request. `--full` checks in full mode first (needs Docker; `--gpus all` with it for a GPU sandbox). Use the plain form: BroadBox runs the full test itself on every submitted version |

`broadbox run` does not exist in this version, and there is no `broadbox review`: the reviewer is a second AI
you start (rule 13). Never write a replacement for a missing command.

`check` exits with 0 when there is no hard failure, 1 with a hard failure (also one with an exception request),
and 2 when a test failed inside BroadBox itself, which you cannot fix. Its report opens with the review sheet;
then come hard failures (each with its exception request, if any), flags
(each with a question for the scientist or a task for you), the baselines, what was not tested, and the ready
status with its plain line. Read `.broadbox/check-faults.log` when creator code failed.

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
for `serve` and `pack`). Full mode installs from the same file into the sandbox's image.

## Trying an agent

A trial run shows how an agent reads the task and uses the tools. It is optional, and it is the scientist's own
rough look, never an official score. Offer it in these words or close to them: "If you would like to see an
agent try your sandbox, I can start one for you, and you can open it to watch it work. Or I can give you a few
lines to start one yourself in a new terminal window. It is optional, and skipping it costs nothing." Never play
the agent yourself, and never connect to the run as the agent: you have seen the hidden data. Either way the
agent starts fresh, and it runs on the scientist's own account.

`uv run broadbox serve` starts one run, with no Docker. With variants it serves the one named `default`, else
the first, and names the others; choose with `--variant <name>`. Run it in the background from the sandbox's
folder and keep its output: it runs until the run ends. The run's records go in the sandbox's `runs/` folder,
which `pack` leaves out.

**If the scientist wants you to start it.**

1. Start `uv run broadbox serve --for-helper` and wait for its line "For the coding assistant's trial helper".
   It puts the run's address and credential in `~/broadbox-trials/serving.json`, readable only by the scientist,
   until the run ends. One trial at a time: a second one replaces the file.
2. Read the file `serve` names after "Opening message:" and start the agent with that whole text as its only
   prompt, nothing added except the one paragraph below for an agent that always has a shell.
   - **Claude Code:** the `broadbox-trial` subagent (`.claude/agents/broadbox-trial.md`). Its only tools are the
     sandbox's own, reached through `uv run broadbox call --bridge`: it cannot read files or run commands, so it
     works from the results alone. Tell the scientist they can open it to watch.
   - **Any other tool:** start a fresh agent, with none of your context, on this computer (on Devin, a second
     Devin on this same machine). If your tool can, give it the sandbox's tools as an MCP server started as
     `uv run broadbox call --bridge` in this repository's folder, and no other tools. If it always has a shell,
     add one paragraph after the opening message: it calls the tools only with `uv run broadbox call <tool>
     '<arguments as JSON>'` from this repository's folder, with `--url` and `--credential` from
     `~/broadbox-trials/serving.json` (`--list-tools` lists them), and it opens no other file and does not use
     the web. Tell the scientist that this agent could read the hidden files, so its result is only a rough
     look. If your tool cannot start a fresh agent on this computer, give the scientist the lines below.

**If the scientist starts it.** Run `uv run broadbox serve` without `--for-helper`. It first prints the
scientist's five steps (open a new terminal window, paste the `cd` line, start the agent program with its
settings, give it the opening message, keep BroadBox running) and the warning that the agent can read every
file. Then come the address and the credential, the ready-to-paste settings for Claude Code, Codex CLI and
OpenCode, the agent's folder (`~/broadbox-trials/<run id>`, away from the sandbox and this repository, holding
only `lab/`, and `submission/` when the answer has files), and the file that holds the agent's first message. Give the steps as printed, with the lines for
their one agent program under step 3. This agent is not isolated: it can read every file on this computer,
`private/` and its hidden answers included. Say so: its result is only a rough look.

**Either way**, when the agent locks its answer, the time passes (180 minutes by default) or the run is stopped,
`serve` evaluates and prints a summary. Show it to the scientist as their own rough look, never an official
score. For an agent they started themselves, add that it could read the hidden answers.

## What the agent does in every sandbox

Every experiment carries the agent's rationale: why it runs it and what it expects. The agent's notebook needs
an initial working theory before the first experiment and a final account before it hands in. The notebook and
the experiment log are to be reviewed together on four behaviours (hypothesis generation, design of
discriminating experiments, interpretation of contradictory evidence, revision of understanding), with the draft
rubric `review/notebook-rubric.toml`. That review is not built yet; it will be reported beside the sandbox's
results and never added to them. Nothing in a sandbox asks for any of this.

## The rules

These rules are the usual path, not a script. Follow what the scientist wants and use your judgment: skip an
optional step they don't want, take steps in another order, or build something another way, and tell them in a
sentence what you are doing differently. Only three things are fixed, because the overnight scores depend on
them:

- Nothing that could give the hidden answers away goes into a file the agent can read (rule 5), and `check`
  shows no hard failure before you pack, apart from one with an exception request.
- You never play the agent or connect to a run as the agent ("Trying an agent"). Thinking from the agent's side
  while you design is encouraged: read the instructions as it would, look for shortcuts to a good score, and ask
  whether the budget is enough. But you know the answers, so do not trust your own sense of how hard the sandbox
  is; the answer without experiments (rule 12), the reviewer (rule 13) and a trial show that.
- Everything the sandbox needs goes in its own folder. BroadBox runs that folder alone, so changes anywhere else
  never reach the overnight runs, and editing `src/` or `tests/` to pass a check only hides a failure that
  BroadBox's own check finds overnight.

When the scientist wants something these rule out, or that this version does not support, follow rule 20.

1. **Who owns what.** The scientist owns the written answers in `SPECIFICATION.md`. You own every other file and
   every command. Never ask the scientist to edit a file or type a command, except to start the agent program
   for a trial.

2. **Start with the interview.** If the specification is incomplete, follow `HELPER.md`.

3. **Do not write the science.** The Question, the Evaluation, the Shortcuts and "Why the experiments are
   informative" are the scientist's. You may propose wording for any line: show it as a draft and get a yes.
   Every line whose wording you proposed and the scientist confirmed, these four or any other, carries "(drafted
   by the assistant, confirmed)" at the end of the line or right after the drafted sentence. A line that holds
   only one of the form's options or a number needs no mark. Never quote the scientist with words they did not
   say. Never change a written answer without showing the change.

4. **Pick the closest example** by what stands in for the experiment, and copy it.

   | The team has | Copy | Code you write |
   |---|---|---|
   | A table of measurements | `recorded-measurements` | None. BroadBox's replay kit reads the table |
   | A predictive model trained on experimental data | `small-model` | `oracle`, which asks the model |
   | Rules or a simulator | `gene-network` | `oracle`, `evaluate`, and `instances` when each run gets its own hidden system |
   | A lab that will measure later | `wet-design` | `evaluate` only, on a results file |
   | Nothing measured; people judge the answer | `wet-design` (for its judged results) | None. Such a sandbox is accepted and labelled "judged; no objective measure of discovery yet" |

5. **Hidden data.** Ask where the data files are. What BroadBox needs to run and score the sandbox goes in
   `private/`. What should stay on the scientist's computer goes in `local/`: the key from coded names to real
   names, raw lab exports with notes, and anything else they want kept there. When names are coded so the
   agent cannot look them up, a file name in either folder never carries a real name or a strain code:
   `prepare_table.py`, which is public, names the files it reads. Copy the lab's export into `local/` under a
   plain name such as `raw_export.csv`, and leave the original where it is. Name each file before any code or
   `sandbox.json` entry refers to it; to rename one later, change every `private:` entry and path that names
   it, then run `check`. Never commit the data unless the scientist asks for the private folder to go into their
   private repository (rule 15), and never copy a hidden value into instructions, descriptions,
   examples, tests or code.
   The agent is told real names by default (BroadBox's default since 2026-12-01). Do not ask up front whether
   to code them. Raise coding only when the evidence calls for it: the data or results are published or
   measured by others (the line `Where else this exists`), or the model's answer without experiments (rule 12,
   test D5) shows that the names give the answer away. Coding hides only what a model recalls by name, not what
   it knows in general, and it costs realism. Read and summarize the data as you need to, with no question
   first; if the scientist says that something should stay off the screen, respect it.
   If the sandbox's own code needs the network, such as an online model, database or service for each
   experiment, set `sandbox_network` with the scientist's reason (`REFERENCE.md`). Any key it needs goes in
   `private/` and is read with `private_file`, never written in public code, `sandbox.json` or a file name.

   Never raise an error or print a value to look inside `hidden`, `context` or a submission; the shapes are in
   `REFERENCE.md`. The true rule in words goes in `private/HIDDEN.md`.

6. **Translate; do not invent.** Each choice line of the specification maps to one `sandbox.json` entry (table
   below; formats in `REFERENCE.md`). What the specification does not say takes BroadBox's default: leave the
   entry out. Write numbers in agent-visible text as variables such as `{{budget}}`. A literal number is flagged
   when it equals a number written in `sandbox.json`, or a limit BroadBox states to the agent (the budget, the
   experiment limit, the report size). Counts that come from the data, such as the number of carbon sources, are
   not settings: write them as numbers. A setting the scientist chose in conversation goes into `sandbox.json`
   only; the scientist sees it on the review sheet's line "Options you changed from BroadBox's standard
   settings". A variant changes only settings and what the agent is told; a line that differs between variants
   is written `Label (variant-name): value`, so such a specification has more than 22 lines. Per-variant example
   files go in `examples/<variant>/`. Variants share `instructions.md` (with variables), or each names its own
   file in its `instructions` entry. When experiments cost different amounts, use `experiment.price` for one
   price per variant, or `cost` in `public.py` for a price that depends on the request, with the scientist's
   rule in words as its docstring (`REFERENCE.md`, "Prices"); never both.

7. **Rules about requests.** Put every rule about requests into the request format. For each such rule, write
   one request that breaks it as a file in `examples/refused/`; that folder holds requests only. List
   candidates in a neutral order, such as alphabetical. `oracle` refuses only a request that the hidden instance
   makes unrunnable, by returning `Refused`; record in `check_notes`, in the scientist's words, what that
   refusal reveals.

8. **Code.** Write only the functions the specification needs (`REFERENCE.md` has their formats). Code is
   public, so the ranges and noise that `instances` and `oracle` draw from go in `private/variants.json`, read
   through `context.variant` (the `variant` argument in `instances`), never as constants in public code.
   `check` reads public Python files for hidden values and flags what it finds (E3, part `in_code`), but it
   does not look for a single constant, so keeping hidden numbers out of public code is still your job.
   A run's seed never reaches the agent: BroadBox derives it from a secret it keeps and never puts it in a
   tool result, the agent's folder or a log. Take every random choice from `context.rng()`, or from `seed` in
   `instances`. Test "same request, same instance": two builds of one seed may give different noisy reports. A
   scripted reference strategy is encouraged and never required; without one `check` raises a flag, and the
   scientist's note may name other evidence that the experiments are informative: a human-designed baseline, a
   known rule the evaluation recovers, positive and negative controls, or an expert's assessment. Write a
   shortcut strategy for each shortcut the scientist named. When the scientist names a property their system
   must always have that no test of `check` covers (mass is conserved, no reading is negative, the network has
   no cycles), write it as an `assert` with a plain message in the function where it must hold. `check` then
   reports a broken property as a crash at that line, the message is in `.broadbox/check-faults.log`, and
   BroadBox's own run after submission hits the same `assert`. Compute what the message shows; never write a
   hidden value into it.

   **A GPU.** When the sandbox's code needs a GPU (a deep-learning model as the oracle, for example), write it to
   use the GPU when one is there. A plain `check` on a computer with the GPU runs that code directly, with no
   Docker. `check --full --gpus all` and `pack --full --gpus all` need Docker with NVIDIA's container toolkit,
   which most clusters do not allow; skip them, since BroadBox runs the full test itself with a GPU. The trial
   (`serve --gpus all`) also needs a computer with the GPU; if importing the sandbox takes more than a minute
   (loading a large model, for example), set `BROADBOX_STARTUP_SECONDS` (for example 600) before `serve`.
   Nothing in `sandbox.json` declares the GPU:
   `final_evaluation.hardware` stays `cpu` (or is left out). Instead tell the scientist to answer "Yes" to the
   form's question "Does your sandbox need a GPU to run?", which is how BroadBox schedules it.

9. **The instruction file.** `instructions.md` is what the agent is told. `check` drafts it from the Question,
   the Hints, what the agent knows from the start and One experiment. The draft opens with a comment the agent
   never sees, asking you to rewrite the task addressed to the agent ("you"), add one sentence on the kind of
   system, and write each number that is a setting as its variable: do so. Then show the scientist what the
   agent will read: `.broadbox/agent-view/<variant>/opening-message.txt` (the first message) and
   `describe.txt` (what the tool `describe` returns). Get their approval or their changes. It says nothing
   about the mechanism beyond the hints. To replace the generated answer format or evaluation text, write it in
   the instruction file under the heading "Answer format" or "How your final submission is evaluated".

10. **Run `check`: resolve required flags, characterize scientific advisories.** Fix hard failures yourself. When one cannot be fixed because `check`
    is wrong for this sandbox or did not foresee it, draft an exception request as its note, in the same form
    as a flag's note: why the sandbox is sound despite it. An exception request always needs the scientist,
    whatever the failure: show it to them with the failure in plain words, and record it only once they
    confirm it; `pack` then packs, and the core team decides. Never request an exception for a failure you
    could fix. Each flag in the report says whom it is for:
    - **"Scientific advisory (optional note)"** is evidence or uncertainty about scientific value, difficulty,
      scoring separation, prior knowledge or the availability of a known solution. Summarize these in plain
      words; ask only useful follow-up questions. Do not manufacture explanations, tune thresholds or change
      the question just to remove them. A missing note, weak baseline or unknown solution is not a blocker.
      Use optional scientist-confirmed notes where useful; retain the findings for core-team review. Confirmed
      leakage, broken evaluation and other required flags still need resolution.
    - **"For the assistant: <what to do>"** is technical: a range, a format, an example with real numbers, a
      hidden value in code, a literal number. Fix it if you can. If you cannot, and the behaviour is intended,
      record your own note with the reason, `{"test": "<id>", "variant": null, "note": "<the note>", "by":
      "assistant"}`, without asking the scientist. When the answer turns on the science, ask them instead, as
      for the next kind.
    - **"Ask the scientist: <question>"** on a required flag concerns a decision that needs confirmation,
      such as web access, giveaway words or a line answered "not sure". Never answer it yourself. Draft a
      note: your best answer to the question, with the reason; where only their knowledge can settle it, say
      so. Show the scientist all your drafts in one message, each beside its flag in plain words, and ask them
      to confirm or correct each. Record each as confirmed or corrected, `{"test": "<id>", "variant": null,
      "note": "<the note>"}`, with no `by`. Never record such a note before they have seen it.

    **When `check` is slow.** A run over a minute names its slowest tests and how long one experiment and one
    scoring take. While you fix findings, rerun less: `broadbox check --only E3,F2` (test ids, or a level:
    static, functional, semantic, leak) runs those tests and what they need, and `--depth light` runs every
    test with fewer requests, random answers and repeats. Neither gives the ready status: run the standard
    `check` again before you show the scientist the review sheet; `pack` runs it itself. Before a run that will
    take more than a minute, tell the scientist how long, start it in the background if your tool can, and
    offer one choice in a sentence: to go through what the run tests, or to keep working on something else
    meanwhile. Let them choose; some want to follow every step, others want to keep moving.

    Ask the scientist in the science's words: never mention shuffled values, random families, percentiles,
    floors, tie widths or scaled scores. Notes go in `check_notes` in `sandbox.json`, which is public, so the
    agent can read every note: a note must not reveal the mechanism, a coded name or a hint the scientist did
    not choose. You know the hidden data, so screen your own drafts and notes most of all; when the scientist's
    words reveal too much, ask them to reword (`HELPER.md`, "Public text"). Never weaken a test to make a
    failure go away. A flag about the science is something to work through with the scientist: when it shows a
    real problem, suggest changes and make the ones they choose; when it is intended, record their reason as
    the note. Never change the question, the hidden system, what is held out, the results and how they are
    measured, or the budget without them, and never just to make a flag go away.

11. **Show the review sheet**, the top of `.broadbox/check-report.txt`: the table summary, one request and its
    report as the agent sees them, and the scores. Give the scientist scores only as the sheet states them,
    each in its result's own units. For each result, say what it measures, whether higher or lower is better,
    its possible range and its one bar for better than guessing, both as the sheet gives them; then each answer
    on the sheet in plain words with its score. For example: "The main result is how well the predictions
    order the held-out compounds. It can range from -1 to 1, and higher is better. Better than guessing means
    scoring above 0.34: the most an answer made with no knowledge of the system reaches, even with luck. The
    true answer scores 1, a short program that runs the experiments sensibly 0.83, and giving every compound its
    class average 0.45." Never put a score on a 0 to 1 scale unless the sheet gives that range, and never call any
    value "chance": the bar is the sheet's. The report's technical part 3 holds more numbers, such as what
    random answers score on average; they are for you, so quote them only if the scientist asks. Where the
    sheet says a result's possible range is not stated and the sandbox's own scoring code computes it, write a
    result's declared range (see the results table in `REFERENCE.md`) and run `check` again. Get "yes, this is
    my sandbox". For a lab sandbox no real score exists yet: show the sheet, the rubric questions, and the
    numbers on the sample results, saying that they are sample only.

12. **Get a model's answer without experiments** once the scientist has said "yes, this is my sandbox", and
    before the reviewer, so that the reviewer sees the result. A model that runs no experiment answers the task
    from what it already knows. A good score characterizes prior knowledge; it is not itself evidence of a
    shortcut or a flawed task. It is never the official measure of learning, which comes from BroadBox's own
    runs after submission (`review/EXPERIMENTAL-CONTROLS.md`). The step is optional and never blocks. Skip it for a variant with a
    budget of 0, where every agent already answers without experiments, and for a lab sandbox scored only on
    sample results, where no real score exists to compare. Tell the scientist in one sentence what it is for,
    then, for each other variant:
    - Start it in one of the ways rule 13 gives for the reviewer, and give it only this sentence, with
      full paths: "You are answering a science task with no experiments. Read
      <repository>/review/NO-EXPERIMENTS.md, then answer the task in
      <repository>/sandboxes/<folder>/.broadbox/agent-view/<variant>/opening-message.txt and describe.txt."
      Add nothing of your own: you know the hidden data. If it cannot be started, skip the step and tell the
      scientist that it was skipped.
    - It replies with one JSON object, `{"model": "<name>", "submission": {...}}`. If the reply is not such an
      object, tell the scientist that the step failed, and save nothing. Otherwise save it in the baseline
      format (`REFERENCE.md`, "Human-designed baselines") as `baselines/no-experiments.json`, or
      `baselines/no-experiments-<variant>.json` for each variant, with `"kind": "model_without_experiments"`,
      its `"model"`, its submission as `"answer"`, and `name`, `made_by` and `description` as in
      `REFERENCE.md`'s example. If it could reach the web and was only told not to use it, say so in
      `description`. Keep every scored value exactly as the model gave it. The file is public and
      free text is never scored, so before saving, replace the text of each field that is not scored (role
      `reviewed` or `recorded`, such as claims) with "(left out: text from a model's answer is not shown)". If
      that text named anything the scientist coded (test it against the key in `local/` inside code, printing
      only the matching codes), tell them: the model guessed it from what it knows, which is itself worth
      knowing.
    - Run `check` again. It scores the file as "a model's answer without experiments", apart from the
      human-designed baselines. If that answer gets more than half of what experimenting adds, `check` asks
      the scientist about it (D5, part `model_prior`). It is a scientific advisory: a model may already know
      the science, which alone is not a defect, and no note is required. If the scientist wants the agent to
      have to find it out by experiment, suggest first holding out cases or changing what is asked, and coding
      the names only when the answer is tied to the names; make the change they choose. Tell legitimate prior knowledge apart from unintended disclosure. If `check` reports hidden
      values in the file (E3), the model reproduced the real data from memory: tell the scientist that the
      data may already be published, which is itself the answer to this step, and move the file to `local/`
      so that it is not shipped.

13. **Start the reviewer** after rule 12, once `check` shows no hard failure without an exception request and
    the scientist has said "yes, this is my sandbox". The reviewer is a second AI with a fresh context that
    answers the questions in `review/rubric.toml`, following `review/REVIEWER.md`. You built the sandbox, so you
    are a poor judge of it. Before you start it, tell the scientist what it is for in one sentence: an AI that
    did not build the sandbox reads it as an outsider would and lists problems, which you fix or bring to them;
    its answers are advice and go into the public archive. When you bring a problem, say what your proposed
    change does for the agent: what it reads, what it may request, or how its answer is scored. Run `check`
    first, so that its report is current. Then:
    - Start it from this repository's folder, in one of these ways:
      - **Claude Code:** the `broadbox-reader` subagent (`.claude/agents/broadbox-reader.md`, whose only tools
        read and find files), or `claude -p "<sentence>" --tools Read,Glob`, with the sentence before `--tools`
        (after it, Claude Code reads the sentence as a tool name). For rule 12 when the sandbox allows web access:
        `claude -p "<sentence>" --tools Read,Glob,WebSearch,WebFetch`.
      - **Codex:** `codex exec --sandbox read-only "<sentence>"`.
      - **Any other tool:** it must start with a fresh context, with no memory of this conversation, and run
        where this repository is, so nothing is copied anywhere new (on Devin, a second Devin on this same
        machine). As far as the tool allows, it cannot change files or run commands and has no web access (for
        rule 12, web access only if the sandbox allows it). Where the tool cannot enforce these, add this sentence after the one below, without "or use
        the web" in rule 12 when the sandbox allows web access: "Do not change any file, run any command or use
        the web." If your tool cannot give it a fresh context on this computer, skip the step and tell the
        scientist; the core team runs it on every submission.

      Its instruction file tells it not to run commands or open anything but the files it names, and a
      read-only tool still enforces only part of that: it can list file names, which is why rule 5 keeps them
      bland. Give it only this sentence, with this repository's full path in place of `<repository>`: "You are
      the reviewer. Read <repository>/review/REVIEWER.md and review <repository>/sandboxes/<folder>." Add
      nothing of your own: no summary, nothing from the conversation.
    - Save its reply as `reviewer-answers.json` in the sandbox's folder: the JSON object exactly, without any
      text around it. Never edit an answer. `pack` puts the file in the public archive.
    - Explain important `fail` and `unclear` findings to the scientist in plain words. Fix actual technical or
      integrity defects in the files you wrote, and show the scientist the change. For scientific questions,
      summarize limitations and offer optional notes; do not require a response to each finding. When useful,
      draft notes as rule 10 says and record confirmed answers in `check_notes` under the question's id:
      `{"test": "V2", "variant": null, "note": "<the note>"}`. An `unclear` that begins "Needs the hidden
      files:" needs no note.
    - If you changed the sandbox, run `check` and start a new reviewer, so that the saved answers describe the
      files you submit. Bring only new problems to the scientist. Start at most three full reviewers in all;
      the idea review (`HELPER.md`) does not count. After the third, bring what remains to the scientist as
      advisories and record optional notes. If you still change files after it, tell the scientist that the saved
      answers predate those changes, and record that as your own note under the id of the question that led
      to the change: `{"test": "V4", "variant": null, "note": "Changed after the last review: <what changed>.
      The saved answers predate it.", "by": "assistant"}`.
    - Report the review as advice. It never changes the ready status, and a `fail` never stops a submission.

14. **Offer a trial run**, as under "Trying an agent", with its caveat.

15. **Package** with `broadbox pack`. It runs the quick `check`; add `--full` only when the scientist wants the
    Docker test on this computer, which can take 20 minutes or more (BroadBox runs it on every submitted
    version anyway). The private archive holds the hidden files: the data, the model, the answers. Then tell the scientist plainly: packaging wrote two files on this computer and sent nothing; both
    go, as they are, with the submission form, together with a few lines `pack` printed that name each file
    and give its digest, a fingerprint that shows it arrived unchanged. Those lines are optional on the form:
    pasting them lets BroadBox check the files, and a submission without them is still accepted. When the status says "Waiting for the
    core team", they go as usual; the core team decides on each exception request before it reviews the
    sandbox. The form's link is in `SETUP.md`. Instead of the public archive, the team may give a link to its
    GitHub repository, with the commit to run; a private repository needs kev489 and sdufays as collaborators.
    The private archive is uploaded either way. If it cannot be uploaded, the private folder may go into the
    team's private repository instead: git ignores `private/`, so add it with `git add -f` only when the
    scientist asks, and only in a private repository. That must be a new repository created as private, never a
    fork of this public starter, since a fork of a public repository is public. Before adding `private/`, run
    `gh repo view <owner>/<name> --json visibility` and go on only if it says `PRIVATE`.

16. **Words.** Say "your sandbox", "the agent" for the AI under test, and "I" for yourself.

17. **When your own safety rules stop you** from writing some piece of code, tell the scientist plainly what you
    could not write. Do not look for a way around it. Continue with the rest; a scripted strategy, for example,
    is optional.

18. **Save progress with git** after each major step that changed files: the specification confirmed, the
    review sheet confirmed, notes recorded, the reviewer's problems settled. Packing changes no tracked file,
    so it needs no commit. Stage only paths inside `sandboxes/<folder>/`, check with `git status` that no data
    file is staged (git ignores `private/` and `local/`), and commit with a message that starts with a verb
    and names the step and what the scientist approved, such as "Record the scientist's approval of the review
    sheet". Push only when the scientist asks. If the repository has no git history, run `git init` once in it. If git asks who you
    are, set a name and email for this repository only, never globally. When you return to a sandbox in a new
    session, read `git log -- sandboxes/<folder>` first: it records what the scientist approved and when.

19. **After packing: submit, then make it better.** Once `pack` has written the archives, tell the scientist to
    submit this version now, so that a working version is in. A later submission replaces it, and BroadBox runs
    each team's latest submission that passes its own `check`. Then offer to improve the sandbox, one change at
    a time, starting from what this sandbox has already shown rather than from general ideas, and framed by what
    the judges look at: whether the question matters, whether the experiments are informative, whether the
    evaluation is valid, and whether an agent can investigate meaningfully. For example:
    - The model's answer without experiments (rule 12) already scores well: hold out cases or change what is
      asked; code names only when the answer is tied to the names.
    - The scripted reference strategy, or the best human-designed baseline, is not clearly better than guessing
      within the budget: the experiments are not informative enough, so change the budget, what one experiment
      reports, or what is asked.
    - The trial agent or the reviewer got stuck somewhere, or found a shortcut.
    - Options the scientist may not know of, among those `HELPER.md` lists as available: a harder version as a
      variant (a smaller budget, fewer hints), held-out cases, noise or replicates, answers in parts
      (stages), experiments with different prices. A second question is a second sandbox, in its own folder
      under `sandboxes/`, packed and submitted on its own.

    Propose; the scientist chooses (rule 3). After each change run `check`, show what changed on the review
    sheet, `pack` again, and tell the scientist to submit again with one line on what changed and why. Keep the
    last packed archives until a new `pack` succeeds (a failed `pack` leaves them as they were), and close to
    the submission deadline, 6 PM on Tuesday, December 1, do not start a change that cannot be checked and
    packed in time.

20. **When something is not supported, or you are not sure.** If the scientist wants something this version
    does not support, a design the starter does not seem to fit, or you are not sure whether it does, say so
    plainly and suggest they talk to the BroadBox organizers, who are at the event and can often find a way.
    Never force their design into a supported shape without their agreement, and never edit `src/` to add it.
    Carry on with the parts that are settled in the meantime.

Never say the sandbox is ready on your own judgment. `check` and `pack` print a counts line, the status, and
under it an "In plain words" line. Tell the scientist the plain line and what is left to do, if anything; quote
the status line itself only if they ask for it.

## Specification lines and `sandbox.json`

| Line | Entry |
|---|---|
| `# Specification:`, `Authors` | `name`, `authors` |
| `Question`, `Hints given to the agent` | The instruction file; `told.hints` |
| `Oracle (where the feedback comes from)` | `oracle.kind`: `replay` (its own kind, in the damp track), `damp`, `dry`, `wet`; `none` when nothing is measured, which has no oracle and is not a kind |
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
