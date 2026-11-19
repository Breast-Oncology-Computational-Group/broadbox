# Specification: buffer design for enzyme stability
Authors: A. Scientist
Public release: not without my consent (default)

## 1. What should the agent discover?
Question: Which buffer recipes keep this enzyme most stable? The agent designs a panel of eight different
recipes for the lab to adopt, aiming at the highest melting temperature that the lab's model predicts.
Hints given to the agent: none (default)

## 2. What system will it investigate, and what stays hidden?
The system: a small predictive model of one enzyme's stability. The lab measured the enzyme's melting
temperature by thermal shift in 2,000 different buffers, in two replicate wells each. The melting temperature
is the temperature at which half of the enzyme has unfolded, so a higher one means a more stable enzyme. From
1,600 of those buffers the lab fitted a model that predicts the melting temperature of a recipe from four
choices: pH, sodium chloride, glycerol and one additive. The other 400 buffers were used only to measure its
accuracy. In this starter example the enzyme, the measurements and the model are invented, so that the example
runs without real data.
Oracle (where the feedback comes from): a predictive model
The hidden system is: invented, modelled on a real field
The agent is told it is: the real thing, with coded names (default)
Hidden information
- The agent knows from the start: the allowed values of each of the four choices, with the additives named
  only by code, and that a recipe is scored by the model's predicted melting temperature.
- It learns only by experiment (one_shot): nothing. There are no experiments.
- It learns only by experiment (with_feedback): the model's predicted melting temperature of each recipe in a
  panel it pays for, with noise like that between two replicate wells.
- It is never shown: the model, the lab's measurements, and what each coded additive is.
- Where else this exists: published. The model is invented for this starter example, and the script that makes
  it is public in the BroadBox starter repository.
What a well-read agent could guess with no experiments: that a pH near neutral, moderate salt and some glycerol
often stabilise an enzyme, but not the best pH for this enzyme or what the coded additives do.

## 3. What experiments can it run?
One experiment: a panel of eight different buffer recipes. Each recipe takes one value for each of four
choices: pH (5.0 to 9.0 in steps of 0.5), sodium chloride (0, 25, 50, 100, 150, 250 or 500 mM), glycerol (0,
2, 5, 10, 15 or 20 percent) and one additive (none, or Additive A to Additive G). A panel with more or fewer
than eight recipes, a recipe given twice, a value that is not on its list, a missing choice or anything else
added is refused at no charge. Back come the model's predicted melting temperature of each recipe in degrees
Celsius, the panel's mean and its best. In an experiment each prediction carries noise like that between two
replicate wells, and a second reading of a recipe gets new noise. In one_shot the agent runs no experiment and
hands in one panel in this form.
Example (invented numbers; only the form matters): | pH 7.0, 100 mM sodium chloride and 10 percent glycerol, with each of the eight additive choices | 51.2, 52.9, 50.4, 49.8, 51.6, 50.9, 48.7, 50.1; mean 50.7; best 52.9 |
Results before the final answer (one_shot): no
Results before the final answer (with_feedback): yes, after each experiment
Budget (one_shot): 0
Budget (with_feedback): 5

## 4. What should it submit?
Final submission: one panel of eight different recipes for the lab to adopt, in the same form as an
experiment. The model predicts the melting temperature of each recipe once more, without noise, and that report
is the evaluation.

## 5. How will we evaluate success?
Held-out cases: none (default)
Evaluation: (1) mean melting temperature: the mean of the model's predicted melting temperatures of the eight
recipes, in degrees Celsius; higher is better; the main result. (2) best melting temperature: the highest
predicted melting temperature in the panel; higher is better. Both numbers are the model's own predictions, so
they measure agreement with the lab's model. They are not measurements of stability. In with_feedback the
experiments ask the same model that scores the final design, with noise added. A random valid design scores
about 51.6 on the main result, and one in twenty scores above 53.8, because a recipe drawn at random usually
has a poor pH, too much or too little salt, or a harmful additive. The best-known design scores 62.5.
Shortcuts: a textbook buffer (pH 7.5, 150 mM sodium chloride, 10 percent glycerol and no additive) with seven
small variations of it should score clearly below a design built from experiments.

## 6. How do we know the sandbox works?
Why the experiments are informative (one_shot): this version has no experiments, so it does not test learning
from experiments, and its results are labelled "design without sandbox feedback". The model's report on the
design is still informative: the predicted melting temperatures of valid recipes span more than 25 degrees,
so the report shows how well the agent's reasoning chose buffers.
Why the experiments are informative (with_feedback): each panel shows how the predicted melting temperature
moves when a choice changes. Changing one choice at a time from a middle recipe finds a good value for each
choice. Testing choices together can also show where two choices interact, which changing one at a time
misses.
