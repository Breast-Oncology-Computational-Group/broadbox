# strategies/one_at_a_time.py
from broadbox.strategy import strategy

NAMES = list("ABCDEFGHIJ")                                 # the nutrient names are public

@strategy(role="reference", knows="nothing beyond the task description")
def play(box, rng):
    base = box.run_experiment({"nutrients": []})["report"]["growth"]
    effects = {n: 0 for n in NAMES}
    for n in NAMES[:7]:                                    # the budget allows eight experiments
        effects[n] = box.run_experiment({"nutrients": [n]})["report"]["growth"] - base
    box.write_notebook("Measured seven nutrients one at a time; the last three are guessed as no effect.")
    return {"explore": {"theory": "Each nutrient adds or removes a fixed amount of growth."},
            "predict": {"effects": effects}}
