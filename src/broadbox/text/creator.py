"""Variables in every piece of creator-written text the agent reads (contract 5.1: "Every number in
creator-written text is a variable"), filled in one place.

`fill_creator_text(variant)` fills `{{budget}}`, `{{experiment_limit}}`, `{{run_minutes}}` and configuration
paths in:

- every `description` inside `experiment.request_schema`, `experiment.report_schema` and
  `experiment.notes_schema` (the replay kit's column descriptions arrive there through `derive`);
- each final-submission field's `description` and `used_for`;
- each result's `meaning`;
- the question text of rubrics shown to the agent (when `rubrics` is given).

It returns a variant whose typed views (`experiment.request_schema`, `final_submission.fields[...]`,
`results[...]`) hold the filled text, while `variant.effective` and `variant.config_digest` stay exactly as
configured, so records and digests never see filled text. Filling is idempotent: a filled variant passed again
comes back unchanged. Every generator in `broadbox.text` (and the final-evaluation statement in
`broadbox.spec`) calls it, and the runtime holds the filled variant, so the opening message, `describe`, the
tool descriptions, refusal problems (`about`) and the statement show one text and never braces.

An unknown variable is the same B6 problem as in the instruction file, with `where` naming the place:
`sandbox.json: final_submission.fields.design.description`. `{{run_minutes}}` stays as its placeholder unless
`runner` gives it, as in the instruction file; the opening message fills it with the runner's value.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field, replace

from .problems import TextProblem
from .variables import fill_variables

_SCHEMAS = ("request_schema", "report_schema", "notes_schema")


@dataclass
class AgentText:
    variant: object
    problems: list[TextProblem] = field(default_factory=list)
    rubrics: dict = field(default_factory=dict)


def _fill(text, original, runner, where, problems):
    if not isinstance(text, str) or ("{{" not in text and "}}" not in text):
        return text
    filled, found = fill_variables(text, original, runner=runner, where=where)
    problems.extend(found)
    return filled


def _fill_schema(node, original, runner, path, problems):
    if isinstance(node, dict):
        out = {}
        for k, v in node.items():
            if k == "description" and isinstance(v, str):
                out[k] = _fill(v, original, runner, f"sandbox.json: {path}.description", problems)
            elif k in ("enum", "const"):
                out[k] = v
            else:
                out[k] = _fill_schema(v, original, runner, f"{path}.{k}", problems)
        return out
    if isinstance(node, list):
        return [_fill_schema(v, original, runner, f"{path}[{i}]", problems) for i, v in enumerate(node)]
    return node


def _rubric_dict(rubric):
    from ..spec.statement import rubric_view
    return copy.deepcopy(rubric_view(rubric))


def fill_schema(schema, variant, *, path: str = "experiment.request_schema", runner: dict | None = None):
    """A schema handed in directly (the replay kit's, a served one) with its descriptions filled."""
    if schema is None:
        return None
    return _fill_schema(schema, variant, runner, path, [])


def fill_creator_text(variant, *, rubrics: dict | None = None, runner: dict | None = None) -> AgentText:
    """Fill variables in the variant's creator text; see the module docstring."""
    from ..config.model import build_variant

    original = variant
    problems: list[TextProblem] = []
    eff = original.effective
    exp = eff.get("experiment") or {}
    for key in _SCHEMAS:
        if exp.get(key) is not None:
            exp[key] = _fill_schema(exp[key], original, runner, f"experiment.{key}", problems)
    fields = dict((eff.get("final_submission") or {}).get("fields") or {})
    for stage in eff.get("stages") or []:       # with stages each stage's fields (5.10)
        if isinstance(stage, dict) and isinstance(stage.get("final_submission"), dict):
            for fname, decl in (stage["final_submission"].get("fields") or {}).items():
                fields[f"{stage.get('name')}.{fname}"] = decl
    for name, decl in fields.items():
        if not isinstance(decl, dict):
            continue
        for key in ("description", "used_for"):
            if isinstance(decl.get(key), str):
                decl[key] = _fill(decl[key], original, runner,
                                  f"sandbox.json: final_submission.fields.{name}.{key}", problems)
        if decl.get("type") == "json" and isinstance(decl.get("schema"), dict):
            decl["schema"] = _fill_schema(decl["schema"], original, runner,
                                          f"final_submission.fields.{name}.schema", problems)
    for i, result in enumerate(eff.get("results") or []):
        if isinstance(result, dict) and isinstance(result.get("meaning"), str):
            result["meaning"] = _fill(result["meaning"], original, runner, f"sandbox.json: results[{i}].meaning",
                                      problems)

    filled_rubrics = {}
    seen_rubrics = {}
    for name, rubric in (rubrics or {}).items():
        view = _rubric_dict(rubric)
        if view is None:
            continue
        key = id(rubric)
        if key in seen_rubrics:
            filled_rubrics[name] = seen_rubrics[key]
            continue
        if view.get("shown_to_agent"):
            pointer = getattr(rubric, "pointer", None) or f"the rubric of {name}"
            for q in view.get("questions") or []:
                if isinstance(q, dict) and isinstance(q.get("text"), str):
                    q["text"] = _fill(q["text"], original, runner, f"{pointer}#questions.{q.get('id', '')}.text",
                                      problems)
        seen_rubrics[key] = view
        filled_rubrics[name] = view

    rebuilt = build_variant(original.task, original.name, eff, original.written, original.public_lists)
    filled = replace(rebuilt, config_digest=original.config_digest, _effective=original.effective)
    if original.stages and not any("." in n for n in original.final_submission.fields):
        # `original` was the view at one stage: keep that view (`broadbox.config.stage_view`).
        from ..config.model import stage_view

        names = list(original.final_submission.fields)
        number = next((s.number for s in filled.stages if list(s.final_submission.fields) == names), 1)
        filled = stage_view(filled, number)
    unique, keys = [], set()
    for p in problems:
        k = (p.where, p.value)
        if k not in keys:
            keys.add(k)
            unique.append(p)
    return AgentText(variant=filled, problems=unique, rubrics=filled_rubrics)


def filled_variant(variant, *, runner: dict | None = None):
    """The variant with its creator text filled (problems dropped; `fill_creator_text` reports them)."""
    return fill_creator_text(variant, runner=runner).variant


def filled_rubrics(variant, rubrics: dict | None) -> dict:
    return fill_creator_text(variant, rubrics=rubrics).rubrics if rubrics else {}
