# strategies/textbook_buffer.py
from broadbox.strategy import strategy

TEXTBOOK = {"ph": 7.5, "nacl_mm": 150, "glycerol_percent": 10, "additive": "none"}
VARIATIONS = [("ph", 7.0), ("ph", 8.0), ("nacl_mm", 100), ("nacl_mm", 250), ("glycerol_percent", 5),
              ("glycerol_percent", 15), ("glycerol_percent", 20)]


@strategy(role="shortcut", knows="a textbook buffer for enzymes: pH 7.5, 150 mM sodium chloride, 10 percent "
                                 "glycerol and no additive. It runs no experiment.")
def play(box, rng):
    box.write_notebook("Handed in a textbook buffer and seven small variations of it, with no experiment.")
    return {"design": {"recipes": [TEXTBOOK] + [{**TEXTBOOK, choice: value} for choice, value in VARIATIONS]}}
