import numpy as np

MECHANISMS = ["competitive", "uncompetitive", "noncompetitive", "mixed"]


def rate(vmax, km, kic, kiu, s, i):
    return vmax * s / (km * (1 + i / kic) + s * (1 + i / kiu))


def log_uniform(rng, low, high):
    return float(np.exp(rng.uniform(np.log(low), np.log(high))))


def instances(seed, variant):
    rng = np.random.default_rng(seed)
    mechanism = MECHANISMS[int(rng.integers(4))]
    vmax, km, ki = log_uniform(rng, 1, 10), log_uniform(rng, 1, 50), log_uniform(rng, 1, 50)
    factor = log_uniform(rng, 3, 10)
    if rng.random() < 0.5:
        factor = 1 / factor
    kic, kiu = {"competitive": (ki, 1e12), "uncompetitive": (1e12, ki), "noncompetitive": (ki, ki),
                "mixed": (ki, ki * factor)}[mechanism]
    return {"public": {"mechanisms": MECHANISMS},
            "hidden": {"vmax": vmax, "km": km, "kic": kic, "kiu": kiu,
                       "reference": {"mechanism": mechanism, "vmax": vmax, "km": km, "ki": ki}}}


def oracle(request, hidden, context):
    true = rate(hidden["vmax"], hidden["km"], hidden["kic"], hidden["kiu"],
                request["substrate_um"], request["inhibitor_um"])
    measured = true * (1 + context.rng().normal(0, context.variant["noise"]))
    return {"rate": round(float(max(measured, 0.0)), 4)}


def evaluate(hidden, submission, context):
    truth = hidden["reference"]
    errors = [abs(np.log10(submission[k]) - np.log10(truth[k])) for k in ("vmax", "km", "ki")]
    return {"mechanism_correct": 1.0 if submission["mechanism"] == truth["mechanism"] else 0.0,
            "constants_error": float(np.mean(errors))}
