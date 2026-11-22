# How to build a science sandbox

A science sandbox is a controlled environment where an AI agent independently runs a limited number of
experiments to figure out how a hidden system works. Its final answer is evaluated using known rules, withheld
evidence, or new experiments, none of which the agent sees. You provide the science, and an AI coding assistant
turns your knowledge into a working sandbox. BroadBox is the Broad Institute's collection of these sandboxes,
and the platform that runs and evaluates AI agents within them.

## What building one looks like

1. **You bring a question** and pick where the feedback comes from: measurements you already have or a model
   trained on them (damp), rules you invent (dry), or a real lab (wet) that tests the agent's final design after
   the run.
2. **Your assistant interviews you,** covering the six questions below. No computational experience required.
3. **It builds and tests.** It runs BroadBox's automatic checks, drafts answers to their questions (flags) for
   you to confirm, and shows you a review sheet to approve.
4. **If you like, watch an agent try it.** Open a new agent window and paste in the lines your assistant gives
   you. See what experiments it runs, where it gets stuck, and whether it finds any unexpected shortcuts.
5. **You submit** 2 files: a public one with your specification and any code the agent can access, and a private
   one with your data and the answers used to score the agent, accessible only to the BroadBox core team.

## The six questions

The example is an imagined unpublished screen of 40 compounds at 8 doses in one cell line.

| Question | What you decide | In the example |
|---|---|---|
| 1. What should the agent discover? | One specific thing to find out: a mechanism, a rule, or something to predict | This cell line's dose-response patterns, and how untested compounds would respond |
| 2. What system will it investigate, and what stays hidden? | Where the feedback comes from; what the agent is told about it (real names, or coded so it cannot look them up); what the agent knows at the start, learns by experimenting, or never sees | A real screen, with coded compound names and each one's target class. Ten compounds held back for scoring so the agent can't measure them |
| 3. What experiments can it run? | What it can test or change (a sample, or an intervention such as a knockout), what comes back, and how many experiments it may run | Request: compound 17 at 1 µM<br>Sandbox returns: fraction of cells that survived<br>Budget: 60 |
| 4. What should it submit? | Each part of the final answer, and whether it is scored, judged by experts, or only read by reviewers | Predicted viability for the held-out compounds (scored) & a few sentences on the patterns it found (read by reviewers) |
| 5. How will we evaluate success? | What the answer is compared with (true values, held-out results or new measurements), the main score, and any shortcuts that should score badly | How well predictions rank the held-out compounds by potency. Predicting the average curve should score clearly worse |
| 6. How do we know the sandbox works? | Why choosing experiments matters, and how the question could in principle be answered. It helps to say how you would tackle it, or a case whose answer you already know | The agent knows the target of each compound, but not which targets kill this cell line. Drugs with the same target respond alike, so a well-chosen quarter of the conditions says a lot about the rest |

BroadBox's checks confirm the sandbox works: every experiment runs and returns what you described, and the
scoring rates the real answer well above any guess made without experiments. A sensible approach, such as a
short program your assistant may write, should score well above those guesses, and any shortcut you named well
below that approach. Your sandbox does not have to be solvable by today's AI.
