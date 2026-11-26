"""The report of `broadbox check` (contract 13.8): the JSON report with fixed fields, and the readable report
a coding assistant reads and relays.

The readable report opens with the review sheet, which the scientist confirms. Then: the hard failures, each with
its exception request if there is one, the flags with each flag's question for the scientist, the two gates and
the baseline table, what was not tested, the tests this version of BroadBox does not run, and the ready status
with its counts.
"""

from __future__ import annotations

import textwrap

from broadbox.spec import plain_status, ready_status
from broadbox.spec.review import STATEMENT_HEADING

from .context import Run
from .notes import answered
from .outcome import COUNTED, ERROR, FLAG, HARD_FAILURE, NOT_RUN, PASS, SKIPPED, UNCHECKED, clean, worst
from .policy import ASSISTANT, INFO, SCIENTIST
from .semantic import few_worlds_sentence, reaches
from .uninformed import family_label, family_meaning

WIDTH = 112
REPORT_VERSION = 1
SHEET_HEADING = ("Your sandbox as BroadBox understood it (the review sheet). If it describes your sandbox, say \"yes, "
                 "this is my sandbox\"; if not, say what is wrong.")
PART_1 = "1. Hard failures: fix each one, or ask the core team for an exception"
PART_2 = "2. Flags: questions for the scientist, and technical points the assistant may answer itself"
# "A flag never blocks" beside "Not ready for review: 1 flag without a note" confused scientists (rehearsals).
# Since 2026-11-21 each flag says who answers it (policy `answered_by`).
FLAGS_LEAD = (
    "Scientific advisories are recorded even without a note and never block submission. Other flags need an "
    "answer; a fix is never required if the issue is intentional and safe. Each flag "
    "says who answers it. \"Ask the scientist\" marks a question about the science: draft a note for each one with "
    "your best answer to its question, show all the drafts to the scientist with each flag in plain words, and "
    "record only what they confirm or correct. \"For the assistant\" marks a technical point: fix it if you can, or "
    "record a note with \"by\": \"assistant\" that says why it is intended. Take a technical point to the scientist "
    "instead when its answer turns on the science; then record their confirmed answer without \"by\".")
# Part 1's opening, printed when there is a hard failure.
HARD_FAILURES_LEAD = (
    "A hard failure blocks submission until it is fixed or has an exception request. Fix it if you can. If `check` "
    "is wrong for this sandbox, or met a case it did not foresee, draft a note that says why, show it to the "
    "scientist, and record it only once they confirm it, in `check_notes` of `sandbox.json` as {\"test\": \"<id>\", "
    "\"variant\": null, \"note\": \"...\"}. That note is the exception request. The core team then decides on it, "
    "before it reviews the sandbox. A note with \"by\": \"assistant\" is never an exception request.")
NOTE_BY_SCIENTIST = "Note, confirmed by the scientist"
NOTE_BY_ASSISTANT = "Note, answered by the assistant (the scientist has not seen it)"
FOR_ASSISTANT = ("Fix it if you can. If it is intended, record a note that says why, with \"by\": \"assistant\".")
NEEDS_SCIENTIST = ("A note with \"by\": \"assistant\" does not answer this question: it needs the scientist. Show "
                   "them the question and the note, and record the answer they confirm without \"by\".")
NOT_LOADED_LEAD = ("A hard failure blocks submission until it is fixed or has an exception request. `sandbox.json` "
                   "does not load yet, so `check` cannot read an exception request from it: fix what stops it "
                   "loading first.")


def _how_many(n: int, k: int, words: str, none: str = "") -> str:
    """", both answered" and the like: how many of n have what `words` names; `none` when no one has."""
    if not n:
        return ""
    if not k:
        return f", {none}" if none else ""
    if k == n:
        return f", {'' if n == 1 else 'both ' if n == 2 else 'all '}{words}"
    return f", {k} {words}"


def counts_line(readiness: dict) -> str:
    """The counts under the status, in words a scientist knows (rehearsals of 2026-11-20: "defaults taken without
    a decision" meant nothing to them). `check` and `pack` both print it. Since 2026-11-21 flags the assistant may
    answer itself are counted apart from the questions for the scientist; a readiness without that split (an older
    report) counts every flag as a question."""
    hard = readiness["hard_failures"]
    requested = readiness.get("hard_failures_with_request") or 0
    flags = readiness.get("flags_for_scientist", readiness["flags"])
    noted = flags - readiness.get("flags_without_note_for_scientist", readiness["flags_without_note"])
    line = (f"Problems that block submission (hard failures): {hard}"
            f"{_how_many(hard, requested, 'with a request for an exception')}. "
            f"Questions for you (flags): {flags}"
            f"{_how_many(flags, noted, 'answered', 'not answered yet' if flags == 1 else 'none answered yet')}. ")
    technical = readiness.get("flags_for_assistant") or 0
    if technical:
        done = technical - (readiness.get("flags_without_note_for_assistant") or 0)
        none = "not answered yet" if technical == 1 else "none answered yet"
        line += f"Technical flags your assistant answers: {technical}{_how_many(technical, done, 'answered', none)}. "
    if readiness.get("advisory_flags"):
        line += (f"Scientific advisories (optional notes): {readiness['advisory_flags']}, "
                 f"{readiness['advisory_flags_without_note']} without a note. ")
    return line + (f"Lines you answered \"not sure\", left at BroadBox's standard setting: "
                   f"{readiness['defaults_without_decision']}.")


MODE_WORDS = {("quick", "inline"): "quick mode", ("full", "docker"): "full mode",
              ("full", "worker"): "full mode's tests (worker process, no container)"}


def _wrap(text: str, indent: int, first: str | None = None) -> str:
    pad = " " * indent
    return textwrap.fill(" ".join(str(text).split()), width=WIDTH, initial_indent=first if first is not None else pad,
                         subsequent_indent=pad, break_long_words=False, break_on_hyphens=False)


def _num(x, digits: int = 2) -> str:
    if x is None:
        return "n/a"
    if abs(x) < 0.095 and x != 0 and digits == 2:
        return f"{x:.3f}"
    return f"{x:.{digits}f}"


# --- the JSON report ----------------------------------------------------------------------------------------------

def _variant_findings(run: Run, vr) -> dict:
    out = {}
    for f in run.rec.findings:
        if vr is None or f.variant in (None, vr.name) and (f.task in (None, vr.task) or not run.several_tasks):
            out.setdefault(f.test, []).append(f)
    return out


def _test_entry(run: Run, test_id: str, found: list) -> dict:
    entry_policy = run.policy.test(test_id)
    status = worst(f.status for f in found) if found else SKIPPED
    main = next((f for f in found if f.status == status), None)
    entry = {"id": test_id, "name": entry_policy.name, "level": entry_policy.level,
             "severity": main.severity if main is not None else entry_policy.worst_severity, "status": status}
    if main is not None:
        entry.update({k: v for k, v in main.to_dict().items() if k not in ("id", "severity", "status")})
    others = [f for f in found if f is not main and f.status in (HARD_FAILURE, FLAG, ERROR, UNCHECKED)]
    if others:
        entry["findings"] = [f.to_dict() for f in [main] + others]
    return entry


def build_report(run: Run, sheets: dict, *, commit, dirty, unused_notes, seconds: float, version: str) -> dict:
    rec, policy = run.rec, run.policy
    overall = {}
    for test_id in policy.tests:
        found = [f for f in rec.findings if f.test == test_id]
        overall[test_id] = worst(f.status for f in found) if found else SKIPPED
    counts = {s: 0 for s in COUNTED}
    for status in overall.values():
        counts[status] += 1
    # Every flag count without "advisory" in its name counts only the flags that need a note; the scientific
    # advisories (policy `advisory_flags`) are counted apart, so the counts line, the status and the JSON agree.
    # The unit is a test: a test with a finding of each kind counts once on each side.
    needs = [f for f in rec.findings if f.status == FLAG and not f.advisory and overall[f.test] == FLAG]
    advisory = [f for f in rec.findings if f.status == FLAG and f.advisory and overall[f.test] == FLAG]
    unanswered = sorted({f.test for f in needs if not answered(f)})
    counts["flags_without_note"] = len(unanswered)
    routed = _routed_counts(rec, overall)
    counts.update(routed)
    counts["advisory_flags"] = len({f.test for f in advisory})
    counts["advisory_flags_without_note"] = len({f.test for f in advisory if not answered(f)})
    # A test whose status is a hard failure has an exception request when every one of its hard failures, and
    # every flag it also raised, has a note that still holds.
    unrequested = sorted({f.test for f in rec.findings if f.status in (HARD_FAILURE, FLAG) and not f.advisory and not answered(f)
                          and overall[f.test] == HARD_FAILURE})
    counts["hard_failures_without_request"] = len(unrequested)
    counts["hard_failures_with_request"] = counts[HARD_FAILURE] - len(unrequested)
    not_sure = 0
    for spec in (run.spec or {}).values() if isinstance(run.spec, dict) else ():
        not_sure += len(spec.not_sure)
    full = run.mode == "full" and run.backend == "docker"
    readiness = {"full_mode": full, "hard_failures": counts[HARD_FAILURE],
                 "hard_failures_with_request": counts["hard_failures_with_request"],
                 "hard_failures_without_request": len(unrequested), "flags": len({f.test for f in needs}),
                 "flags_without_note": len(unanswered), **routed,
                 "defaults_without_decision": not_sure, "errors": counts[ERROR],
                 "advisory_flags": counts["advisory_flags"],
                 "advisory_flags_without_note": counts["advisory_flags_without_note"]}
    readiness["status"] = ready_status(hard_failures=counts[HARD_FAILURE],
                                       hard_failures_without_request=len(unrequested), flags=readiness["flags"],
                                       flags_without_note=len(unanswered), defaults_without_decision=not_sure,
                                       full_mode=full)
    broken = [t for t, status in overall.items() if status == ERROR]
    if broken:
        # A test that failed inside BroadBox was not run, so nothing is ready. The line says whose it is to fix.
        lead = "Not ready for review: "
        before = readiness["status"][len(lead):].rstrip(".") + "; " if readiness["status"].startswith(lead) else ""
        readiness["status"] = (f"{lead}{before}{len(broken)} test{'s' if len(broken) != 1 else ''} failed inside "
                               f"BroadBox itself ({', '.join(broken)}). That is BroadBox's to fix, and nothing in "
                               "the sandbox causes it. Send `.broadbox/check-report.json` to BroadBox.")
    readiness["plain"] = plain_status(hard_failures=counts[HARD_FAILURE],
                                      hard_failures_without_request=len(unrequested), flags=readiness["flags"],
                                      flags_without_note=len(unanswered), full_mode=full, errors=len(broken),
                                      flags_for_assistant=routed["flags_for_assistant"],
                                      flags_for_scientist=routed["flags_for_scientist"],
                                      flags_without_note_for_assistant=routed["flags_without_note_for_assistant"],
                                      flags_without_note_for_scientist=routed["flags_without_note_for_scientist"])
    if advisory:
        readiness["plain"] = readiness["plain"].replace("raised no question for you",
                                                       "raised no question that requires an answer before submission")
        readiness["plain"] += (" Scientific advisories describe what the sandbox does or does not yet demonstrate. "
                               "They are retained for review; answering them is optional.")
    variants = []
    for vr in run.variants:
        found = _variant_findings(run, vr)
        sheet = sheets.get(vr.key)
        entry = {"variant": vr.name, "stage": None}
        if run.several_tasks:
            entry["task"] = vr.task
        entry.update({
            "review_sheet": sheet.text if sheet is not None else None,
            "digests": vr.digests,
            "worlds": [{"world": cw.label, "seed": cw.seed, "source": cw.world.record.get("source", "local"),
                        "hidden_state_digest": cw.world.record.get("hidden_digest")} for cw in vr.worlds],
            "tests": [_test_entry(run, t, found.get(t, [])) for t in policy.tests],
            "baselines": vr.baselines,
            "gates": {k: {"status": g["status"], "tests": g["tests"], "words": g.get("words")}
                      for k, g in vr.gates.items()},
            "facts": _facts(vr),
            "not_tested": _not_tested(run, vr),
        })
        variants.append(entry)
    first = next((s for s in sheets.values() if s is not None), None)
    report = {
        "report": "broadbox-check", "report_version": REPORT_VERSION, "check_version": version,
        "policy": {"version": policy.version, "profile": policy.profile}, "mode": run.mode,
        "backend": run.backend,
        "sandbox": {"name": run.sandbox.name if run.sandbox is not None else None, "repo_commit": commit,
                    "repo_dirty": dirty, "image_digest": run.image_digest,
                    "hidden_system": sorted({str(vr.variant.framing.origin) for vr in run.variants
                                             if getattr(vr.variant, "framing", None) is not None
                                             and vr.variant.framing.origin})},
        "counts": counts,
        "review_sheet": first.paragraph if first is not None else None,
        "variants": variants,
        "tests": [_test_entry(run, t, [f for f in rec.findings if f.test == t]) for t in policy.tests]
        if not run.variants else None,
        "not_run_in_this_version": [{"id": t, "name": e.name} for t, e in policy.tests.items() if not e.built],
        "written_by_check": list(run.drafts), "agent_view": list(run.views), "notices": list(run.notices),
        "unused_notes": list(unused_notes),
        "readiness": readiness,
        "seconds": round(seconds, 2),
        "timings": [{"variant": v, "tests": t, "stage": s, "seconds": x} for v, t, s, x in run.timings],
        "depth": run.depth,
        "call_seconds": _call_seconds(run),
    }
    if report["tests"] is None:
        del report["tests"]
    return clean_report(report)


def _routed_counts(rec, overall: dict) -> dict:
    """The flags by who answers them (2026-11-21). The unit is a test, once for each person who answers part of
    it: C12 with a flag of each kind counts once among the questions for the scientist and once among the
    assistant's technical flags. A test counts as answered for a person when every flag finding routed to them has
    an answering note. `flags_answered_by_assistant` counts the assistant's answered tests whose answer is a note
    by the assistant, which the scientist never saw. Scientific advisories are left out: they need no note."""
    groups: dict = {SCIENTIST: {}, ASSISTANT: {}}
    for f in rec.findings:
        if f.status == FLAG and overall.get(f.test) == FLAG and not f.advisory:
            groups[ASSISTANT if f.answered_by == ASSISTANT else SCIENTIST].setdefault(f.test, []).append(f)
    out = {}
    for who, tests in groups.items():
        out[f"flags_for_{who}"] = len(tests)
        out[f"flags_without_note_for_{who}"] = sum(1 for fs in tests.values() if not all(answered(f) for f in fs))
    out["flags_answered_by_assistant"] = sum(
        1 for fs in groups[ASSISTANT].values()
        if all(answered(f) for f in fs) and any(f.note_by == "assistant" for f in fs))
    return out


def clean_report(value):
    if isinstance(value, dict):
        return {str(k): clean_report(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [clean_report(v) for v in value]
    return clean(value)


def _facts(vr) -> dict:
    f = vr.facts
    possible, budget = f.get("possible_requests"), vr.variant.budget
    share = None
    if possible and budget is not None and vr.interactive:
        share = float(budget) / possible
    table = None
    if vr.sheet is not None and vr.rt is not None and vr.rt.kit is not None:
        from .sheet import table_summary

        t = table_summary(vr)
        table = {"key_counts": t.key_counts, "replicates_per_condition": t.replicates_per_condition,
                 "combinations_never_measured": t.combinations_never_measured,
                 "value_ranges": {k: list(v) for k, v in (t.value_ranges or {}).items()}}
    return {
        "budget_share_of_requests": share, "possible_requests": str(possible) if possible is not None and
        possible > 10 ** 15 else possible, "refused_requests": f.get("refused_requests"),
        "top_of_scale_reached": f.get("top_of_scale_reached"), "order_test": f.get("order_test"),
        "identical_report_share": None, "reports_differ": f.get("reports_differ"),
        "largest_report_chars": f.get("largest_report_chars"),
        "slowest_experiment_s": f.get("slowest_experiment_s"), "names_not_found": f.get("names_not_found", []),
        "not_sure_choices": f.get("not_sure_choices", []), "table_summary": table,
        "small_answer_spaces": f.get("small_answer_spaces"),
        "best_reference_strategy": f.get("best_reference_strategy"),
        "builtin_not_played": dict(f.get("builtin_not_played") or {}),
    }


SLOW_RUN_SECONDS = 60


def _slowest(run: Run, report: dict) -> str | None:
    """One line on where a slow run spent its time (2026-11-25), so that the assistant can rerun only what it is
    fixing (`--only`); None for a run under a minute."""
    if report["seconds"] < SLOW_RUN_SECONDS or not run.timings:
        return None
    rows = sorted(((x, v, t, s) for v, t, s, x in run.timings), key=lambda row: -row[0])[:5]
    parts = []
    for seconds, variant, tests, stage in rows:
        name = ", ".join(tests) if tests else stage.replace("_", " ")
        where = f" ({variant})" if variant and run.several_variants else ""
        parts.append(f"{name}{where} {seconds:.0f} s")
    calls = report.get("call_seconds") or {}
    each = [f"one {what} about {_fmt_seconds(s)}" for what, s in (("experiment", calls.get("experiment")),
                                                                    ("scoring", calls.get("scoring"))) if s]
    light = ("" if run.depth == "light" else " While you fix findings, `--only` reruns some tests and `--depth light` "
             "runs every test with fewer requests and random answers.")
    return (f"This run took {report['seconds']:.0f} seconds" + (f" ({', '.join(each)})" if each else "")
            + ". The slowest tests: " + "; ".join(parts)
            + ". Every stage's time is in the JSON report, under `timings`." + light)


def _fmt_seconds(s: float) -> str:
    return f"{s:.0f} s" if s >= 10 else f"{s:.1f} s" if s >= 0.1 else f"{s * 1000:.0f} ms"


def _call_seconds(run: Run) -> dict:
    """The mean time of one experiment (A3's calls) and of one scoring (every scorer), for the assistant to judge
    how long a run will take (2026-11-25)."""
    total, n = run.call_seconds["experiment"]
    scored = [cw.scorer for vr in run.variants for cw in vr.worlds if getattr(cw, "scorer", None) is not None]
    s_total, s_n = sum(x.seconds for x in scored), sum(x.calls for x in scored)
    return {"experiment": round(total / n, 4) if n else None, "scoring": round(s_total / s_n, 4) if s_n else None}


def _not_tested(run: Run, vr) -> list[str]:
    v = vr.variant
    out = ["Whether the hidden data, or the rule, can be found anywhere else (a question for review).",
           "Leaks that need reasoning, such as combining two allowed experiments to work out a held-out case."]
    out += list(vr.not_tested)
    for name, f in v.final_submission.fields.items():
        if f.type == "text":
            who = "read by reviewers" if f.role == "reviewed" else "free text"
            out.append(f"The `{name}` field (free text, {who}).")
    judged = [r.name for r in v.results if r.method == "judged"]
    if judged:
        out.append("The judged results (" + ", ".join(judged) + "): people judge them. `check` tests only that "
                   "the rubric is complete.")
    flagged = set(vr.facts.get("no_range_fields") or ())
    for name, reason in (vr.facts.get("unsupported_fields") or {}).items():
        out.append(f"Random uninformed answers: {reason}" + (" (see C2)." if name in flagged else "."))
    for stop in vr.facts.get("sampler_stops") or ():
        out.append(stop)
    if run.backend != "docker":
        out.append("The sandbox's image and container: built and tested only in full mode, which needs Docker. "
                   "BroadBox runs full mode on every submitted version.")
    return out


# --- the readable report ------------------------------------------------------------------------------------------

def _variants_words(run: Run) -> str:
    names = [vr.name for vr in run.variants]
    if not names:
        return "no variant could be read"
    worlds = run.variants[0].worlds
    if not worlds:
        instances = "no check world was built"
    elif worlds[0].seed is None:
        instances = "1 hidden instance (fixed)"
    else:
        instances = (f"{len(worlds)} check worlds per variant (public seeds "
                     + ", ".join(str(w.seed) for w in worlds) + ")")
    tasks = ""
    if run.several_tasks:
        tasks = f"{len(run.sandbox.tasks)} tasks (" + ", ".join(t.name for t in run.sandbox.tasks) + "), "
    return (f"{tasks}{len(names)} variant{'s' if len(names) != 1 else ''} ({', '.join(names)}), no stages, "
            f"{instances}")


def _group(findings: list) -> list:
    """Findings that say the same thing in several variants are printed once (contract 13.1 rule 6)."""
    groups: dict = {}
    for f in findings:
        key = (f.test, f.part, f.message, f.fix, f.where)
        groups.setdefault(key, []).append(f)
    return list(groups.values())


def _scope(run: Run, group: list) -> str:
    names = [f.variant for f in group if f.variant]
    if not names or not run.several_variants:
        return ""
    names = list(dict.fromkeys(names))
    if len(names) == len(run.variants):
        return " (every variant)"
    return f" (variant{'s' if len(names) > 1 else ''} {', '.join(names)})"


def _entries(run: Run, found: list, *, flag: bool) -> list[str]:
    """One block per test, in the order of contract 13.7: the test's name once, then each thing it found with
    the place to change, the measured values in words, and what to do."""
    lines = []
    for test_id in run.policy.tests:
        mine = [f for f in found if f.test == test_id]
        if not mine:
            continue
        lines.append(_wrap(run.policy.test(test_id).name, 7, first=f"  {test_id:<5}"))
        for group in _group(mine):
            lines += _entry_lines(run, group, flag=flag)
    return lines


def _entry_lines(run: Run, group: list, *, flag: bool) -> list[str]:
    f = group[0]
    pad, first = 8, "    - "
    scope = _scope(run, group).strip()
    lines = []
    technical = flag and f.answered_by == ASSISTANT
    if flag and f.advisory:
        lines.append(_wrap("Scientific advisory (optional note): " + (f.question or f.fix or "See finding below."),
                           pad, first=first))
        first = "      "
    elif technical:
        # A technical flag (policy `answered_by`): what the assistant does comes first.
        lines.append(_wrap(f"For the assistant: {f.fix + ' ' if f.fix else ''}{FOR_ASSISTANT}", pad, first=first))
        first = "      "
    elif flag and f.question:
        # The plain question comes first: it is what the assistant drafts an answer to and brings to the scientist.
        lines.append(_wrap(f"Ask the scientist: \"{f.question}\"", pad, first=first))
        first = "      "
    if f.where:
        lines.append(_wrap(f"Where: {f.where}" + (f" {scope}" if scope else ""), pad, first=first))
        first = "      "
    elif scope:
        lines.append(_wrap(scope.strip("()").capitalize() + ".", pad, first=first))
        first = "      "
    if f.message:
        lines.append(_wrap(f"Found: {f.message}", pad, first=first))
        first = "      "
    if f.fix and (not technical or f.advisory):
        lead = "Consider: " if f.advisory else ("What to do: " if flag else "Fix: ")
        lines.append(_wrap(lead + f.fix, pad, first=first))
    if technical and f.question and not f.advisory:
        lines.append(_wrap(f"If the answer turns on the science, ask the scientist instead: \"{f.question}\"", pad,
                           first="      "))
    if flag:
        lines += _note_lines(run, group, pad, technical)
    elif _holds_notes(run):
        lines += _request_lines(run, group, pad)
    return lines


def _note_lines(run: Run, group: list, pad: int, technical: bool) -> list[str]:
    """Under a flag: its note, saying who answered it, or the JSON form of the note still to write."""
    f = group[0]
    states = {x.note_state for x in group}
    noted = [x for x in group if x.note is not None]
    lines = []
    if noted:
        label = NOTE_BY_ASSISTANT if noted[0].note_by == "assistant" else NOTE_BY_SCIENTIST
        lines.append(_wrap(f"{label}: \"{noted[0].note.get('note')}\"", pad, first="      "))
    if noted and len(noted) == len(group) and states == {"answered"}:
        return lines
    if "needs_scientist" in states:
        return lines + [_wrap("Optional: seek the scientist's confirmation before recording their answer."
                              if f.advisory else NEEDS_SCIENTIST, pad, first="      ")]
    if noted and "changed" in states:
        if f.advisory:
            return lines + [_wrap("The measured values changed; the earlier note may no longer apply. "
                                  "Updating it is optional.", pad, first="      ")]
        return lines + [_wrap("The measured values changed since this note was written, so the flag counts as new. "
                              "Ask the question again, update the note, and delete the note's `measured` entry in "
                              "`sandbox.json`; `check` writes it again.", pad, first="      ")]
    missing = [x.variant for x in group if x.note is None and x.variant]
    which = f" for {', '.join(missing)}" if noted and missing else ""
    variant = (f"\"{f.variant}\"" if f.variant and run.several_variants
               and len({x.variant for x in group}) < len(run.variants) else "null")
    if f.advisory:
        by = ', "by": "assistant"' if technical else ""
        return lines + [_wrap(f"No note yet{which}; optional, not required for submission. "
                              f'If recording a note: {{"test": "{f.test}", "variant": {variant}{by}, "note": "..."}}.',
                              pad, first="      ")]
    if technical:
        return lines + [_wrap(f"No note yet{which}. If it is intended, write in `check_notes` of `sandbox.json`: "
                              f"{{\"test\": \"{f.test}\", \"variant\": {variant}, \"by\": \"assistant\", \"note\": "
                              "\"...\"}; with the scientist's confirmed answer, leave out \"by\".", pad,
                              first="      ")]
    return lines + [_wrap(f"No note yet{which}. Write the note the scientist confirmed in `check_notes` of "
                          f"`sandbox.json`: {{\"test\": \"{f.test}\", \"variant\": {variant}, \"note\": \"...\"}}.",
                          pad, first="      ")]


def _holds_notes(run: Run) -> bool:
    """`sandbox.json` loaded, so its `check_notes` were read. A file that does not load holds no request."""
    return run.sandbox is not None and not run.config_broken


def _request_lines(run: Run, group: list, pad: int) -> list[str]:
    """Under a hard failure: whether an exception is requested, with the note."""
    states = {x.note_state for x in group}
    noted = [x for x in group if x.note is not None]
    if noted and len(noted) == len(group) and states == {"answered"}:
        return [_wrap(f"Exception requested: \"{noted[0].note.get('note')}\"", pad, first="      ")]
    if "needs_scientist" in states:
        return [_wrap(f"{NOTE_BY_ASSISTANT}: \"{noted[0].note.get('note')}\"", pad, first="      "),
                _wrap("This is no exception request: only the scientist can ask for an exception. Show them the hard "
                      "failure and the note, and record it without \"by\" once they confirm it.", pad,
                      first="      ")]
    if noted and "changed" in states:
        return [_wrap(f"Exception requested: \"{noted[0].note.get('note')}\"", pad, first="      "),
                _wrap("This hard failure changed since the request was written, so the request counts as none. "
                      "Show the scientist the hard failure again, update the note if they still ask for the "
                      "exception, and delete the note's `measured` entry in `sandbox.json`; `check` writes it "
                      "again.", pad, first="      ")]
    missing = [x.variant for x in group if x.note is None and x.variant]
    which = f" for {', '.join(missing)}" if noted and missing else ""
    if group[0].variant and run.several_variants and len({x.variant for x in group}) < len(run.variants):
        # A request for one variant names it; the opening of part 1 gives the form for every variant.
        return [_wrap(f"No exception requested{which}. A request for this variant would be {{\"test\": "
                      f"\"{group[0].test}\", \"variant\": \"{group[0].variant}\", \"note\": \"...\"}}.", pad,
                      first="      ")]
    return [_wrap(f"No exception requested{which}.", pad, first="      ")]


def _gate_detail(run: Run, vr, gate: str) -> str:
    g = vr.gates.get(gate) or {}
    words = g.get("words", "not checked")
    rec = run.rec
    if g.get("status") != PASS:
        return words
    pooled = next((b["pooled"] for b in vr.baselines.values() if b.get("role") == "primary" and b.get("pooled")),
                  None)
    if gate == "gate_1":
        d2 = next((f for f in rec.for_test("D2", vr.name) if f.status == PASS and f.measured
                   and f.part != "built_in"), None)
        if d2 is None:
            return words
        m = d2.measured
        marks = [v for v in (m.get("p95") or {}).values() if v is not None]
        mark = " and ".join(_num(v) for v in marks)
        if m.get("coarse"):
            return (f"shown (the scripted reference strategy {m.get('strategy')} scores {_num(m.get('mean'))} on "
                    f"average over the {m.get('worlds')} check world{'s' if m.get('worlds') != 1 else ''}; a "
                    f"random answer's average reaches {(pooled and reaches(pooled)) or mark or 'n/a'}. The result "
                    f"takes only {m.get('distinct_values')} different values, so the check worlds are compared "
                    "together)")
        many = f", on at least {len(vr.worlds) - 1} of {len(vr.worlds)} check worlds" if len(vr.worlds) > 1 else ""
        return (f"shown (the scripted reference strategy {m.get('strategy')} scores {_num(m.get('score'))}, above "
                f"the 95th percentile of each random family{', ' + mark if mark else ''}, and above every fixed "
                f"answer{many})")
    c4 = next((f for f in rec.for_test("C4", vr.name) if f.status == PASS and f.measured), None)
    if c4 is None:
        return words
    m = c4.measured
    kind = {"true_answer": "the true answer", "best_known": "the best known answer"}.get(
        vr.variant.final_evaluation.reference_kind, "the reference answer")
    many = " on every check world" if len(vr.worlds) > 1 else ""
    if m.get("coarse"):
        marks = " and ".join(_num(v) for v in (m.get("p95") or {}).values() if v is not None)
        return (f"shown (the reference answer, {kind}, scores {_num(m.get('reference'))} on average over the "
                f"{m.get('worlds')} check world{'s' if m.get('worlds') != 1 else ''}; a random answer's average "
                f"reaches {(pooled and reaches(pooled)) or marks or 'n/a'}. The result takes only "
                f"{m.get('distinct_values')} different values, so the check worlds are compared together)")
    return (f"shown (the reference answer, {kind}, scores {_num(m.get('reference'))}, above all "
            f"{m.get('uninformed_total')} random answers and every fixed answer{many})")


def _row(label: str, score, remark: str = "") -> str:
    head = ""
    if len(label) > 47:     # a long label gets a line of its own, so that nothing is cut
        head, label = _wrap(label, 6, first="    ") + "\n", ""
    line = f"    {label:<48}{score:>14}"
    return head + ((line + "   " + remark).rstrip() if remark else line.rstrip())


def _score(x, status=None) -> str:
    if x is None:
        return f"({status})" if status and status != "scored" else "n/a"
    text = f"{x:.2f}"
    return "0.00" if text == "-0.00" else text


def _above(flag) -> str:
    return {True: "above uninformed", False: "not above uninformed", None: ""}[flag]


# The remark on a row of the main result's table whose score is the review sheet's one bar for "better than
# guessing" (rehearsal of 2026-11-22).
BAR_SET_BY = "sets the review sheet's bar for better than guessing"


def _remarks(*parts) -> str:
    """Remarks joined with "; ", leaving out empty ones and the trailing "; " that `mark` gives."""
    return "; ".join(p.strip().rstrip(";") for p in parts if p and p.strip().rstrip(";"))


MODEL_LABEL = "a model's answer without experiments"


def _table(vr, name: str, b: dict, w: dict) -> list[str]:
    """One result on one check world, as raw scores (since 2026-11-21 the scaled column is gone: raw results are
    the record)."""
    direction = {"higher": "higher is better", "lower": "lower is better"}.get(b["direction"], "never ranked")
    role = "primary" if b["role"] == "primary" else f"{b['role'] or 'supporting'}; information only"
    sample = "; sample only" if w.get("sample_only") else ""
    world = f" Check world: {w['world']}." if len(vr.worlds) > 1 else ""
    scored_families = [u for u in w["uninformed"] if u.get("scored")]
    means = [u["mean"] for u in scored_families if u.get("mean") is not None]
    # The floor counts each kind of random answer by its median; beside it, what random answers score on average,
    # so that "Floor 0.00" on a yes-or-no result does not read as "guessing scores zero" (creator trials).
    average = ("; random answers average " + " and ".join(_score(m) for m in means)) if means else ""
    floor = f" Floor {_score(w['floor'])}{average}." if w["floor"] is not None else " Floor: not available."
    lines = [_wrap(f"Result \"{name}\" ({role}, {direction}{sample}).{floor}{world}", 4, first="  ")]
    # The review sheet's one bar for "better than guessing" on the main result: the rows that set it say so, so
    # the assistant can explain the number. A coarse result's bar is over averages, in the paragraph below.
    bar = w.get("bar") if b["role"] == "primary" and not b.get("pooled") and not vr.wet else None

    def sets_bar(value) -> bool:
        return bar is not None and value is not None and abs(value - bar) <= 1e-9 * max(1.0, abs(bar))

    lines.append(f"    {'':<48}{'score':>14}")
    floor_marked = False

    def mark(score):
        nonlocal floor_marked
        if not floor_marked and score is not None and w["floor"] is not None and abs(score - w["floor"]) < 1e-12:
            floor_marked = True
            return "the floor; "
        return ""

    ref = w.get("reference")
    kind_words = "reference"
    if ref:
        kind_words = {"true_answer": "true answer", "best_known": "best known answer",
                      "sample": "sample answer"}.get(ref["kind"], "reference")
        lines.append(_row(f"reference answer ({kind_words})", _score(ref["score"], ref.get("status")),
                          f"SD {_score(ref['sd'])} across evaluation seeds" if ref.get("sd") else ""))
    if w["ceilings"].get("replicates"):
        lo, hi = w["ceilings"]["replicates"]
        digits = 3 if _score(lo) == _score(hi) and lo != hi else 2
        lines.append(_row("your replicates against each other", f"{lo:.{digits}f} to {hi:.{digits}f}",
                          "about the best any answer can expect"))
    role_words = {"reference": "scripted reference strategy", "shortcut": "scripted shortcut strategy",
                  "uninformed": "scripted uninformed strategy"}
    for kind in ("reference", "shortcut", "uninformed"):
        for s in w["strategies"]:
            if s["role"] != kind:
                continue
            remark = "; ".join(x for x in (_above(s["above_uninformed"]), f"{s['experiments']} experiments") if x)
            lines.append(_row(f"{role_words[kind]}  {s['name']}", _score(s["score"], s.get("status")), remark))
    for key, label in (("human_designed", "human-designed baseline"), ("model_without_experiments", MODEL_LABEL)):
        for h in w.get(key) or ():
            if h["problem"]:
                lines.append(_row(f"{label}  {h['name']}", "n/a", "not scored; see below"))
                continue
            lines.append(_row(f"{label}  {h['name']}", _score(h["score"], h.get("status")),
                              _above(h["above_uninformed"])))
    for u in w["uninformed"]:
        words = u["words"]
        if u["family"] == "reference_permuted":
            words = ("true" if kind_words == "true answer" else "reference") + " values permuted"
        if not u.get("scored"):
            lines.append(_row(f"uninformed, {words}", "n/a", f"{u['draws']} draws, none with a value"))
            continue
        average = f", average {_score(u['mean'])}" if u.get("mean") is not None else ""
        sets = f"; its 95th percentile {BAR_SET_BY}" if sets_bar(u.get("p95")) else ""
        lines.append(_row(f"uninformed, {words}", _score(u["median"]),
                          f"{mark(u['median'])}{u['draws']} draws, median shown{average}, SD {_score(u['sd'])}, "
                          f"95th percentile {_score(u['p95'])}, best {_score(u['best'])}{sets}"))
    ex = w.get("example_submission")
    if ex and ex.get("drafted_by_check"):
        lines.append(_row("the example final submission (check's draft)", _score(ex["score"], ex.get("status")),
                          "placeholder values that check wrote; not a baseline"))
    elif ex:
        lines.append(_row("the example final submission (examples/)", _score(ex["score"], ex.get("status")),
                          "the creator's example; not a baseline"))
    unscored: dict = {}
    for f in w["fixed"]:
        if f["score"] is None:
            unscored[f.get("status")] = unscored.get(f.get("status"), 0) + 1
            continue
        label = "uninformed, " + (f["shape"].replace("_", " ") if f["kind"] == "prior" else f["words"])
        lines.append(_row(label, _score(f["score"]),
                          _remarks(mark(f["score"]), BAR_SET_BY if sets_bar(f["score"]) else "")))
    for f in w["placeholders"]:
        if f["score"] is None:
            unscored[f.get("status")] = unscored.get(f.get("status"), 0) + 1
            continue
        lines.append(_row("placeholder, " + f["words"], _score(f["score"]),
                          _remarks(mark(f["score"]), "BroadBox labels it a placeholder",
                                   BAR_SET_BY if sets_bar(f["score"]) else "")))
    for status, n in unscored.items():
        why = " (the sample results hold no measurement of them)" if w.get("sample_only") else ""
        lines.append(_wrap(f"{n} fixed uninformed answer{'s' if n != 1 else ''} got the status "
                           f"`{status}` and no value{why}.", 4))
    for o in w.get("other_world_reference") or ():
        lines.append(_row(f"another instance's reference answer ({o['from']})", _score(o["score"]), "control"))
    for key in ("human_designed", "model_without_experiments"):
        for h in w.get(key) or ():
            if h["problem"]:
                lines.append(_wrap(f"`{h['file']}` was not scored: {h['problem']}.", 4))
    if w.get("not_applicable"):
        lines.append(_wrap("Not offered, because a rule of `validate_submission` refuses them: "
                           + ", ".join(w["not_applicable"]) + ".", 4))
    if w["draws"] and w["draws"] < 100 and w["uninformed"]:
        lines.append(_wrap(f"{w['draws']} random answers were drawn per family, as many as fit this mode's time "
                           f"allowance. The smallest share this can resolve is 1 in {w['draws'] + 1}.", 4))
    return lines


def _who(vr) -> list[str]:
    """What each strategy knows and who made each human-designed baseline, once per variant."""
    lines, seen = [], set()
    for b in vr.baselines.values():
        for w in b["worlds"][:1]:
            for s in w["strategies"]:
                if s["name"] not in seen:
                    seen.add(s["name"])
                    built = " (built in)" if s.get("built_in") else ""
                    lines.append(_wrap(f"The scripted {s['role']} strategy {s['name']}{built} knows: "
                                       f"{s['knows'].rstrip('.')}.", 4))
            for h in w["human_designed"]:
                if h["name"] not in seen and not h["problem"]:
                    seen.add(h["name"])
                    lines.append(_wrap(f"The human-designed baseline {h['name']} was made by {h['made_by']}: "
                                       f"{str(h['description']).rstrip('.')}.", 4))
            for h in w.get("model_without_experiments") or ():
                if h["name"] not in seen and not h["problem"]:
                    seen.add(h["name"])
                    lines.append(_wrap(f"The model's answer without experiments {h['name']} ({h['file']}) came "
                                       f"from {h['model']}, run by {h['made_by']}, which saw only what the agent "
                                       f"sees at the start: {str(h['description']).rstrip('.')}.", 4))
    return lines


BUILTIN_ROLES = {"global_mean": "a shortcut", "group_mean": "a reference strategy"}


def builtin_left_out(vr) -> str | None:
    """One line: the replay kit's strategies that are not in the score tables, and why (creator trials of
    2026-11-20: their rows vanished with no word beside the tables)."""
    gone = vr.facts.get("builtin_not_played") or {}
    if not gone:
        return None
    by_reason: dict = {}
    for name in sorted(gone, key=lambda n: (n != "global_mean", n)):
        by_reason.setdefault(str(gone[name]).rstrip("."), []).append(name)
    sentences = []
    for why, names in by_reason.items():
        named = " and ".join(f"`{n}` ({BUILTIN_ROLES.get(n, 'a strategy')})" for n in names)
        many = len(names) > 1
        sentences.append(f"BroadBox's built-in strateg{'ies' if many else 'y'} {named} "
                         f"{'were' if many else 'was'} left out of the tables above, because {why}.")
    many = len(gone) > 1
    return " ".join(sentences) + (f" This is a limit of the built-in strateg{'ies' if many else 'y'} and no fault "
                                  "of the sandbox.")


def _pooled_lines(b: dict, full_worlds: int | None = None) -> list[str]:
    """A coarse result: what its tests compared, over the check worlds together, and for a yes-or-no main result
    how often a random answer is right on most check worlds."""
    p = b.get("pooled")
    if not p:
        return []
    n = p["worlds"]
    bits = []
    if p.get("reference") is not None:
        bits.append(f"reference answer {_score(p['reference'])}")
    for s in p["strategies"] + list(p.get("model_without_experiments") or ()):
        bits.append(f"{s['name']} {_score(s['mean'])} ({_above(s['above_uninformed']) or 'no comparison'})")
    marks = reaches(p)
    if marks:
        bits.append("a random answer's average reaches " + marks)
    fixed = [v for v in p["fixed"].values() if v is not None]
    if fixed:
        bits.append(f"the best fixed uninformed answer {_score(max(fixed) if b['direction'] != 'lower' else min(fixed))}")
    lead = (f"This result is coarse: it took {p['distinct_values']} different value"
            f"{'s' if p['distinct_values'] != 1 else ''} over {p['scored_answers']} scored answers. On one check "
            "world a random answer ties the best score too often to compare with, so the tests compare averages "
            f"over the {n} check world{'s' if n != 1 else ''}: ")
    tail = "" if p.get("separable") else (" Even the reference answer's average is not above the uninformed "
                                          "answers', so these check worlds are too few to compare with.")
    lines = [_wrap(lead + "; ".join(bits) + "." + tail + _pooled_bar(b), 6, first="    ")]
    few = few_worlds_sentence(p, full_worlds=full_worlds) if b.get("role") == "primary" else None
    if few:
        lines.append(_wrap(few, 6, first="    "))
    return lines


def _pooled_bar(b: dict) -> str:
    """For a coarse main result, which averages set the review sheet's bar for better than guessing."""
    p = b["pooled"]
    bar = p.get("bar")
    if b.get("role") != "primary" or bar is None:
        return ""

    def at_bar(value) -> bool:
        return value is not None and abs(value - bar) <= 1e-9 * max(1.0, abs(bar))

    first = b["worlds"][0] if b["worlds"] else {}
    kind = (first.get("reference") or {}).get("kind")
    words = {u["family"]: family_label(u["family"], u["words"], kind) for u in first.get("uninformed") or ()}
    who = [f"the 95th percentile of a random answer's average (uninformed, {words.get(f, f)})"
           for f, m in p["p95"].items() if at_bar(m)]
    who += [f"the average of the fixed answer \"{f}\"" for f, m in p["fixed"].items() if at_bar(m)]
    return f" The review sheet's bar for better than guessing is {_score(bar)}, set by {' and '.join(who)}."


def _full_worlds(run: Run, vr) -> int | None:
    """How many check worlds full mode builds, where quick mode built fewer of a sandbox that draws them."""
    if run.mode != "quick" or not vr.worlds or vr.worlds[0].seed is None:
        return None
    return int(run.policy.sampling["check_worlds_full"])


def how_to_read(run: Run) -> list[str]:
    """What the score column, the floor and each kind of random answer mean, and what the review sheet's one bar
    for better than guessing is, said once before the tables (creator trials of 2026-11-20: "Floor 0.00" read as
    "guessing scores zero"; rehearsal of 2026-11-22: the assistant must be able to explain the bar). Since
    2026-11-21 the tables hold raw scores only: raw results are the record."""
    families: dict = {}
    for vr in run.variants:
        kind = vr.variant.final_evaluation.reference_kind if vr.variant is not None else None
        for b in vr.baselines.values():
            for w in b["worlds"][:1]:
                scored = [u for u in w["uninformed"] if u.get("scored")]
                for u in scored:
                    meaning = family_meaning(u["family"], kind)
                    if meaning:
                        families.setdefault(family_label(u["family"], u["words"], kind), meaning)
    if not families and not any(vr.baselines for vr in run.variants):
        return []
    # The review sheet gives a bar wherever it gives scores: a main result that is not a lab's sample results.
    bar = any(not vr.wet and any(b["role"] == "primary" and b["worlds"] for b in vr.baselines.values())
              for vr in run.variants)
    text = ("How to read the tables: \"score\" is the result itself, in its own units, as the sandbox's scoring "
            "gives it. Compare the rows with each other and with the floor. The floor is the best score among the "
            "answers made with no knowledge: each fixed answer, and the middle score (the median) of each kind of "
            "random answer. On a yes-or-no result most random answers score 0, so their median is 0 although some "
            "are right; each table gives their average beside it.")
    if families:
        text += " Kinds of random answer: " + "; ".join(f"\"uninformed, {label}\" is {meaning}"
                                                       for label, meaning in families.items()) + "."
    if bar:
        text += (" The review sheet gives one bar for better than guessing on the main result: the best of every "
                 "fixed answer's score and every kind of random answer's 95th percentile (what it reaches one time "
                 "in twenty). It is what \"above uninformed\" means, and the bar test D2 uses. On a coarse result "
                 "these are averages over the check worlds. The row that sets it says \"" + BAR_SET_BY + "\"; on a "
                 "coarse result, the paragraph under its table names it.")
    return [_wrap(text, 2)]


def _worlds_line(run: Run, vr) -> str:
    """How many check worlds the tables rest on, and that quick mode uses that number by design."""
    n = len(vr.worlds)
    if n and vr.worlds[0].seed is None:
        return ("The sandbox has one fixed hidden instance, so every number below comes from that one check "
                "world.")
    quick, full = (run.policy.sampling["check_worlds_quick"], run.policy.sampling["check_worlds_full"])
    mode = (f"Quick mode uses {quick} by design, to stay fast; full mode uses {full}." if run.mode == "quick"
            else f"Full mode uses {full}; quick mode uses {quick}.")
    return (f"Measured on {n} check worlds (hidden instances that `check` builds from public seeds). {mode} Each "
            f"table shows the check world of {vr.worlds[0].label}; the lines under a primary result give the "
            "others.")


def _other_worlds(vr, name: str, b: dict) -> list[str]:
    lines = []
    for w in b["worlds"][1:]:
        bits = [f"floor {_score(w['floor'])}"]
        if w.get("reference") and w["reference"]["score"] is not None:
            bits.append(f"reference answer {_score(w['reference']['score'])}")
        for s in w["strategies"] + list(w.get("model_without_experiments") or ()):
            if s.get("problem"):
                continue
            above = _above(s["above_uninformed"])
            bits.append(f"{s['name']} {_score(s['score'])}" + (f" ({above})" if above else ""))
        p95 = [u.get("p95") for u in w["uninformed"] if u.get("p95") is not None]
        if p95:
            bits.append("95th percentile of random answers " + " and ".join(_score(p) for p in p95))
        lines.append(_wrap(f"{w['world']}: " + "; ".join(bits) + ".", 6, first="    "))
    return lines


def render_text(run: Run, report: dict, sheets: dict) -> str:
    rec, policy = run.rec, run.policy
    counts, readiness = report["counts"], report["readiness"]
    mode = MODE_WORDS.get((run.mode, run.backend), f"{run.mode} mode")
    out = [f"check {report['check_version']}, policy {policy.version} ({policy.profile}), {mode}"]
    sandbox = report["sandbox"]
    if sandbox["repo_commit"]:
        state = "uncommitted changes" if sandbox["repo_dirty"] else "clean"
        version = f"commit {sandbox['repo_commit'][:7]} ({state})"
    else:
        version = "not in version control"
    image = f", image {sandbox['image_digest'][:19]}" if sandbox["image_digest"] else ""
    out.append(f"Sandbox \"{sandbox['name'] or run.folder.name}\", {version}{image}")
    out.append(_wrap(_variants_words(run), 0))
    for line in list(run.drafts) + list(run.views):
        out.append(_wrap(f"Written by check: {line}", 2, first=""))
    for line in run.notices:
        out.append(_wrap(f"Note: {line}", 2, first=""))

    # The review sheet.
    out += ["", _wrap(SHEET_HEADING, 0)]
    printed = None
    for vr in run.variants:
        sheet = sheets.get(vr.key)
        if sheet is None:
            out.append(_wrap("The review sheet could not be written for "
                             + (f"variant {vr.name}" if run.several_variants else "this sandbox")
                             + "; see the failures below.", 2))
            continue
        if run.several_variants:
            out.append(f"  Variant {vr.name}" + (f" (task {vr.task})" if run.several_tasks else ""))
        # The sheet is short labelled lines under headings (spec/AGENTS.md); wrap each line, keep its indent.
        for line in sheet.paragraph.splitlines():
            indent = 2 + len(line) - len(line.lstrip())
            out.append(_wrap(line, indent + 2, first=" " * indent))
        for line in sheet.held_out_lines:
            out.append(_wrap(line, 2))
        if printed is not None and sheet.statement == printed[1]:
            out.append(_wrap(f"{STATEMENT_HEADING}: the same as for variant {printed[0]}.", 2))
        else:
            out.append(_wrap(f"{STATEMENT_HEADING}:", 4, first="  "))
            if sheet.statement_lead:
                out.append(_wrap(sheet.statement_lead, 4, first="  "))
            for line in sheet.statement:
                out.append(_wrap(line, 5, first="  "))
            printed = printed or (vr.name, sheet.statement)
    if not run.variants:
        out.append(_wrap("`sandbox.json` does not load yet, so there is nothing to describe. The review sheet is "
                         "written once the failures below are fixed.", 2))

    # Part 1.
    hard = [f for f in rec.findings if f.status == HARD_FAILURE]
    out += ["", PART_1]
    if not hard:
        out.append("  No hard failures.")
    elif _holds_notes(run):
        out.append(_wrap(HARD_FAILURES_LEAD, 2))
    else:
        out.append(_wrap(NOT_LOADED_LEAD, 2))
    out += _entries(run, hard, flag=False)
    errors = [f for f in rec.findings if f.status == ERROR]
    if errors:
        out += ["", "Problems in BroadBox itself (not yours to fix)"]
        for group in _group(errors):
            f = group[0]
            out.append(_wrap(f"{f.message}{_scope(run, group)}", 6, first=f"  {f.test:<4}"))
        out.append(_wrap("These are problems in BroadBox itself, which you cannot fix. Tell the scientist, keep "
                         "`.broadbox/check-report.json`, and send it to BroadBox.", 2))

    # Part 2.
    flags = [f for f in rec.findings if f.status == FLAG]
    out += ["", PART_2]
    if not flags:
        out.append("  No flags.")
    else:
        out.append(_wrap(FLAGS_LEAD, 2))
    out += _entries(run, flags, flag=True)
    for line in report.get("unused_notes") or ():
        out.append(_wrap(line, 2))

    # Part 3.
    out += ["", "3. The two gates and the baselines"]
    out.append(_wrap("These gates characterize scientific evidence, not admission requirements. A high prior-"
                     "knowledge score or a missing reference strategy is not a technical failure.", 2))
    model = any(w.get("model_without_experiments") for vr in run.variants for b in vr.baselines.values()
                for w in b["worlds"][:1])
    # A model's answer without experiments is a fifth kind, kept apart from the human-designed baselines.
    out.append(_wrap(f"{'Five' if model else 'Four'} kinds of row: the reference answer (the answer the evaluation "
                     "should rate best), uninformed baselines (answers made with no knowledge of the hidden system), "
                     "human-designed baselines (final submissions made by people), "
                     + ("a model's answer without experiments (an answer an AI model gave from what the agent sees at "
                        "the start alone, in `baselines/`), " if model else "")
                     + "and scripted strategies (programs with no AI model that play the sandbox through the agent's "
                     "tools).", 2))
    out += how_to_read(run)
    info_ids = [t for t, e in policy.tests.items() if e.built]
    for vr in run.variants:
        if run.several_variants:
            out += ["", f"  Variant {vr.name}"]
        if vr.blocked or not vr.gates:
            out.append(_wrap("Not measured: " + (vr.blocked or "the tests above stopped before the gates") + ".", 2))
            continue
        out.append(_wrap(_gate_detail(run, vr, "gate_1"), 47, first="  Gate 1, a sensible approach gets somewhere:  "))
        out.append(_wrap(_gate_detail(run, vr, "gate_2"), 47, first="  Gate 2, an uninformed answer does not:       "))
        if vr.baselines and vr.worlds:
            out.append(_wrap(_worlds_line(run, vr), 2))
        for name, b in vr.baselines.items():
            if not b["worlds"]:
                continue
            out.append("")
            out += _table(vr, name, b, b["worlds"][0])
            if len(b["worlds"]) > 1 and b["role"] == "primary":
                out += _other_worlds(vr, name, b)
            out += _pooled_lines(b, _full_worlds(run, vr))
        who = _who(vr)
        left_out = builtin_left_out(vr)
        if left_out:
            who.append(_wrap(left_out, 4))
        if who:
            out += [""] + who
        infos = [f for t in info_ids for f in rec.for_test(t) if f.variant == vr.name and f.status == PASS
                 and f.severity == INFO and f.message and f.test != "D7"]
        if infos:
            out.append("")
        for f in infos:
            out.append(_wrap(f.message, 7, first=f"  {f.test:<5}"))

    # Part 4.
    out += ["", "4. Not tested by this run"]
    unchecked = [f for f in rec.findings if f.status == UNCHECKED]
    by_reason: dict = {}
    for f in unchecked:
        by_reason.setdefault((f.reason or f.message, _scope(run, [x for x in unchecked if x.test == f.test]),
                              f.fix), []).append(f.test)
    for (reason, scope, fix), tests in by_reason.items():
        ids = ", ".join(dict.fromkeys(tests))
        out.append(_wrap(f"{ids}: not checked{scope}: {str(reason).rstrip('.')}.", 4, first="  "))
        if fix:
            out.append(_wrap(f"What to do: {fix}", 6, first="    "))
    pointers = len(out)     # tests that a line of this report points at, and that nothing else prints, go here
    seen = []
    for v in report["variants"]:
        for line in v["not_tested"]:
            if line not in seen:
                seen.append(line)
    for line in seen:
        out.append(_wrap(line, 4, first="  "))
    if counts[SKIPPED]:
        out.append(_wrap(f"{counts[SKIPPED]} tests did not apply to this sandbox or to this mode; their ids and "
                         "reasons are in `.broadbox/check-report.json`.", 4, first="  "))
    slow = _slowest(run, report)
    if slow:
        out.append(_wrap(slow, 4, first="  "))

    # Tests this version does not run.
    missing = report["not_run_in_this_version"]
    if missing:
        # One line with the ids: their 18 formal names made the report long and told the scientist nothing.
        n = len(missing)
        out += ["", "Not run in this version of BroadBox",
                _wrap(f"{n} test{'s are' if n != 1 else ' is'} not built in this version and never count"
                      f"{'' if n != 1 else 's'} as a pass: " + ", ".join(t["id"] for t in missing) + ". What each "
                      "one tests is in `.broadbox/check-report.json`, under `not_run_in_this_version`.", 4,
                      first="  ")]

    # Counts and the ready status.
    out.append("")
    out.append(f"{len(policy.tests)} tests: {counts[PASS]} passed, {counts[HARD_FAILURE]} hard "
               f"failure{'s' if counts[HARD_FAILURE] != 1 else ''}, {counts[FLAG]} flag{'s' if counts[FLAG] != 1 else ''}"
               f", {counts[SKIPPED]} skipped, {counts[UNCHECKED]} unchecked, {counts[ERROR]} "
               f"error{'s' if counts[ERROR] != 1 else ''}, {counts[NOT_RUN]} not run in this version.")
    out.append(_wrap(counts_line(readiness), 0))
    out.append(_wrap(readiness["status"], 0))
    if readiness.get("plain"):
        out.append(_wrap(readiness["plain"], 0))
    out[pointers:pointers] = _pointed_at(run, out)
    return "\n".join(out)


def _pointed_at(run: Run, lines: list[str]) -> list[str]:
    """A line may say "(see D2)". A test that did not run is otherwise only counted, so each one that a line
    points at is printed here with its reason."""
    import re

    text = " ".join(" ".join(lines).split())
    named = []
    for m in re.finditer(r"\bsee ((?:[A-H]\d{1,2})(?:(?:, | and | or )[A-H]\d{1,2})*)", text):
        named += re.findall(r"[A-H]\d{1,2}", m.group(1))
    out = []
    for test in dict.fromkeys(named):
        if test not in run.policy.tests:
            continue
        found = [f for f in run.rec.findings if f.test == test]
        if not found or worst(f.status for f in found) != SKIPPED:
            continue        # a failure, a flag, an unchecked test and a test not run are each printed elsewhere
        groups: dict = {}
        for f in found:
            groups.setdefault(f.reason, []).append(f)
        for reason, group in groups.items():
            out.append(_wrap(f"{test}: did not run{_scope(run, group)}: {str(reason).rstrip('.')}.", 4,
                             first="  "))
    return out
