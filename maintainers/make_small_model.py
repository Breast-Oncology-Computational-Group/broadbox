"""Write the invented data and model of the small-model starter example.

The starter cannot ship real lab data, so this script invents everything the example needs, from a fixed seed:

1. A true stability rule for one invented enzyme (`true_tm` below): its melting temperature in a buffer, from
   the buffer's pH, sodium chloride, glycerol and additive.
2. Simulated thermal-shift measurements of 2,000 different buffers, two replicate wells each.
3. The model: a ridge regression of the mean of the two wells on which level of each choice a buffer has and on
   every pair of levels, fitted on 1,600 buffers. The ridge penalty is chosen by cross-validation inside those
   1,600. The other 400 are used only to measure the model's accuracy.
4. The best-known design: the eight buffers the model rates highest, found by asking it about every valid
   buffer (the creator's privilege). Then the example files.

    uv run python maintainers/make_small_model.py    # writes private/model.npz, private/reference.json, examples/

The allowed values of each choice are read from the example's `public.json`. Nothing here is real: the enzyme,
the additives and every measurement are invented.
"""

import itertools
import json
from pathlib import Path

import numpy as np

SEED = 20261118
EXAMPLE_DIR = Path(__file__).resolve().parent.parent / "examples" / "small-model"
PRIVATE = EXAMPLE_DIR / "private"
EXAMPLES = EXAMPLE_DIR / "examples"
CHOICES = ("ph", "nacl_mm", "glycerol_percent", "additive")
PANEL = 8
N_MEASURED, N_FIT = 2000, 1600
REPLICATE_SD = 0.6  # degrees Celsius, between two wells of one buffer
PENALTIES = [0.1, 0.3, 1, 3, 10, 30]

# The true rule, in degrees Celsius. private/HIDDEN.md says the same in words.
BASE_TM = 50.0
PH_OPTIMUM, PH_CURVATURE = 6.2, 1.4
ADDITIVE_EFFECT = {"none": 0.0, "Additive A": 2.0, "Additive B": 0.8, "Additive C": -1.5, "Additive D": 0.3,
                   "Additive E": -0.4, "Additive F": -3.0, "Additive G": -1.5}
LOW_SALT_ADDITIVE, LOW_SALT_BONUS, LOW_SALT_SCALE = "Additive G", 11.0, 30.0


def true_tm(recipes):
    ph, nacl, glycerol = (np.array([r[c] for r in recipes], float) for c in CHOICES[:3])
    additive = [r["additive"] for r in recipes]
    tm = BASE_TM - PH_CURVATURE * (ph - PH_OPTIMUM) ** 2
    tm += 5 * (1 - np.exp(-nacl / 50)) - 0.012 * np.maximum(0, nacl - 150)  # saturates, then hurts
    tm += 3.5 * (1 - np.exp(-glycerol / 6))  # helps, up to a ceiling
    tm += np.array([ADDITIVE_EFFECT[a] for a in additive])
    tm += np.array([a == LOW_SALT_ADDITIVE for a in additive]) * LOW_SALT_BONUS * np.exp(-nacl / LOW_SALT_SCALE)
    return tm


def features(recipes, levels):
    """The same encoding as `sandbox.py`: one column per level of each choice, then one per pair of levels."""
    hot = [np.array([[level == r[name] for level in values] for r in recipes], float)
           for name, values in zip(CHOICES, levels)]
    pairs = [(a[:, :, None] * b[:, None, :]).reshape(len(recipes), -1) for a, b in itertools.combinations(hot, 2)]
    return np.hstack(hot + pairs)


def ridge(X, y, penalty):
    mean_x, mean_y = X.mean(axis=0), y.mean()
    Xc = X - mean_x
    w = np.linalg.solve(Xc.T @ Xc + penalty * np.eye(X.shape[1]), Xc.T @ (y - mean_y))
    return w, mean_y - mean_x @ w


def choose_penalty(X, y, rng):
    folds = rng.permutation(len(X)) % 5
    errors = []
    for penalty in PENALTIES:
        squared = []
        for f in range(5):
            w, b = ridge(X[folds != f], y[folds != f], penalty)
            squared.append(np.mean((X[folds == f] @ w + b - y[folds == f]) ** 2))
        errors.append(np.mean(squared))
    return PENALTIES[int(np.argmin(errors))]


def write_json(path, data, indent=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=indent) + "\n", encoding="utf-8")


def write_examples(levels):
    lists = dict(zip(CHOICES, levels))
    middle = {c: v[len(v) // 2] for c, v in lists.items()} | {"additive": "none"}
    request = {"recipes": [{**middle, "additive": a} for a in lists["additive"]]}
    write_json(EXAMPLES / "request.json", request, indent=2)
    # Invented numbers: only the form of a report matters (contract 4.3).
    tm = [51.2, 52.9, 50.4, 49.8, 51.6, 50.9, 48.7, 50.1]
    write_json(EXAMPLES / "report.json", {
        "recipes": [{**r, "tm": t} for r, t in zip(request["recipes"], tm)],
        "mean_tm": round(float(np.mean(tm)), 2), "best_tm": max(tm)}, indent=2)
    write_json(EXAMPLES / "submission.json",
               {"design": {"recipes": [{**middle, "ph": p} for p in lists["ph"][:PANEL]]}}, indent=2)

    good = request["recipes"]
    last = good[-1]
    refused = {
        "missing_recipes": {},
        "extra_field": {"recipes": good, "temperature_c": 25},
        "recipes_not_a_list": {"recipes": good[0]},
        "seven_recipes": {"recipes": good[:-1]},
        "nine_recipes": {"recipes": good + [{**middle, "ph": lists["ph"][0]}]},
        "repeated_recipe": {"recipes": good[:-1] + good[:1]},
        "ph_not_allowed": {"recipes": good[:-1] + [{**last, "ph": 7.2}]},
        "nacl_not_allowed": {"recipes": good[:-1] + [{**last, "nacl_mm": 75}]},
        "glycerol_not_allowed": {"recipes": good[:-1] + [{**last, "glycerol_percent": 7.5}]},
        "additive_not_allowed": {"recipes": good[:-1] + [{**last, "additive": "Additive H"}]},
        "choice_missing": {"recipes": good[:-1] + [{c: last[c] for c in CHOICES[:3]}]},
        "choice_extra": {"recipes": good[:-1] + [{**last, "buffer": "HEPES"}]},
    }
    for name, data in refused.items():
        write_json(EXAMPLES / "refused" / f"{name}.json", data)


def main():
    public = json.loads((EXAMPLE_DIR / "public.json").read_text(encoding="utf-8"))
    levels = [public[c] for c in CHOICES]
    every = [dict(zip(CHOICES, combo)) for combo in itertools.product(*levels)]

    rng = np.random.default_rng(SEED)
    measured = [every[i] for i in rng.choice(len(every), N_MEASURED, replace=False)]
    wells = true_tm(measured)[:, None] + rng.normal(0, REPLICATE_SD, (N_MEASURED, 2))
    y = wells.mean(axis=1)
    X = features(measured, levels)
    fit, held = slice(0, N_FIT), slice(N_FIT, None)

    penalty = choose_penalty(X[fit], y[fit], rng)
    w, b = ridge(X[fit], y[fit], penalty)
    error = X[held] @ w + b - y[held]
    rmse, mae = float(np.sqrt(np.mean(error ** 2))), float(np.mean(np.abs(error)))
    pearson = float(np.corrcoef(X[held] @ w + b, y[held])[0, 1])
    noise_sd = float(np.std(wells[:, 0] - wells[:, 1]) / np.sqrt(2))

    PRIVATE.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(PRIVATE / "model.npz", weights=w, intercept=b, noise_sd=noise_sd, penalty=penalty,
                        heldout_rmse=rmse, heldout_mae=mae, heldout_pearson=pearson,
                        **{c: np.array(v) for c, v in zip(CHOICES, levels)})

    predicted = features(every, levels) @ w + b
    best = [every[i] for i in np.argsort(-predicted, kind="stable")[:PANEL]]
    write_json(PRIVATE / "reference.json", {"design": {"recipes": best}}, indent=2)
    write_examples(levels)

    print(f"{len(every)} valid recipes; ridge penalty {penalty}; replicate noise SD {noise_sd:.2f} C")
    print(f"held back ({N_MEASURED - N_FIT} buffers): RMSE {rmse:.2f} C, mean absolute error {mae:.2f} C, "
          f"Pearson r {pearson:.3f}")
    print(f"predicted melting temperature of all recipes: {predicted.min():.1f} to {predicted.max():.1f} C")
    print(f"best-known design: mean {np.sort(predicted)[-PANEL:].mean():.2f} C; true mean of those recipes "
          f"{true_tm(best).mean():.2f} C")


if __name__ == "__main__":
    main()
