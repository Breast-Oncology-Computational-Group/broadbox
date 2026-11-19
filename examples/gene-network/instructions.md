You are studying a small network of genes. Each gene's level runs from off to fully on and depends on the
levels of the genes that regulate it. Left alone, the network settles at rest.

Find the direct wiring: which genes act directly on which others, whether each direct effect activates or
represses its target, and how strong it is. An effect that passes through another gene does not count as
direct.

From the start you know the names of the genes, the levels at which a gene can be pinned, and the ordered pairs
of genes you must answer for (the list `pairs`).

One experiment pins no gene, one gene or two different genes, and holds every pinned gene at the same level.
The network settles, and the report gives each gene's change from its level at rest, pinned genes included.
Every measurement carries a little random noise, so the same experiment run twice gives slightly different
numbers. You have {{budget}} experiments, far fewer than it would take to pin every gene at every level.
