# How to build a science sandbox

A science sandbox, or box, is a controlled setting in which an AI agent, the AI under test, runs experiments
within a budget to learn how a hidden system works. Its final answer is scored against a truth it never sees.
You bring the science. A coding assistant, an AI tool that writes software, builds the sandbox from your
answers. BroadBox runs the agents.

## What building one looks like

1. **You bring** a question and one of four things: a table of measurements, a model trained on real data,
   rules you can write down, or a lab that will measure later.
2. **Your assistant interviews you.** Six questions, one short answer at a time. Your answers become the
   specification, the one file that is yours. You write no code.
3. **It builds and tests.** It runs `check`, which uses no AI model, and shows you a review sheet: your
   sandbox in plain words, for you to confirm or correct.
4. **Optionally, you watch an agent try it.** You start that yourself. The agent runs on your computer and
   could read your files, so with unpublished data you may skip it. BroadBox's own runs are isolated.
5. **You submit** two files your assistant packs: one public, one with everything hidden.

## The six questions

The example is an unpublished screen of 40 compounds at 8 doses in one cell line.

| Question | What you decide | In the example |
|---|---|---|
| 1. What should the agent discover? | One specific unknown: a mechanism, a rule, or something to predict | How this cell line responds across doses, and the response of compounds it never measured |
| 2. What system will it investigate, and what stays hidden? | Where the feedback comes from (the oracle: your table, model, rules or lab). What the system is and what the agent is told it is. What the agent knows from the start, learns only by experiment, and never sees | The agent sees coded compound names and target classes. Ten compounds are held out |
| 3. What experiments can it run? | What it sends in or changes (a sample, or a change such as fixing a gene), what comes back, and a budget well below everything it could ask for | One compound at one dose returns the fraction of cells alive in three wells. Budget: 60 of 240 |
| 4. What should it submit? | Each part of the final answer, and whether it is compared with the truth or read by reviewers | Predicted viabilities for the held-out compounds (compared) and short claims (read) |
| 5. How will we evaluate success? | What the answer is scored against, which number is the main one, and any shortcut that should score badly | How well predictions rank the held-out compounds. Predicting the average curve should score clearly worse |
| 6. How do we know the sandbox works? | Why the experiments teach something, and how the question could in principle be answered. No proof is needed | Drugs with the same target respond alike, so a well-chosen quarter of the conditions carries over |

`check` then shows, with numbers, that an answer made with no knowledge scores low and a sensible approach
gets somewhere. Today's agents need not solve your sandbox. BroadBox's core team judges the science.

**What every agent does.** It gives a reason for each experiment and keeps a notebook, from a first theory to
a final account. BroadBox reviews both beside your results. Experts can also judge an answer, such as a design,
beside or before any measurement.

> **Before you come**
>
> - Bring your data as one row per measurement (what was tested, each setting, the value, the replicate, and
>   a column that groups similar things), or the original file.
> - For a model: no GPU, one prediction in a few seconds on a laptop, every file on your computer.
> - Hidden files: at most 2 GB (provisional).
> - Settle who may permit sharing your data with BroadBox.
> - Install the software from `SETUP.md`.

**Your data.** Agents see only the measurements they ask for, and those go to the companies that run the
models. BroadBox's core team receives your hidden files when you submit, and your assistant asks your
permission first. Nothing is made public without your consent. Your assistant also sends what it reads to its
company, so it works from summaries and asks before reading rows.

**At the hackathon.** Shape your idea beforehand with the idea helper sent with registration. On Day 1,
December 1, mentors go through your review sheet with you, and you submit by about 6 PM.
