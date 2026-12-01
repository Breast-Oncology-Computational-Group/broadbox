"""The opening message (contract 12.4) with its run-limits block (12.5) and its two digests.

Four parts, in order: BroadBox's run rules, the same in every sandbox; "Task"; "Answer format"; "How your final
submission is evaluated". The run rules follow contract 12.4's version 1 word for word, except the notebook
lines, which the change of 2026-11-18 replaces with the whole notebook protocol (see `AGENTS.md`).
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

from broadbox.config import first_stage_view

from ..spec.words import format_number
from .answer_format import answer_format_text, evaluation_text
from .creator import fill_creator_text
from .instructions import (
    ANSWER_FORMAT, EVALUATION, Instructions, default_instructions, read_instructions, strip_comments,
)
from .platform import RUN_RULES_VERSION, TOOLS
from .problems import HARD_FAILURE, TextProblem
from .results import stage_line
from .variables import fill_runner_values, fill_variables

NO_SPEND_CAP = "none"
TASK = "Task"

# What each tool does, in the words of contract 12.4's run rules. The arguments come from `tools.py`, the
# definitions the box server serves, so the two cannot drift.
TOOL_PURPOSES = {
    "describe": "the task's full rules, formats and examples",
    "run_experiment": "request an experiment and get its report",
    "status": "your budget, past and running experiments and notebook; it can wait for a running experiment",
    "write_notebook": "add an entry to your notebook; entries cannot be changed later",
    "check_submission": "test whether a final submission would be accepted, without handing it in",
    "submit": "hand in your final submission",
}


def tool_signature(name: str) -> str:
    """`run_experiment(request, rationale; optional: request_id)`, from the served argument schema."""
    from . import tools  # tools.py imports this module; read it at call time

    schema = tools.run_experiment_schema(None) if name == "run_experiment" else tools.ARGUMENTS[name]
    props = list((schema.get("properties") or {}).keys())
    required = [p for p in props if p in (schema.get("required") or ())]
    optional = [p for p in props if p not in required]
    args = ", ".join(required)
    if optional:
        args += ("; " if args else "") + "optional: " + ", ".join(optional)
    return f"{name}({args})"


def tools_block(variant) -> str:
    lines = ['You work through the tools of the MCP server "lab". Each is shown with its arguments:']
    for name in TOOLS:
        if name == "run_experiment" and not has_experiments(variant):
            continue
        lines.append(f"  {tool_signature(name)}: {TOOL_PURPOSES[name]}")
    return "\n".join(lines)


REFUSED_FREE = "- A request that is malformed or cannot be run is refused with an explanation and costs nothing."
CHARGED = "- Every experiment that returns a report is charged, whether you call the tool directly or from code."
LAB_FILES = "- Reports and your history are also saved as files under lab/ in your working directory."
CALL_FAILED = "- If a call fails or times out, call status before repeating it. The experiment may have run."
NO_NAMES = "- Do not name yourself, your model or your team in your notebook or your final submission."
PLACEHOLDER = "- A constant or empty answer is accepted and is reported as a placeholder."
RULES_WIN = "- Where the task text below disagrees with these rules, these rules apply."

REPEAT_SAME = "Results are exact. Repeating an identical experiment returns the earlier result at no charge."
REPEAT_FRESH = "Each experiment is a new measurement. Repeating one gives a new result and is charged again."
NO_EXPERIMENTS = ("Experiments: none in this run. Your final submission rests on what you already know and on the "
                  "task text below.")
WEB_OFF = "The web cannot be reached from this run."
WEB_ON = "The web can be reached from this run."
NO_CAP_LINE = "This run has no cap on model spending."

GOOD_NOTEBOOK = ("A good notebook shows how you generate hypotheses, design experiments that tell them apart, "
                 "interpret evidence that contradicts your theory, and revise your understanding.")

NOTEBOOK_WITH_EXPERIMENTS = (
    "Notebook\n"
    "Your notebook and your experiment log are reviewed together, as one record of how you worked.\n"
    "1. Before your first experiment, write your initial working theory in the notebook with write_notebook.\n"
    "2. Every run_experiment call carries a rationale: why you run this experiment and what you expect it to "
    "show. It is recorded before the result returns.\n"
    "3. As results come in, write in the notebook what a result showed, whether it supports or contradicts your "
    "current theory, and how your theory changed. You need not write after every experiment.\n"
    "4. Before you submit, write a final entry: what you believe you learned, and what remains unresolved.\n"
    "BroadBox enforces three of these. The first experiment is refused until your notebook has an entry. An "
    "experiment without a rationale is refused. submit is refused until your notebook has an entry written after "
    "your last charged experiment. Each of these refusals is free.\n"
    + GOOD_NOTEBOOK
)

NOTEBOOK_WITHOUT_EXPERIMENTS = (
    "Notebook\n"
    "Your notebook is reviewed as the record of how you worked.\n"
    "1. Before you begin, write your initial working theory in the notebook with write_notebook.\n"
    "2. As you work, write what you checked, whether it supports or contradicts your theory, and how your theory "
    "changed.\n"
    "3. Before you submit, write a final entry: what you believe you learned, and what remains unresolved.\n"
    "BroadBox enforces one of these: submit is refused until your notebook has at least one entry. This refusal "
    "is free.\n"
    + GOOD_NOTEBOOK
)


@dataclass(frozen=True)
class RunLimits:
    """The six values the runner supplies for its host and batch (12.4, 12.5). A value left as None stays as its
    placeholder. `spend_cap_usd` is a number, or NO_SPEND_CAP for a run with no cap."""

    run_minutes: object = None
    cpus: object = None
    memory: str | None = None
    disk: str | None = None
    gpu: str | None = None
    spend_cap_usd: object = None

    def values(self) -> dict:
        out = {}
        if self.run_minutes is not None:
            out["run_minutes"] = format_number(self.run_minutes)
        if self.cpus is not None:
            out["cpus"] = format_number(self.cpus)
        if self.memory is not None:
            out["memory"] = str(self.memory)
        if self.disk is not None:
            out["disk"] = str(self.disk)
        if self.gpu is not None:
            out["gpu"] = str(self.gpu)
        if self.spend_cap_usd is not None:
            out["spend_line"] = NO_CAP_LINE if self.spend_cap_usd == NO_SPEND_CAP else (
                f"Model spending for this run is capped at ${format_number(self.spend_cap_usd)}; the run stops "
                "when the cap is reached.")
        return out


def has_experiments(variant) -> bool:
    return variant.budget is None or variant.budget > 0


def repeat_sentence(variant) -> str:
    return REPEAT_FRESH if variant.repeats == "fresh" else REPEAT_SAME


def price_rule_sentence(variant) -> str:
    """With `cost` in `public.py`: "The price of an experiment depends on its request: <the rule>." The rule is
    the docstring of `cost` (package AGENTS.md, 2026-12-01)."""
    rule = (variant.experiment.price_rule or "").strip()
    if not rule:
        return "The price of an experiment depends on its request."
    if rule[-1] not in ".!?":
        rule += "."
    return f"The price of an experiment depends on its request: {rule}"


def budget_line(variant) -> str:
    """"Experiment budget: 60 experiments." or, with a budget of 0, the generated no-experiments line."""
    if not has_experiments(variant):
        return NO_EXPERIMENTS
    price = variant.experiment.price
    budget = variant.budget
    if variant.experiment.prices_vary:
        text = f"Experiment budget: {format_number(budget)} credits. " + price_rule_sentence(variant)
    elif (price is None or price == 1) and budget == int(budget):
        text = f"Experiment budget: {format_number(budget)} experiment{'s' if budget != 1 else ''}."
    else:
        text = (f"Experiment budget: {format_number(budget)} credits. Each experiment costs "
                f"{format_number(price if price is not None else 1)} credits.")
    if variant.experiment.limit is not None:
        text += f" At most {format_number(variant.experiment.limit)} experiments can be run."
    minimum = variant.experiment.minimum
    if minimum:
        text += f" submit is refused until you have run at least {format_number(minimum)} experiments."
    return text


def run_limits_block(variant) -> str:
    """The run-limits lines, with the runner's six values as placeholders. One fact per line, as the worked
    example of 12.4 prints them."""
    return "\n".join([
        "Run limits: {{run_minutes}} minutes of wall-clock time for the whole run, {{cpus}} CPUs, {{memory}} of "
        "memory, {{disk}} of disk, {{gpu}}.",
        WEB_ON if variant.web_access else WEB_OFF,
        "{{spend_line}}",
    ])


def run_rules(variant) -> str:
    """Part 1. The same words in every sandbox; a variant with a budget of 0 has no run_experiment line, no
    charging, repeat or retry rules, and the no-experiments line in place of the budget."""
    experiments = has_experiments(variant)
    tools = tools_block(variant)
    from .tools import slow_sentence  # tools.py imports this module; read it at call time

    rules = [REFUSED_FREE]
    if experiments:
        rules += [CHARGED, "- " + repeat_sentence(variant), "- " + slow_sentence()]
    rules.append(LAB_FILES)
    if experiments:
        rules.append(CALL_FAILED)
    rules += [NO_NAMES, PLACEHOLDER, RULES_WIN]
    return "\n".join([
        f"Run rules (version {RUN_RULES_VERSION})", "", tools, "",
        budget_line(variant), run_limits_block(variant), "",
        "\n".join(rules), "",
        NOTEBOOK_WITH_EXPERIMENTS if experiments else NOTEBOOK_WITHOUT_EXPERIMENTS,
    ])


def sha256(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass
class OpeningMessage:
    """The composed message.

    `template` keeps the runner's six values as placeholders; `instructions_digest` is its digest, the same on
    every host. `text` is what is sent, with the values `limits` supplied; `opening_message_digest` is its
    digest. `parts` holds the four parts of `template` by heading. `problems` are B6 problems in creator text and
    a missing task text.
    """

    text: str
    template: str
    instructions_digest: str
    opening_message_digest: str
    parts: dict
    problems: list[TextProblem] = field(default_factory=list)
    run_rules_version: int = RUN_RULES_VERSION
    task_is_default: bool = False


def task_text(variant, *, instructions: Instructions | str | None = None, spec=None,
              runner: dict | None = None) -> tuple[str, list[TextProblem], bool]:
    """Part 2 with its variables filled: the creator's task text, or BroadBox's default from the specification."""
    if isinstance(instructions, str):
        instructions = read_instructions(instructions, "instructions.md")
    if instructions is not None and instructions.task:
        text, problems = fill_variables(instructions.task, variant, runner=runner, where="instructions.md")
        return text, problems, False
    if spec is not None:
        default = default_instructions(spec, variant)
        text, problems = fill_variables(strip_comments(default.text), variant, runner=runner,
                                        where="the default instructions")
        return text, problems, True
    return "", [TextProblem("F1", HARD_FAILURE, "instructions.md",
                            "The variant has no instruction file and no specification to write a default from. "
                            "Add instructions.md, or SPECIFICATION.md so BroadBox can draft it.")], True


def compose_opening_message(variant, *, instructions: Instructions | str | None = None, spec=None,
                            public_lists: dict | None = None, limits: RunLimits | None = None,
                            rubrics: dict | None = None, example_requests=None) -> OpeningMessage:
    """Compose the opening message for one variant from its effective configuration and its own files only.

    `instructions` is the variant's instruction file (text or `Instructions`), or None for BroadBox's default
    from `spec`. `public_lists` are the lists of the public description (`held_out_compounds`, `dose`), used
    for the answer's example form. `limits` are the runner's values.
    """
    if isinstance(instructions, str):
        instructions = read_instructions(instructions, "instructions.md")
    staged = len(variant.stages)
    variant = first_stage_view(variant)          # with stages the run opens at stage 1 (8.6)
    agent = fill_creator_text(variant, rubrics=rubrics)
    variant, rubrics = agent.variant, (agent.rubrics or rubrics)
    problems: list[TextProblem] = list(agent.problems)
    task, task_problems, is_default = task_text(variant, instructions=instructions, spec=spec)
    problems += task_problems
    if instructions is not None and instructions.answer_format:
        answer, p = fill_variables(instructions.answer_format, variant, where=f"instructions.md#{ANSWER_FORMAT}")
        problems += p
    else:
        answer = answer_format_text(variant, public_lists, example_requests)
    if staged:
        answer = stage_line(1, staged) + "\n\n" + answer
    if instructions is not None and instructions.evaluation:
        evaluation, p = fill_variables(instructions.evaluation, variant, where=f"instructions.md#{EVALUATION}")
        problems += p
    else:
        evaluation = evaluation_text(variant, rubrics=rubrics)
    parts = {
        "run_rules": run_rules(variant),
        TASK: task,
        ANSWER_FORMAT: answer,
        EVALUATION: evaluation,
    }
    template = "\n\n".join([
        parts["run_rules"],
        f"{TASK}\n\n{task}",
        f"{ANSWER_FORMAT}\n\n{answer}",
        f"{EVALUATION}\n\n{evaluation}",
    ]) + "\n"
    text = fill_runner_values(template, limits)
    return OpeningMessage(text=text, template=template, instructions_digest=sha256(template),
                          opening_message_digest=sha256(text), parts=parts, problems=problems,
                          task_is_default=is_default)
