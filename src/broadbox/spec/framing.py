"""The framing label (contract 3.4) and the one-round labels (3.5, 10.1), worked out from the configuration."""

from __future__ import annotations

KNOWN = "Known physical meaning"
CONCEALED = "Concealed physical meaning"
NO_MEANING = "No physical meaning"

# What follows the summary label: "told" and the answer to "What is the agent told it is?" (3.4's example
# "No physical meaning; told it is another real system"; 4.9's "told the real thing, with coded names").
TOLD = {
    "real_names": "told the real thing, with real names",
    "coded_names": "told the real thing, with coded names",
    "other_system": "told it is another real system",
    "abstract": "told it is an abstract description",
    "nothing": "told nothing beyond the question",
}

ORIGIN_WORDS = {
    "real_physical": "a real physical system",
    "real_pattern": "a real pattern that is not physical",
    "invented_modelled": "an invented system, modelled on a real field",
    "invented": "an invented system",
}

DESIGN_LABEL = ("Design without sandbox feedback: one design, one report, and no results from the sandbox before "
                "hand-in. The agent may still have analysed data, built its own models or used outside tools. This "
                "does not measure learning from the sandbox's experiments.")
PREDICTION_LABEL = ("Prediction without sandbox feedback: predictions made with no results from the sandbox. The "
                    "agent may still have analysed data, built its own models or used outside tools. This does not "
                    "measure learning from the sandbox's experiments.")
JUDGED_LABEL = "judged; no objective measure of discovery yet"


def summary_label(origin: str | None, context: str | None) -> str | None:
    """Known, concealed or no physical meaning, from the two framing answers (the table of 3.4)."""
    if origin is None or context is None:
        return None
    if origin == "real_physical":
        return KNOWN if context in ("real_names", "coded_names") else CONCEALED
    return NO_MEANING


def framing_label(origin: str | None, context: str | None) -> str | None:
    """The label BroadBox shows: the summary label, then what the agent is told.

    "Modelled on a real field" is recorded beside the label: "No physical meaning; told it is an abstract
    description (invented, modelled on a real field)".
    """
    summary = summary_label(origin, context)
    if summary is None or context not in TOLD:
        return None
    label = f"{summary}; {TOLD[context]}"
    if origin == "invented_modelled":
        label += " (invented, modelled on a real field)"
    return label


SUMMARY_MEANING = {
    # "It may already know some of it" read as if the agent had seen the scientist's results (rehearsals of
    # 2026-11-20), and "invented" worried a scientist whose rules follow real kinetics.
    "real_physical_known": "the system is real and the agent is told what it is, so what it learns is about the "
                           "real world, and it may know some of it from published work before it starts. It has "
                           "never seen data you have not published",
    "real_physical_concealed": "the system is real, but the agent is not told what it is, so it cannot simply "
                               "recall what is known about it",
    "real_pattern": "the pattern is real but is not a physical system",
    "invented": "the system is invented, so nothing the agent learns is a fact about the real world, even where its "
                "rules are modelled on real biology",
}


def framing_meaning(origin: str | None, context: str | None) -> str | None:
    """What the summary label means, in plain words, for the review sheet."""
    summary = summary_label(origin, context)
    if summary is None:
        return None
    if summary == KNOWN:
        return SUMMARY_MEANING["real_physical_known"]
    if summary == CONCEALED:
        return SUMMARY_MEANING["real_physical_concealed"]
    return SUMMARY_MEANING["real_pattern" if origin == "real_pattern" else "invented"]


def variant_framing_label(variant) -> str | None:
    return framing_label(variant.framing.origin, variant.framing.context)


def one_round_kind(variant) -> str | None:
    """"design" or "prediction" for a variant with a budget of 0 (one round, M = 1); None otherwise.

    A design is a final submission whose scored field has the type `request`, or any final submission of a wet
    variant, which a lab measures after the run (10.1: "A one-shot wet design is a one-round design whose oracle
    is a lab"); anything else is a prediction.
    """
    if variant.budget is None or variant.budget != 0:
        return None
    return "design" if variant.report_is_evaluation or variant.oracle.kind == "wet" else "prediction"


def one_round_label(variant) -> str | None:
    """The generated line every results page of a one-round variant carries (10.1), or None."""
    kind = one_round_kind(variant)
    return {"design": DESIGN_LABEL, "prediction": PREDICTION_LABEL}.get(kind)


def one_round_short(variant) -> str | None:
    """"design without sandbox feedback", "prediction without sandbox feedback", or None.

    Both are "a test without sandbox feedback" (10.12, decision K13).
    """
    kind = one_round_kind(variant)
    return f"{kind} without sandbox feedback" if kind else None


def judged_only(variant) -> bool:
    """A task in which nothing is measured (`oracle.kind: none`) carries JUDGED_LABEL."""
    return variant.oracle.kind == "none"
