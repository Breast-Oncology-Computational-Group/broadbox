"""Write the invented plate screen of the recorded-measurements starter example.

The table is synthetic: 40 coded compounds in 6 coded target classes, 8 doses, 3 replicate wells, viability
after 72 hours. Compounds in one class share a Hill dose-response curve, with modest compound-to-compound
variation and well-to-well noise. The output is deterministic from SEED.

    uv run python maintainers/make_drug_response_table.py              # write private/viability.csv
    uv run python maintainers/make_drug_response_table.py --check      # simulate the two gates, no framework
    uv run python maintainers/make_drug_response_table.py --example-submission "Compound 02,Compound 05,..."

`--example-submission` rewrites examples/submission.json keyed by the ten held-out compounds BroadBox drew
(the review sheet of `broadbox check` lists them). Its numbers are invented and never read from the table.
"""

import argparse
import csv
import hashlib
import json
import sys
from pathlib import Path

import numpy as np

SEED = 20261118
EXAMPLE_DIR = Path(__file__).resolve().parent.parent / "examples" / "recorded-measurements"
TABLE = EXAMPLE_DIR / "private" / "viability.csv"
SUBMISSION = EXAMPLE_DIR / "examples" / "submission.json"

DOSES = ["0.01", "0.03", "0.1", "0.3", "1", "3", "10", "30"]  # micromolar, shortest decimal form (5.8)
DOSE_UM = np.array([float(d) for d in DOSES])
WELLS = ["1", "2", "3"]
N_COMPOUNDS = 40
N_HELD_OUT = 10
BUDGET = 60
EXAMPLE_COMPOUND = "Compound 17"  # named in the example request, so the pick never takes it (5.6)
RANGE = (0.0, 1.5)  # the declared range of the predictions field

# class: (members, log10 IC50 in uM, maximum effect, Hill slope)
# Classes B, C and D reach a similar mean viability by different routes (partial effect at low dose, full
# effect at mid dose), so the class curves differ more in shape than in potency.
CLASSES = {
    "Class A": (8, -0.8, 0.95, 2.0),
    "Class B": (7, -2.0, 0.50, 0.9),
    "Class C": (6, 0.0, 0.95, 2.5),
    "Class D": (9, -1.5, 0.45, 1.0),
    "Class E": (5, 1.8, 0.12, 1.0),
    "Class F": (5, 0.5, 0.80, 3.0),
}
SD_LOG_IC50 = 0.50
SD_EMAX = 0.10
SD_LOG_HILL = 0.15
WELL_SD_ABS = 0.012
WELL_SD_REL = 0.035
MAX_EFFECT = 0.97


def build(seed=SEED):
    rng = np.random.default_rng(seed)
    labels = [c for c, (n, *_) in CLASSES.items() for _ in range(n)]
    assert len(labels) == N_COMPOUNDS
    labels = [labels[i] for i in rng.permutation(N_COMPOUNDS)]
    names = [f"Compound {i:02d}" for i in range(1, N_COMPOUNDS + 1)]
    group = dict(zip(names, labels))
    wells = {}
    for name in names:
        _, mu, emax, hill = CLASSES[group[name]]
        ic50 = 10 ** rng.normal(mu, SD_LOG_IC50)
        e = float(np.clip(rng.normal(emax, SD_EMAX), 0.0, MAX_EFFECT))
        h = hill * np.exp(rng.normal(0.0, SD_LOG_HILL))
        curve = 1.0 - e * DOSE_UM**h / (ic50**h + DOSE_UM**h)
        noise = rng.normal(0.0, 1.0, size=(len(DOSES), len(WELLS)))
        sd = WELL_SD_ABS + WELL_SD_REL * curve[:, None]
        wells[name] = np.round(np.clip(curve[:, None] + sd * noise, 0.0, None), 3)
    return names, group, wells


def write_table(names, group, wells):
    TABLE.parent.mkdir(parents=True, exist_ok=True)
    with TABLE.open("w", newline="") as f:
        out = csv.writer(f, lineterminator="\n")
        out.writerow(["compound", "dose", "well", "viability", "target_class"])
        for name in names:
            for i, dose in enumerate(DOSES):
                for j, well in enumerate(WELLS):
                    out.writerow([name, dose, well, f"{wells[name][i, j]:.3f}", group[name]])


def stratified_pick(names, group, n, rng, exclude=(EXAMPLE_COMPOUND,)):
    """Proportional allocation by largest remainder, ties broken at random, members drawn at random.

    The kit's own pick (5.6, 9.3) is BroadBox's; this stands in for it in the self-check only."""
    pool = [c for c in names if c not in exclude]
    classes = sorted({group[c] for c in pool})
    members = {k: [c for c in pool if group[c] == k] for k in classes}
    quota = {k: n * len(members[k]) / len(pool) for k in classes}
    take = {k: int(quota[k]) for k in classes}
    order = sorted(classes, key=lambda k: (-(quota[k] - take[k]), rng.random()))
    for k in order[: n - sum(take.values())]:
        take[k] += 1
    picked = []
    for k in classes:
        picked += list(rng.choice(members[k], size=take[k], replace=False))
    return sorted(picked)


def spearman(x, y):
    """Spearman's rank correlation with average ranks; 0 when either side is constant (5.8)."""
    x, y = np.asarray(x, float), np.asarray(y, float)
    if np.all(x == x[0]) or np.all(y == y[0]):
        return 0.0

    def ranks(v):
        order = np.argsort(v, kind="mergesort")
        r = np.empty(len(v))
        r[order] = np.arange(1, len(v) + 1)
        for value in np.unique(v):
            tied = v == value
            r[tied] = r[tied].mean()
        return r

    return float(np.corrcoef(ranks(x), ranks(y))[0, 1])


def score(pred, truth):
    """Both declared results. `pred` and `truth` are (compounds x doses) arrays over the held-out set.

    potency_rank_correlation uses per: compound, so each side is first averaged over the doses (5.7, 5.8);
    mean_abs_error compares every case, one per compound and dose."""
    return spearman(pred.mean(axis=1), truth.mean(axis=1)), float(np.mean(np.abs(pred - truth)))


def group_and_global_mean(reads, held, group):
    """The kit's two strategies applied to a set of reads (5.8): group_mean and global_mean."""
    by_dose = {i: [] for i in range(len(DOSES))}
    by_group_dose, by_group = {}, {}
    for (c, i), value in reads.items():
        by_dose[i].append(value)
        by_group_dose.setdefault((group[c], i), []).append(value)
        by_group.setdefault(group[c], []).append(value)
    overall = np.mean(list(reads.values()))
    global_curve = np.array([np.mean(by_dose[i]) if by_dose[i] else overall for i in range(len(DOSES))])
    group_pred = []
    for c in held:
        k = group[c]
        if k not in by_group:
            group_pred.append(global_curve)
            continue
        group_pred.append(np.array([np.mean(by_group_dose[(k, i)]) if (k, i) in by_group_dose
                                    else np.mean(by_group[k]) for i in range(len(DOSES))]))
    return np.array(group_pred), np.tile(global_curve, (len(held), 1))


def even_reads(open_compounds):
    """Reads spread evenly: two doses per open compound, the doses rotating so each is read equally often."""
    cells, k = [], 0
    for c in open_compounds:
        for _ in range(BUDGET // len(open_compounds)):
            cells.append((c, k % len(DOSES)))
            k += 3
    return cells


def self_check(n_picks=200, n_random=100):
    names, group, wells = build()
    truth_all = {c: wells[c].mean(axis=1) for c in names}
    rng = np.random.default_rng(SEED + 1)
    rows = {}

    def add(label, rank, mae):
        rows.setdefault(label, ([], []))
        rows[label][0].append(rank)
        rows[label][1].append(mae)

    above = {"group_mean (random reads)": 0, "group_mean (even reads)": 0}
    wins = {"rank_vs_global": 0, "rank_vs_every_uninformed": 0, "mae_vs_global": 0, "mae_vs_prior_mean": 0}
    for _ in range(n_picks):
        held = stratified_pick(names, group, N_HELD_OUT, rng)
        open_compounds = [c for c in names if c not in held]
        assert all(sum(group[c] == k for c in open_compounds) >= 2 for k in CLASSES)
        truth = np.array([truth_all[c] for c in held])
        cells = [(c, i) for c in open_compounds for i in range(len(DOSES))]
        chosen = rng.choice(len(cells), size=BUDGET, replace=False)
        reads = {cells[j]: truth_all[cells[j][0]][cells[j][1]] for j in chosen}
        grp, glob = group_and_global_mean(reads, held, group)
        even = {cell: truth_all[cell[0]][cell[1]] for cell in even_reads(open_compounds)}
        grp_even, _ = group_and_global_mean(even, held, group)
        every = {cell: truth_all[cell[0]][cell[1]] for cell in cells}
        grp_every, _ = group_and_global_mean(every, held, group)

        scores = {
            "(a) group_mean, 60 random open reads": score(grp, truth),
            "(a') group_mean, 60 reads spread evenly": score(grp_even, truth),
            "(e) class mean from all 240 open conditions": score(grp_every, truth),
            "(b) global_mean, same 60 reads": score(glob, truth),
            "(c) reference: mean of the 3 wells": score(truth, truth),
            "(d) all zeros": score(np.zeros_like(truth), truth),
            "(d) constant 0.5": score(np.full_like(truth, 0.5), truth),
            "(d) prior mean (median of the true values)": score(np.full_like(truth, np.median(truth)), truth),
        }
        ceiling = [score(np.array([wells[c][:, w] for c in held]),
                         np.array([np.delete(wells[c], w, axis=1).mean(axis=1) for c in held]))
                   for w in range(len(WELLS))]
        scores["ceiling: one well against the other two"] = tuple(np.mean(ceiling, axis=0))
        uniform = [score(rng.uniform(*RANGE, size=truth.shape), truth) for _ in range(n_random)]
        permuted = [score(rng.permutation(truth.ravel()).reshape(truth.shape), truth) for _ in range(n_random)]
        for label, (r, m) in scores.items():
            add(label, r, m)
        for r, m in uniform:
            add("(d) uniform random in [0, 1.5] (all draws)", r, m)
        for r, m in permuted:
            add("(d) true values permuted (all draws)", r, m)

        p95 = max(np.percentile([u[0] for u in uniform], 95), np.percentile([p[0] for p in permuted], 95))
        fixed_best = max(scores[k][0] for k in scores if k.startswith("(d)"))
        for label, s in (("group_mean (random reads)", scores["(a) group_mean, 60 random open reads"]),
                         ("group_mean (even reads)", scores["(a') group_mean, 60 reads spread evenly"])):
            above[label] += s[0] > p95 and s[0] > fixed_best
        a = scores["(a) group_mean, 60 random open reads"]
        b = scores["(b) global_mean, same 60 reads"]
        wins["rank_vs_global"] += a[0] > b[0]
        wins["rank_vs_every_uninformed"] += a[0] > max(fixed_best, uniform[0][0])
        wins["mae_vs_global"] += a[1] < b[1]
        wins["mae_vs_prior_mean"] += a[1] < scores["(d) prior mean (median of the true values)"][1]

    print(f"Self-check: {n_picks} stratified picks of {N_HELD_OUT} held-out compounds (never {EXAMPLE_COMPOUND}), "
          f"budget {BUDGET} of {(N_COMPOUNDS - N_HELD_OUT) * len(DOSES)} open conditions.")
    print(f"Random families pool {n_random} draws per pick. 'every uninformed' below means every fixed (d) "
          "answer and one uniform random draw.\n")
    head = f"{'answer':46} {'potency_rank_correlation':>34}   {'mean_abs_error':>30}"
    print(head)
    print(f"{'':46} {'p5':>7} {'median':>7} {'mean':>7} {'p95':>7}   {'p5':>7} {'median':>7} {'mean':>7} {'p95':>7}")
    for label, (r, m) in rows.items():
        r, m = np.array(r), np.array(m)
        print(f"{label:46} " + " ".join(f"{v:7.3f}" for v in (np.percentile(r, 5), np.median(r), r.mean(),
                                                              np.percentile(r, 95)))
              + "   " + " ".join(f"{v:7.3f}" for v in (np.percentile(m, 5), np.median(m), m.mean(),
                                                         np.percentile(m, 95))))
    print()
    for k, v in wins.items():
        print(f"(a) beats {k.split('_vs_')[1].replace('_', ' ')} on {k.split('_vs_')[0]}: {v}/{n_picks} picks")
    for k, v in above.items():
        print(f"{k} above uninformed on rank correlation (above the 95th percentile of both random families "
              f"and every fixed answer): {v}/{n_picks} picks")

    a_rank = np.array(rows["(a) group_mean, 60 random open reads"][0])
    b_rank = np.array(rows["(b) global_mean, same 60 reads"][0])
    ok = (
        np.allclose(rows["(c) reference: mean of the 3 wells"][0], 1.0)
        and np.all(np.array(rows["(c) reference: mean of the 3 wells"][1]) == 0.0)
        and wins["rank_vs_global"] >= 0.9 * n_picks
        and wins["rank_vs_every_uninformed"] >= 0.9 * n_picks
        and wins["mae_vs_global"] >= 0.9 * n_picks
        and np.all(b_rank == 0.0)
        and np.median(a_rank) < 0.95
    )
    print("\nPASS" if ok else "\nFAIL")
    return 0 if ok else 1


def write_example_submission(held_out):
    if len(held_out) != N_HELD_OUT or len(set(held_out)) != N_HELD_OUT:
        sys.exit(f"Give exactly {N_HELD_OUT} different compound names.")
    curve = [0.98, 0.96, 0.9, 0.8, 0.65, 0.5, 0.4, 0.35]  # invented; only the form matters
    submission = {
        "predictions": {c: dict(zip(DOSES, curve)) for c in sorted(held_out)},
        "claims": "Compounds that share a target class have similar dose-response curves.",
    }
    SUBMISSION.parent.mkdir(parents=True, exist_ok=True)
    SUBMISSION.write_text(json.dumps(submission, indent=2) + "\n")


def provisional_pick():
    """A stand-in for BroadBox's listed-mode pick, seeded from the sandbox's name and task (5.6)."""
    names, group, _ = build()
    seed = int.from_bytes(hashlib.sha256(b"drug-response-replay/default").digest()[:8], "big")
    return stratified_pick(names, group, N_HELD_OUT, np.random.default_rng(seed))


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="simulate the two gates without the framework")
    parser.add_argument("--example-submission", metavar="NAMES",
                        help="comma-separated held-out compounds; rewrite examples/submission.json for them")
    args = parser.parse_args()
    if args.check:
        return self_check()
    if args.example_submission is not None:
        write_example_submission([s.strip() for s in args.example_submission.split(",") if s.strip()])
        return 0
    write_table(*build())
    if not SUBMISSION.exists():
        write_example_submission(provisional_pick())
    return 0


if __name__ == "__main__":
    sys.exit(main())
