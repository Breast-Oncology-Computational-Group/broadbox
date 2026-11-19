# strategies/class_average.py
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


@strategy(role="shortcut", knows="the public classes and the held-out list")
def play(box, rng):
    left = box.describe()["budget"]["experiments_left"]
    members = {}
    for source in sorted(CLASS):
        members.setdefault(CLASS[source], []).append(source)
    readings = {}
    # Two members of each class at 34 °C, the closest measured temperature, at each salt level.
    for salt in SALTS:
        for cls, sources in members.items():
            for source in sources[:2]:
                if left == 0:
                    break
                out = box.run_experiment({"carbon_source": source, "temp_C": 34, "NaCl_M": salt},
                                         rationale="Class average at 34 °C as a stand-in for 37 °C.")
                if out.get("ok"):
                    left -= 1
                    readings.setdefault((cls, salt), []).append(float(np.mean(out["report"]["growth_rate"])))
    box.write_notebook("Predicted every source at 37 °C as its class's average at 34 °C, at the same salt level.")
    return {"predictions": answer(lambda source, salt: np.mean(readings.get((CLASS[source], salt), [0.1]))),
            "claims": "Each source behaves like its class; 37 °C looks like 34 °C."}
