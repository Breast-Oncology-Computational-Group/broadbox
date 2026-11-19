import json
from broadbox import private_file
NAMES = list("ABCDEFGHIJ")

def oracle(request, hidden, context):        # hidden is empty during a run; the fixed world is private/world.json
    with open(private_file("world.json")) as f:
        effects = json.load(f)["effects"]
    return {"growth": 3 + sum(effects[n] for n in request["nutrients"])}

def evaluate(hidden, submission, context):   # the reference answer, loaded from private/reference.json, is the truth
    stated, truth = submission["effects"], hidden["reference"]["effects"]
    return {"effect_error": sum(abs(stated[n] - truth[n]) for n in NAMES) / len(NAMES)}
