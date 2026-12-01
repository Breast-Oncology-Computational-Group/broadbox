"""Slow and pending experiments in `broadbox check` (decision D24): A14 tests `experiment.one_at_a_time` in full
mode, and A3 counts an `oracle` that returns `Pending` as measured elsewhere, not as a failure."""

from __future__ import annotations

import json

from check_helpers import by_id, check


def _set(folder, **experiment):
    path = folder / "sandbox.json"
    data = json.loads(path.read_text())
    data["experiment"].update(experiment)
    path.write_text(json.dumps(data))


def test_a14_passes_when_one_at_a_time_refuses_a_second_experiment_while_one_runs(sandbox):
    folder = sandbox("nutrient-effects-fixed")
    _set(folder, one_at_a_time=True)
    result = check(folder, mode="full", backend="worker", only=frozenset({"A14"}))
    found = by_id(result)["A14"]
    assert found["status"] == "pass", found
    assert found["measured"] == {"refused_while_running": True, "accepted_after": True}


def test_a14_is_skipped_when_one_at_a_time_is_off(sandbox):
    result = check(sandbox("nutrient-effects-fixed"), mode="full", backend="worker", only=frozenset({"A14"}))
    found = by_id(result)["A14"]
    assert found["status"] == "skipped" and "one_at_a_time" in found["reason"]


def test_a3_counts_an_oracle_that_returns_pending_as_measured_elsewhere(sandbox):
    folder = sandbox("nutrient-effects-fixed")
    (folder / "sandbox.py").write_text((folder / "sandbox.py").read_text().replace(
        "def oracle(request, hidden, context):",
        "def oracle(request, hidden, context):\n    from broadbox import Pending\n    return Pending()\n\n"
        "def _measured(request, hidden, context):"))
    found = by_id(check(folder, only=frozenset({"A3"})))["A3"]
    assert found["status"] == "pass", found
    assert found["measured"]["pending"] == found["measured"]["requests_tried"] > 0
