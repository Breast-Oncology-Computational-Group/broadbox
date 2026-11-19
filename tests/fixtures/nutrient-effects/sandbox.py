import random
NAMES = list("ABCDEFGHIJ")

def instances(seed, variant):                # build one hidden instance from a seed
    effects = [1, 1, 1, 1, -1, -1, -1, 0, 0, 0]
    random.Random(seed).shuffle(effects)
    truth = dict(zip(NAMES, effects))
    return {"public": {"nutrients": NAMES},     # "reference" is the answer that should score best
            "hidden": {"effects": truth, "reference": {"effects": truth}}}

def oracle(request, hidden, context):        # run one experiment, return its report
    return {"growth": 3 + sum(hidden["effects"][n] for n in request["nutrients"])}

def evaluate(hidden, submission, context):   # one number for each declared result
    stated, truth = submission["effects"], hidden["effects"]
    return {"effect_error": sum(abs(stated[n] - truth[n]) for n in NAMES) / len(NAMES)}
