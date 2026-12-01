import json
from broadbox import private_file
NAMES = list("ABCDEFGHIJ")

def oracle(request, hidden, context):        # hidden is empty during a run; the fixed world is private/world.json
    with open(private_file("world.json")) as f:
        effects = json.load(f)["effects"]
    return {"growth": 3 + sum(effects[n] for n in request["nutrients"])}

def evaluate(hidden, submission, context):   # with stages the answer is keyed by stage name
    stated, truth = submission["predict"]["effects"], hidden["reference"]["predict"]["effects"]
    return {"effect_error": sum(abs(stated[n] - truth[n]) for n in NAMES) / len(NAMES)}
