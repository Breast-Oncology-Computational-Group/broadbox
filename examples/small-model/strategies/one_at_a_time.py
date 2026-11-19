# strategies/one_at_a_time.py
from itertools import product

from broadbox.strategy import strategy

CHOICES = ("ph", "nacl_mm", "glycerol_percent", "additive")
PANEL = 8


def key(recipe):
    return tuple(recipe[c] for c in CHOICES)


@strategy(role="reference", knows="nothing beyond the task description. With fewer than two experiments it "
                                  "hands in the middle recipe and seven untested variations of it.")
def play(box, rng):
    start = box.describe()
    lists = {c: start["public"][c] for c in CHOICES}
    panels_left = start["budget"]["experiments_left"]
    every = [dict(zip(CHOICES, values)) for values in product(*lists.values())]
    readings = {}

    def measure(panel):
        nonlocal panels_left
        while len(panel) < PANEL:  # fill the panel with recipes not read yet, picked at random
            extra = every[rng.integers(len(every))]
            if key(extra) not in readings and extra not in panel:
                panel.append(extra)
        for row in box.run_experiment({"recipes": panel})["report"]["recipes"]:
            readings[key(row)] = row["tm"]
        panels_left -= 1

    # 1. From the middle recipe, change one choice at a time to each of its other values.
    middle = {c: v[len(v) // 2] for c, v in lists.items()} | {"additive": "none"}
    sweep = [middle] + [{**middle, c: v} for c in CHOICES for v in lists[c] if v != middle[c]]
    if panels_left < 2:
        box.write_notebook("Too few experiments to vary each choice, so handed in untested recipes.")
        return {"design": {"recipes": sweep[:PANEL]}}
    for i in range(0, len(sweep), PANEL):
        if panels_left > 1:  # keep the last experiment to check the combined recipes
            measure(sweep[i:i + PANEL])

    # 2. Add up the effect of each value, read against the middle recipe; values not read count as no effect.
    def estimate(recipe):
        return sum(readings.get(key({**middle, c: recipe[c]}), readings[key(middle)]) - readings[key(middle)]
                   for c in CHOICES)

    # 3. Read the best combinations, then hand in the eight best readings.
    ranked = sorted(every, key=estimate, reverse=True)
    while panels_left > 0:
        measure([r for r in ranked if key(r) not in readings][:PANEL])
    best = sorted(readings, key=readings.get, reverse=True)[:PANEL]
    box.write_notebook("Changed one choice at a time from the middle recipe, added up the effects, read the "
                       "best combinations and handed in the eight best readings.")
    return {"design": {"recipes": [dict(zip(CHOICES, k)) for k in best]}}
