import numpy as np

from broadbox.strategy import strategy

SUBSTRATE = [0.5, 3, 15, 80]
INHIBITOR = [0, 5, 15, 45]


def model(mechanism, p, s, i):
    vmax, km, ki, factor = p[:, 0:1], p[:, 1:2], p[:, 2:3], p[:, 3:4]
    kic = {"competitive": ki, "uncompetitive": 1e12, "noncompetitive": ki, "mixed": ki}[mechanism]
    kiu = {"competitive": 1e12, "uncompetitive": ki, "noncompetitive": ki, "mixed": ki * factor}[mechanism]
    return vmax * s / (km * (1 + i / kic) + s * (1 + i / kiu))


@strategy(role="reference", knows="the four rate equations and the allowed ranges")
def play(box, rng):
    s, i, y = [], [], []
    for sub in SUBSTRATE:
        for inh in INHIBITOR:
            rate = box.run_experiment({"substrate_um": sub, "inhibitor_um": inh})["report"]["rate"]
            s.append(sub), i.append(inh), y.append(max(rate, 1e-6))
    s, i, y = np.array(s), np.array(i), np.array(y)
    n = 40000
    p = np.column_stack([np.exp(rng.uniform(np.log(0.3), np.log(30), n)), np.exp(rng.uniform(np.log(0.3), np.log(150), n)),
                         np.exp(rng.uniform(np.log(0.3), np.log(150), n)), np.exp(rng.uniform(np.log(1 / 12), np.log(12), n))])
    best = None
    for mech in ("competitive", "uncompetitive", "noncompetitive", "mixed"):
        pred = model(mech, p, s, i)
        err = np.sum((np.log(pred) - np.log(y)) ** 2, axis=1)
        k = int(np.argmin(err))
        cost = len(y) * np.log(err[k] / len(y)) + (4 if mech == "mixed" else 3) * np.log(len(y))
        if best is None or cost < best[0]:
            best = (cost, mech, p[k])
    _, mech, (vmax, km, ki, _) = best
    return {"mechanism": mech, "vmax": float(vmax), "km": float(km), "ki": float(ki),
            "rationale": "Fitted the four rate equations to a grid of 16 measurements and kept the best."}
