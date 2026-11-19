from broadbox.strategy import strategy


@strategy(role="shortcut", knows="nothing beyond the task description")
def play(box, rng):
    genes = box.describe()["public"]["genes"]
    wiring = {}
    for g in genes:                                        # pin each gene fully on, one at a time
        change = box.run_experiment({"pinned": [g], "level": 1})["report"]["change"]
        for t in genes:
            if t != g:                                     # every gene that moved is read as a direct target
                wiring[f"{g}->{t}"] = max(-1.0, min(1.0, change[t]))
    return {"wiring": wiring}
