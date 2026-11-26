# Specification: decay predictor
Authors: A. Scientist
Public release: not without my consent (default)

## 1. What should the agent discover?
Question: How does an invented signal fall after a pulse, well enough to predict the readings of experiments the
agent has never seen?
Hints given to the agent: none (default)

## 2. What system will it investigate, and what stays hidden?
The system: a simulated signal that starts with a pulse of a chosen size and then falls over time. Each reading
of the signal carries a little noise.
Oracle (where the feedback comes from): rules we wrote
The hidden system is: invented, modelled on a real field
The agent is told it is: an abstract description (default)
Hidden information
- The agent knows from the start: the four pulse sizes it may choose and the nine times at which the signal can
  be read.
- It learns only by experiment: noisy readings of the signal at up to five times after a pulse it chooses.
- It is never shown: the rule by which the signal falls, how fast it falls, and the five experiments its
  program is scored on.
- Where else this exists: nowhere. The signal and its rule were invented for this sandbox.
What a well-read agent could guess with no experiments: that the signal probably falls exponentially, but not
how fast.

## 3. What experiments can it run?
One experiment: one pulse size (0.5, 1, 2 or 4) and one to five different times, from 0 to 8 seconds, at which
to read the signal. Back comes one noisy reading at each requested time, in order.
Example (invented numbers; only the form matters): | pulse size 1, read at 0, 1 and 2 seconds | readings 1.02, 0.71 and 0.48 |
Results before the final answer: yes, after each experiment (default)
Budget: 20

## 4. What should it submit?
Final submission: a Python program in the folder submission/predictor/, whose function predict in predictor.py
takes the pulse size and the times of one experiment and returns eight possible outcomes of it, one row per
outcome and one column per requested time. After the run BroadBox runs the program on hidden experiments, and
its predictions are compared with the stored readings.

## 5. How will we evaluate success?
Held-out cases: hidden from the agent, 5 experiments, each a combination of pulse size and times that the
program is scored on without having seen it
Evaluation: (1) error: the mean absolute difference between the mean of the predicted outcomes and the stored
reading, over every time of every hidden experiment; lower is better; the main result.
Shortcuts: none that I know (default)

## 6. How do we know the sandbox works?
Why the experiments are informative: readings of one pulse at several times show how fast the signal falls, and
pulses of different sizes show that it falls in proportion to the pulse, so twenty experiments are enough to fit
the rule and predict an experiment the agent has not run.
