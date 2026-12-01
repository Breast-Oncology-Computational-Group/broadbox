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

from ..config.entries import FIELD_BASE, FIELD_TYPES_NOT_BUILT, RESULT, availability, entry_spec
from ..replay.measures import RANGES
from . import template as T
from .budget import not_sure_budget
from .framing import JUDGED_LABEL, framing_label, framing_meaning, one_round_label, summary_label
from .reader import Specification
from .statement import final_evaluation_statement
from .words import format_number, join_and

NOT_MEASURED = "not measured yet"
# The heading of the final-evaluation statement on the sheet: the agent reads the same ten lines.
STATEMENT_HEADING = "How the agent's final answer is scored (the agent reads this text too)"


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
    """What each kind of answer scores on the main result, on the check world, as raw scores, and the one bar an
    answer must pass to count as better than guessing."""

    reference_strategy: object = None              # a scripted reference strategy's score
    reference_strategy_name: str | None = None
    reference_strategy_builtin: bool = False
    beats_guessing: bool | None = None             # that strategy is above every answer made with no knowledge
    shortcuts: list = field(default_factory=list)          # (name, score) of each shortcut strategy
    human_baselines: list = field(default_factory=list)    # (name, score) of each human-designed baseline
    model_answers: list = field(default_factory=list)      # (name, model, score): a model's answer without experiments
    reference_answer: object = None                # the reference answer's score
    reference_answer_kind: str | None = None       # true_answer, best_known, sample
    # The best of every fixed uninformed answer's score and every kind of random answer's 95th percentile: the
    # bar test D2 compares with ("above uninformed"). On a coarse result, of their averages over the check worlds.
    bar: object = None
    averaged: str | None = None                    # "each number is an average over the 3 check worlds, ..."
    few_worlds: str | None = None                  # a yes-or-no result over few check worlds, in one sentence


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
    held_results: dict | None = None               # result name -> cases, for each result kept back after hand-in
    held_per_round: bool = False                   # the hidden system is drawn from a seed for each run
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
    statement_lead: str = ""          # "In short: ...", printed above the statement on the sheet only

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
        lead = self.statement_lead + "\n" if self.statement_lead else ""
        return self.paragraph + f"\n\n{STATEMENT_HEADING}:\n" + lead + "\n".join(self.statement)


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


def _share(budget, possible, *, not_sure: bool = False, provisional: bool = False) -> str:
    if possible is None or budget is None:
        return f"the share of all possible requests it covers is {NOT_MEASURED}"
    if possible <= 0:
        return f"the share of all possible requests it covers is {NOT_MEASURED}"
    if budget >= possible:
        return (f"enough for all {format_number(possible)} requests the agent could ask for, which leaves it no "
                "decisions to make")
    rounded = budget == not_sure_budget(possible) and Fraction(Decimal(budget)) / possible != Fraction(1, 4)
    if not_sure and rounded:
        return (f"a quarter of the {format_number(possible)} the agent could ask for, rounded to a whole number "
                "(the rule for a budget answered \"not sure\")")
    if provisional and rounded:
        return f"a quarter of the {format_number(possible)} the agent could ask for, rounded to a whole number"
    frac = Fraction(Decimal(budget)) / possible
    names = {Fraction(1, 4): "a quarter", Fraction(1, 2): "half", Fraction(1, 3): "a third",
             Fraction(3, 4): "three quarters", Fraction(1, 10): "a tenth", Fraction(1, 5): "a fifth"}
    if frac in names:
        return f"{names[frac]} of the {format_number(possible)} the agent could ask for"
    return (f"{format_number(budget)} of the {possible:,} the agent could ask for (about {_percent(frac)})")


def _value_built(path: str, value) -> bool:
    """Whether this version builds the entry at `path` with this value (`oracle.gap_rule: model` is not)."""
    return availability()[path] and value not in getattr(entry_spec(path), "unavailable", ())


# Settings of contract 4.6 that the review sheet reads back: (noun for "Not used", test, words when used,
# whether this version builds it). The last part comes from the configuration reader's catalogue, so the sheet
# never offers an option that `sandbox.json` would refuse as not available in this version.
def _settings(variant, sandbox) -> list[tuple[str, bool, str, bool]]:
    eff = variant.effective
    exp = eff.get("experiment", {})
    fields = variant.final_submission.fields.values()
    results = variant.results
    built = availability()
    rows = [
        ("stages", bool(eff.get("stages")), "the answer is handed in in stages", built["stages"]),
        ("versions", len(sandbox.task(variant.task).variants) > 1 if sandbox else False,
         "the task has several variants", built["variants"]),
        ("judged parts", any(r.method == "judged" for r in results), "a part is judged by people or a model",
         "judged" not in RESULT.entries["method"].unavailable),
        ("prices", variant.experiment.prices_vary or exp.get("price", 1) != 1,
         ("the price of an experiment depends on its request"
          + (f": {variant.experiment.price_rule}" if variant.experiment.price_rule else "")
          if variant.experiment.prices_vary else f"each experiment costs {format_number(exp.get('price', 1))} credits"),
         built["experiment.price"]),
        ("notes on experiments", bool(exp.get("notes_schema")), "the agent writes notes with each experiment",
         built["experiment.notes_schema"]),
        ("a minimum", bool(exp.get("minimum")), f"at least {format_number(exp.get('minimum') or 0)} experiments "
                                                 "before the final submission", built["experiment.minimum"]),
        ("an experiment limit", exp.get("limit") is not None,
         f"at most {format_number(exp.get('limit') or 0)} experiments", built["experiment.limit"]),
        ("new measurements on a repeat", variant.repeats == "fresh",
         "a repeated experiment is a new measurement and is charged", _value_built("repeats", "fresh")),
        ("estimates for combinations never measured", variant.oracle.gap_rule == "model",
         "a combination never measured is estimated with a model", _value_built("oracle.gap_rule", "model")),
        ("give-away words", bool(variant.giveaway_words), "give-away words: " + join_and(variant.giveaway_words),
         built["giveaway_words"]),
        ("repeated scoring", (variant.final_evaluation.seeds or 1) > 1,
         f"each score is the mean of {format_number(variant.final_evaluation.seeds or 1)} scorings",
         built["final_evaluation.seeds"]),
        ("undetermined answers", any(f.declaration.get("abstain") for f in fields),
         "a part may be answered \"undetermined\"", FIELD_BASE["abstain"].available),
        ("a program as the answer", any(f.type == "program" for f in fields), "the answer is a program",
         "program" not in FIELD_TYPES_NOT_BUILT),
        ("network for your code", bool(eff.get("sandbox_network")),
         "your sandbox's own code may reach the network, because "
         + (eff.get("sandbox_network") or {}).get("reason", "a reason was given")
         if isinstance(eff.get("sandbox_network"), dict) else "your sandbox's own code may reach the network",
         built["sandbox_network"]),
    ]
    return rows


UNINFORMED = "an answer made with no knowledge of the hidden system"
SCRIPTED = "a short program with no AI model that plays the sandbox"
HUMAN = "an answer a person designed"
REFERENCE = "the answer the evaluation should rate best"
# What each kind of feedback does, for the sheet only: the template's prompt keeps `template.KIND_TAGS`. A
# scientist could not tell what "(replay, in the damp track)" meant (rehearsals of 2026-11-20).
KIND_ON_SHEET = {
    "replay": "each experiment looks up your table (BroadBox's kind: replay)",
    "damp": "the model answers each experiment (BroadBox's kind: damp)",
    "dry": "the written rules answer each experiment (BroadBox's kind: dry)",
    "wet": "the lab measures what the agent proposes (BroadBox's kind: wet)",
    "none": "every result is judged",
}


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


def result_range(result) -> tuple | None:
    """The values a result can take, as (low, high) with None for an open end, or None when nobody states them:
    the result's own `range` where it declares one, else the range of the replay kit's measure that scores it
    (`broadbox.replay.measures.RANGES`)."""
    if result.range is not None:
        return tuple(result.range)
    if result.measure:
        return RANGES.get(result.measure)
    return None


NO_RANGE = "its possible range is not stated"


def range_words(rng) -> str:
    """A result's possible range in words: "it can range from -1 to 1", "it can be 0 or more"."""
    if rng is None:
        return NO_RANGE
    low, high = rng
    if low is not None and high is not None:
        return f"it can range from {format_number(low)} to {format_number(high)}"
    if low is not None:
        return f"it can be {format_number(low)} or more"
    return f"it can be {format_number(high)} or less"


REFERENCE_ON_SHEET = {"true_answer": "The true answer", "best_known": "The best answer known so far",
                      "sample": "The sample answer"}
SHORTCUT = "a shortcut (a way to score well without learning the system)"
MODEL = "a model's answer without experiments"


def _bar_line(sc: MainResultScores, direction) -> str:
    """The one number for "better than guessing" (rehearsal of 2026-11-22: four numbers for chance on one result,
    the best answer made with no knowledge, a floor, and one bar for each kind of random answer, were five of a
    scientist's seventeen complaints). Which answer sets it is in part 3 of `check`'s report. It is named by
    knowledge, never by experiments: a model's answer without experiments can score above it (D5, part
    `model_prior`), and with a budget of 0 the agent's own answer is made without experiments."""
    bar = _score(sc.bar)
    side = "below" if direction == "lower" else "above"
    return (f"Better than guessing means scoring {side} {bar}: the most an answer made with no knowledge of the "
            "system reaches, even with luck.")


def _scores_lines(v, sc: MainResultScores) -> list[str]:
    """The scores on the main result, one raw score per line (2026-11-21: raw results are the record, and the
    scale with its "halfway" mark is gone), then the bar for better than guessing and whether the short program
    beats it."""
    main = next((r for r in v.results if r.role == "primary"), None)
    head = "Scores on the main result" + (f", {main.name.replace('_', ' ')}" if main is not None else "")
    if main is not None and main.direction in ("higher", "lower"):
        head += f", where {main.direction} is better"
    if main is not None:
        head += f"; {range_words(result_range(main))}"
    head += ":"
    if sc.averaged:
        head += f" {sc.averaged[0].upper()}{sc.averaged[1:]}."
    ref_kind = REFERENCE_ON_SHEET.get(sc.reference_answer_kind or "true_answer", "The reference answer")
    rows = [f"{ref_kind}: {_score(sc.reference_answer)}."]
    # With a budget of 0 there are no experiments to run, and gate 1 does not apply, so no verdict is given.
    experiments = v.budget != 0
    plays = "runs the experiments" if experiments else "plays the sandbox"
    if sc.reference_strategy_name:
        whose = f"a short program built into BroadBox that {plays}" if sc.reference_strategy_builtin \
            else f"a short program written for this sandbox that {plays}"
        rows.append(f"{sc.reference_strategy_name}, {whose} sensibly, with no AI: {_score(sc.reference_strategy)}.")
    rows += [f"{name}, {SHORTCUT}: {_score(score)}." for name, score in sc.shortcuts]
    rows += [f"{name}, {HUMAN}: {_score(score)}." for name, score in sc.human_baselines]
    rows += [f"{name}, {MODEL} (from {model}): {_score(score)}." for name, model, score in sc.model_answers]
    if sc.bar is not None:
        rows.append(_bar_line(sc, main.direction if main is not None else None))
    if sc.reference_strategy_name and sc.beats_guessing is not None and experiments:
        rows.append(f"So {sc.reference_strategy_name} {'beats' if sc.beats_guessing else 'does not beat'} guessing "
                    "on this result.")
    return [head] + ["  " + row for row in rows]


def _left_as_template(spec, variant, line_id) -> bool:
    """The line still shows the standard setting: it is absent, or it still says "(default)"."""
    if spec is None:
        return True
    ln = spec.line(line_id, variant.name)
    return ln is None or (ln.default_mark and not ln.not_sure)


KEPT_BACK = "kept back until BroadBox stops using those hidden answers for scoring"
# A sandbox that draws its hidden system from a seed: everyone who enters one submission round plays the same
# hidden systems (contract 9.7, `per_world_set`).
KEPT_BACK_ROUND = ("kept back until the submission round ends, since everyone who enters a round plays the same "
                   "hidden systems")
# A line still marked "(default)" may have been asked about and answered with the default, so the sheet says only
# what it can see.
STILL_STANDARD = ("Still at BroadBox's standard setting (its line in your specification says \"(default)\", or "
                  "there is no line for it): ")


def _names(results) -> str:
    return join_and([r.replace("_", " ") for r in results])


def _clauses(parts: list[str]) -> str:
    """Clauses that hold "and" themselves: "a, b, and c"."""
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + ", and " + parts[-1]


def _after_hand_in(v, facts) -> str:
    """What `status` shows the agent once its final submission is locked, with `results_to_agent: after_lock`
    (contract 9.7; `broadbox.server.evaluation.released_to_agent`). A judged result, and a result waiting for a
    lab's measurement, is "pending" then; a scored result over fewer than 10 cases is held until its key closes
    (E18, which `check` measures as `facts.held_results`)."""
    wet = v.oracle.kind == "wet"
    judged = [r.name for r in v.results if r.method == "judged"]
    lab = [r.name for r in v.results if r.method == "computed" and wet and r.truth == "measured"]
    waiting = set(judged + lab)
    known = facts.held_results is not None
    held = [r.name for r in v.results if r.name in (facts.held_results or {}) and r.name not in waiting]
    shown = [r.name for r in v.results if r.name not in waiting and r.name not in held]
    why = []
    if held:
        one = len(held) == 1
        # A result over no held-out set counts the values the answer gives about the hidden system, not cases.
        over_sets = all(any(o in v.held_out for o in (r.over if isinstance(r.over, tuple) else (r.over,)))
                        for r in v.results if r.name in held)
        noun = "cases" if over_sets or not facts.held_per_round else "compared values"
        kept = KEPT_BACK_ROUND if facts.held_per_round else KEPT_BACK
        why.append(f"{_names(held)} {'rests' if one else 'rest'} on fewer than 10 {noun} and {'is' if one else 'are'} "
                   f"{kept}")
    if lab:
        why.append(f"{_names(lab)} {'waits' if len(lab) == 1 else 'wait'} for the lab's measurement")
    if judged:
        why.append(f"{_names(judged)} {'waits' if len(judged) == 1 else 'wait'} for the judges")
    unknown = "" if known or not shown else (
        f" (a result that rests on fewer than 10 cases is {KEPT_BACK})")
    if not why:
        return "the agent sees its results right after it hands in its final submission" + unknown
    if not shown:
        return "the agent sees none of its results right after it hands in its final submission, because " + \
            _clauses(why)
    return (f"the agent sees {_names(shown)} right after it hands in its final submission{unknown}, and not the "
            "other results, because " + _clauses(why))


def _standard_settings(spec, v, facts) -> list[str]:
    """Standard settings a scientist cares about that no answer or entry has changed, in plain words."""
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
        out.append(_after_hand_in(v, facts))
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

    def quoted(line_id, what):
        """A written answer quoted on the sheet, saying whose words it is in, or why there is none."""
        ln = spec.line(line_id, v.name) if spec is not None else None
        text = answer(line_id)
        if text is not None:
            whose = "drafted by your assistant and confirmed by you" if ln.drafted_mark else "in your words"
            return f"{what}, {whose}: {text}"
        if spec is None:
            return f"{what}: not given, because no specification was read."
        label = T.BY_ID[line_id].label
        if ln is None:
            return f"{what}: not answered yet. The specification has no \"{label}\" line."
        state = "still holds the template's prompt, the text in angle brackets" if ln.blank else "is empty"
        return f"{what}: not answered yet. The \"{label}\" line of the specification {state}."

    g[1].append(quoted("A2", "The question"))

    # The three framing properties (change 8 of 2026-11-18), each stated once in the scientist's words of 4.5,
    # so that, for example, "a predictive model" and "an invented system" cannot be fused into one claim.
    kind = v.oracle.kind
    b1, b6, b7 = T.BY_ID["B1"], T.BY_ID["B6"], T.BY_ID["B7"]
    tag = f"; {KIND_ON_SHEET[kind]}" if kind in KIND_ON_SHEET else ""
    g[2].append(f"Where the feedback comes from: {T.option_text(b1, kind) or kind}{tag}.")
    if kind != "none":
        g[2].append(f"What the hidden system is: {T.option_text(b6, v.framing.origin) or 'not stated'}.")
    g[2].append(f"What the agent is told it is: {T.option_text(b7, v.framing.context) or 'not stated'}.")
    label = framing_label(v.framing.origin, v.framing.context)
    meaning = framing_meaning(v.framing.origin, v.framing.context)
    if label:
        summary = summary_label(v.framing.origin, v.framing.context)
        g[2].append(f"BroadBox's label for this framing (fixed wording): {label[0].lower() + label[1:]}. {summary} "
                    f"means {meaning}.")
    if kind == "none":
        g[5].append(f"Every result is labelled \"{JUDGED_LABEL}\".")
    one_round = one_round_label(v)
    if one_round:
        g[3].append(one_round)

    if facts.public_lists:
        listed = [f"{name} ({format_number(len(items))} items)" if isinstance(items, (list, tuple)) else name
                  for name, items in facts.public_lists.items()]
        g[2].append(f"Lists the agent sees, named as in the files: {join_and(listed)}.")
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
        unit = "credits" if v.experiment.prices_vary or v.experiment.price not in (None, 1) else "experiments"
        b3 = spec.line("B3", v.name) if spec is not None else None
        # A first scored draft comes before the scientist answers the Budget line: `sandbox.json` then holds a
        # provisional budget, and the sheet must not read as if the scientist chose it.
        provisional = spec is not None and v.budget is not None and (
            b3 is None or (not b3.answered and not b3.not_sure))
        share = _share(v.budget, facts.possible_requests, not_sure=bool(b3 is not None and b3.not_sure),
                       provisional=provisional)
        g[3].append(f"Budget: {format_number(v.budget)} {unit}, {share}."
                    + (" This is a provisional number, used until the Budget line of your specification is "
                       "answered." if provisional else ""))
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
        # Only the number can be unknown here. "Not measured" would read as if the cases had no measurement.
        count = f"{format_number(n)} cases" if n is not None else "cases (how many is not counted yet)"
        what = ""
        if hs.kind == "new_entity" and hs.same_case:
            what = f", each a whole {join_and(hs.same_case)} the agent can never measure"
        elif hs.kind == "new_condition":
            what = ", each a new condition of things the agent can otherwise measure"
        if pick is not None:
            who = "picked by BroadBox" + (" and listed below" if cases else "")
        elif isinstance(hs.cases, str) and hs.cases.startswith("private:"):
            who = "listed by the team in private/" + hs.cases[len("private:"):]
        else:
            who = "listed by the team"
        if hs.mode == "listed":
            refused = (f"the {format_number(facts.refused_requests)} requests it could make for them are refused, "
                       "at no cost" if facts.refused_requests is not None else
                       f"the requests it could make for them are refused, at no cost (how many is {NOT_MEASURED})")
            told = f"the agent is told which they are, and {refused}"
        else:
            told = "the agent is not told which cases they are; nothing is refused"
        label = f"Held out ({held_meaning})" if i == 0 else "Held out"
        g[5].append(f"{label}: {count} in the set {hs.name}{what}, {who}; {told}.")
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
        res.append(f"{r.name.replace('_', ' ')} ({', '.join(bits)}; {range_words(result_range(r))})")
    if res:
        g[5].append(f"Results: {join_and(res)}.")

    g[6].append(quoted("A11", "Why the experiments are informative"))
    sc = facts.scores
    if sc is None:
        g[5].append(f"On the main result, what an uninformed baseline ({UNINFORMED}), a scripted reference strategy "
                    f"({SCRIPTED}), the reference answer ({REFERENCE}) and random answers score: {NOT_MEASURED}.")
    else:
        g[5].extend(_scores_lines(v, sc))
        if sc.few_worlds:
            g[5].append(sc.few_worlds)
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
        used = [words for _, on, words, _ in rows if on]
        unused = [noun for noun, on, _, built in rows if not on and built]
    closing.append("Options you changed from BroadBox's standard settings (your answers above are not counted "
                   "here): " + ("; ".join(used) if used else "none") + ".")
    if unused:
        closing.append("Options BroadBox has that your sandbox does not use: " + ", ".join(unused) + ".")

    if facts.defaults_without_decision is not None:
        undecided = list(facts.defaults_without_decision)
    else:
        undecided = [_chosen(ln, v, facts) for ln in spec.not_sure] if spec is not None else []
    closing.append("You answered \"not sure\" here, so BroadBox chose: " + "; ".join(undecided) + "."
                   if undecided else "You did not answer \"not sure\" anywhere.")
    standard = _standard_settings(spec, v, facts)
    closing.append(STILL_STANDARD + ("; ".join(standard) if standard else "nothing") + ".")
    if facts.drafted_answers is not None:
        drafted = list(facts.drafted_answers)
    else:
        # This variant's lines only, each label once: a line written per variant appears in each variant's sheet.
        drafted = list(dict.fromkeys(ln.label for ln in spec.drafted if ln.variant in (None, v.name))) \
            if spec is not None else []
    closing.append("Answers drafted by your assistant and confirmed by you: "
                   + (", ".join(drafted) if drafted else "none") + ".")

    groups = [(f"{n}. {T.HEADINGS[n]}", [x for x in g[n] if x]) for n in range(1, 7)]
    return ReviewSheet(groups=groups, closing=closing, statement=final_evaluation_statement(v, rubrics=rubrics),
                       statement_lead=_statement_lead(v))


def _statement_lead(v) -> str:
    """One line above the final-evaluation statement, which a scientist found dense (rehearsals of 2026-11-20).
    It follows line 7 of the statement: the result the task ranks by, and the ones shown beside it."""
    results = [r.name for r in v.results]
    if not results:
        return ""
    primary = [r.name for r in v.results if r.role == "primary"]
    ranked = [v.headline] if v.headline and v.headline != "none" and v.headline in results else primary
    if not ranked:
        return "In short: the answer the agent hands in is scored once, after it is locked."
    beside = [n for n in results if n not in ranked]
    text = f"In short: the answer the agent hands in is scored once, on {_names(ranked)}"
    if len(ranked) > 1:
        text += ", each ranked on its own"
    if beside:
        text += (f"; {_names(beside)} {'is' if len(beside) == 1 else 'are'} shown beside "
                 f"{'them' if len(ranked) > 1 else 'it'}")
    return text + "."
