# strategies/textbook_order.py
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

TEXTBOOK = {"fermentable sugar": 0.3, "sugar alcohol": 0.15, "non-fermentable": 0.1}


@strategy(role="shortcut", knows="textbook yeast physiology and the public classes; runs no experiment")
def play(box, rng):
    box.write_notebook("No experiments: predicted from the class alone, sugars above sugar alcohols above "
                       "non-fermentable sources, at every salt level.")
    return {"predictions": answer(lambda source, salt: TEXTBOOK[CLASS[source]]),
            "claims": "Fermentable sugars support the fastest growth, non-fermentable sources the slowest."}
