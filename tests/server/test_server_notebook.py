"""The notebook protocol and the rationale rule (changes 1 to 3 of 2026-11-18; contract 7.12): three platform
gates, each a free refusal with `notebook_required`; a required rationale on every experiment; and a scripted
strategy that passes all of them without writing anything.
"""

import json

from server_helpers import NUTRIENT_FIXED, ZEROS, assert_books_balance, is_free_refusal, nutrients

from broadbox.server import StrategyBox
from broadbox.strategy import discover, run_strategy


def test_the_first_experiment_is_refused_free_until_the_notebook_has_an_entry(open_box):
    box = open_box(NUTRIENT_FIXED)
    content = is_free_refusal(box.run_experiment(nutrients("A")), "notebook_required")
    assert content["problems"][0]["field"] == "notebook"
    assert content["problems"][0]["rule"] == "at least one entry before the first experiment"
    assert "write_notebook" in content["message"]
    assert box.write_notebook({"entry": "Each nutrient has its own fixed effect."}).content["entry"] == 1
    assert box.run_experiment(nutrients("A")).content["experiment"] == 1
    # The first-entry gate is met for the rest of the run: no entry is needed between experiments.
    assert box.run_experiment(nutrients("B")).content["experiment"] == 2
    assert_books_balance(box)


def test_an_experiment_without_a_rationale_is_refused_free_with_the_field_rationale(nutrient_box):
    box = nutrient_box()
    for bad in ({}, {"rationale": ""}, {"rationale": "  "}, {"rationale": 5}, {"rationale": "x" * 4001},
                {"rationale": None}):
        content = is_free_refusal(box.run_experiment({"request": {"nutrients": ["A"]}, **bad}), "invalid_request")
        assert [p["field"] for p in content["problems"]] == ["rationale"]
        assert content["problems"][0]["about"] == "Why you run this experiment and what you expect it to show."
    assert box.run_experiment(nutrients("A", rationale="x")).content["ok"]
    assert_books_balance(box)


def test_the_rationale_is_stored_before_the_oracle_runs_and_never_reaches_oracle_or_evaluate(nutrient_box):
    # `evaluate` returns 0 only when it read both charged experiments from `context.log` and neither carried a
    # rationale or notes: the reasoning is reviewed by people, never judged by code.
    box = nutrient_box("""
        def oracle(request, hidden, context):
            assert set(request) == {"nutrients"}, request
            assert all(set(item) == {"experiment", "request", "report", "cost"} for item in context.log), context.log
            return {"growth": len(context.log)}
        def evaluate(hidden, submission, context):
            kept = {"experiment", "request", "report", "cost"}
            ok = len(context.log) == 2 and all(set(item) == kept for item in context.log)
            return {"effect_error": 0.0 if ok else 1.0}
    """)
    seen = []
    real = box.rt.oracle

    def spy(*a, **k):
        seen.append(box._store.one("SELECT status, rationale, stamp FROM experiments ORDER BY seq DESC LIMIT 1"))
        return real(*a, **k)

    box.rt.oracle = spy
    assert box.run_experiment(nutrients("A", rationale="First look.")).content["report"] == {"growth": 0}
    assert box.run_experiment(nutrients("B", rationale="Second look.")).content["report"] == {"growth": 1}
    assert [(r["status"], r["rationale"]) for r in seen] == [("running", "First look."), ("running", "Second look.")]
    status = box.status({}).content
    assert [e["rationale"] for e in status["recent"]] == ["First look.", "Second look."]
    lines = (box.run_dir / "lab" / "experiments.jsonl").read_text()
    assert '"rationale":"First look."' in lines
    box.write_notebook({"entry": "Done."})
    assert box.submit({"answer": ZEROS}).content["locked"]
    result = box.evaluate()["results"]["effect_error"]
    assert result["status"] == "scored" and result["value"] == 0.0      # `evaluate` saw no rationale
    # The reasoning record, which people read, still carries every rationale.
    reasoning = json.dumps(box.reasoning_record())
    assert "First look." in reasoning and "Second look." in reasoning


def test_a_rationale_is_not_part_of_a_requests_identity(nutrient_box):
    box = nutrient_box()
    first = box.run_experiment(nutrients("A", rationale="One reason.")).content
    again = box.run_experiment(nutrients("A", rationale="Quite another reason.")).content
    assert again["repeat_of"] == first["experiment"] and again["cost"] == 0


def test_submit_needs_an_entry_written_after_the_last_charged_experiment(nutrient_box):
    box = nutrient_box()
    box.run_experiment(nutrients("A"))
    result = box.submit({"answer": ZEROS})
    content = is_free_refusal(result, "notebook_required")
    assert content["locked"] is False and "Nothing was locked" in content["message"]
    assert content["problems"] == [{"field": "notebook", "rule": "an entry written after the last charged experiment",
                                    "got": "1 entry, none after experiment 1",
                                    "about": "Your notebook, written with write_notebook. The final entry says what "
                                             "you learned and what remains unresolved."}]
    assert box._store.run()["state"] == "open"
    # check_submission still works and names the unmet gate in its notes.
    check = box.check_submission({"answer": ZEROS}).content
    assert check["ok"] and check["locked"] is False
    assert any("no entry written after your last charged experiment" in n for n in check["notes"])
    box.write_notebook({"entry": "A helps. The rest is unresolved."})
    assert box.submit({"answer": ZEROS}).content["locked"] is True


def test_an_entry_before_the_last_experiment_does_not_meet_the_hand_in_gate(nutrient_box):
    box = nutrient_box()
    box.run_experiment(nutrients("A"))
    box.write_notebook({"entry": "A helps."})
    box.run_experiment(nutrients("B"))
    is_free_refusal(box.submit({"answer": ZEROS}), "notebook_required")
    # A free repeat and a refused call are not charged experiments, so they do not reopen the gate.
    box.write_notebook({"entry": "B hinders."})
    box.run_experiment(nutrients("B"))
    box.run_experiment(nutrients("Z"))
    assert box.submit({"answer": ZEROS}).content["locked"] is True


def test_the_gate_problem_and_the_answers_problems_are_listed_together(nutrient_box):
    box = nutrient_box()
    box.run_experiment(nutrients("A"))
    content = is_free_refusal(box.submit({"answer": {"effects": {"A": 7}}}), "notebook_required")
    assert [p["field"] for p in content["problems"]] == ["notebook", "effects", "effects[A]"]


def test_with_a_budget_of_0_submit_needs_at_least_one_entry(open_box, make_sandbox):
    box = open_box(make_sandbox(config={"budget": 0}))
    content = is_free_refusal(box.submit({"answer": ZEROS}), "notebook_required")
    assert content["problems"][0]["rule"] == "at least one entry before submit"
    assert content["message"] == ("Refused, not charged. Nothing was locked. Your notebook has no entry. Write one "
                                  "with write_notebook, then send submit again.")
    box.write_notebook({"entry": "No experiments here; my answer rests on the task text."})
    assert box.submit({"answer": ZEROS}).content["locked"] is True


def test_a_notebook_entry_is_stamped_numbered_and_cannot_be_changed(nutrient_box, clock):
    box = nutrient_box()
    box.run_experiment(nutrients("A"))
    clock.advance(minutes=44, seconds=11)
    result = box.write_notebook({"entry": "A raises growth by one."})
    assert result.content == {"ok": True, "entry": 2,
                              "stamp": {"at": "2026-12-01T15:44:11Z", "experiments_run": 1, "spent": 1, "stage": 1},
                              "budget": {"experiments_run": 1, "experiments_left": 7},
                              "time": {"used_min": 44, "left_min": 136}}
    # The same entry twice in a row with no experiment between is stored once.
    assert box.write_notebook({"entry": "A raises growth by one."}).content["entry"] == 2
    assert box.status({}).content["notebook_entries"] == 2
    box.run_experiment(nutrients("B"))
    assert box.write_notebook({"entry": "A raises growth by one."}).content["entry"] == 3
    read = box.status({"notebook": {"from": 1, "to": 9}}).content
    assert [e["entry"] for e in read["notebook"]] == [1, 2, 3] and read["range"]["notebook"] == {"from": 1, "to": 3,
                                                                                                "of": 3}
    assert read["notebook"][1]["stamp"]["experiments_run"] == 1
    copy = (box.run_dir / "lab" / "notebook.md").read_text()
    assert "## Entry 2 (after experiment 1, 2026-12-01T15:44:11Z)" in copy and "A raises growth by one." in copy
    assert "## Entry 1 (before any experiment" in copy


def test_a_strategy_box_passes_every_gate_without_the_strategy_writing_anything(open_box):
    from broadbox.strategy import Strategy

    def play(box, rng):
        base = box.run_experiment({"nutrients": []})
        assert base["ok"], base
        assert box.run_experiment({"nutrients": ["A"]})["ok"]
        return ZEROS

    server = open_box(NUTRIENT_FIXED)
    run = run_strategy(Strategy("silent", "reference", "nothing", None, play), StrategyBox(server, "silent"))
    assert run.ok and run.receipt["locked"] is True
    entries = server.status({"notebook": {"from": 1, "to": 5}}).content["notebook"]
    assert [e["stamp"]["experiments_run"] for e in entries] == [0, 2]
    assert all(e["text"].startswith("Scripted strategy silent:") for e in entries)
    rationales = [e["rationale"] for e in server.status({}).content["recent"]]
    assert rationales == ["Scripted strategy silent: this experiment was chosen by a fixed script, which states no "
                          "reason and no expectation."] * 2
    assert server.run_record()["experiments"]["refused"] == {}          # no gate was ever tripped
    assert_books_balance(server)


def test_the_strategy_box_adds_no_final_entry_when_the_strategy_wrote_one(open_box):
    server = open_box(NUTRIENT_FIXED)
    [strategy] = discover(NUTRIENT_FIXED)
    run = run_strategy(strategy, StrategyBox(server, strategy.name))
    assert run.ok
    entries = server.status({"notebook": {"from": 1, "to": 5}}).content["notebook"]
    assert len(entries) == 2
    assert entries[0]["text"].startswith("Scripted strategy one_at_a_time:")
    assert entries[1]["text"] == "Measured seven nutrients one at a time; the last three are guessed as no effect."


def test_after_the_lock_the_notebook_takes_no_more_entries(nutrient_box):
    box = nutrient_box()
    assert box.submit({"answer": ZEROS}).content["locked"]
    content = is_free_refusal(box.write_notebook({"entry": "An afterthought."}), "run_closed")
    assert "locked" in content["message"]
    assert box.status({}).content["notebook_entries"] == 1
