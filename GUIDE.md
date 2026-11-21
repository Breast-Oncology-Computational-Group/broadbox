# How to build a science sandbox

A science sandbox is a controlled environment where an AI agent independently runs a limited number of
experiments to figure out how a hidden system works. Its final answer is evaluated using known rules, withheld
evidence, or new experiments, none of which it sees. You provide the science, and an AI coding assistant turns
your knowledge into a working sandbox. BroadBox is the Broad Institute's collection of these sandboxes, and the
platform that runs and evaluates AI agents within them.

## What building one looks like

1. **You bring a question** and say where the feedback comes from: a table of measurements, a model trained on
   experimental data (damp), rules you invent (dry), or a real lab (wet) that tests the agent's final design
   after the run. A task judged only by experts works too.
2. **Your assistant interviews you,** one short question at a time, covering the six questions below. No
   computational experience required. Your answers go, in your words, into the specification, which, like the
   sandbox's code, counts as visible to the agent. So nothing that could give the answer away is written
   without your yes.
3. **It builds and tests.** It runs BroadBox's automatic checks, drafts answers to their questions (flags) for
   you to confirm, and shows you a review sheet, your sandbox in plain words, to approve. A second AI that
   didn't build it reads it over and lists problems for your assistant to fix or bring to you.
4. **If you like, watch an agent try it.** You start it by pasting your assistant's lines in a new terminal
   window. Unlike the agents BroadBox will run, this one could read your files, hidden answers included: it is
   only a rough look, and with unpublished data, skipping it is reasonable.
5. **You submit** two files, which your assistant builds from the closest of the starter repository's four
   working examples: a public one with your specification and any code, which the agent may see (public never
   means published), and a private one with your data and the answers it is scored against, which only
   BroadBox's core team receives, and only with your yes. The submission form, and who reads the private file,
   aren't set yet.

## The six questions

The example is an imagined unpublished screen of 40 compounds at 8 doses in one cell line.

| Question | What you decide | In the example |
|---|---|---|
| 1. What should the agent discover? | One specific thing to find out: a mechanism, a rule, or something to predict | This cell line's dose-response patterns, and how untested compounds would respond |
| 2. What system will it investigate, and what stays hidden? | Where the feedback comes from; what the system really is and what the agent is told it is; what the agent knows at the start, learns by experimenting, or never sees | A real screen, with coded compound names and each one's target class. Ten compounds held out (withheld for scoring) |
| 3. What experiments can it run? | What it can test or change (a sample, or an intervention such as a knockout), what comes back, and its budget of experiments (well below all possible) | Request: compound 17 at 1 µM. Back come the fractions of cells alive in three wells: 0.41, 0.44 and 0.42. 60 experiments out of 240 possible |
| 4. What should it submit? | Each part of the final answer, and whether it is scored, judged by experts, or only read | Predicted viability for the held-out compounds (scored) and short claims (read) |
| 5. How will we evaluate success? | What the answer is scored against, the main score, and any shortcut that should score badly | How well predictions rank the held-out compounds. Predicting the average curve should score clearly worse |
| 6. How do we know the sandbox works? | Why choosing experiments matters, and how the question could in principle be answered. A worked approach or known controls help; no proof needed | Drugs with the same target respond alike, so a well-chosen quarter of the conditions says a lot about the rest |

The checks show that the sandbox works: every experiment runs and returns what you described, and the true or
best known answer (1.00) beats every answer made with no knowledge (0.00 at best). A sensible approach, such as
a short program your assistant may write, should land well above 0.00, and any shortcut you named well below
it. Your sandbox does not have to be solvable by today's AI. BroadBox's core team reviews the science.

**Agents show their reasoning.** Each agent explains every experiment before seeing its result and keeps a
notebook, from a first theory to a final account. BroadBox will review this apart from the score; you set
none of it up. Experts can also judge an answer with questions you write; BroadBox can't record their verdicts
yet.

> **Before you come**
>
> - Set up your laptop and a coding assistant with the setup guide (the Setup tab; `SETUP.md` in the
>   repository).
> - Bring your data, ideally one row per measurement (what was tested, conditions, value, replicate, and a
>   grouping such as drug target), or the original file.
> - With a model, check that it predicts within seconds on a laptop, without a GPU or internet.
> - With a lab, bring the list of designs it can test and one sample results file in its usual format.
> - Find out whether your data or rules are published, and who must approve sharing them with BroadBox and
>   with your assistant's AI company, which sees what it reads.
