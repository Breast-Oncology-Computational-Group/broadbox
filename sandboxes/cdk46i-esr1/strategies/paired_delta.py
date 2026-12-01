"""A sensible approach: a held-out patient's baseline plus the mean on-treatment
change seen in patients of the same group."""

import statistics

from broadbox.strategy import strategy

LATER = {"progression", "surgery"}


def _val(report, gene):
    v = report.get(gene)
    return v[0] if isinstance(v, list) else v


@strategy(role="reference", knows="a patient's baseline plus the mean change of similar patients")
def play(box, rng):
    public = box.describe()["public"]
    genes = public["genes"]
    groups = public.get("group") or {}
    conditions = {(c["patient"], c["timepoint"]) for c in public["measured_conditions"]}
    held = public["held_out_samples"]
    held_patients = {c["input"]["patient"] for c in held}
    later_of = {p: tp for p, tp in conditions if tp in LATER}
    treated_paired = sorted(
        p for p in later_of
        if p not in held_patients and "palbociclib" in groups.get(p, ""))

    budget = box.describe()["budget"]["experiments_left"]
    wanted = [(c["input"]["patient"], "pre-treatment") for c in held]
    for p in treated_paired:
        wanted += [(p, "pre-treatment"), (p, later_of[p])]
    reports = {}
    for p, tp in wanted:
        if len(reports) >= budget:
            break
        if (p, tp) in conditions:
            reports[(p, tp)] = box.run_experiment({"patient": p, "timepoint": tp})["report"]

    deltas = {}
    for p in treated_paired:
        if (p, "pre-treatment") in reports and (p, later_of[p]) in reports:
            for g in genes:
                d = _val(reports[(p, later_of[p])], g) - _val(reports[(p, "pre-treatment")], g)
                deltas.setdefault(groups.get(p, ""), {}).setdefault(g, []).append(d)
                deltas.setdefault("*", {}).setdefault(g, []).append(d)
    delta_mean = {k: {g: statistics.mean(v) for g, v in gs.items()} for k, gs in deltas.items()}

    predictions = {}
    for c in held:
        pid, tp = c["input"]["patient"], c["input"]["timepoint"]
        base = reports.get((pid, "pre-treatment"))
        grp = groups.get(pid, "")
        row = {}
        for g in genes:
            start = _val(base, g) if base else 8.0
            d = delta_mean.get(grp, {}).get(g, delta_mean.get("*", {}).get(g, 0.0))
            row[g] = min(17.0, max(0.0, start + d))
        predictions[c["id"]] = row
    return {"predictions": predictions,
            "claims": "Each held-out sample is predicted as that patient's baseline plus the mean "
                      "on-treatment change measured in treated patients of the same group."}
