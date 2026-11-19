"""Variables in creator-written text (contract 5.1, 7.10, 12.4): `{{budget}}`, `{{experiment_limit}}`,
`{{run_minutes}}`, or any entry of the variant's effective configuration by its path (`{{experiment.price}}`,
`{{settings.genes}}`). An unknown variable is a hard failure (test B6).
"""

from __future__ import annotations

import difflib
import re
from decimal import Decimal

from ..spec.words import format_number
from .problems import HARD_FAILURE, TextProblem

VARIABLE = re.compile(r"\{\{\s*([^{}]*?)\s*\}\}")
_BROKEN = re.compile(r"\{\{(?![^{}]*\}\})|(?<!\{)\{(?!\{)\s*[A-Za-z_][\w.]*\s*\}\}|\{\{\s*[A-Za-z_][\w.]*\s*\}(?!\})")

# The runner fills these from its own configuration for the host and batch (contract 12.4, 12.5). They stay as
# placeholders in the text whose digest is `instructions_digest`.
RUNNER_VALUES = ("run_minutes", "cpus", "memory", "disk", "gpu", "spend_line")
SPECIAL = ("budget", "experiment_limit", "run_minutes")


def _leaf_paths(value, prefix="") -> list[str]:
    out = []
    if isinstance(value, dict):
        for k, v in value.items():
            p = f"{prefix}.{k}" if prefix else k
            out.append(p)
            out.extend(_leaf_paths(v, p))
    return out


def known_variables(variant) -> list[str]:
    return list(SPECIAL) + _leaf_paths(variant.effective)


def render_value(value) -> str | None:
    """A configuration value as text: an exact number, a text, or a list of these joined with commas."""
    if isinstance(value, (bool, int, float, Decimal)):
        return format_number(value)
    if isinstance(value, str):
        return value
    if isinstance(value, list) and all(isinstance(v, (str, int, float, Decimal)) and not isinstance(v, bool)
                                       for v in value):
        return ", ".join(render_value(v) for v in value)
    return None


def resolve(name: str, variant, runner: dict | None = None):
    """(text, None) for a variable, or (None, reason) when it cannot be filled.

    `runner` holds the runner's values (`run_minutes`); a runner value not supplied stays as its placeholder.
    """
    eff = variant.effective
    if name == "budget":
        return (format_number(variant.budget), None) if variant.budget is not None else (None, "no budget is set")
    if name == "experiment_limit":
        if variant.experiment.limit is None:
            return None, "this variant sets no experiment limit (`experiment.limit`)"
        return format_number(variant.experiment.limit), None
    if name == "run_minutes":
        value = (runner or {}).get("run_minutes")
        if value is None:
            declared = eff.get("limits", {}).get("run_minutes")
            return ("{{run_minutes}}", None) if declared is None else (format_number(declared), None)
        return format_number(value) if not isinstance(value, str) else value, None
    node = eff
    for part in name.split("."):
        if isinstance(node, dict) and part in node:
            node = node[part]
        else:
            return None, "unknown"
    text = render_value(node)
    if text is None:
        return None, f"`{name}` is not a number, a text or a list of these"
    return text, None


def fill_variables(text: str, variant, *, runner: dict | None = None,
                   where: str = "instructions.md") -> tuple[str, list[TextProblem]]:
    """Fill every variable from the variant's effective configuration. Unknown ones stay and are reported (B6)."""
    problems = variable_problems(text, variant, where=where)

    def sub(m):
        value, reason = resolve(m.group(1), variant, runner)
        return value if value is not None else m.group(0)

    return VARIABLE.sub(sub, text), problems


def variable_problems(text: str, variant, *, where: str = "instructions.md") -> list[TextProblem]:
    """Test B6 for one text: every `{{...}}` names a variable that exists, and none is malformed."""
    out = []
    known = None
    for m in VARIABLE.finditer(text):
        name = m.group(1)
        value, reason = resolve(name, variant)
        if value is not None:
            continue
        if reason == "unknown":
            known = known or known_variables(variant)
            guess = difflib.get_close_matches(name, known, n=1, cutoff=0.6)
            hint = f" Did you mean `{{{{{guess[0]}}}}}`?" if guess else ""
            out.append(TextProblem("B6", HARD_FAILURE, where,
                                   f"`{m.group(0)}` in {where} is not a variable BroadBox knows.{hint} A variable "
                                   "is `{{budget}}`, `{{experiment_limit}}`, `{{run_minutes}}` or an entry of the "
                                   "configuration by its path, such as `{{experiment.price}}`.",
                                   value=m.group(0), suggestion=guess[0] if guess else None, start=m.start()))
        else:
            out.append(TextProblem("B6", HARD_FAILURE, where, f"`{m.group(0)}` in {where} cannot be filled: "
                                   f"{reason}.", value=m.group(0), start=m.start()))
    for m in _BROKEN.finditer(text):
        out.append(TextProblem("B6", HARD_FAILURE, where,
                               f"`{m.group(0).strip()}` in {where} looks like a variable with missing braces. Write "
                               "it as `{{name}}`.", value=m.group(0), start=m.start()))
    return out


def fill_runner_values(text: str, limits) -> str:
    """Fill the runner's placeholders from `limits` (a `RunLimits`); values it does not supply stay."""
    values = limits.values() if limits is not None else {}

    def sub(m):
        name = m.group(1)
        if name in RUNNER_VALUES and values.get(name) is not None:
            return values[name]
        return m.group(0)

    return VARIABLE.sub(sub, text)
