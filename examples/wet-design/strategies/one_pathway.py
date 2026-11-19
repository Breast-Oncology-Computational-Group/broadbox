# strategies/one_pathway.py
from broadbox.strategy import strategy


@strategy(role="reference", knows="What the target classes mean, and that this cell line carries a BRAF mutation.")
def play(box, rng):
    treatments = box.describe()["public"]["treatments"]

    def strongest(target_class):
        members = [t for t in treatments if t["target_class"] == target_class]
        return max(members, key=lambda t: t["dose_micromolar"])["id"]

    design = [strongest(c) for c in ("BRAF inhibitor", "MEK inhibitor", "ERK inhibitor")]
    box.write_notebook("Block the BRAF pathway at three points with the strongest listed dose of each class.")
    return {"design": design, "predicted_outcome": 0.2,
            "rationale": "Scripted strategy: one BRAF, one MEK and one ERK inhibitor, each at its highest "
                         "listed dose, block the pathway this cell line depends on at three points."}
