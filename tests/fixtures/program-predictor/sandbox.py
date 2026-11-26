import json
import math

import numpy as np

from broadbox import private_file


def _rate():
    with open(private_file("rate.json")) as f:
        return json.load(f)["rate"]


def oracle(request, hidden, context):
    rng = context.rng()
    k = _rate()
    return {"readings": [request["amplitude"] * math.exp(-k * t) + float(rng.normal(0, 0.05))
                         for t in request["times"]]}


def evaluate(hidden, submission, context):
    by_id = {p["id"]: p for p in submission["predictor"]}
    errors = []
    for case in hidden["held_out"]["suite"]:
        samples = np.asarray(by_id[case["id"]]["prediction"]["samples"], dtype=float)
        errors.extend(abs(m - t) for m, t in zip(samples.mean(axis=0), case["truth"]))
    return {"error": float(np.mean(errors))}
