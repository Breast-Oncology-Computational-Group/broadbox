# What building a sandbox looks like

In a science sandbox, an AI agent runs a limited number of experiments on a hidden system, and its final answer
is evaluated using known rules, withheld evidence, or new experiments, none of which it sees. The one-pager (the
first tab; `GUIDE.md` in the repository) says how you build one, and this page shows one session.

The session was a rehearsal of this starter. An AI played the scientist, a yeast physiologist with an
unpublished growth screen, and her data were invented for the rehearsal. The excerpts quote that session
exactly, and a "…" marks each cut.

The **specification** is the short file that holds the scientist's answers, in her words. It counts as public,
so it is written as if the agent could read it.

## The first question

The scientist opens her coding assistant in this repository and types the sentence from the setup guide: `Read
AGENTS.md and help me build my sandbox.`

**Assistant:** … First question: what stands in for a real experiment, that is, where does the agent's feedback
come from? …

**Scientist:** … I have an unpublished growth screen of an industrial isolate we call Y7: 12 carbon sources, 4
temperatures, 3 salt levels, three replicates each, with the maximum growth rate recorded. So it's a table of
measurements …

**Assistant:** … recorded measurements, where each experiment the agent asks for looks up a measurement in your
table. …

## What is sensitive

The assistant copies the data file into the sandbox's hidden folder, which the agent never sees. It asks before
it reads any values, because what it reads goes to the company that runs its model.

**Assistant:** … So far I have read only the column names … Before I read any values: what in the file is
sensitive? … Anything I read goes to the company that runs my model, so I ask first.

**Scientist:** … I'd rather you didn't print or paste rows anywhere. On the carbon sources: yes, I'd like them
coded. Glucose versus glycerol is textbook, so an AI that knows the literature could answer without any
experiments. …

The names become codes such as "Carbon source 07", and each keeps its class: fermentable sugar, non-fermentable
or sugar alcohol. With her permission, a small script reshapes the table and prints no row. Under the current
rules, the raw file and the key to the codes go in `local/`, a folder that never leaves her computer; this
rehearsal came before that folder existed.

## What is kept back for scoring

Later the assistant asks what the agent's answer is scored against. The phrase is new to the scientist.

**Scientist:** … I'm not sure what "scored against" means here, … I'd want the AI's predicted growth rates for
the carbon sources it was never allowed to measure, compared with what my lab actually measured for them. … What
I care most about is whether it gets the ranking of those held-back carbon sources right at each temperature and
salt level. …

**Assistant:** … BroadBox's word for those carbon sources is "held out": kept back for scoring, so the agent
never sees their results, and its answer is compared with them. …

The assistant warns that if whole carbon sources are held out and the agent knows only each one's class, the
class average may be the best answer anyone could give, and no experiment could beat it. The scientist chooses
a middle option: the agent may measure each held-out source at 3 settings, and its other settings are kept back.

## Scores before you commit

Before anything is fixed, the assistant builds a draft and runs the checks, BroadBox's automatic tests, which
use no AI. They score three kinds of answer side by side. The rehearsal used an earlier report format, which put
every score on one scale; the report now gives each answer's own score, in the units of the evaluation.

**Assistant:** … The "scaled" column puts 1.00 at the true answer and 0.00 at the best an answer made with no
knowledge gets. … the true answer: 1.00 … the class average at each setting (BroadBox's built-in sensible
approach, using 24 experiments): 0.84 … your lazy answer, one average for every source at a setting: 0.00 …

**Scientist:** An 0.84 for the class average is too easy. I wanted this hard but fair, and a ranking that mostly
follows class doesn't test whether the AI learned Y7's own behaviour. …

With only sugars held out, the class average does no better than the best answer made with no knowledge. A
short program the assistant writes, with no AI model, plays the sandbox sensibly and scores almost as well as
the true answer, also at the final budget of 16 experiments. She later held out a second, smaller set, from two
non-fermentable sources. BroadBox's built-in scoring handles one set of held-out cases, so the assistant wrote
scoring code for the two; a sandbox with one set needs none.

## Catching a give-away

The assistant checks each public line for give-aways, words that hand the agent a real name or a hint she did
not choose, such as the strain code "Y7" in her question and "like glycerol" in another line. Then she drafts
the line on why the experiments are informative.

**Scientist:** Carbon sources in the same class tend to behave similarly, though not every source follows its
class. …

**Assistant:** … The first sentence is a problem because this line is public: "Carbon sources in the same class
tend to behave similarly" is almost exactly the hint you chose not to give, and "not every source follows its
class" tells the agent that an odd one exists. …

**Scientist:** You're right, I gave away the hint I'd decided against. …

One hint stays: the scoring rules, which the agent reads, may tell a careful agent that slow growth at high
temperature matters. The assistant says so, and the scientist accepts it.

## The review sheet

The report from the checks opens with the review sheet, the sandbox as BroadBox understood it in plain words,
and the assistant takes the scientist through it, explaining any term she has not met. Below is part of the
sheet for the finished sandbox.

```
What BroadBox understood (the review sheet: the scientist reads it and confirms "yes, this is my sandbox")
  1. What should the agent discover?
    The question, drafted by your assistant and confirmed by you: From a limited number of growth measurements,
      can the AI predict an industrial yeast isolate's growth rate at the temperature and salt settings it never
      measured for some carbon sources? …
  …
  3. What experiments can it run?
    …
    Budget: 16 experiments, 16 of the 88 the agent could ask for (about 18%).
  …
  5. How will we evaluate success?
    Held out (cases kept back for scoring, whose true values the agent never sees): 35 cases in the set
      held_out_sugars, …
```

**Scientist:** Yes, this is my sandbox. …

## Checking and packing

In a sandbox built now, after that yes, an AI model first answers the task with no experiments, an early warning
if the task can be answered from what models already know. Then a second AI that did not build the sandbox reads
it over and lists problems, which the assistant fixes or brings to the scientist. This rehearsal came before
both steps existed. `check`, the automatic tests, ends with a status line. It counts hard failures, which block
submission unless the scientist confirms a request for an exception, and flags, which are questions: the
assistant settles the technical ones, and those about the science need her confirmed answer. `pack` runs the
tests again and writes the two files to submit, each an archive (one compressed file that holds many).

**Assistant:** I've packaged your sandbox. The package step reran the test and printed: "77 tests: 47 passed, 0
hard failures, 0 flags ... Ready for review once BroadBox's full test passes on the submitted version". It wrote
two files in your sandbox folder, a public archive and a private archive, … Do not upload yet: you haven't said
yes to sending the hidden files, and who at BroadBox can read them is not written down yet. …

The full test is the same checks, which BroadBox runs again itself on what you submit, in a sealed copy of the
sandbox; it needs nothing from you. Under the heading "Before you upload", `pack` also says that nothing is
uploaded until the scientist says yes to sending the hidden files. The starter does not yet say who at BroadBox
reads a private archive, how long it is kept, or how to have it deleted. The submission form does not exist
yet.

## What you end up with

The sandbox's folder, `sandboxes/yeast-growth/`, holds the files below. A sandbox built now also has `local/`,
for what never leaves the scientist's computer, `baselines/no-experiments.json`, a model's answer made with no
experiments, and `reviewer-answers.json`, the second AI's answers.

- `SPECIFICATION.md`: the scientist's file, her answers in plain words.
- `instructions.md`: the task text the agent reads first, approved by the scientist.
- `sandbox.json`: the settings BroadBox reads.
- `prepare_table.py`: the script that reshaped the lab's table and coded the names.
- `sandbox.py`: the scoring code the assistant wrote.
- `strategies/`: the short programs that played the sandbox in the checks.
- `examples/`: sample requests and answers.
- `private/`: the hidden folder, with the table and the true answers.
- `yeast-growth-screen.public.tar.gz` and `yeast-growth-screen.private.tar.gz`: the two files that get
  submitted. The private one holds only `private/` and goes only to BroadBox's core team, who review and accept
  sandboxes.
