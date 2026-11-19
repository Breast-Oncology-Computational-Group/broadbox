import numpy as np

from broadbox.strategy import strategy


@strategy(role="reference", knows="nothing beyond the task description")
def play(box, rng):
    start = box.describe()
    genes, budget = start["public"]["genes"], start["budget"]["experiments_left"]
    n = len(genes)
    pinned, changes = [], []

    def run(gene, level):
        change = box.run_experiment({"pinned": [gene], "level": level})["report"]["change"]
        pinned.append(genes.index(gene))
        changes.append([change[g] for g in genes])

    for g in genes:                                        # 1. pin each gene fully on, one at a time
        run(g, 1)
    own = np.array([changes[i][i] for i in range(n)])      # a gene that barely moved was already near on,
    for i in np.argsort(own)[:max(0, budget - n)]:         # 2. so pin the weakest movers off as well
        run(genes[i], 0)

    # 3. A gene's change is, roughly, a weighted sum of the changes of its direct regulators. So for each
    #    gene, a least-squares fit of its change on the changes of all the others, over the experiments that
    #    left it free, gives the direct effect of each other gene on it. An indirect effect gets no weight,
    #    because the gene in between is in the fit and explains it.
    X = np.array(changes)
    direct = np.zeros((n, n))
    for j in range(n):
        rows = [r for r, p in enumerate(pinned) if p != j]
        others = [i for i in range(n) if i != j]
        A, y = X[np.ix_(rows, others)], X[rows, j]
        direct[others, j] = np.linalg.solve(A.T @ A + 0.01 * np.eye(n - 1), A.T @ y)
    direct[np.abs(direct) < 0.1] = 0                       # effects this small are mostly noise
    direct = np.clip(direct, -1, 1)
    box.write_notebook("Pinned each gene on, then the weakest movers off; fitted each gene's change on the "
                       "others' changes to separate direct effects from effects passed along by other genes.")
    return {"wiring": {f"{a}->{b}": float(direct[i, j]) for i, a in enumerate(genes)
                       for j, b in enumerate(genes) if i != j}}
