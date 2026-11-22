"""The replay kit's menu of measures (5.7, 5.8).

Rank measures use average ranks and are computed in whole numbers (twice the rank), so a perfect ranking gives
exactly 1.0. They return 0 when every predicted or every true number is the same ("no ranking").
"""

from __future__ import annotations

import math

MEASURES = ("rank_correlation", "kendall_tau_b", "mean_abs_error", "rmse", "top_k_overlap")
# The values each measure can take, as (lowest, highest), None where there is no bound. `per` and `within` keep
# the same range. The review sheet states it for a result the kit scores.
RANGES = {"rank_correlation": (-1, 1), "kendall_tau_b": (-1, 1), "mean_abs_error": (0, None), "rmse": (0, None),
          "top_k_overlap": (0, 1)}


def _doubled_ranks(values) -> list[int]:
    """Twice the average rank of each value (ties share the mean of their places), as whole numbers."""
    order = sorted(range(len(values)), key=lambda i: values[i])
    ranks = [0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        doubled = (i + 1) + (j + 1)  # twice the mean of places i+1 .. j+1
        for t in range(i, j + 1):
            ranks[order[t]] = doubled
        i = j + 1
    return ranks


def _constant(values) -> bool:
    return all(v == values[0] for v in values)


def rank_correlation(predicted, truth) -> float:
    """Spearman's rank correlation with average ranks; 0 when either side is constant."""
    if len(predicted) < 2 or _constant(predicted) or _constant(truth):
        return 0.0
    a, b = _doubled_ranks(predicted), _doubled_ranks(truth)
    n = len(a)
    sab = n * sum(x * y for x, y in zip(a, b)) - sum(a) * sum(b)
    saa = n * sum(x * x for x in a) - sum(a) ** 2
    sbb = n * sum(y * y for y in b) - sum(b) ** 2
    if sab == saa == sbb:
        return 1.0
    return max(-1.0, min(1.0, sab / math.sqrt(saa * sbb)))


def kendall_tau_b(predicted, truth) -> float:
    """Kendall's tau-b; 0 when either side is constant."""
    if len(predicted) < 2 or _constant(predicted) or _constant(truth):
        return 0.0
    concordant = discordant = ties_p = ties_t = 0
    n = len(predicted)
    for i in range(n):
        for j in range(i + 1, n):
            dp = (predicted[i] > predicted[j]) - (predicted[i] < predicted[j])
            dt = (truth[i] > truth[j]) - (truth[i] < truth[j])
            if dp == 0 and dt == 0:
                continue
            if dp == 0:
                ties_p += 1
            elif dt == 0:
                ties_t += 1
            elif dp == dt:
                concordant += 1
            else:
                discordant += 1
    denom = math.sqrt((concordant + discordant + ties_p) * (concordant + discordant + ties_t))
    return (concordant - discordant) / denom if denom else 0.0


def mean_abs_error(predicted, truth) -> float:
    return sum(abs(p - t) for p, t in zip(predicted, truth)) / len(predicted)


def rmse(predicted, truth) -> float:
    return math.sqrt(sum((p - t) ** 2 for p, t in zip(predicted, truth)) / len(predicted))


def _top_shares(values, k: int) -> list[float]:
    """Each item's share of the top k (largest values first); items tied across the k-th place share equally."""
    order = sorted(values, reverse=True)
    kth = order[k - 1]
    above = sum(1 for v in values if v > kth)
    tied = sum(1 for v in values if v == kth)
    share = (k - above) / tied
    return [1.0 if v > kth else share if v == kth else 0.0 for v in values]


def top_k_overlap(predicted, truth, k: int) -> float:
    """The share of the true top k (largest values) that the predicted top k holds."""
    k = min(int(k), len(predicted))
    if k <= 0:
        return 0.0
    sp, st = _top_shares(predicted, k), _top_shares(truth, k)
    return sum(a * b for a, b in zip(sp, st)) / k


def compute(measure: str, predicted, truth, k=None) -> float:
    if measure == "rank_correlation":
        return rank_correlation(predicted, truth)
    if measure == "kendall_tau_b":
        return kendall_tau_b(predicted, truth)
    if measure == "mean_abs_error":
        return mean_abs_error(predicted, truth)
    if measure == "rmse":
        return rmse(predicted, truth)
    if measure == "top_k_overlap":
        return top_k_overlap(predicted, truth, k)
    raise ValueError(f"unknown measure {measure!r}")
