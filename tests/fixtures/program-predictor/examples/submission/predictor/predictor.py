import numpy as np


def predict(amplitude, times, n_samples=8, seed=0):
    rng = np.random.default_rng(seed)
    t = np.asarray(times, dtype=float)
    mean = amplitude * np.exp(-0.3 * t)
    return {"samples": mean + rng.normal(0, 0.05, size=(n_samples, len(t)))}
