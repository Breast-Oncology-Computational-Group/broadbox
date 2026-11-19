# Specification: gene network
Authors: A. Scientist
Public release: not without my consent (default)

## 1. What should the agent discover?
Question: Which genes of a small invented network act directly on which others, whether each direct effect
activates or represses its target, and how strong it is? An effect that passes through another gene does not
count as direct.
Hints given to the agent: none (default)

## 2. What system will it investigate, and what stays hidden?
The system: a simulated network of genes named G1 to G6 in the small version and G1 to G9 in the large one.
Each gene's level runs from 0 (off) to 1 (fully on) and depends on the levels of the genes that regulate it.
Left alone, the network settles at rest. Every measurement carries a little random noise, so the same
experiment run twice gives slightly different numbers.
Oracle (where the feedback comes from): rules we wrote
The hidden system is: invented (default)
The agent is told it is: an abstract description (default)
Hidden information
- The agent knows from the start: the names of the genes, the levels at which a gene can be pinned, and the
  ordered pairs of genes it must answer for.
- It learns only by experiment: how much each gene's level changes from rest when it pins genes.
- It is never shown: the wiring, the level of any gene at rest, or the rule that sets a gene's level.
- Where else this exists: nowhere. The network and its rules were invented for this sandbox, and each hidden
  network is drawn from a seed.
What a well-read agent could guess with no experiments: nothing about one network, because it is invented and
its genes are named by numbers; it could guess that each gene has few direct regulators.

## 3. What experiments can it run?
One experiment: the agent pins no gene, one gene or two different genes, and holds every pinned gene at the
same level, which is 0 (off), 0.5 (half on) or 1 (fully on). The network settles, and back comes each gene's
change from its level at rest, with a little noise. A request with an unknown gene, more than two genes, a gene
named twice, another level or anything else added is refused at no charge.
Example (invented numbers; only the form matters): | G2 pinned at level 0 | G1 0.03, G2 -0.58, G3 0.31, G4 -0.02, G5 0.17, G6 0.01 |
Results before the final answer: yes, after each experiment (default)
Budget (small): 8
Budget (large): 12

## 4. What should it submit?
Final submission: for every ordered pair of genes, a number from -1 to 1 that says how strongly the first gene
directly activates (positive) or represses (negative) the second, with 0 for no direct effect; compared with
the true wiring.

## 5. How will we evaluate success?
Held-out cases: none (default)
Evaluation: (1) wiring correlation: the correlation between the stated and the true direct effects over every
ordered pair of genes, so only signs and relative strengths count; higher is better; the main result.
(2) direct over indirect: how often a true direct effect is stated as stronger than an effect that passes only
through other genes, where 0.5 means no separation; higher is better.
Shortcuts: reading every gene that moved when another gene was pinned as a direct target of that gene should
score clearly worse, because an effect passed along a chain of genes looks like a direct one.

## 6. How do we know the sandbox works?
Why the experiments are informative: pinning a gene moves its direct targets and, through them, the genes they
regulate. When each gene is pinned in turn, a change that is fully explained by the change of a gene in between
is indirect, so comparing the changes across experiments separates direct effects from passed-along ones.
