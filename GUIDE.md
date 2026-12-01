# How to build a science sandbox

A science sandbox is a controlled environment where an AI agent investigates a scientific question, often by
independently running a limited number of experiments. Its final answer can be evaluated using known rules,
withheld evidence, new measurements, or a well-defined expert assessment. The best answer need not be known. You provide the science, and an AI coding assistant
turns your knowledge into a working sandbox. BroadBox is the Broad Institute's collection of these sandboxes,
and the platform that runs and evaluates AI agents within them.

## What building one looks like

1. **You bring a question** and pick where the feedback comes from: measurements you already have or a model
   trained on them (damp), rules you invent (dry), or a real lab (wet) that tests the agent's final design after
   the run.
2. **Your assistant interviews you,** covering the six questions below. No computational experience required.
3. **It builds and tests.** It runs BroadBox's automatic checks, helps resolve technical and information-
   integrity issues, and shows you what the sandbox can and cannot yet demonstrate. Scientific advisories
   do not require an answer before submission. You confirm the review sheet.
4. **If you like, watch an agent try it.** Open a new agent window and paste in the lines your assistant gives
   you. See what experiments it runs, where it gets stuck, and whether it finds any unexpected shortcuts.
5. **You submit** 2 files: a public one with your specification and any code the agent can access, and a private
   one with your data and the answers used to score the agent, which the agent never sees.

## The six questions

The example is an imagined unpublished screen of 40 compounds at 8 doses in one cell line.

| Question | What you decide | In the example |
|---|---|---|
| 1. What should the agent discover? | One specific thing to find out: a mechanism, a rule, or something to predict | This cell line's dose-response patterns, and how untested compounds would respond |
| 2. What system will it investigate, and what stays hidden? | Where the feedback comes from; what the agent is told about it (real names by default; coded names only when, for example, the data are already published); what the agent knows at the start, learns by experimenting, or never sees | A real screen, with the compounds' real names and each one's target class. Ten compounds held back for scoring so the agent can't measure them |
| 3. What experiments can it run? | What it can test or change (a sample, or an intervention such as a knockout), what comes back, and how many experiments it may run | Request: compound 17 at 1 µM<br>Sandbox returns: fraction of cells that survived<br>Budget: 60 |
| 4. What should it submit? | Each part of the final answer, and whether it is scored, judged by experts, or only read by reviewers | Predicted viability for the held-out compounds (scored) & a few sentences on the patterns it found (read by reviewers) |
| 5. How will we evaluate success? | What the answer is compared with (true values, held-out results or new measurements), the main score, and any shortcuts that should score badly | How well predictions rank the held-out compounds by potency. Predicting the average curve should score clearly worse |
| 6. How do we know the sandbox works? | Why choosing experiments matters, and how the question could in principle be answered. It helps to say how you would tackle it, or a case whose answer you already know | The agent knows the target of each compound, but not which targets kill this cell line. Drugs with the same target respond alike, so a well-chosen quarter of the conditions says a lot about the rest |

BroadBox checks whether the sandbox runs as described and protects hidden answers. It also characterizes the
scientific evidence: what the evaluation measures, how guesses and known approaches score, and whether
experiments are informative. These comparisons are useful, not entry requirements. You do not need to know
the best answer or have a working solution. A strong result against a simulation or predictive model is
not necessarily a discovery about real biology; describe the evidence that connects the two.

If you want to do something the starter doesn't seem to support, or you're not sure whether it does, talk to us
at the event. We can usually figure out a way.
