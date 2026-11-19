"""Tasks, variants, the override allowlist (test H4) and the effective configuration with its digest."""

import json
from decimal import Decimal

import pytest
from config_testdata import find, nutrient, recorded

from broadbox.config import VARIANT_ENTRIES, derive, digest, read_sandbox_text

# Contract section 5.9, "Overrides", in the order written there. `experiment.one_at_a_time` (decision D24 of
# 2026-11-19) is marked V, "a variant may override it", in the entry table of section 5; the sentence of 5.9
# was not extended when the row was added.
ALLOWLIST_5_9 = ["framing.origin", "framing.context", "budget", "experiment.price", "experiment.limit",
                 "experiment.minimum", "repeats", "instructions", "budget_advisory", "limits.run_minutes",
                 "limits.report_bytes", "web_access", "giveaway_words", "told.hints", "withholds", "after", "carries",
                 "experiment.one_at_a_time"]


def read(data):
    return read_sandbox_text(json.dumps(data))


def test_variant_entries_are_exactly_the_allowlist_of_section_5_9():
    assert sorted(VARIANT_ENTRIES) == sorted(ALLOWLIST_5_9)


def test_no_variants_entry_gives_one_variant_named_default():
    task = read(nutrient()).sandbox.task("default")
    assert [v.name for v in task.variants] == ["default"]


def test_allowed_overrides_apply_and_giveaway_words_extend():
    data = nutrient()
    data["giveaway_words"] = ["microbe"]
    data["variants"] = [
        {"name": "small", "settings": {"genes": 10}, "budget": 4, "experiment": {"limit": 3}},
        {"name": "large", "settings": {"genes": 30}, "repeats": "fresh", "giveaway_words": ["yeast"],
         "told": {"hints": ["Some nutrients interact."]}, "framing": {"context": "other_system"},
         "web_access": {"reason": "To look up nutrient names."}},
    ]
    result = read(data)
    assert result.problems == ()
    small, large = result.sandbox.task().variants
    assert small.budget == Decimal(4) and small.experiment.limit == 3 and small.repeats == "same"
    assert small.settings == {"genes": 10}
    assert small.giveaway_words == ("microbe",)
    assert large.budget == Decimal(8) and large.experiment.limit is None and large.repeats == "fresh"
    assert large.giveaway_words == ("microbe", "yeast")
    assert large.told_hints == ("Some nutrients interact.",)
    assert large.framing.context == "other_system" and large.framing.origin == "invented"
    assert large.web_access == {"reason": "To look up nutrient names."}
    assert large.effective["settings"] == {"genes": 30}
    assert small.config_digest != large.config_digest
    assert small.written["budget"] == "variants[0].budget"
    assert large.written["budget"] == "budget"


@pytest.mark.parametrize("override, path", [
    ({"results": []}, "variants[0].results"),
    ({"headline": "none"}, "variants[0].headline"),
    ({"final_evaluation": {"seeds": 3}}, "variants[0].final_evaluation"),
    ({"oracle": {"kind": "wet"}}, "variants[0].oracle"),
    ({"experiment": {"request_schema": {"type": "object"}}}, "variants[0].experiment.request_schema"),
    ({"experiment": {"max_seconds": 10}}, "variants[0].experiment.max_seconds"),
    ({"final_submission": {"fields": {}}}, "variants[0].final_submission"),
    ({"held_out": {}}, "variants[0].held_out"),
    ({"name_of_task": 1}, None),
])
def test_override_outside_the_allowlist_is_h4(override, path):
    data = nutrient()
    data["variants"] = [dict({"name": "a"}, **override)]
    result = read(data)
    if path is None:
        assert find(result, "unknown_entry")
        return
    [p] = find(result, "override_not_allowed")
    assert (p.path, p.test, p.severity) == (path, "H4", "hard_failure")
    assert "A variant may override only" in p.message


def test_opposite_direction_variant_is_h4():
    data = nutrient()
    data["variants"] = [{"name": "a", "results": [{"name": "effect_error", "direction": "higher",
                                                    "meaning": "m"}]}]
    assert find(read(data), "override_not_allowed")[0].test == "H4"


def test_variant_names_are_unique_and_required():
    data = nutrient()
    data["variants"] = [{"name": "a"}, {"name": "a"}, {"budget": 3}]
    result = read(data)
    assert find(result, "invalid_value", "variants[1].name")
    assert find(result, "missing_entry", "variants[2].name")


def test_one_task_is_built_and_takes_the_top_level_entries():
    data = nutrient()
    data["tasks"] = [{"name": "growth", "budget": 5, "variants": [{"name": "x"}, {"name": "y", "budget": 2}]}]
    result = read(data)
    assert result.problems == ()
    task = result.sandbox.task("growth")
    assert [(v.name, v.budget, v.task) for v in task.variants] == [("x", Decimal(5), "growth"),
                                                                    ("y", Decimal(2), "growth")]
    assert task.variant("x").written["budget"] == "tasks[0].budget"


def test_more_than_one_task_is_not_available():
    data = nutrient()
    data["tasks"] = [{"name": "one"}, {"name": "two", "budget": 3}]
    result = read(data)
    [p] = find(result, "not_available")
    assert p.path == "tasks" and "this entry is not available in this version" in p.message
    assert [t.name for t in result.sandbox.tasks] == ["one", "two"]


def test_task_variants_replace_top_level_variants():
    data = nutrient()
    data["variants"] = [{"name": "top"}]
    data["tasks"] = [{"name": "t", "variants": [{"name": "own"}]}]
    assert [v.name for v in read(data).sandbox.task("t").variants] == ["own"]
    data["tasks"] = [{"name": "t"}]
    assert [v.name for v in read(data).sandbox.task("t").variants] == ["top"]


def test_digest_is_stable_across_key_order_and_spacing():
    data = recorded()
    reordered = json.loads(json.dumps(data), object_pairs_hook=lambda pairs: dict(reversed(pairs)))
    a = read(data).sandbox.task().variant("default")
    b = read_sandbox_text(json.dumps(reordered, indent=4)).sandbox.task().variant("default")
    assert list(reordered) != list(data)
    assert a.config_digest == b.config_digest
    assert a.config_digest == digest(a.effective)


def test_digest_changes_when_a_value_changes():
    base = read(recorded()).sandbox.task().variant("default").config_digest
    for mutate in (lambda d: d.update(budget=61),
                   lambda d: d["final_submission"]["fields"]["predictions"].update(max=1.4),
                   lambda d: d["results"][1].update(meaning="Another sentence."),
                   lambda d: d.update(repeats="fresh")):
        data = recorded()
        mutate(data)
        assert read(data).sandbox.task().variant("default").config_digest != base


def test_writing_a_default_explicitly_does_not_change_the_digest():
    base = read(recorded()).sandbox.task().variant("default").config_digest
    data = recorded()
    data["repeats"] = "same"
    data["results"][0]["role"] = "primary"
    data["release"] = {"public_review": False}
    assert read(data).sandbox.task().variant("default").config_digest == base


def test_check_notes_do_not_change_the_digest():
    base = read(recorded()).sandbox.task().variant("default").config_digest
    data = recorded()
    data["check_notes"] = [{"test": "D5", "note": "The shortcut is expected to do well.", "measured": {"x": 1}}]
    result = read(data)
    assert result.problems == ()
    assert result.sandbox.task().variant("default").config_digest == base
    assert result.sandbox.check_notes[0]["test"] == "D5"


def test_a_note_for_every_variant_has_the_variant_null():
    # Contract 13.8: "`variant` is `null` when the note covers every variant."
    data = recorded()
    data["check_notes"] = [{"test": "D5", "variant": None, "note": "Intended."},
                           {"test": "E10", "variant": "default", "note": "No such word."}]
    result = read(data)
    assert result.problems == ()
    assert result.sandbox.check_notes[0]["variant"] is None
    assert result.sandbox.check_notes[1]["variant"] == "default"
    data["check_notes"][0]["variant"] = 3
    assert [p.path for p in read(data).problems] == ["check_notes[0].variant"]


def test_the_kit_supplies_derived_entries():
    variant = read(recorded()).sandbox.task().variant("default")
    schema = {"type": "object", "properties": {"compound": {"enum": ["C1"]}}, "required": ["compound"],
              "additionalProperties": False}
    derived = derive(variant, request_schema=schema, report_schema={"type": "object"},
                     public_lists={"dose": ["0.01", "0.1"]})
    assert derived.experiment.request_schema == schema
    assert derived.effective["experiment"]["report_schema"] == {"type": "object"}
    assert derived.config_digest != variant.config_digest
    assert derived.public_lists == {"dose": ["0.01", "0.1"]}
    lists_only = derive(variant, public_lists={"dose": ["1"]})
    assert lists_only.config_digest == variant.config_digest
    assert variant.experiment.request_schema is None


def test_effective_is_a_copy():
    variant = read(recorded()).sandbox.task().variant("default")
    variant.effective["budget"] = 1
    assert variant.effective["budget"] == 60
