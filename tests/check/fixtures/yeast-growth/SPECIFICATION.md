# Specification: Y7 growth screen
Authors: Lena Brandt
Public release: not without my consent (default)

## 1. What should the agent discover?
Question: Work out how Y7's growth rate depends on carbon source, temperature and salt, using only a limited
number of measurements at 25 to 34 °C, and then predict the growth rate of every carbon source at 37 °C, at every
salt level. (drafted by the assistant, confirmed)
Hints given to the agent: none (default)

## 2. What system will it investigate, and what stays hidden?
The system: a plate-reader growth screen of the industrial yeast isolate Y7 on 12 carbon sources in three
classes (fermentable sugar, non-fermentable, sugar alcohol), at 4 temperatures (25, 30, 34, 37 °C) and 3 salt
levels (0, 0.4, 0.8 M NaCl), in triplicate. The reader software took the maximum growth rate (per hour) from
each OD curve and subtracted the blank-well background. The blank (medium-only) control wells are not in the
table, and 3 conditions, all three replicates of each, were excluded as contaminated. (drafted by the
assistant, confirmed)
Oracle (where the feedback comes from): recorded measurements
The hidden system is: a real physical system (default)
The agent is told it is: the real thing, with coded names (default)
Hidden information
- The agent knows from the start: that this is a growth screen of a yeast isolate; the 12 coded carbon sources
  and the class of each; the 4 temperatures and 3 salt levels; and that every source at 37 °C is held out.
- It learns only by experiment: the growth rate in each of the three replicate wells, for any carbon source at
  25, 30 or 34 °C and any salt level it pays for.
- It is never shown: the growth rates at 37 °C, or the real names of any source.
- Where else this exists: nowhere. The data are unpublished, nobody else has them, and the strain is not public.
What a well-read agent could guess with no experiments: that fermentable sugars support faster growth than
non-fermentable sources, and that heat and salt slow growth, non-fermentable growth more so at high
temperature; but not by how much for this isolate, or how each coded source responds to heat and salt.
(drafted by the assistant, confirmed)

## 3. What experiments can it run?
One experiment: one of the 12 carbon sources at 25, 30 or 34 °C and one of the 3 salt levels; back comes the
maximum growth rate (per hour) in each of the three replicate wells. A request at 37 °C, or for a condition that
was excluded as contaminated, is refused at no charge. (drafted by the
assistant, confirmed)
Example (invented numbers; only the form matters): | Source D, 30 °C, 0.4 M NaCl | 0.21, 0.23, 0.22 per hour |
Results before the final answer: yes, after each experiment (default)
Budget: not sure

## 4. What should it submit?
Final submission: a predicted growth rate for every carbon source at 37 °C at each salt level (compared with
the measured values), and short claims about the patterns found (read by reviewers). (drafted by
the assistant, confirmed)

## 5. How will we evaluate success?
Held-out cases: told to the agent, every carbon source at 37 °C at each salt level (35 cases; one was
contaminated), listed by me. Holding out 37 °C was my decision, so that predicting needs Y7's own responses to
heat and salt. (drafted by the assistant, confirmed)
Evaluation: (1) ranking within each class at 37 °C: for each class at each salt level, how well the
predictions order that class's sources by growth rate (the mean of the three replicates), averaged over classes
and salt levels, larger classes weighing more; higher is better; the main result. (2) mean error of the
predicted growth rates over every source and salt level at 37 °C; lower is better. (drafted by the assistant, confirmed)
Shortcuts: the textbook order (sugars above sugar alcohols above non-fermentables, with no experiments) and
predicting each source as its class's average at 34 °C should both score clearly worse. (drafted by the
assistant, confirmed)

## 6. How do we know the sandbox works?
Why the experiments are informative: carbon sources in the same class tend to behave alike, with exceptions.
So measuring a spread of conditions, across classes, temperatures and salt levels, should teach the agent the
patterns well enough to predict how each source grows at 37 °C. It should also check whether any source
behaves unlike its class. (drafted by the assistant, confirmed)
