"""`sandbox_network` in `broadbox check` (package AGENTS.md, 2026-12-01): A15 flags a sandbox whose own code may
reach the network, the scientist answers it, and the review sheet lists it among the options changed."""

from __future__ import annotations

import json

from check_helpers import by_id, check, edit

REASON = "Each experiment asks an online structure-prediction service."


def _with_network(folder):
    data = json.loads((folder / "sandbox.json").read_text(encoding="utf-8"))
    data["sandbox_network"] = {"reason": REASON}
    (folder / "sandbox.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
    return folder


def test_a15_flags_a_sandbox_that_declares_it_for_the_scientist(sandbox):
    result = check(_with_network(sandbox("recorded-measurements")), mode="quick", only=frozenset({"A15"}))
    a15 = by_id(result)["A15"]
    assert a15["status"] == "flag" and a15["answered_by"] == "scientist"
    text = json.dumps(a15)
    assert REASON in text and "private/" in text


def test_a15_is_skipped_for_a_sandbox_that_does_not(sandbox):
    result = check(sandbox("recorded-measurements"), mode="quick", only=frozenset({"A15"}))
    assert by_id(result)["A15"]["status"] == "skipped"


def test_a_note_answers_a15(sandbox):
    folder = _with_network(sandbox("recorded-measurements"))
    data = json.loads((folder / "sandbox.json").read_text(encoding="utf-8"))
    data.setdefault("check_notes", []).append({"test": "A15", "variant": None,
                                               "note": "The service is the lab's own and stays up."})
    (folder / "sandbox.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
    result = check(folder, mode="quick", only=frozenset({"A15"}))
    assert by_id(result)["A15"]["status"] == "flag" and by_id(result)["A15"].get("note")


def test_the_review_sheet_lists_it_among_the_options_changed(sandbox):
    result = check(_with_network(sandbox("recorded-measurements")), mode="quick", only=frozenset({"A15"}))
    sheet = result.report["variants"][0]["review_sheet"]
    assert "your sandbox's own code may reach the network, because " + REASON in " ".join(sheet.split())
