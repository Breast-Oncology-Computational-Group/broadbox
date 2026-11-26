"""Contradictions of section 5.1 that need facts from other files than `sandbox.json`.

The reader cannot see `sandbox.py`, `public.py` or the private upload. These helpers take those facts from the
caller (`check`, the runtime) and return problems in the reader's form.
"""

from __future__ import annotations

from pathlib import Path
from typing import Iterable, Mapping

from .model import Sandbox
from .problems import CONTRADICTION, Problem

SANDBOX_FUNCTIONS = ("oracle", "evaluate", "instances", "stage_inputs", "parse_results")


def _where(sandbox: Sandbox, variant) -> str:
    if len(sandbox.tasks) > 1 or sandbox.tasks[0].name != "default":
        return f"task `{variant.task}`, variant `{variant.name}`"
    if len(sandbox.variants) > 1 or variant.name != "default":
        return f"variant `{variant.name}`"
    return ""


def _requirements(sandbox: Sandbox) -> list[tuple[str, str, str]]:
    """(function, reason, JSON path that calls for it), in file order, first reason per function."""
    found: dict[str, tuple[str, str, str]] = {}

    def need(fn, reason, path, where):
        if fn not in found:
            found[fn] = (fn, reason + (f" ({where})" if where else ""), path)

    for v in sandbox.variants:
        if v.oracle.kind == "none":
            continue
        where = _where(sandbox, v)
        replay = v.oracle.replay is not None
        if not replay:
            if v.budget is not None and v.budget > 0:
                need("oracle", "the budget is above 0 and there is no `oracle.replay`",
                     v.written.get("budget", "budget"), where)
            for f in v.final_submission.fields.values():
                if f.type == "request":
                    need("oracle", f"the final-submission field `{f.name}` has the type `request`, so the "
                         "oracle's report on it is the evaluation",
                         v.written.get("final_submission.fields", "final_submission.fields") + f".{f.name}.type",
                         where)
        computed = [r for r in v.results if r.method == "computed"]
        if computed and not v.report_is_evaluation:
            if not replay:
                need("evaluate", f"the result `{computed[0].name}` is computed, the oracle's report is not the "
                     "evaluation, and there is no replay kit to supply `evaluate`",
                     v.written.get("results", "results"), where)
            else:
                for i, r in enumerate(v.results):
                    if r.method == "computed" and r.measure is None:
                        need("evaluate", f"the result `{r.name}` names no `measure`, so the replay kit cannot "
                             "compute it", f"{v.written.get('results', 'results')}[{i}]", where)
        for s in v.held_out.values():
            if s.cases == "instances":
                need("instances", f"the held-out set `{s.name}` takes its cases from `instances`",
                     f"{v.written.get('held_out', 'held_out')}.{s.name}.cases", where)
    return list(found.values())


def required_functions(sandbox: Sandbox) -> dict[str, str]:
    """Each function the configuration calls for, with the reason, such as {"oracle": "the budget is ..."}.

    `oracle` and `evaluate` follow section 5.1; `instances` follows section 5.6 (a held-out set whose `cases`
    is, or defaults to, `instances`). A task with `oracle.kind: none` calls for none.
    """
    return {fn: reason for fn, reason, _ in _requirements(sandbox)}


def function_problems(sandbox: Sandbox, defined: Iterable[str]) -> list[Problem]:
    """Problems between the configuration and the functions the sandbox defines.

    `defined` holds the names found in `sandbox.py` and `public.py`, such as {"oracle", "evaluate", "cost"}.
    Reports a missing function the file calls for, a `cost` function together with `experiment.price`, and
    functions in a sandbox whose every task has `oracle.kind: none`.
    """
    defined = set(defined)
    problems = []
    for fn, reason, path in _requirements(sandbox):
        if fn not in defined:
            file = "sandbox.py"
            problems.append(Problem(CONTRADICTION, path, f"The configuration calls for the function `{fn}` because "
                                    f"{reason}, but `{file}` does not define it. Write `{fn}` in `{file}`, or change "
                                    "the configuration."))
    if "cost" in defined:
        for v in sandbox.variants:
            if "experiment.price" in v.written:
                problems.append(Problem(CONTRADICTION, v.written["experiment.price"],
                                        "`public.py` defines `cost`, which gives the price of every request, so "
                                        "`experiment.price` must be left out everywhere. Remove it."))
    if sandbox.variants and all(v.oracle.kind == "none" for v in sandbox.variants):
        written = sorted(defined & set(SANDBOX_FUNCTIONS + ("cost", "validate_request", "validate_submission",
                                                             "validate_prediction", "notes_feedback", "case_key",
                                                             "uninformed")))
        if written:
            problems.append(Problem(CONTRADICTION, sandbox.variants[0].written.get("oracle.kind", "oracle.kind"),
                                    "`oracle.kind: none` means the sandbox has no oracle and every result is "
                                    "judged, so it writes no function. Remove: "
                                    + ", ".join(f"`{f}`" for f in written) + "."))
    return _unique(problems)


def private_variants_problems(sandbox: Sandbox, private_variants: Mapping) -> list[Problem]:
    """Problems between `sandbox.json` and `private/variants.json` (an object keyed by variant name).

    Reports a variant whose `framing` is written both in `sandbox.json` and in `private/variants.json`.
    """
    problems = []
    if not isinstance(private_variants, Mapping):
        return [Problem(CONTRADICTION, "private/variants.json", "`private/variants.json` must hold one object "
                        "keyed by variant name.")]
    for v in sandbox.variants:
        hidden = private_variants.get(v.name)
        if not isinstance(hidden, Mapping) or "framing" not in hidden:
            continue
        for entry in ("framing.origin", "framing.context"):
            path = v.written.get(entry)
            if path and "variants[" in path:
                problems.append(Problem(CONTRADICTION, path,
                                        f"The framing of variant `{v.name}` is written both here and in "
                                        "`private/variants.json`. Keep it in one place: in "
                                        "`private/variants.json` when even the category would give the task "
                                        "away, here otherwise."))
    return _unique(problems)


def reference_file_problems(sandbox: Sandbox, has_instances: bool, sandbox_dir=None) -> list[Problem]:
    """Problems with per-variant reference files (section 6.5) in a sandbox without `instances`.

    When one variant has `private/<variant>/reference.json`, every variant must.
    """
    if has_instances:
        return []
    folder = Path(sandbox_dir) if sandbox_dir is not None else sandbox.folder
    if folder is None:
        return []
    names = list(dict.fromkeys(v.name for v in sandbox.variants))
    having = {n for n in names if (folder / "private" / n / "reference.json").is_file()}
    if having and len(having) < len(names):
        lacking = [n for n in names if n not in having]
        return [Problem(CONTRADICTION, f"private/{lacking[0]}/reference.json",
                        "Some variants have their own reference answer (" + ", ".join(
                            f"`private/{n}/reference.json`" for n in names if n in having)
                        + ") and others do not (" + ", ".join(f"`{n}`" for n in lacking)
                        + "). Give every variant its own file, or use one `private/reference.json` for all.")]
    return []


def _unique(problems):
    seen, out = set(), []
    for p in problems:
        key = (p.path, p.message)
        if key not in seen:
            seen.add(key)
            out.append(p)
    return out
