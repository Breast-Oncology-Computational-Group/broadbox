"""The six tools as served (contract 7.1, 7.10, 7.11): names, descriptions, argument schemas and hints, and the
check of one call's arguments against them.

Names, descriptions and argument names are BroadBox's and the same in every sandbox. Two things follow the
variant: the `request` argument's schema, and the budget, experiment limit and request rules written into the
`run_experiment` description. A variant with a budget of 0 has no `run_experiment`.
"""

from __future__ import annotations

from ..spec.words import join_and
from .creator import fill_schema
from .opening import budget_line, has_experiments, repeat_sentence
from .platform import NOTEBOOK_ENTRY_CHARS, RATIONALE_SCHEMA, SLOW_REPLY_SECONDS, STATUS_WAIT_SECONDS, TOOLS
from .schema_words import ROOT_WORDS, render_rules, run_experiment_problems, schema_problems

REQUEST_ID_CHARS = 64
RULES_IN_DESCRIPTION = 3500
SECTION_NAMES = ("task", "experiments", "final_submission", "limits")
LARGEST_NUMBER = 1_000_000_000      # of an experiment, an entry or an offset: a bound, so no value is unbounded

_RANGE = {
    "type": "object",
    "properties": {"from": {"type": "integer", "minimum": 1, "maximum": LARGEST_NUMBER,
                            "description": "The first number of the range."},
                   "to": {"type": "integer", "minimum": 1, "maximum": LARGEST_NUMBER,
                          "description": "The last number of the range."}},
    "required": ["from", "to"], "additionalProperties": False,
}

REQUEST_ID_SCHEMA = {
    "type": "string", "minLength": 1, "maxLength": REQUEST_ID_CHARS,
    "description": "Optional. Your own id for this call. The same id with the same request returns the stored "
                   "result and is not charged again.",
}

ARGUMENTS = {
    "describe": {
        "type": "object",
        "properties": {"section": {"enum": list(SECTION_NAMES),
                                   "description": "Optional. One section of the description. Leave it out for "
                                                  "all four."}},
        "additionalProperties": False,
    },
    "status": {
        "type": "object",
        "properties": {
            "experiments": {**_RANGE, "description": "Optional. A range of experiments, by experiment number."},
            "notebook": {**_RANGE, "description": "Optional. A range of notebook entries, by entry number."},
            "experiment": {"type": "integer", "minimum": 1, "maximum": LARGEST_NUMBER,
                           "description": "Optional. One experiment, with its whole report."},
            "offset": {"type": "integer", "minimum": 0, "maximum": LARGEST_NUMBER,
                       "description": "Optional, with experiment. Where to read on in a report too large for one "
                                      "result."},
            "wait_seconds": {"type": "number", "minimum": 0, "maximum": STATUS_WAIT_SECONDS,
                             "description": f"Optional, 0 to {STATUS_WAIT_SECONDS}. Wait up to this many seconds for "
                                            "a running experiment to finish; status returns as soon as one does, "
                                            "and at once when none is running."},
        },
        "additionalProperties": False,
    },
    "write_notebook": {
        "type": "object",
        "properties": {"entry": {"type": "string", "minLength": 1, "maxLength": NOTEBOOK_ENTRY_CHARS,
                                 "description": "The entry to add to your notebook. It cannot be changed later."}},
        "required": ["entry"], "additionalProperties": False,
    },
    "check_submission": {
        "type": "object",
        "properties": {"answer": {"type": "object",
                                  "description": "Your final submission: one object holding the fields the answer "
                                                 "format names to type here. Fields it hands in as files are not "
                                                 "in `answer`: they are read from your folder submission/."}},
        "required": ["answer"], "additionalProperties": False,
    },
}
ARGUMENTS["submit"] = ARGUMENTS["check_submission"]

DESCRIPTIONS = {
    "describe": "Read the task's full rules, formats and examples. No argument returns all four sections: task, "
                "experiments, final_submission and limits.",
    "status": "Read the state of your run: budget, time, your last experiments, the experiments still running "
              "and your notebook. Ranges of experiments and notebook entries are read by number. With "
              "wait_seconds, it waits for a running experiment to finish.",
    "write_notebook": "Add one entry to your notebook. Entries are stamped and cannot be changed or removed. The "
                      "notebook is reviewed together with your experiments.",
    "check_submission": "Test whether a final submission would be accepted, without handing it in. It never "
                        "locks and never returns a score. A refusal is free and lists every problem.",
    "submit": "Hand in your final submission. If the answer is accepted it is locked and cannot be changed; if it "
              "is refused, nothing is locked and you may send it again.",
}

for _tool in TOOLS:
    ROOT_WORDS.setdefault(_tool, (f"the arguments of {_tool}", f"{_tool} takes"))


def slow_sentence() -> str:
    """What a slow experiment does (7.5, decision D24), in the run rules and the `run_experiment` description."""
    return (f"An experiment still running after {SLOW_REPLY_SECONDS} seconds returns its number with state "
            "running and goes on; wait for it with status and wait_seconds, or keep working: every tool result lists "
            "the experiments that finished since your last call under finished.")


def run_experiment_schema(request_schema: dict | None) -> dict:
    return {
        "type": "object",
        "properties": {"request": request_schema or {"type": "object"}, "rationale": dict(RATIONALE_SCHEMA),
                       "request_id": dict(REQUEST_ID_SCHEMA)},
        "required": ["request", "rationale"], "additionalProperties": False,
    }


def run_experiment_description(variant, request_schema: dict | None) -> str:
    """The budget, the charging rule, what a repeat does and the request rules in words (7.10). A rule set over
    3,500 characters keeps its first lines and points to `describe`, which always holds all of them."""
    head = ("Request one experiment and get its report. Arguments: request (the experiment, in the format below) "
            "and rationale (why you run it and what you expect). " + budget_line(variant) + " A request that is "
            "malformed or cannot be run is refused with an explanation and costs nothing. Every experiment that "
            "returns a report is charged. " + repeat_sentence(variant) + " " + slow_sentence())
    rules = render_rules(request_schema, "request") if request_schema else ""
    if len(rules) > RULES_IN_DESCRIPTION:
        kept = []
        for line in rules.split("\n"):
            if sum(len(k) + 1 for k in kept) + len(line) > RULES_IN_DESCRIPTION:
                break
            kept.append(line)
        rules = "\n".join(kept) + "\nMore rules apply; describe with section experiments lists all of them."
    return head + ("\nA request is an object with these fields:\n" + rules if rules else "")


def tool_definitions(variant, request_schema: dict | None = None) -> list[dict]:
    """The tools of one variant, in order: `name`, `description`, `input_schema`, `read_only` and `idempotent`
    (the MCP hints of 7.1). `answer` is a plain object: the answer format is delivered as text (8.1)."""
    request_schema = fill_schema(request_schema, variant)
    out = []
    for name in TOOLS:
        if name == "run_experiment":
            if not has_experiments(variant):
                continue
            out.append({"name": name, "description": run_experiment_description(variant, request_schema),
                        "input_schema": run_experiment_schema(request_schema), "read_only": False,
                        "idempotent": variant.repeats == "same"})
        else:
            out.append({"name": name, "description": DESCRIPTIONS[name], "input_schema": ARGUMENTS[name],
                        "read_only": name in ("describe", "status", "check_submission"), "idempotent": False})
    return out


def _strip(tool: str, problems: list[dict]) -> list[dict]:
    out = []
    for p in problems:
        field = p["field"]
        if field == tool:
            field = "arguments"
        elif field.startswith(tool + "."):
            field = field[len(tool) + 1:]
        out.append({**p, "field": field})
    return out


def argument_problems(tool: str, arguments) -> list[dict]:
    """Every problem with the arguments of one call of `describe`, `status`, `write_notebook`,
    `check_submission` or `submit`, as problem objects whose `field` is the argument (`entry`, `section`,
    `experiments.from`)."""
    return _strip(tool, schema_problems(arguments, ARGUMENTS[tool], root=tool))


def experiment_argument_problems(arguments: dict, request_schema: dict) -> list[dict]:
    """Every problem with one `run_experiment` call (7.5 step 5): the request against its schema, the required
    rationale, `request_id`, and any argument the tool does not take (`notes` and `request_file` exist only
    where a sandbox declares them, 7.13 and 7.15)."""
    out = run_experiment_problems(arguments, request_schema)
    rest = {k: v for k, v in arguments.items() if k not in ("request", "rationale")}
    schema = {"type": "object", "properties": {"request": {}, "rationale": {}, "request_id": REQUEST_ID_SCHEMA},
              "additionalProperties": False}
    out.extend(_strip("run_experiment", schema_problems(rest, schema, root="run_experiment")))
    return out


def section_names() -> str:
    return join_and(SECTION_NAMES)
