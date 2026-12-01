"""Scoring for the held-out samples: predicted versus measured panel expression."""

import statistics

from broadbox import not_comparable


def _spearman(pairs):
    def ranks(values):
        order = sorted(range(len(values)), key=lambda i: values[i])
        out = [0.0] * len(values)
        i = 0
        while i < len(order):
            j = i
            while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
                j += 1
            for k in range(i, j + 1):
                out[order[k]] = (i + j) / 2 + 1
            i = j + 1
        return out

    rp, rt = ranks([p for p, _ in pairs]), ranks([t for _, t in pairs])
    mp, mt = statistics.mean(rp), statistics.mean(rt)
    num = sum((a - mp) * (b - mt) for a, b in zip(rp, rt))
    den = (sum((a - mp) ** 2 for a in rp) * sum((b - mt) ** 2 for b in rt)) ** 0.5
    return num / den if den else None


def evaluate(hidden, submission, context):
    cases = (hidden.get("held_out") or {}).get("held_out_samples") or []
    answer = (submission or {}).get("predictions") or {}
    errors, by_gene = [], {}
    for case in cases:
        preds = answer.get(case.get("id")) or {}
        for gene, reps in (case.get("truth") or {}).items():
            pred = preds.get(gene)
            if pred is None:
                continue
            errors.append(abs(float(pred) - statistics.mean(reps)))
            by_gene.setdefault(gene, []).append((float(pred), statistics.mean(reps)))
    if not errors:
        reason = "the answer holds no prediction for any held-out sample and gene"
        return {"expression_error": not_comparable(reason),
                "patient_ordering": not_comparable(reason)}
    out = {"expression_error": statistics.mean(errors)}
    rhos = [r for r in (_spearman(pairs) for pairs in by_gene.values()) if r is not None]
    if rhos:
        out["patient_ordering"] = statistics.mean(rhos)
    else:
        out["patient_ordering"] = not_comparable("every held-out patient is predicted the same value")
    return out
