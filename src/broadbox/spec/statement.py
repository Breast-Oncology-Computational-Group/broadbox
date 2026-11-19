"""The ten-line final-evaluation statement (contract 4.8), generated from a variant's effective configuration.

The same lines are printed on the review sheet and are the default of the agent's part "How your final
submission is evaluated" (12.4), so the scientist, the agent and the core team read one text. Lines 7 to 10
print their defaults until the extensions that change them are built (4.8). Line 10 also follows the change
of 2026-11-18: judged results are built, and the notebook is reviewed together with the experiment log.

A variant in which the agent sees no results before its final answer (budget 0) is never described as testing
learning from experiments (sections 3.5 and 10.1, reviewer question V15): line 4 carries its one-round label.
"""

from __future__ import annotations

from .framing import JUDGED_LABEL, one_round_kind, one_round_short
from .words import format_number, join_and

MEASURE_WORDS = {
    "rank_correlation": "the Spearman rank correlation between the predicted and the true values (tied values get "
                        "their average rank; 0 when either side is all one value)",
    "kendall_tau_b": "Kendall's tau-b between the predicted and the true values",
    "mean_abs_error": "the mean absolute difference between the predicted and the true values",
    "rmse": "the root mean squared difference between the predicted and the true values",
    "top_k_overlap": "the overlap between the top {k} predicted and the top {k} true items",
}
RANK_MEASURES = {"rank_correlation", "kendall_tau_b", "top_k_overlap"}

TRUTH_WORDS = {
    "measured": "measured",
    "model_generated": "produced by a predictive model (agreement with the stand-in model)",
    "invented": "set by the sandbox's own written rules",
}
ROLE_WORDS = {
    "reviewed": "read by reviewers and not scored",
    "recorded": "kept in the record only and not scored",
}
_COUNT_WORDS = {2: "Two", 3: "Three", 4: "Four", 5: "Five", 6: "Six", 7: "Seven", 8: "Eight", 9: "Nine"}
WHO = {"people": ("person", "people"), "model": ("model", "models")}


def rubric_view(rubric) -> dict | None:
    """A rubric as a plain dict, from a `broadbox.config.Rubric` or the parsed file itself."""
    if rubric is None:
        return None
    if isinstance(rubric, dict):
        return rubric
    raw = getattr(rubric, "raw", None)
    if isinstance(raw, dict):
        return raw
    return {"judges": {"who": getattr(rubric, "judges_who", None),
                       "per_submission": getattr(rubric, "judges_per_submission", None)},
            "shown_to_agent": getattr(rubric, "shown_to_agent", None),
            "questions": [{"id": q.id, "result": q.result, "text": q.text} for q in getattr(rubric, "questions", ())]}


def questions_for(rubric, result_name: str) -> list[dict]:
    """The rubric's questions that count toward one result. A rubric whose questions name no result serves
    every result that points at it."""
    view = rubric_view(rubric) or {}
    questions = list(view.get("questions") or [])
    if any(q.get("result") for q in questions):
        return [q for q in questions if q.get("result") == result_name]
    return questions


def _sentence(text: str) -> str:
    text = text.strip()
    if not text:
        return text
    text = text[0].upper() + text[1:]
    return text if text.endswith((".", "!", "?")) else text + "."


def _direction(result) -> str:
    return {"higher": "Higher is better.", "lower": "Lower is better.",
            "none": "It is reported and never ranked."}.get(result.direction, "")


def judges_words(rubric, result_name: str) -> str:
    """How a judged result is judged: by whom, how many judges, how many questions, and whether the agent is
    shown the questions."""
    view = rubric_view(rubric)
    if not view:
        return ("It is judged by people or a model with a rubric, not computed, and has no truth to compare "
                "with.")
    judges = view.get("judges") or {}
    one, many = WHO.get(judges.get("who") or "people", (judges.get("who"), judges.get("who")))
    n = judges.get("per_submission")
    who = f"{format_number(n)} {one if n == 1 else many}" if n is not None else many
    q = len(questions_for(view, result_name))
    questions = f"{format_number(q)} question{'s' if q != 1 else ''}" if q else "the questions of a rubric"
    shown = ("The agent is shown these questions." if view.get("shown_to_agent")
             else "The agent is not shown these questions.")
    return (f"It is judged, not computed, and has no truth to compare with: {who} judge each submission, "
            f"answering {questions}. {shown}")


def _from_report(variant, result) -> str | None:
    """The report field a result is read from when the oracle's report on the design is the evaluation."""
    if result.from_report:
        return result.from_report
    return result.name if variant.report_is_evaluation else None


def _over(variant, result) -> str:
    if result.role == "completion":
        return " It is computed from the run's own reports."
    field = _from_report(variant, result)
    if field is not None:
        # Contract 10.1 (final mode), 10.8 and reviewer question V16: a model's number is never a measurement.
        text = (" After the lock, the oracle scores the final design once more, and this result is the number "
                f"{field} in that report.")
        if result.truth == "model_generated":
            text += " It is the model's prediction, never a measurement of the real system."
        return text
    over = result.over
    if over in (None, "mechanism"):
        if variant.oracle.kind == "wet":
            return " It is computed from the lab's measurement of the design."
        if result.truth == "model_generated":
            return (" It is compared with the model's prediction, which is not a measurement of the real "
                    "system.")
        return " It is compared with the hidden truth of this system."
    names = over if isinstance(over, tuple) else (over,)
    sets = [n for n in names if n in variant.held_out]
    if sets:
        return f" It is computed over the held-out set{'s' if len(sets) > 1 else ''} {join_and(sets)}."
    return f" It is computed over {join_and(names)}."


def _measure(variant, result) -> str:
    if not result.measure:
        if _from_report(variant, result) is None and result.role != "completion":
            # BroadBox cannot know how the sandbox's own evaluate computes it; claim nothing about ranks or ties.
            return " The sandbox's own scoring code computes this result."
        return ""
    words = MEASURE_WORDS.get(result.measure, result.measure).format(k=result.k)
    text = f" It is {words}"
    within = tuple(getattr(result, "within", ()) or ())
    if within:
        # The kit's `within`: the measure inside each group of these key columns, then the mean of the groups.
        text += (f", computed separately within each {join_and(within)} (the cases that share one value of "
                 f"{join_and(within)}) and then averaged over those groups; a group with too few cases to compare "
                 "is left out")
        return text + "."
    if result.per:
        keys = variant.oracle.replay.key_columns if variant.oracle.replay else ()
        rest = [k for k in keys if k not in result.per]
        text += f", comparing one number for each {join_and(result.per)}"
        if rest:
            text += f": the mean over {join_and(rest)}"
    return text + "."


def _describe_result(variant, result, rubrics) -> str:
    head = f"{result.name}: {_sentence(result.meaning or '')} {_direction(result)}"
    if result.method == "judged":
        body = " " + judges_words((rubrics or {}).get(result.name), result.name)
    else:
        body = _over(variant, result) + _measure(variant, result)
    return (head + body).replace("  ", " ").strip()


def final_evaluation_statement(variant, *, rubrics: dict | None = None) -> list[str]:
    """The ten numbered lines, each one string starting "1. " to "10. ".

    `rubrics` maps a judged result's name to its rubric: a `broadbox.config.Rubric` (from `read_rubric`) or the
    parsed file as a dict (contract 10.14: `judges.who`, `judges.per_submission`, `shown_to_agent`,
    `questions`, each question naming the `result` it counts toward).
    """
    from ..text.creator import fill_creator_text  # one place fills variables in creator text

    agent = fill_creator_text(variant, rubrics=rubrics)
    variant, rubrics = agent.variant, (agent.rubrics or rubrics)
    results = list(variant.results)
    computed = [r for r in results if r.method != "judged"]
    judged = [r for r in results if r.method == "judged" and r.role != "reasoning"]
    fields = variant.final_submission.fields
    one_round = one_round_short(variant)
    wet = variant.oracle.kind == "wet"
    lines = []

    # Contract 8.12: the candidate is the last answer sent to check_submission or to a refused submit.
    lines.append("The final submission that counts is the one handed in with submit. If the run ends before "
                 "that, BroadBox collects the last answer the agent sent, whether to check_submission or to a "
                 "submit that was refused, even if an earlier one was valid. BroadBox checks that answer: if it "
                 "passes, it is locked and labelled collected; if it fails, it gets no number. A collected answer "
                 "is never ranked with answers handed in. BroadBox never picks the best earlier report.")

    second = ("It is evaluated once, after it is locked (stored so that it can never change), under the official "
              "evaluation settings, never under the settings of a report seen during the run.")
    if wet and one_round_kind(variant) == "design":
        second += " After the lock, a lab measures the design; that measurement is what the computed results use."
    elif variant.report_is_evaluation:
        second += " The oracle's report on the locked design, made after the lock, is the evaluation."
    if variant.final_evaluation.seeds and variant.final_evaluation.seeds > 1:
        second += (f" Each score is the mean of {format_number(variant.final_evaluation.seeds)} scorings with "
                   "fixed evaluation seeds, the same for every submission.")
    lines.append(second)

    if results:
        n = len(results)
        count = _COUNT_WORDS.get(n, format_number(n))
        lines.append(f"{'One number comes' if n == 1 else f'{count} numbers come'} out. "
                     + " ".join(_describe_result(variant, r, rubrics) for r in results))
    else:
        lines.append("No numbers are declared.")

    primary = [r.name for r in results if r.role == "primary"]
    four = []
    if primary:
        verb = "is the primary result" if len(primary) == 1 else "are the primary results"
        if one_round:
            four.append(f"{join_and(primary)} {verb}, the main measure of the final submission.")
            four.append(f"These results describe a {one_round}: the agent saw no results from the sandbox before "
                        "its final answer, so they do not measure learning from the sandbox's experiments.")
        else:
            four.append(f"{join_and(primary)} {verb}, the main evidence that the agent learned something.")
    if variant.headline and variant.headline != "none":
        four.append(f"The headline, the one result this task ranks by, is {variant.headline}.")
    else:
        four.append("There is no headline: each primary result is shown in its own table, with no overall ranking.")
    for r in results:
        if r.role == "primary":
            continue
        if r.role == "completion":
            four.append(f"{r.name} is a completion check: a number the agent can read off its own reports. It is "
                        "never primary.")
        elif r.role == "reasoning":
            four.append(f"{r.name} reviews the agent's reasoning and is shown beside the primary results, never "
                        "added to them.")
        else:
            four.append(f"{r.name} is a supporting result.")
    if variant.oracle.kind == "none" or (primary and all(r.method == "judged" for r in results
                                                         if r.role == "primary")):
        four.append(f"Every result is labelled \"{JUDGED_LABEL}\".")
    lines.append(" ".join(four))

    five = []
    for f in fields.values():
        if f.role == "scored":
            used = (f.declaration.get("used_for") or "compared with the hidden truth").strip()
            if used[:1].isupper() and used[1:2].islower():
                used = used[0].lower() + used[1:]
            five.append(f"{f.name} is scored: {used.rstrip('.')}.")
    for f in fields.values():
        if f.role in ROLE_WORDS:
            five.append(f"{f.name} is {ROLE_WORDS[f.role]}.")
    lines.append(" ".join(five) if five else "No part of the submission is declared.")

    truths = []
    for r in computed:
        if r.truth and r.truth != "none" and r.truth not in truths:
            truths.append(r.truth)
    six = []
    if truths:
        six.append("The truth behind the computed results is " + join_and(TRUTH_WORDS.get(t, t) for t in truths)
                   + ".")
    if wet and "measured" in truths:
        six.append("A lab measures the designs after the run, so the measured results stay pending until the lab's "
                   "results arrive; pending is not a score.")
        if judged:
            six.append("The panel's judgment can arrive before the lab's measurement.")
    if "measured" in truths:
        how = variant.final_evaluation.reference_replicates or "mean"
        six.append(f"Where a condition was measured more than once, the truth is the {how} of the repeated "
                   "measurements.")
    elif truths and all(t == "invented" for t in truths):
        six.append("There are no repeated measurements to combine.")
    elif "model_generated" in truths:
        six.append("A model's prediction is not a measurement of the real system, so no replicates are combined.")
    if judged:
        six.append(f"{join_and(r.name for r in judged)} {'is' if len(judged) == 1 else 'are'} judged and "
                   f"{'has' if len(judged) == 1 else 'have'} no truth to compare with.")
    lines.append(" ".join(six) if six else "No truth is declared.")

    ranked = [r.name for r in computed if r.measure in RANK_MEASURES]
    by_code = [r.name for r in computed if not r.measure and _from_report(variant, r) is None]
    by_report = [r.name for r in computed if not r.measure and _from_report(variant, r) is not None]
    seven = []
    if ranked:
        seven.append(f"Tied true values get their average rank in {join_and(ranked)}.")
    if by_code:
        seven.append(f"The sandbox's own scoring code computes {join_and(by_code)}, so how "
                     f"{'it treats' if len(by_code) == 1 else 'they treat'} ties is set by that code.")
    if by_report:
        seven.append(f"{join_and(by_report)} {'is' if len(by_report) == 1 else 'are'} read from the oracle's "
                     "report, so ties are as that report gives them.")
    if not seven:
        seven.append("No declared result ranks values, so ties in the true values need no rule.")
    lines.append(" ".join(seven))

    stated = [r for r in results if r.ties_within is not None]
    if stated:
        lines.append(" ".join(f"Two scores of {r.name} that differ by no more than {format_number(r.ties_within)} "
                              "count as tied." for r in stated)
                     + (" For the other results, BroadBox computes the tie width; when scoring is exact there is "
                        "none." if len(stated) < len(results) else ""))
    else:
        lines.append("Two scores closer than BroadBox's computed tie width count as tied. When scoring is exact "
                     "there is no tie width.")

    nine = ["An incomplete answer is refused before the lock, at no cost, and can be sent again.",
            "A missing answer gets no number, never 0."]
    if any(f.declaration.get("abstain") for f in fields.values()):
        nine.append("Where a part allows the answer \"undetermined\", that answer is counted on its own.")
    else:
        nine.append("No part may be answered \"undetermined\".")
    lines.append(" ".join(nine))

    review = ("BroadBox's standard review, which reads the notebook and the experiment log together. It is "
              "reported beside the results and never added to them.")
    if judged:
        ten = [f"Judged: {join_and(r.name for r in judged)}, as described in line 3.",
               "Beside them is " + review]
    else:
        ten = ["Nothing is judged except " + review]
    lines.append(" ".join(ten))

    return [f"{i}. {text}" for i, text in enumerate(lines, start=1)]
