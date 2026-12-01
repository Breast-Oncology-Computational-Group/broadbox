# BroadBox sandbox starter

BroadBox is the Broad Institute's collection of science sandboxes. A science sandbox is a controlled setting in
which an AI agent runs a limited number of experiments to learn how a hidden system works, then hands in a final
answer that is evaluated using known rules, withheld evidence, or new experiments, none of which it sees. This
repository is where a scientist and their AI coding assistant build one: the scientist brings the science and
answers questions in plain words, and the assistant writes everything else.

**Version 0.1, work in progress.**

## Start here

1. Read the Google Doc [How to Build a Science Sandbox](https://docs.google.com/document/d/1PE90Qn3-cMQMPnsoSgdDD9romx-pJNCwydsmaFRuivw/edit).
   Its first tab is the one-pager on what building one looks like, and the second is the setup guide. The same
   text is in `GUIDE.md` and `SETUP.md` here.
2. Follow the setup guide once, before the event if you can, or at the start of Day 1.
3. Open your coding assistant in this folder and tell it: "Read AGENTS.md and help me build my sandbox."

**Want to plan your idea first?** Download `IDEA-HELPER.md`, upload it to any chat assistant (such as ChatGPT
or Claude), and ask it to help you plan your sandbox. It interviews you and writes a first draft of your answers
to the six questions, which you then give your coding assistant.

## What's in this repository

```
GUIDE.md                   the one-pager (tab 1 of the Google Doc)
SETUP.md                   install steps (tab 2)
IDEA-HELPER.md             upload to any chat assistant to plan before the event
AGENTS.md                  the coding assistant's instructions; it reads this first
HELPER.md                  how the assistant interviews you
REFERENCE.md               the formats of every file the assistant writes
SPECIFICATION-TEMPLATE.md  the blank specification the assistant fills in with your answers
review/                    instructions for the reviewer and for a model answering without experiments, the
                           reviewer's questions, and the draft notebook rubric
examples/                  four example sandboxes to copy
  recorded-measurements/   a table of measurements; no code       the answer is a list of predicted values
  gene-network/            rules we wrote; two sizes              experiments change it; the answer is its wiring
  small-model/             a model trained on experimental data   one design, scored by the model
  wet-design/              a real lab; no results yet             one design from a list, measured after the run
sandboxes/                 your own sandbox goes here, copied from the closest example; its local/ folder
                           holds what never leaves your computer
src/, tests/               BroadBox itself; never edited by a creator
.claude/agents/            helpers Claude Code starts: a read-only one for the review steps, and the agent of a
                           trial run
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
| `broadbox serve` | Serves one trial run of the sandbox, either to a helper your coding assistant starts or to an agent program you start yourself. No Docker |
| `broadbox call` | Calls one tool of a served run, for the assistant's own tests |
| `broadbox pack` | Checks, then writes the two files to submit: a public archive, and a private one with `private/` only. `local/` goes into neither |
