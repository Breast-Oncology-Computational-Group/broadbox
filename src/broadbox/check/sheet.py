"""The facts `check` measures for the review sheet (contract 4.9, 13.8, 15.3), and the sheet of each variant.

The sheet shows hidden data only in the forms the contract allows: scores, counts and the summary of a recorded
table. The example request and report it quotes are the repository's own, whose numbers are invented.
"""

from __future__ import annotations

from broadbox.server.envelope import plain
from broadbox.spec import MainResultScores, ReviewFacts, TableSummary, review_sheet

from .context import Run, VariantRun
from .leak import rubrics_of
from .scoring import best


def table_summary(vr: VariantRun) -> TableSummary | None:
    kit = vr.rt.kit if vr.rt is not None else None
    if kit is None:
        return None
    counts = sorted(set(kit.replicates.values()))
    replicates = counts[0] if len(counts) == 1 else (f"{counts[0]} to {counts[-1]}" if counts else None)
    possible = 1
    for values in kit.values.values():
        possible *= len(values)
    ranges = {}
    for column in kit.value_columns:
        numbers = []
        for rows in kit.cells.values():
            for row in rows:
                try:
                    numbers.append(float(row.get(column)))
                except (TypeError, ValueError):
                    pass
        if numbers:
            ranges[column] = (min(numbers), max(numbers))
    return TableSummary(key_counts={c: len(v) for c, v in kit.values.items()}, replicates_per_condition=replicates,
                        combinations_never_measured=possible - len(kit.cells), value_ranges=ranges,
                        control_rows=None)


def main_scores(vr: VariantRun) -> MainResultScores | None:
    """What an uninformed baseline, the scripted reference strategy, a human-designed baseline and the reference
    answer score on the main result, on the first check world."""
    primary = next((name for name, b in vr.baselines.items() if b.get("role") == "primary"), None)
    if primary is None or not vr.baselines[primary]["worlds"]:
        return None
    b = vr.baselines[primary]
    w = b["worlds"][0]
    direction = b["direction"]
    fixed = [f for f in w["fixed"] + w["placeholders"] if f["score"] is not None]
    top = None
    if fixed:
        value = best([f["score"] for f in fixed], direction)
        top = next(f for f in sorted(fixed, key=lambda f: f["kind"] != "fixed") if f["score"] == value)
    strategies = [s for s in w["strategies"] if s["role"] == "reference" and s["score"] is not None]
    strat = None
    if strategies:
        value = best([s["score"] for s in strategies], direction)
        strat = next(s for s in strategies if s["score"] == value)
    human = [h for h in w["human_designed"] if h["score"] is not None]
    hb = None
    if human:
        value = best([h["score"] for h in human], direction)
        hb = next(h for h in human if h["score"] == value)
    p95 = best([u.get("p95") for u in w["uninformed"]], direction)
    ref = w.get("reference") or {}
    space = (vr.facts.get("small_answer_spaces") or {}).get(primary)
    coarse = f"because this result has only {space:,} possible answers" if space else None
    pooled = b.get("pooled")
    if pooled:
        # A coarse result: its tests compare averages over the check worlds, and so does the sheet.
        n, many = pooled["worlds"], pooled["worlds"] != 1
        means = {s["name"]: s["mean"] for s in pooled["strategies"]}
        fixed_means = [v for v in pooled["fixed"].values() if v is not None]
        return MainResultScores(
            uninformed=best(fixed_means, direction) if fixed_means else None,
            uninformed_answer=top["words"] if top else None,
            reference_strategy=means.get(strat["name"]) if strat else None,
            reference_strategy_name=strat["name"] if strat else None,
            reference_strategy_builtin=bool(strat and strat.get("built_in")),
            human_baseline=hb["score"] if hb else None, human_baseline_name=hb["name"] if hb else None,
            reference_answer=pooled.get("reference"), reference_answer_kind=ref.get("kind"),
            random_p95=best(list(pooled["p95"].values()), direction),
            coarseness=(f"each number being an average over the {n} check world{'s' if many else ''}, because "
                        f"this result takes only {pooled['distinct_values']} different values"))
    return MainResultScores(
        uninformed=top["score"] if top else None, uninformed_answer=top["words"] if top else None,
        reference_strategy=strat["score"] if strat else None,
        reference_strategy_name=strat["name"] if strat else None,
        reference_strategy_builtin=bool(strat and strat.get("built_in")),
        human_baseline=hb["score"] if hb else None, human_baseline_name=hb["name"] if hb else None,
        reference_answer=ref.get("score"), reference_answer_kind=ref.get("kind"), random_p95=p95,
        coarseness=coarse)


def facts_for(run: Run, vr: VariantRun) -> ReviewFacts:
    public = vr.worlds[0].world.public if vr.worlds else dict(vr.variant.public_lists or {})
    ex = vr.examples
    request = plain(ex.requests[0]) if ex is not None and ex.requests else None
    report = plain(ex.report) if ex is not None and ex.report is not None else None
    held = {}
    for name, decl in vr.variant.held_out.items():
        items = public.get(name)
        if isinstance(items, list) and isinstance(decl.cases, dict) and "pick" in decl.cases:
            held[name] = [i if isinstance(i, str) else plain(i) for i in items]
    possible = vr.facts.get("possible_requests")
    if possible is not None and possible > 10 ** 12:
        possible = None
    return ReviewFacts(
        public_lists={k: plain(v) for k, v in public.items()} or None,
        example_request=request if vr.sends_requests else None,
        example_report=report if vr.sends_requests else None,
        possible_requests=possible, refused_requests=vr.facts.get("refused_requests"),
        held_out_cases=held or None, scores=main_scores(vr) if vr.baselines and not vr.wet else None,
        table=table_summary(vr))


def review_sheets(run: Run) -> dict:
    """`{(task, variant): ReviewSheet}`, in the order of `sandbox.json`."""
    out = {}
    for vr in run.variants:
        spec = (run.spec or {}).get(vr.task) if isinstance(run.spec, dict) else None
        try:
            vr.sheet = review_sheet(spec, run.sandbox, vr.variant, facts_for(run, vr),
                                    rubrics=rubrics_of(run, vr.variant))
        except Exception:  # noqa: BLE001 - a sheet that cannot be written must not hide the tests' findings
            import traceback

            from broadbox.runtime import Fault

            run.faults.add("check itself, writing the review sheet", Fault("exception", traceback.format_exc(),
                                                                            "check"))
            vr.sheet = None
        out[vr.key] = vr.sheet
    return out
