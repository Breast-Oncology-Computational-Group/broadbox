# How to build a science sandbox

A science sandbox is a controlled setting in which an AI agent, an AI that works through a task on its own, runs
a limited number of experiments to learn how a hidden system works. Its final answer is scored against a truth
it's never shown. You bring the science. An AI coding assistant builds the sandbox from your answers. BroadBox
is the Broad's collection of science sandboxes, such as MPRAbox and CodonBox, and it runs the agents in them.

## What building one looks like

1. **You bring a question** and a source of results: a table of measurements, a model trained on real data,
   rules you can write down, or a lab that will test the agent's final design after the run. A task in which
   experts only judge the answer works too.
2. **Your assistant interviews you,** one short question at a time, covering the six questions below. No code
   required! Your answers and the sandbox's code count as visible to the agent, so your assistant checks with
   you before writing anything that could give away the answer.
3. **It builds and tests.** It runs automatic checks, asks you about anything they flag, and shows you a review
   sheet: your sandbox described in plain words, for you to confirm or correct.
4. **If you like, watch an agent try it.** This trial runs on your computer, where the agent could read your
   files, including the hidden answers, so treat it as a rough look; with unpublished data, skipping it is
   reasonable. When BroadBox runs agents itself, they will not see your files.
5. **You submit** two files that your assistant prepares: a public one, which the agent may see, and a private
   one with everything the agent must not see, which only BroadBox's core team receives.

## The six questions

Your assistant asks these one at a time and helps you shape each answer. The example is an imagined unpublished
screen of 40 compounds at 8 doses in one cell line.

| Question | What you decide | In the example |
|---|---|---|
| 1. What should the agent discover? | One specific thing to find out: a mechanism, a rule, or something to predict | How this cell line responds across doses, and how untested compounds would respond |
| 2. What system will it investigate, and what stays hidden? | Where the results come from; what the system really is and what the agent is told it is; what the agent knows at the start, learns by experimenting, or never sees | A real screen, presented with coded compound names and each one's target class. Ten compounds kept back for scoring |
| 3. What experiments can it run? | What it can test or change (a sample, or an intervention such as a gene knockout), what comes back, and how many experiments it gets (well below all possible) | One compound at one dose returns the fraction of cells alive in three wells. 60 experiments out of 240 possible |
| 4. What should it submit? | Each part of the final answer, and whether it is scored, judged by experts, or only read | Predicted viability for the kept-back compounds (scored) and short claims (read) |
| 5. How will we evaluate success? | What the answer is scored against, the main score, and any shortcut that should score badly | How well predictions rank the kept-back compounds. Predicting the average curve should score clearly worse |
| 6. How do we know the sandbox works? | Why experimenting helps, and how the question could in principle be answered. A worked approach or known controls help; no proof needed | Drugs with the same target respond alike, so a well-chosen quarter of the conditions says a lot about the rest |

The checks score answers made without any experiments, so you can see there is room for experiments to help.
If your assistant writes down a sensible approach, they also show that it does better. Your sandbox doesn't
have to be one today's agents can solve. BroadBox's core team reviews the science.

**Agents show their reasoning.** Each agent explains every experiment before seeing its result and keeps a
notebook, from a first theory to a final account. BroadBox will review this reasoning separately from the
score (the review is still being designed), and you don't need to set any of it up. Experts can also judge an
answer, such as a design, using questions you write, even before any lab results exist.

> **Before you come**
>
> - Set up your laptop and a coding assistant, following the setup guide (`SETUP.md`).
> - Bring your data, ideally one row per measurement (what was tested, conditions, value, replicate, and a
>   grouping such as drug target), or the original file.
> - If you bring a model, check that it runs on a laptop without a GPU or internet and predicts in a few
>   seconds.
> - If you work with a lab, bring the list of designs it can test and one sample results file in its usual
>   format.
> - Find out whether your data or rules are published anywhere, and who needs to approve sharing them with
>   BroadBox.
