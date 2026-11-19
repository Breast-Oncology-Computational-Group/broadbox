# Specification: drug response in one cell line
Authors: A. Scientist, B. Colleague
Public release: not without my consent (default)

## 1. What should the agent discover?
Question: From a limited number of measurements, can the agent learn how this cell line responds to drugs
across doses, and predict the dose-response of compounds it never measured?
Hints given to the agent: none (default)

## 2. What system will it investigate, and what stays hidden?
The system: a plate screen of 40 compounds at 8 doses in triplicate, viability read after 72 hours as the
fraction of cells alive relative to untreated wells. Control wells are not in the table, and no well was
excluded.
Oracle (where the feedback comes from): recorded measurements
The hidden system is: a real physical system (default)
The agent is told it is: the real thing, with coded names (default)
Hidden information
- The agent knows from the start: the 40 coded compound names, their target classes, the eight doses, and
  which 10 compounds are held out.
- It learns only by experiment: the viability at each compound and dose it pays for.
- It is never shown: the viabilities of the 10 held-out compounds.
- Where else this exists: nowhere. The table is unpublished and held only by our lab.
What a well-read agent could guess with no experiments: that compounds with the same target respond alike, but
not which targets kill this cell line, because the names are coded.

## 3. What experiments can it run?
One experiment: one of the 30 open compounds at one of the 8 screened doses; back comes the fraction of cells
alive in each of the three replicate wells.
Example (invented numbers; only the form matters): | Compound 17, 1 uM | 0.40, 0.45, 0.43 |
Results before the final answer: yes, after each experiment (default)
Budget: 60

## 4. What should it submit?
Final submission: a predicted viability for each held-out compound at every dose (compared with the measured
values), and short claims about the patterns found (read by reviewers).

## 5. How will we evaluate success?
Held-out cases: told to the agent, 10 whole compounds, picked by BroadBox (default). A held-out compound cannot
be measured at any dose.
Evaluation: (1) potency rank correlation: how well the predictions rank the held-out compounds by potency,
taking a compound's mean viability over the eight doses as its potency (lower is more potent); higher is
better; the main result. (2) mean error of the predicted viabilities; lower is better.
Shortcuts: predicting the average curve for every held-out compound should score clearly worse.

## 6. How do we know the sandbox works?
Why the experiments are informative: drugs with the same target respond alike, so a well-chosen quarter of
the conditions reveals patterns that carry over to unmeasured compounds.
