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
from .semantic import few_worlds_sentence, how_often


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


def _mean_over(b: dict, key: str, name: str):
    """A row's mean over the check worlds, for a coarse result whose sheet gives averages; None where a world has
    no score for it."""
    scores = [next((x["score"] for x in w.get(key) or () if x["name"] == name), None) for w in b["worlds"]]
    return sum(scores) / len(scores) if scores and all(s is not None for s in scores) else None


def main_scores(vr: VariantRun, run: Run | None = None) -> MainResultScores | None:
    """What each kind of answer scores on the main result, on the first check world, as raw scores: the reference
    answer, the best scripted reference strategy, each shortcut, each human-designed baseline, a model's answer
    without experiments, the best uninformed baseline and random answers."""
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
    shortcuts = [(s["name"], s["score"]) for s in w["strategies"] if s["role"] == "shortcut" and s["score"] is not None]
    human = [(h["name"], h["score"]) for h in w["human_designed"] if h["score"] is not None]
    models = [(h["name"], h.get("model"), h["score"]) for h in w.get("model_without_experiments") or ()
              if h["score"] is not None]
    ref = w.get("reference") or {}
    # The kinds of random answer: the one whose 95th percentile is the higher bar is quoted. Part 3 of the report
    # says which kind that is, and why (`report.how_to_read`, `report._table`).
    families = [u for u in w["uninformed"] if u.get("scored") and u.get("p95") is not None]
    p95 = best([u["p95"] for u in families], direction) if families else None
    quoted = next((u for u in families if u["p95"] == p95), None)
    space = (vr.facts.get("small_answer_spaces") or {}).get(primary)
    coarse = f"because this result has only {space:,} possible answers" if space else None
    pooled = b.get("pooled")
    if pooled:
        # A coarse result: its tests compare averages over the check worlds, and so does the sheet.
        n, many = pooled["worlds"], pooled["worlds"] != 1
        means = {s["name"]: s["mean"] for s in pooled["strategies"]}
        verdicts = {s["name"]: s["above_uninformed"] for s in pooled["strategies"]}
        fixed_means = [v for v in pooled["fixed"].values() if v is not None]
        marks = {f: m for f, m in pooled["p95"].items() if m is not None}
        mark = best(list(marks.values()), direction) if marks else None
        family = next((f for f, m in marks.items() if m == mark), None)
        full = run.policy.sampling["check_worlds_full"] if run is not None and run.mode == "quick" and n > 1 \
            else None
        return MainResultScores(
            uninformed=best(fixed_means, direction) if fixed_means else None,
            uninformed_answer=top["words"] if top else None,
            reference_strategy=means.get(strat["name"]) if strat else None,
            reference_strategy_name=strat["name"] if strat else None,
            reference_strategy_builtin=bool(strat and strat.get("built_in")),
            beats_guessing=verdicts.get(strat["name"]) if strat else None,
            shortcuts=[(name, means.get(name)) for name, _ in shortcuts if means.get(name) is not None],
            human_baselines=[(name, _mean_over(b, "human_designed", name)) for name, _ in human
                             if _mean_over(b, "human_designed", name) is not None],
            model_answers=[(name, model, _mean_over(b, "model_without_experiments", name)) for name, model, _ in models
                           if _mean_over(b, "model_without_experiments", name) is not None],
            reference_answer=pooled.get("reference"), reference_answer_kind=ref.get("kind"),
            random_p95=mark, random_mean=(pooled.get("random_mean") or {}).get(family),
            yes_no=bool(pooled.get("yes_no")), random_over_worlds=n,
            random_how_often=how_often((pooled.get("chance_at_p95") or {}).get(family)) if family else None,
            averaged=(f"each number is an average over the {n} check world{'s' if many else ''}, because this "
                      f"result takes only {pooled['distinct_values']} different values"),
            few_worlds=few_worlds_sentence(pooled, define=True, full_worlds=full))
    return MainResultScores(
        uninformed=top["score"] if top else None, uninformed_answer=top["words"] if top else None,
        reference_strategy=strat["score"] if strat else None,
        reference_strategy_name=strat["name"] if strat else None,
        reference_strategy_builtin=bool(strat and strat.get("built_in")),
        beats_guessing=strat.get("above_uninformed") if strat else None,
        shortcuts=shortcuts, human_baselines=human, model_answers=models,
        reference_answer=ref.get("score"), reference_answer_kind=ref.get("kind"), random_p95=p95,
        coarseness=coarse, random_mean=quoted.get("mean") if quoted else None)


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
    # How many cases each set holds, as the runtime read them (for a listed set, from the team's private file).
    counts = {}
    if vr.worlds:
        for name, s in vr.worlds[0].world.shareable()["held_out"].items():
            if s.get("count") is not None:
                counts[name] = s["count"]
    possible = vr.facts.get("possible_requests")
    if possible is not None and possible > 10 ** 12:
        possible = None
    return ReviewFacts(
        public_lists={k: plain(v) for k, v in public.items()} or None,
        example_request=request if vr.sends_requests else None,
        example_report=report if vr.sends_requests else None,
        possible_requests=possible, refused_requests=vr.facts.get("refused_requests"),
        held_out_cases=held or None, held_out_counts=counts or None, held_results=vr.facts.get("held_results"),
        held_per_round=bool(vr.rt is not None and vr.rt.has_instances),
        scores=main_scores(vr, run) if vr.baselines and not vr.wet else None,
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
