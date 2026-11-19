from broadbox.strategy import strategy


@strategy(role="shortcut", knows="nothing beyond the task description")
def play(box, rng):
    return {"mechanism": "competitive", "vmax": 3.0, "km": 7.0, "ki": 7.0, "rationale": "textbook default"}
