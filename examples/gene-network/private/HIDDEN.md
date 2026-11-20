# Hidden notes: gene network
The hidden mechanism, in words: a gene's level is a logistic function of its own bias plus a weighted sum of the
levels of its direct regulators. Each gene has no regulator, one or two, chosen at random for each hidden
network from its seed. Each weight has a strength between 3 and 7 and activates its target with probability
0.6, otherwise it represses it. A network with a strong feedback loop is drawn again, which keeps one settled
state; so most networks are cascades with no loop, and a few have one weak loop. Every network has at least one
pair of genes linked only through another gene. Pinned genes are held at the requested level, the others
settle, and the report is each gene's change from rest plus independent noise with a standard deviation of
0.05. The true answer for a pair is its weight divided by 7, and 0 where there is no direct effect. All of
this is `instances` and `oracle` in `sandbox.py`; the strength range (3 to 7) and the noise (0.05) are hidden
settings in `private/variants.json`, so no public file states them.
What the system really is: nothing real. The genes, their names and the rule were invented for this sandbox.
