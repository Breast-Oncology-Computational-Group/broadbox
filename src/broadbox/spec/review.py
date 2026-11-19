"""The review sheet (contract 4.9 and 13.8): the sandbox as BroadBox understood it, in plain words.

Part of it comes from the specification and the configuration. The rest is measured by `check`, which fills
`ReviewFacts`; a fact left as None is printed as "not measured yet".

Four terms stay apart (change of 2026-11-18): the reference answer (the answer the evaluation should rate
best), an uninformed baseline (an answer made with no knowledge of the hidden state), a human-designed
baseline, and a scripted reference strategy (a program with no AI model that plays the sandbox). A scripted
reference strategy is encouraged and never required.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from decimal import Decimal
from fractions import Fraction

from . import template as T
from .budget import not_sure_budget
from .framing import JUDGED_LABEL, framing_label, framing_meaning, one_round_label, summary_label
from .reader import Specification
from .statement import final_evaluation_statement
from .words import format_number, join_and

NOT_MEASURED = "not measured yet"


@dataclass
class TableSummary:
    """For a recorded table: what `check` counts (contract 15.3)."""

    key_counts: dict | None = None                 # key column -> number of distinct values
    replicates_per_condition: object = None        # a number, or words such as "2 to 3"
    combinations_never_measured: int | None = None
    value_ranges: dict | None = None               # value column -> (lowest, highest)
    control_rows: int | None = None


@dataclass
class MainResultScores:
    """What four kinds of answer score on the main result, on the check world."""

    uninformed: object = None                      # the best fixed uninformed baseline's score
    uninformed_answer: str | None = None           # in words: "the average of everything measured"
    reference_strategy: object = None              # a scripted reference strategy's score
    reference_strategy_name: str | None = None
    reference_strategy_builtin: bool = False
    human_baseline: object = None
    human_baseline_name: str | None = None
    reference_answer: object = None                # the reference answer's score
    reference_answer_kind: str | None = None       # true_answer, best_known, sample
    random_p95: object = None                      # random answers reach this one time in twenty
    coarseness: str | None = None                  # "because only 10 compounds are held out"


@dataclass
class ReviewFacts:
    """Facts only `check` measures. Every field is optional."""

    public_lists: dict | None = None               # list name -> list, as the agent sees them
    example_request: object = None                 # one request as the agent sees it
    example_report: object = None                  # its report as the agent sees it
    possible_requests: int | None = None           # every different request the agent could send
    refused_requests: int | None = None            # requests refused because they name a held-out case
    held_out_cases: dict | None = None             # set name -> the cases BroadBox picked
    held_out_counts: dict | None = None            # set name -> how many cases (for a set read from a file)
    scores: MainResultScores | None = None
    table: TableSummary | None = None
    drafted_answers: list | None = None            # labels; None: read from the specification
    settings_not_at_default: list | None = None    # sentences; None: worked out from the configuration
    defaults_without_decision: list | None = None  # labels; None: read from the specification


@dataclass
class ReviewSheet:
    """The sheet as short labelled lines, grouped under the six headings of the specification, then the closing
    lines and the final-evaluation statement.

    `paragraph` is the grouped lines as text (a heading per line, its facts indented by two spaces), kept under
    that name for `check`'s report. `held_out_lines` stays empty: the held-out cases are listed in group 5.
    """

    groups: list[tuple[str, list[str]]]
    closing: list[str]
    statement: list[str]
    held_out_lines: list[str] = field(default_factory=list)

    @property
    def lines(self) -> list[str]:
        out = []
        for heading, facts in self.groups:
            out.append(heading)
            out.extend("  " + f for f in facts)
        out.extend(self.closing)
        return out

    @property
    def paragraph(self) -> str:
        return "\n".join(self.lines)

    @property
    def text(self) -> str:
        return self.paragraph + "\n\nThe final-evaluation statement:\n" + "\n".join(self.statement)


def _score(x) -> str:
    if x is None:
        return NOT_MEASURED
    if isinstance(x, float):
        return f"{x:.2f}"
    return format_number(x)


def _json(value) -> str:
    from ..config import canonical_json
    try:
        return canonical_json(value)
    except (TypeError, ValueError):
        return str(value)


def _percent(frac: Fraction) -> str:
    """A share a scientist can check: one significant figure below 1%, a whole percent above."""
    pct = float(frac) * 100
    if pct < 1:
        digits = -int(math.floor(math.log10(pct)))
        return f"{round(pct, digits):.{digits}f}%"
    return f"{round(pct)}%"


def _share(budget, possible, *, not_sure: bool = False) -> str:
    if possible is None or budget is None:
        return f"the share of all possible requests it covers is {NOT_MEASURED}"
    if possible <= 0:
        return f"the share of all possible requests it covers is {NOT_MEASURED}"
    if budget >= possible:
        return (f"enough for all {format_number(possible)} requests the agent could ask for, which leaves it no "
                "decisions to make")
    if not_sure and budget == not_sure_budget(possible) and Fraction(Decimal(budget)) / possible != Fraction(1, 4):
        return (f"a quarter of the {format_number(possible)} the agent could ask for, rounded to a whole number "
                "(the rule for a budget answered \"not sure\")")
    frac = Fraction(Decimal(budget)) / possible
    names = {Fraction(1, 4): "a quarter", Fraction(1, 2): "half", Fraction(1, 3): "a third",
             Fraction(3, 4): "three quarters", Fraction(1, 10): "a tenth", Fraction(1, 5): "a fifth"}
    if frac in names:
        return f"{names[frac]} of the {format_number(possible)} the agent could ask for"
    return (f"{format_number(budget)} of the {possible:,} the agent could ask for (about {_percent(frac)})")


# Settings of contract 4.6 that the review sheet reads back: (noun for "Not used", test, words when used).
def _settings(variant, sandbox) -> list[tuple[str, bool, str]]:
    eff = variant.effective
    exp = eff.get("experiment", {})
    fields = variant.final_submission.fields.values()
    results = variant.results
    rows = [
        ("stages", bool(eff.get("stages")), "the answer is handed in in stages"),
        ("versions", len(sandbox.task(variant.task).variants) > 1 if sandbox else False,
         "the task has several variants"),
        ("judged parts", any(r.method == "judged" for r in results), "a part is judged by people or a model"),
        ("prices", exp.get("price", 1) != 1, f"each experiment costs {format_number(exp.get('price', 1))} credits"),
        ("notes on experiments", bool(exp.get("notes_schema")), "the agent writes notes with each experiment"),
        ("a minimum", bool(exp.get("minimum")), f"at least {format_number(exp.get('minimum') or 0)} experiments "
                                                 "before the final submission"),
        ("an experiment limit", exp.get("limit") is not None,
         f"at most {format_number(exp.get('limit') or 0)} experiments"),
        ("new measurements on a repeat", variant.repeats == "fresh",
         "a repeated experiment is a new measurement and is charged"),
        ("estimates for combinations never measured", variant.oracle.gap_rule == "model",
         "a combination never measured is estimated with a model"),
        ("give-away words", bool(variant.giveaway_words), "give-away words: " + join_and(variant.giveaway_words)),
        ("repeated scoring", (variant.final_evaluation.seeds or 1) > 1,
         f"each score is the mean of {format_number(variant.final_evaluation.seeds or 1)} scorings"),
        ("undetermined answers", any(f.declaration.get("abstain") for f in fields),
         "a part may be answered \"undetermined\""),
        ("a program as the answer", any(f.type == "program" for f in fields), "the answer is a program"),
    ]
    return rows


UNINFORMED = "an answer made with no knowledge of the hidden system"
SCRIPTED = "a short program with no AI model that plays the sandbox"
HUMAN = "an answer a person designed"
REFERENCE = "the answer the evaluation should rate best"


def _chosen(ln, variant, facts) -> str:
    """What a `not sure` line took, in words."""
    sl = ln.spec
    if sl.kind == T.BUDGET:
        possible = facts.possible_requests
        if possible:
            return f"{sl.label}: {format_number(not_sure_budget(possible))} experiments, a quarter of the " \
                   f"{format_number(possible)} the agent could ask for"
        return f"{sl.label}: {format_number(variant.budget)} experiments"
    if sl.id == "B6":
        return f"{sl.label}: {T.option_text(sl, variant.framing.origin)}"
    if sl.id == "B7":
        return f"{sl.label}: {T.option_text(sl, variant.framing.context)}"
    if sl.id == "B4":
        return f"{sl.label}: " + ("none" if not variant.held_out else "told to the agent, picked by BroadBox")
    return f"{sl.label}: {ln.option or sl.default}"


def _left_as_template(spec, variant, line_id) -> bool:
    """The scientist was not asked: the line is absent or still says "(default)"."""
    if spec is None:
        return True
    ln = spec.line(line_id, variant.name)
    return ln is None or (ln.default_mark and not ln.not_sure)


def _standard_settings(spec, v) -> list[str]:
    """Standard settings a scientist cares about that were never set, in plain words."""
    out = []
    written = v.written
    if not v.web_access:
        out.append("web access off")
    if not v.held_out and _left_as_template(spec, v, "B4"):
        out.append("nothing held out")
    if v.repeats == "same" and "repeats" not in written and (v.budget is None or v.budget > 0):
        out.append("a repeated request returns the earlier result free")
    if v.oracle.kind == "replay" and v.oracle.gap_rule == "refuse" and "oracle.gap_rule" not in written:
        out.append("a request for something never measured is refused at no cost")
    if not v.told_hints and _left_as_template(spec, v, "A12"):
        out.append("no hints given to the agent")
    if v.results_to_agent == "after_lock" and "results_to_agent" not in written:
        out.append("the agent sees its results right after it hands in its final submission")
    if _left_as_template(spec, v, "B5"):
        out.append("not considered for the public site without your consent")
    return out


def review_sheet(spec: Specification | None, sandbox, variant=None, facts: ReviewFacts | None = None, *,
                 rubrics: dict | None = None) -> ReviewSheet:
    """The review sheet for one variant (the first of the sandbox when none is named)."""
    facts = facts or ReviewFacts()
    v = variant or sandbox.variants[0]
    g = {n: [] for n in range(1, 7)}
    closing = []

    def answer(line_id):
        ln = spec.line(line_id, v.name) if spec is not None else None
        if ln is None or not ln.answered:
            return None
        text = " ".join(ln.value.split())
        return text if text.endswith((".", "?", "!")) else text + "."

    question = answer("A2")
    g[1].append(f"The question, in your words: {question}" if question else
                "The question, in your words: not given, because no specification was read.")

    # The three framing properties (change 8 of 2026-11-18), each stated once in the scientist's words of 4.5,
    # so that, for example, "a predictive model" and "an invented system" cannot be fused into one claim.
    kind = v.oracle.kind
    b1, b6, b7 = T.BY_ID["B1"], T.BY_ID["B6"], T.BY_ID["B7"]
    g[2].append(f"Where the feedback comes from: {T.option_text(b1, kind) or kind}.")
    if kind != "none":
        g[2].append(f"What the hidden system is: {T.option_text(b6, v.framing.origin) or 'not stated'}.")
    g[2].append(f"What the agent is told it is: {T.option_text(b7, v.framing.context) or 'not stated'}.")
    label = framing_label(v.framing.origin, v.framing.context)
    meaning = framing_meaning(v.framing.origin, v.framing.context)
    if label:
        summary = summary_label(v.framing.origin, v.framing.context)
        g[2].append(f"Framing label: {label[0].lower() + label[1:]}. {summary} means {meaning}.")
    if kind == "none":
        g[5].append(f"Every result is labelled \"{JUDGED_LABEL}\".")
    one_round = one_round_label(v)
    if one_round:
        g[3].append(one_round)

    if facts.public_lists:
        listed = [f"{name} ({format_number(len(items))} items)" if isinstance(items, (list, tuple)) else name
                  for name, items in facts.public_lists.items()]
        g[2].append(f"The agent sees these public lists: {join_and(listed)}.")
    else:
        g[2].append(f"The names and columns the agent sees: {NOT_MEASURED}.")
    if facts.example_request is not None and facts.example_report is not None:
        g[3].append(f"One request as the agent will see it: {_json(facts.example_request)} returns "
                 f"{_json(facts.example_report)}.")
    elif v.budget != 0:
        g[3].append(f"One request and its report as the agent will see them: {NOT_MEASURED}.")

    if v.budget is not None and v.budget == 0:
        g[3].append("Budget: none. The agent runs no experiments before its final submission.")
    else:
        unit = "experiments" if (v.experiment.price is None or v.experiment.price == 1) else "credits"
        b3 = spec.line("B3", v.name) if spec is not None else None
        share = _share(v.budget, facts.possible_requests, not_sure=bool(b3 is not None and b3.not_sure))
        g[3].append(f"Budget: {format_number(v.budget)} {unit}, {share}.")
        g[3].append("A repeated request returns the earlier result free." if v.repeats == "same"
                 else "A repeated request is a new measurement and is charged.")

    held_meaning = "cases kept back for scoring, whose true values the agent never sees"
    if not v.held_out:
        g[5].append(f"Held out ({held_meaning}): nothing.")
    for i, hs in enumerate(v.held_out.values()):
        pick = hs.cases.get("pick") if isinstance(hs.cases, dict) else None
        cases = (facts.held_out_cases or {}).get(hs.name)
        n = pick if pick is not None else (facts.held_out_counts or {}).get(hs.name)
        if n is None and cases is not None:
            n = len(cases)
        count = f"{format_number(n)} cases" if n is not None else f"a number of cases ({NOT_MEASURED})"
        what = ""
        if hs.kind == "new_entity" and hs.same_case:
            what = f", each a whole {join_and(hs.same_case)} the agent can never measure"
        elif hs.kind == "new_condition":
            what = ", each a new condition of things the agent can otherwise measure"
        who = "picked by BroadBox" + (" and listed below" if cases else "") if pick is not None else \
            "listed by the team"
        told_words = "the agent is told which cases they are" if hs.mode == "listed" else \
            "the agent is not told which cases they are"
        refused = (f"{format_number(facts.refused_requests)} requests are refused"
                   if facts.refused_requests is not None else f"how many requests are refused is {NOT_MEASURED}")
        if hs.mode != "listed":
            refused = "nothing is refused"
        label = f"Held out ({held_meaning})" if i == 0 else "Held out"
        g[5].append(f"{label}: {count} in the set {hs.name}{what}, {who}; {told_words}; {refused}.")
        if cases:
            g[5].append(f"Held-out cases in {hs.name}: " + ", ".join(
                c if isinstance(c, str) else _json(c) for c in cases) + ".")

    roles = {"scored": "scored", "reviewed": "read by reviewers", "recorded": "kept only"}
    parts = [f"{f.name} ({roles.get(f.role, f.role)})" for f in v.final_submission.fields.values()]
    if parts:
        g[4].append(f"The agent hands in {join_and(parts)}.")

    res = []
    for r in v.results:
        bits = []
        if r.role == "primary":
            bits.append("main")
        bits.append({"higher": "higher is better", "lower": "lower is better"}.get(r.direction, "never ranked"))
        res.append(f"{r.name.replace('_', ' ')} ({', '.join(bits)})")
    if res:
        g[5].append(f"Results: {join_and(res)}.")

    why = answer("A11")
    g[6].append(f"Why the experiments are informative, in your words: {why}" if why else
                "Why the experiments are informative, in your words: not given.")
    sc = facts.scores
    if sc is None:
        g[5].append(f"On the main result, what an uninformed baseline ({UNINFORMED}), a scripted reference strategy "
                    f"({SCRIPTED}), the reference answer ({REFERENCE}) and random answers score: {NOT_MEASURED}.")
    else:
        bits = []
        lazy = f"an uninformed baseline ({UNINFORMED}" + (f"; here: {sc.uninformed_answer})" if sc.uninformed_answer
                                                          else ")")
        bits.append(f"{lazy} scores {_score(sc.uninformed)}")
        if sc.reference_strategy_name:
            which = "the built-in scripted reference strategy" if sc.reference_strategy_builtin else \
                "the scripted reference strategy"
            bits.append(f"{which} ({SCRIPTED}) {sc.reference_strategy_name} {_score(sc.reference_strategy)}")
        if sc.human_baseline_name:
            bits.append(f"the human-designed baseline ({HUMAN}) {sc.human_baseline_name} "
                        f"{_score(sc.human_baseline)}")
        ref = {"true_answer": "the true answer", "best_known": "the best known answer",
               "sample": "the sample answer"}.get(sc.reference_answer_kind or "true_answer", "the reference answer")
        bits.append(f"the reference answer ({REFERENCE}; here: {ref}) {_score(sc.reference_answer)}")
        sentence = "On the main result " + join_and(bits)
        if sc.random_p95 is not None:
            sentence += f"; random answers reach {_score(sc.random_p95)} one time in twenty"
            if sc.coarseness:
                sentence += f", {sc.coarseness}"
        g[5].append(sentence + ".")
        if sc.reference_answer is not None and sc.uninformed is not None:
            g[5].append(f"How to read these numbers: {_score(sc.reference_answer)} is the reference answer's score "
                        f"and {_score(sc.uninformed)} is what an answer made with no knowledge gets; a score between "
                        "them shows how far an answer got from knowing nothing toward the reference answer.")
        if not sc.reference_strategy_name:
            g[6].append("No scripted reference strategy was written; one is encouraged, never required.")

    if spec is not None:
        b8 = spec.line("B8", v.name)
        a14 = spec.line("A14", v.name)
        if b8 is not None and b8.answered:
            g[2].append(f"You said where else this exists: {b8.value.rstrip('.')}.")
        if a14 is not None and a14.answered:
            g[2].append(f"You said a well-read agent could guess, with no experiments: {a14.value.rstrip('.')}.")

    if kind == "replay":
        t = facts.table
        if t is None:
            g[2].append(f"The table: {NOT_MEASURED}.")
        else:
            bits = []
            for col, n in (t.key_counts or {}).items():
                bits.append(f"{format_number(n)} {col} values")
            if t.replicates_per_condition is not None:
                bits.append(f"{t.replicates_per_condition} replicates per condition")
            if t.combinations_never_measured is not None:
                bits.append("every combination measured" if t.combinations_never_measured == 0 else
                            f"{format_number(t.combinations_never_measured)} combinations have no measurement in "
                            "the table")
            for col, (lo, hi) in (t.value_ranges or {}).items():
                bits.append(f"{col} from {_score(lo)} to {_score(hi)}")
            if t.control_rows is not None:
                bits.append("no control rows" if t.control_rows == 0 else
                            f"{format_number(t.control_rows)} rows marked as controls")
            g[2].append("The table: " + (", ".join(bits) if bits else NOT_MEASURED) + ".")

    web = v.web_access
    if web:
        reason = web.get("reason", "a reason was given") if isinstance(web, dict) else "it is declared"
        g[2].append(f"Web access: on, because {reason}.")

    if facts.settings_not_at_default is not None:
        used, unused = list(facts.settings_not_at_default), []
    else:
        rows = _settings(v, sandbox)
        used = [words for _, on, words in rows if on]
        unused = [noun for noun, on, _ in rows if not on]
    closing.append("Options you changed from BroadBox's standard settings (your answers above are not counted "
                   "here): " + ("; ".join(used) if used else "none") + ".")
    if unused:
        closing.append("Not used: " + ", ".join(unused) + ".")

    if facts.defaults_without_decision is not None:
        undecided = list(facts.defaults_without_decision)
    else:
        undecided = [_chosen(ln, v, facts) for ln in spec.not_sure] if spec is not None else []
    closing.append("You answered \"not sure\" here, so BroadBox chose: " + "; ".join(undecided) + "."
                   if undecided else "You did not answer \"not sure\" anywhere.")
    standard = _standard_settings(spec, v)
    closing.append("Left at BroadBox's standard setting without being asked: "
                   + ("; ".join(standard) if standard else "nothing") + ".")
    if facts.drafted_answers is not None:
        drafted = list(facts.drafted_answers)
    else:
        drafted = [ln.label for ln in spec.drafted] if spec is not None else []
    closing.append("Answers drafted by your assistant and confirmed by you: "
                   + (", ".join(drafted) if drafted else "none") + ".")

    groups = [(f"{n}. {T.HEADINGS[n]}", [x for x in g[n] if x]) for n in range(1, 7)]
    return ReviewSheet(groups=groups, closing=closing, statement=final_evaluation_statement(v, rubrics=rubrics))
