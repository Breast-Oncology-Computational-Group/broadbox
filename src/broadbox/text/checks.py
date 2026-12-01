"""Checks on agent-visible text that `check` runs: tests B6, F1 (first part) and F2 (contract 13.7)."""

from __future__ import annotations

import re
from decimal import Decimal

from ..spec.words import format_number
from .numbers import configured_number_flags, find_numbers
from .platform import TOOLS
from .problems import HARD_FAILURE, TextProblem
from .variables import variable_problems

__all__ = ["configured_number_flags", "limits_not_shown", "missing_tools_named", "variable_problems"]


def agent_limits(variant) -> list[tuple[str, Decimal | str]]:
    """Every limit the configuration sets for the agent (F2): budget, price, experiment limit and minimum, run
    minutes, and answer limits, as (entry path, value). Run minutes is the variable `{{run_minutes}}`."""
    out: list = []
    if variant.budget is not None and variant.budget > 0:
        out.append(("budget", variant.budget))
        price = variant.experiment.price
        if price is not None and price != 1:
            out.append(("experiment.price", price))
    if variant.experiment.limit is not None:
        out.append(("experiment.limit", variant.experiment.limit))
    if variant.experiment.minimum:
        out.append(("experiment.minimum", variant.experiment.minimum))
    out.append(("limits.run_minutes", "{{run_minutes}}"))
    for name, f in variant.final_submission.fields.items():
        for k in ("min", "max", "min_chars", "max_chars", "k", "count"):
            v = f.declaration.get(k)
            if v is not None and not isinstance(v, (bool, str, list, dict)):
                out.append((f"final_submission.fields.{name}.{k}", v))
    return out


def limits_not_shown(variant, texts, *, run_minutes=None) -> list[TextProblem]:
    """Test F2, first part (hard failure): each agent limit must appear somewhere in the agent-visible texts.

    `texts` are every text the agent can read for this variant (the opening message, `describe`, the tool
    descriptions), with variables filled. A number counts as shown when it appears as a number on its own. Run
    minutes counts as shown when its placeholder or the runner's value (`run_minutes`) appears.
    """
    joined = "\n".join(texts)
    shown = {n.value for n in find_numbers(joined)}
    out = []
    for path, value in agent_limits(variant):
        if value == "{{run_minutes}}":
            if "{{run_minutes}}" in joined or (run_minutes is not None and Decimal(str(run_minutes)) in shown):
                continue
            out.append(TextProblem("F2", HARD_FAILURE, "agent-visible text",
                                   "The run's time limit is never shown to the agent. Keep BroadBox's run rules, or "
                                   "write `{{run_minutes}}` where the time limit is stated.",
                                   value="run_minutes", paths=(path,)))
            continue
        if Decimal(str(value)) in shown:
            continue
        out.append(TextProblem("F2", HARD_FAILURE, "agent-visible text",
                               f"The limit `{path}` ({format_number(value)}) is never shown to the agent. Keep the "
                               "generated text that states it, or write it in the creator's text as "
                               f"`{{{{{'budget' if path == 'budget' else path}}}}}`.",
                               value=format_number(value), paths=(path,)))
    has_budget = variant.budget is None or variant.budget > 0
    if has_budget and variant.experiment.prices_vary and not (variant.experiment.price_rule or "").strip():
        out.append(TextProblem("F2", HARD_FAILURE, "agent-visible text",
                               "`cost` in `public.py` sets the price of each experiment, but the agent is never "
                               "told how. Write the rule in words as the docstring of `cost`, for example "
                               "\"\"\"One credit for each time point read.\"\"\"; BroadBox shows it to the agent.",
                               value="cost", paths=("public.py: cost",)))
    return out


def missing_tools_named(text: str, variant, *, where: str = "instructions.md") -> list[TextProblem]:
    """Test F1, first part (hard failure): creator text names a standard tool the variant lacks. A variant with
    a budget of 0 has no `run_experiment`."""
    lacking = [] if (variant.budget is None or variant.budget > 0) else ["run_experiment"]
    out = []
    for tool in lacking:
        for m in re.finditer(r"(?<![\w])(?:mcp__lab__|lab_)?" + re.escape(tool) + r"(?![\w])", text):
            out.append(TextProblem("F1", HARD_FAILURE, where,
                                   f"{where} names the tool {tool}, which this variant does not have (it has a "
                                   "budget of 0). Remove it, or describe what the agent does instead.",
                                   value=m.group(0), start=m.start()))
            break
    return out


STANDARD_TOOLS = TOOLS
