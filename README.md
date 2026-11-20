# BroadBox sandbox starter

BroadBox is the Broad Institute's collection of science sandboxes. A science sandbox is a controlled setting in
which an AI agent runs a limited number of experiments to learn how a hidden system works, then hands in a final
answer that is evaluated using known rules, withheld evidence, or new experiments, none of which it sees. This
repository is where a scientist and their AI coding
assistant build one: the scientist brings the science and answers questions in plain words, and the assistant
writes everything else.

**Version 0.1, work in progress.**

## Start here

1. Read `GUIDE.md`, one page on what you will be asked. `WALKTHROUGH.md` shows what a session looks like.
2. Follow `SETUP.md` once, before the event.
3. Open your coding assistant in this folder and tell it: "Read AGENTS.md and help me build my sandbox."

**Want to start before the event?** Download `IDEA-HELPER.md`, upload it to any chat assistant (such as ChatGPT
or Claude), and ask it to help you plan your sandbox. It interviews you and writes a first draft of your answers
to the six questions, which you bring on Day 1.

## Who reads what

| File | For | What it is |
|---|---|---|
| `GUIDE.md` | The scientist | The six questions on one page, with the box "Before you come" |
| `WALKTHROUGH.md` | The scientist | One session, from the first question to the two files submitted |
| `SETUP.md` | The scientist, once | Install steps, and the one sentence that starts any coding assistant |
| `IDEA-HELPER.md` | The scientist, before the event | Everything needed to shape an idea with any chat assistant, in one file |
| `AGENTS.md` | The coding assistant | Its instructions |
| `HELPER.md` | The coding assistant | How to interview the scientist |
| `REFERENCE.md` | The coding assistant | The format of every file it writes |
| `SPECIFICATION-TEMPLATE.md` | Both | The blank specification |
| `review/REVIEWER.md` | The reviewer | Instructions for a second AI that reviews a finished sandbox with a fresh eye |
| `review/rubric.toml` | The reviewer, and anyone curious | The questions the reviewer answers |
| `review/notebook-rubric.toml` | Anyone curious | The draft rubric for reviewing every agent's notebook |

## Layout

```
AGENTS.md                  instructions for any coding assistant
GUIDE.md                   for the scientist: the six questions on one page
WALKTHROUGH.md             for the scientist: what building one looks like
HELPER.md                  how the coding assistant interviews the scientist
REFERENCE.md               the formats of every file the coding assistant writes
IDEA-HELPER.md             the same, complete in one file, for any chat assistant with nothing installed
SETUP.md                   install steps, and one sentence that starts any assistant
SPECIFICATION-TEMPLATE.md  the blank specification
review/                    the reviewer's instructions and questions, and the draft notebook rubric
examples/
  recorded-measurements/   a table of measurements; no code     the answer is a list of predicted values
  gene-network/            rules we wrote; two sizes            experiments change it; the answer is its wiring
  small-model/             a model trained on real data         one design, scored by the model
  wet-design/              a real lab; no results yet           one design from a list, measured after the run
sandboxes/                 your own sandbox goes here, copied from the closest example; its local/ folder
                           holds what never leaves your computer
src/, tests/               BroadBox itself; never edited by a creator
maintainers/               scripts for the people who maintain this repository
```

## Commands

The coding assistant runs these from the sandbox's folder, as `uv run broadbox <command>`. You never need to
type them.

| Command | What it does |
|---|---|
| `broadbox check` | Tests the sandbox, with no AI model. The report opens with the review sheet, your sandbox described back in plain words |
| `broadbox check --full` | The full test: the same tests inside a sealed copy of the sandbox (its software image). Needs Docker. BroadBox runs it itself on every submitted version |
| `broadbox check --no-write` | The tests, writing nothing: for comparing designs without overwriting drafts |
| `broadbox serve` | Serves one trial run of the sandbox to an agent program you start, in a folder away from the repository. No Docker |
| `broadbox call` | Calls one tool of a served run, for the assistant's own tests |
| `broadbox pack` | Checks, then writes the two files to submit: a public archive, and a private one with `private/` only. `local/` goes into neither |
