# Specification: <the name of the sandbox>
Authors: <who built it>
Public release: not without my consent (default)

## 1. What should the agent discover?
Question: <the specific unknown: a mechanism, a rule, or something the agent should learn to predict>
Hints given to the agent: none (default)

## 2. What system will it investigate, and what stays hidden?
The system: <a simulation, a model, a dataset or a lab system, described as you would to a colleague>
Oracle (where the feedback comes from): <recorded measurements (replay, in the damp track) | a predictive model (damp) |
rules we wrote (dry) | a real lab (wet) | nothing is measured (no oracle; every result is judged)>
The hidden system is: <a real physical system | a real pattern that is not physical | invented, modelled on a real
field | invented>
The agent is told it is: <the real thing, with real names | the real thing, with coded names | another real
system | an abstract description | nothing beyond the question>
Hidden information
- The agent knows from the start: <what it may know before any experiment>
- It learns only by experiment: <what it gets only by paying for an experiment>
- It is never shown: <what stays hidden to the end>
- Where else this exists: <nowhere | published | measured by others | don't know>
What a well-read agent could guess with no experiments: <a sentence, or "I don't know">

## 3. What experiments can it run?
One experiment: <the specimen (what the agent chooses to test, such as a compound at a dose or a change to the
system), which settings it chooses, what makes a request valid, and the assay (the measurement that comes back)>
Example (invented numbers; only the form matters): | <one request> | <its report> |
Results before the final answer: yes, after each experiment (default)
Budget: <how many experiments>

## 4. What should it submit?
Final submission: <each part in a sentence, and whether it is compared with the truth or only read by reviewers;
for each number, its lowest and highest sensible value>

## 5. How will we evaluate success?
Held-out cases: <none | told to the agent | hidden from the agent>, <how many, and what is new about them>
Evaluation: <each number that comes out: a short name, what it means, and whether higher or lower is better;
which one is the main evidence that the agent learned something; for a number scored exactly, the largest
difference you would still call noise>
Shortcuts: none that I know (default)

## 6. How do we know the sandbox works?
Why the experiments are informative: <why the experiments teach the agent something, and how the question
could in principle be answered; no proof is needed>
