import pytest

from broadbox.runtime import Call, Fault, open_runtime

NOISY = """
def oracle(request, hidden, context):
    if request.get("fail"):
        raise RuntimeError("fault")
    if request.get("named"):
        return {"values": [float(context.rng(n).normal()) for n in request["nutrients"]],
                "k": context.repeat_index}
    return {"value": float(context.rng().normal()), "seed": context.seed("other"), "k": context.repeat_index}

def evaluate(hidden, submission, context):
    return {"effect_error": float(context.rng().uniform())}
"""


def _runtime(make_sandbox, repeats, backend="inline"):
    return open_runtime(make_sandbox(NOISY, config={"repeats": repeats}), backend=backend)


class Run:
    """One run's view: the box server's counts, advanced only by charged reports."""

    def __init__(self, rt, world):
        self.rt, self.world, self.counts = rt, world, {}

    def measure(self, request, charge=True):
        out = self.rt.oracle(self.world, request, Call(counts=dict(self.counts)))
        if charge and not isinstance(out, Fault):
            for k, n in out.draws.items():
                self.counts[k] = self.counts.get(k, 0) + n
        return out


@pytest.mark.parametrize("backend", ["inline", "worker"])
def test_fresh_second_measurement_of_a_condition_is_a_new_draw(make_sandbox, backend):
    rt = _runtime(make_sandbox, "fresh", backend)
    try:
        run = Run(rt, rt.build_world())
        first, second = run.measure({"nutrients": ["A"]}), run.measure({"nutrients": ["A"]})
    finally:
        rt.close()
    assert first.report["value"] != second.report["value"]
    assert (first.report["k"], second.report["k"]) == (0, 1)


def test_fresh_kth_measurement_is_the_same_for_every_run_on_one_world(make_sandbox):
    rt = _runtime(make_sandbox, "fresh")
    world = rt.build_world()
    a, b = Run(rt, world), Run(rt, world)
    seq_a = [a.measure({"nutrients": ["A"]}).report["value"] for _ in range(3)]
    b.measure({"nutrients": ["B"]})  # unrelated calls before it change nothing
    seq_b = [b.measure({"nutrients": ["A"]}).report["value"] for _ in range(3)]
    assert seq_a == seq_b and len(set(seq_a)) == 3


def test_fresh_noise_belongs_to_the_world(make_sandbox):
    rt = _runtime(make_sandbox, "fresh")
    assert Run(rt, rt.build_world()).measure({"nutrients": ["A"]}).report["value"] != \
        Run(rt, open_runtime(rt.folder).build_world()).measure({"nutrients": ["A"]}).report["value"]


def test_same_gives_identical_reports_for_the_same_request(make_sandbox):
    rt = _runtime(make_sandbox, "same")
    run = Run(rt, rt.build_world())
    reports = [run.measure({"nutrients": ["A"]}) for _ in range(3)]
    assert reports[0].report == reports[1].report == reports[2].report
    assert all(r.draws == {} and r.report["k"] == 0 for r in reports)


def test_only_charged_experiments_advance_the_count(make_sandbox):
    rt = _runtime(make_sandbox, "fresh")
    run = Run(rt, rt.build_world())
    first = run.measure({"nutrients": ["A"]})
    assert isinstance(run.measure({"nutrients": ["A"], "fail": True}), Fault)
    run.measure({"nutrients": ["A"]}, charge=False)  # e.g. a report that failed the report check
    assert run.measure({"nutrients": ["A"]}).report["k"] == 1
    assert first.draws and all(n >= 1 for n in first.draws.values())


def test_named_draws_continue_across_requests_and_within_one_call(make_sandbox):
    rt = _runtime(make_sandbox, "fresh")
    world = rt.build_world()
    alone = Run(rt, world)
    a1 = alone.measure({"nutrients": ["A"], "named": True}).report["values"][0]
    a2 = alone.measure({"nutrients": ["A"], "named": True}).report["values"][0]
    mixed = Run(rt, world)
    b1 = mixed.measure({"nutrients": ["A"], "named": True}).report["values"][0]
    b2 = mixed.measure({"nutrients": ["B", "A"], "named": True}).report["values"][1]
    assert (a1, a2) == (b1, b2) and a1 != a2
    twice = Run(rt, world).measure({"nutrients": ["A", "A"], "named": True}).report["values"]
    assert twice == [a1, a2]


def test_evaluate_draws_come_from_the_evaluation_seed(make_sandbox):
    rt = _runtime(make_sandbox, "same")
    world = rt.build_world()
    value = lambda seed: rt.evaluate(world, {"effects": {}}, Call(mode="final", evaluation_seed=seed)) \
        .results["effect_error"].value
    assert value(1) == value(1) != value(2)
