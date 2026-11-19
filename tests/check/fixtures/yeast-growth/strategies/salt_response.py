# strategies/salt_response.py
import numpy as np

from broadbox.strategy import strategy

# Public lists the agent is given from the start, written out because a strategy's box returns only summaries
# of them.
CLASS = {"Source A": "fermentable sugar", "Source B": "sugar alcohol", "Source C": "fermentable sugar",
         "Source D": "non-fermentable", "Source E": "non-fermentable", "Source F": "fermentable sugar",
         "Source G": "non-fermentable", "Source H": "fermentable sugar", "Source I": "fermentable sugar",
         "Source J": "non-fermentable", "Source K": "fermentable sugar", "Source L": "sugar alcohol"}
SALTS = [0, 0.4, 0.8]
NEVER_MEASURED = {("Source F", 0.8)}
# The held-out cases, in the order of their ids held_out_37C-1, -2, ...: every source at 37 °C, by salt level.
CASES = [(source, salt) for salt in SALTS for source in sorted(CLASS) if (source, salt) not in NEVER_MEASURED]


def answer(predict):
    return {f"held_out_37C-{i + 1}": float(predict(source, salt)) for i, (source, salt) in enumerate(CASES)}


@strategy(role="reference", knows="the public classes and the held-out list")
def play(box, rng):
    left = box.describe()["budget"]["experiments_left"]
    means = {}

    def measure(source, temp, salt):
        nonlocal left
        if left == 0:
            return
        out = box.run_experiment({"carbon_source": source, "temp_C": temp, "NaCl_M": salt},
                                 rationale="Each source's own response to salt near 37 °C.")
        if out.get("ok"):
            left -= 1
            means[(source, temp, salt)] = float(np.mean(out["report"]["growth_rate"]))

    # 1. Every source at 34 °C, the closest open temperature, with no salt and with the most salt.
    for source in sorted(CLASS):
        measure(source, 34, 0)
        measure(source, 34, 0.8)

    # 2. Rank each source at 37 °C as it ranks at 34 °C at that salt level; the middle level is the average.
    def predict(source, salt):
        low, high = means.get((source, 34, 0)), means.get((source, 34, 0.8))
        if low is None or high is None:
            return 0.1
        return {0: low, 0.4: (low + high) / 2, 0.8: high}[salt]
    box.write_notebook("Measured every source at 34 °C with no salt and with the most salt, and predicted 37 °C "
                       "from each source's own reading at the nearest temperature and salt level.")
    return {"predictions": answer(predict),
            "claims": "Sources differ in how much salt slows them; each source keeps its order from 34 to 37 °C."}
