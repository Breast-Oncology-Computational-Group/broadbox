from itertools import combinations

import numpy as np

from broadbox import private_file

CHOICES = ("ph", "nacl_mm", "glycerol_percent", "additive")

# The model is loaded once, when this file is imported (contract 6.2). Its weights are private.
_model = np.load(private_file("model.npz"))
LEVELS = [list(_model[name]) for name in CHOICES]  # the values of each choice the model was trained on
WEIGHTS, INTERCEPT = _model["weights"], float(_model["intercept"])
NOISE_SD = float(_model["noise_sd"])  # degrees Celsius between two replicate wells of the training data


def predict(recipes):
    """The model's melting temperature of each recipe, in degrees Celsius."""
    hot = [np.array([[level == r[name] for level in levels] for r in recipes], float)
           for name, levels in zip(CHOICES, LEVELS)]
    pairs = [(a[:, :, None] * b[:, None, :]).reshape(len(recipes), -1) for a, b in combinations(hot, 2)]
    return np.hstack(hot + pairs) @ WEIGHTS + INTERCEPT


def oracle(request, hidden, context):
    recipes = request["recipes"]
    tm = predict(recipes)
    if context.mode == "experiment":
        # An experiment reads each recipe like one well: the prediction plus replicate noise, drawn per recipe,
        # so the k-th reading of a recipe is the same in every run. The final-mode call after the lock reports
        # the prediction itself, so the published number is never a report the agent saw (contract 10.1).
        tm = tm + [context.rng(recipe).normal(0, NOISE_SD) for recipe in recipes]
    return {
        "recipes": [{**recipe, "tm": round(float(t), 2)} for recipe, t in zip(recipes, tm)],
        "mean_tm": round(float(np.mean(tm)), 2),
        "best_tm": round(float(np.max(tm)), 2),
    }
