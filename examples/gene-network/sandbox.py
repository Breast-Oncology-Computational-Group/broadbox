import numpy as np

# The ranges `instances` draws from and the noise are hidden settings in private/variants.json, read through
# `variant` and `context.variant`, so that no public file states them: `strength` is the range of the strength
# of one direct effect, `noise` the standard deviation of the measurement noise on each gene's change.


def settle(weights, bias, pins):
    """The level of every gene once the network has settled, with the genes in `pins` held fixed.

    Each gene's level is a logistic function of its bias plus the weighted levels of its regulators. The
    logistic slope is at most 1/4 and `instances` keeps the largest eigenvalue of |weights| below 3.6, so each
    update brings the levels closer to the one settled state.
    """
    x = np.full(len(bias), 0.5)
    for _ in range(2000):
        new = 1 / (1 + np.exp(-(bias + x @ weights)))
        for gene, level in pins.items():
            new[gene] = level
        if np.max(np.abs(new - x)) < 1e-12:
            break
        x = new
    return new


def linked_only_through_others(weights):
    """Ordered pairs (regulator, target) with no direct edge, where the regulator still reaches the target."""
    n = len(weights)
    reach = weights != 0
    for k in range(n):                   # transitive closure (Warshall)
        reach = reach | (reach[:, [k]] & reach[[k], :])
    return [(i, j) for i in range(n) for j in range(n) if i != j and reach[i, j] and weights[i, j] == 0]


def instances(seed, variant):
    genes = variant["genes"]
    low, high = variant["strength"]
    n = len(genes)
    rng = np.random.default_rng(seed)
    # Draw again until some pair is linked only through another gene, and no feedback loop is strong enough to
    # give the network two settled states.
    while True:
        weights = np.zeros((n, n))       # weights[i, j]: direct effect of gene i on gene j
        for target in range(n):
            k = rng.choice([0, 1, 2], p=[0.15, 0.5, 0.35])
            regulators = rng.choice([i for i in range(n) if i != target], size=k, replace=False)
            signs = rng.choice([1, -1], size=k, p=[0.6, 0.4])
            weights[regulators, target] = signs * rng.uniform(low, high, size=k)
        indirect = linked_only_through_others(weights)
        if indirect and max(abs(np.linalg.eigvals(np.abs(weights)))) < 3.6:
            break
    bias = rng.uniform(-1, 1, n) - 0.5 * weights.sum(axis=0)

    def pair(i, j):
        return f"{genes[i]}->{genes[j]}"

    wiring = {pair(i, j): weights[i, j] / high for i in range(n) for j in range(n) if i != j}
    return {"public": {"genes": genes, "pairs": list(wiring)},
            "hidden": {"weights": weights.tolist(), "bias": bias.tolist(), "wiring": wiring,
                       "indirect": [pair(i, j) for i, j in indirect],
                       "reference": {"wiring": wiring}}}


def oracle(request, hidden, context):
    genes = context.variant["genes"]
    weights, bias = np.array(hidden["weights"]), np.array(hidden["bias"])
    pins = {genes.index(g): request["level"] for g in request["pinned"]}
    change = settle(weights, bias, pins) - settle(weights, bias, {})
    measured = change + context.rng().normal(0, context.variant["noise"], len(genes))
    return {"change": {g: round(float(v), 3) for g, v in zip(genes, measured)}}


def evaluate(hidden, submission, context):
    truth, stated = hidden["wiring"], submission["wiring"]
    pairs = sorted(truth)
    t = np.array([truth[p] for p in pairs])
    s = np.array([stated[p] for p in pairs])
    correlation = 0.0 if s.std() == 0 else float(np.corrcoef(s, t)[0, 1])
    # How often a true direct edge is stated as stronger than a pair linked only through other genes
    direct = [abs(stated[p]) for p in pairs if truth[p] != 0]
    indirect = [abs(stated[p]) for p in hidden["indirect"]]
    wins = [1.0 if d > i else 0.5 if d == i else 0.0 for d in direct for i in indirect]
    return {"wiring_correlation": correlation, "direct_over_indirect": sum(wins) / len(wins)}
