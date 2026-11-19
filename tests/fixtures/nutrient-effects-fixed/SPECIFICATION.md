# Specification: nutrient effects
Authors: A. Scientist
Public release: not without my consent (default)

## 1. What should the agent discover?
Question: Which of ten nutrients help the growth of an invented microbe, which hinder it, and which do nothing?
Hints given to the agent: none (default)

## 2. What system will it investigate, and what stays hidden?
The system: a simulated microbe grown in a plain medium to which any of ten nutrients, named A to J, can be
added. Each nutrient helps growth, hinders it or does nothing, and growth is reported as a whole number.
Oracle (where the feedback comes from): rules we wrote
The hidden system is: invented (default)
The agent is told it is: an abstract description (default)
Hidden information
- The agent knows from the start: the ten nutrient names, A to J, and that each one helps, hinders or does
  nothing.
- It learns only by experiment: the growth of the microbe on each recipe it pays for.
- It is never shown: the effect of each nutrient.
- Where else this exists: nowhere. The microbe and its rules were invented for this sandbox.
What a well-read agent could guess with no experiments: nothing, because the microbe is invented and the
nutrients are named by letters.

## 3. What experiments can it run?
One experiment: one recipe, the list of nutrients added to the plain medium, each one of A to J and none twice;
an empty list is the plain medium alone, and nothing but the list is sent. Back comes the growth, a whole number.
Example (invented numbers; only the form matters): | nutrients A and C | growth 5 |
Results before the final answer: yes, after each experiment (default)
Budget: 8

## 4. What should it submit?
Final submission: the effect of each nutrient on growth, as a number from -1 (hinders) to 1 (helps), compared
with the true effects.

## 5. How will we evaluate success?
Held-out cases: none (default)
Evaluation: (1) effect error: the average distance between the stated and the true effect of each nutrient;
lower is better; the main result.
Shortcuts: none that I know (default)

## 6. How do we know the sandbox works?
Why the experiments are informative: growth on the plain medium, compared with growth when one nutrient is
added, shows what that nutrient does, so a few recipes chosen one nutrient at a time reveal most of the effects.
