import numpy as np

# The class of each coded source, as the agent is told it.
CLASS = {"Source A": "fermentable sugar", "Source B": "sugar alcohol", "Source C": "fermentable sugar",
         "Source D": "non-fermentable", "Source E": "non-fermentable", "Source F": "fermentable sugar",
         "Source G": "non-fermentable", "Source H": "fermentable sugar", "Source I": "fermentable sugar",
         "Source J": "non-fermentable", "Source K": "fermentable sugar", "Source L": "sugar alcohol"}


def average_ranks(values):
    values = np.asarray(values, dtype=float)
    order = values.argsort()
    ranks = np.empty(len(values))
    ranks[order] = np.arange(len(values))
    for v in np.unique(values):
        tied = values == v
        ranks[tied] = ranks[tied].mean()
    return ranks


def spearman(a, b):
    ra, rb = average_ranks(a), average_ranks(b)
    if ra.std() == 0 or rb.std() == 0:
        return 0.0
    return float(np.corrcoef(ra, rb)[0, 1])


def evaluate(hidden, submission, context):
    truth = hidden["reference"]["predictions"]
    stated = submission["predictions"]
    groups = {}
    for case in hidden["held_out"]["held_out_37C"]:
        source, salt = case["input"]["carbon_source"], case["input"]["NaCl_M"]
        groups.setdefault((CLASS[source], salt), []).append((truth[case["id"]], stated[case["id"]]))
    # Each class at each salt level is ranked on its own; larger groups weigh more.
    scores = [spearman([t for t, _ in pairs], [s for _, s in pairs]) for pairs in groups.values()]
    sizes = [len(pairs) for pairs in groups.values()]
    errors = [abs(t - s) for pairs in groups.values() for t, s in pairs]
    return {"within_class_rank_correlation_at_37C": float(np.average(scores, weights=sizes)),
            "mean_abs_error": float(np.mean(errors))}
