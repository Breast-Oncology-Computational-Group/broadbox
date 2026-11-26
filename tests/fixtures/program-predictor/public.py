def validate_prediction(request, prediction, public):
    samples = prediction["samples"]
    shape = samples["shape"] if isinstance(samples, dict) else [len(samples), len(samples[0]) if samples else 0]
    if len(shape) != 2 or shape[1] != len(request["times"]):
        return [f"`samples` must have one column per requested time ({len(request['times'])}); its shape is {shape}"]
    return []
