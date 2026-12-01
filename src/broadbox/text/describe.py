"""The four sections of `describe` (contract 7.11), composed from the same pieces as the opening message."""

from __future__ import annotations

import json

from ..config import canonical_json, first_stage_view, substitute_public
from ..spec.words import format_number, join_and
from .answer_format import answer_format_text, evaluation_text
from .creator import fill_creator_text, fill_schema
from .instructions import ANSWER_FORMAT, EVALUATION, Instructions, read_instructions
from .opening import RunLimits, budget_line, has_experiments, price_rule_sentence, repeat_sentence, task_text
from .platform import NOTEBOOK_ENTRY_CHARS, RATIONALE_SCHEMA, TYPED_LIMIT
from .schema_words import FieldRule, render_rules, rule_in_words
from .variables import fill_runner_values, fill_variables

SECTIONS = ("task", "experiments", "final_submission", "limits")


def _json(value) -> str:
    try:
        return canonical_json(value)
    except (TypeError, ValueError):
        return str(value)


def request_schema_for(variant, request_schema: dict | None = None) -> dict | None:
    """The request schema as served: the variant's (or the one given), with `public:<name>` values replaced by
    the variant's public settings."""
    schema = request_schema if request_schema is not None else variant.experiment.request_schema
    return fill_schema(substitute_public(schema, variant.settings), variant) if schema else None


RATIONALE_PLACEHOLDER = "<why you run this experiment and what you expect>"


def _example_call(request_schema, example_request) -> str:
    """`{"request": {...}, "rationale": "..."}`, from the sandbox's example request, or from the request
    format's field names when there is none."""
    if example_request is None:
        props = (request_schema or {}).get("properties") or {}
        example_request = {name: f"<{name}>" for name in props}
    return json.dumps({"request": json.loads(_json(example_request)), "rationale": RATIONALE_PLACEHOLDER},
                      ensure_ascii=False)


def experiments_section(variant, *, request_schema=None, report_schema=None, public_lists=None,
                        example_request=None, example_report=None) -> str:
    lines = []
    request = request_schema_for(variant, request_schema)
    report = report_schema if report_schema is not None else variant.experiment.report_schema
    report = fill_schema(report, variant, path="experiment.report_schema")
    if has_experiments(variant):
        lines.append("Each experiment is one call of run_experiment with two separate arguments: request, an "
                     "object that describes the experiment, and rationale, text that says why you run it. The "
                     "rationale is not a field of the request.")
        lines.append("")
        if request:
            lines.append("The first argument, request. The request object holds only these fields:")
            lines.append(render_rules(request, "request"))
        else:
            lines.append("The request format is not available yet.")
        lines.append("")
        lines.append("The second argument, rationale:")
        lines.append(FieldRule("rationale", "rationale", True, rule_in_words(RATIONALE_SCHEMA),
                               RATIONALE_SCHEMA["description"]).line()
                     + " It is recorded before the result returns.")
        lines.append("")
        lines.append("The arguments of one whole call, as JSON:")
        lines.append(_example_call(request, example_request))
        lines.append("")
        if report:
            lines.append("The report. Each report is an object with these fields:")
            lines.append(render_rules(report, "report"))
            bulk = variant.effective.get("experiment", {}).get("bulk_fields") or []
            for entry in bulk:
                lines.append(BULK_SENTENCE[entry["format"]].format(field=entry["field"]))
            lines.append("")
        if example_request is not None and example_report is not None:
            lines.append("An example request and the form of its report (the numbers are invented; only the form "
                         "matters):")
            lines.append(f"request: {_json(example_request)}")
            lines.append(f"report: {_json(_as_delivered(variant, example_report))}")
            lines.append("")
        price = variant.experiment.price
        if variant.experiment.prices_vary:
            lines.append(price_rule_sentence(variant) + " Only an experiment that returns a report is charged, "
                         "never more than its price, and a request that costs more than the credits left is "
                         "refused free.")
        elif price is None or price == 1:
            lines.append("Each experiment that returns a report uses one experiment of the budget.")
        else:
            lines.append(f"Each experiment that returns a report costs {format_number(price)} credits.")
        lines.append(repeat_sentence(variant))
    else:
        lines.append("Experiments: none in this run. There is no run_experiment tool.")
        if variant.report_is_evaluation and request:
            lines.append("")
            lines.append("Your final submission is one design in the request format. A request is an object with "
                         "these fields:")
            lines.append(render_rules(request, "request"))
    listed = [hs for hs in variant.held_out.values() if hs.mode == "listed"]
    if listed:
        lines.append("")
        for hs in listed:
            items = (public_lists or {}).get(hs.name)
            text = (f"Held out for evaluation: the cases in the list `{hs.name}`. A request that names one is "
                    "refused at no cost.")
            if items is not None:
                shown = [i if isinstance(i, str) else _json(i) for i in items]
                text += f" The list: {', '.join(shown)}."
            lines.append(text)
    return "\n".join(lines).strip()


BULK_SENTENCE = {
    "npz": ("`{field}` is always delivered as a file, `{field}.npz` in the experiment's folder under "
            "lab/experiments/. In the report it is an object: `file` (the path), `format`, and `arrays` (the "
            "shape and type of each array in the file). Read it with numpy.load(path, allow_pickle=False)."),
    "csv": ("`{field}` is always delivered as a file, `{field}.csv` in the experiment's folder under "
            "lab/experiments/. In the report it is an object: `file` (the path), `format`, `rows`, and `columns` "
            "when the rows have named fields."),
    "json": ("`{field}` is always delivered as a file, `{field}.json` in the experiment's folder under "
             "lab/experiments/. In the report it is an object: `file` (the path), `format`, and `summary`."),
}


def _as_delivered(variant, report):
    """The example report in the form the agent receives it: each declared bulk field as its file object."""
    bulk = variant.effective.get("experiment", {}).get("bulk_fields")
    if not bulk:
        return report
    from broadbox.server import report_files
    from broadbox.server.lab import experiment_folder

    try:
        return report_files.with_paths(report_files.bulk(report, bulk), experiment_folder(1))
    except report_files.BulkError:
        return report


def limits_section(variant) -> str:
    lines = []
    if has_experiments(variant):
        lines.append(budget_line(variant))
    else:
        lines.append("Experiments: none in this run.")
    lines.append("Time: {{run_minutes}} minutes of wall-clock time for the whole run. status shows the minutes used "
                 "and left.")
    report_bytes = variant.effective.get("limits", {}).get("report_bytes")
    if has_experiments(variant) and report_bytes is not None:
        lines.append(f"A report holds at most {format_number(report_bytes)} bytes.")
    if has_experiments(variant):
        lines.append(f"A rationale holds {format_number(RATIONALE_SCHEMA['minLength'])} to "
                     f"{format_number(RATIONALE_SCHEMA['maxLength'])} characters.")
    lines.append(f"A notebook entry holds at most {format_number(NOTEBOOK_ENTRY_CHARS)} characters.")
    lines.append(f"The inline part of one check_submission or submit call holds at most {TYPED_LIMIT} of JSON.")
    lines.append("Files: lab/ is written by BroadBox and read-only for you. It holds lab/description.json (what "
                 "describe returns), lab/public/ (the public lists), lab/experiments/NNNN/ (the request and report "
                 "of experiment NNNN), lab/experiments.jsonl (every charged experiment) and lab/notebook.md (your "
                 "notebook)." + (" Answers declared as files go in submission/, beside lab/: you write them there."
                                if variant.final_submission.file_fields else ""))
    return "\n".join(lines)


def describe_sections(variant, *, instructions: Instructions | str | None = None, spec=None,
                      public_lists: dict | None = None, request_schema: dict | None = None,
                      report_schema: dict | None = None, example_request=None, example_report=None,
                      limits: RunLimits | None = None, rubrics: dict | None = None,
                      section: str | None = None, example_requests=None) -> dict:
    """The four sections of `describe` as text: `task`, `experiments`, `final_submission`, `limits`.

    With `section`, only that one. The runner's values in `limits` fill `{{run_minutes}}`; a value not
    supplied stays as its placeholder.
    """
    variant = first_stage_view(variant)          # with stages, stage 1 unless a later stage's view
    if isinstance(instructions, str):
        instructions = read_instructions(instructions, "instructions.md")
    agent = fill_creator_text(variant, rubrics=rubrics)
    variant, rubrics = agent.variant, (agent.rubrics or rubrics)
    task, _, _ = task_text(variant, instructions=instructions, spec=spec)
    if instructions is not None and instructions.answer_format:
        answer, _ = fill_variables(instructions.answer_format, variant)
    else:
        answer = answer_format_text(variant, public_lists, example_requests)
    if instructions is not None and instructions.evaluation:
        evaluation, _ = fill_variables(instructions.evaluation, variant)
    else:
        evaluation = evaluation_text(variant, rubrics=rubrics)
    out = {
        "task": task,
        "experiments": experiments_section(variant, request_schema=request_schema, report_schema=report_schema,
                                           public_lists=public_lists, example_request=example_request,
                                           example_report=example_report),
        "final_submission": f"{ANSWER_FORMAT}\n\n{answer}\n\n{EVALUATION}\n\n{evaluation}",
        "limits": limits_section(variant),
    }
    out = {k: fill_runner_values(v, limits) for k, v in out.items()}
    if section is not None:
        if section not in SECTIONS:
            raise ValueError(f"describe has no section {section!r}; the sections are {join_and(SECTIONS)}")
        return {section: out[section]}
    return out
