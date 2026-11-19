"""Text the agent reads, generated from the configuration (contract 7.10, 8.1, 10.9, 12.4, 12.5, 7.11):
variables, the schema in words and refusal problems, the instruction file, the answer format, the evaluation
text, the opening message with its digests, and `describe`. See `AGENTS.md` in this folder.
"""

from . import results
from .answer_format import answer_format_text, evaluation_text, field_form
from .checks import agent_limits, limits_not_shown, missing_tools_named
from .describe import SECTIONS, describe_sections, experiments_section, limits_section, request_schema_for
from .instructions import (
    ANSWER_FORMAT, DRAFT_NOTE, EVALUATION, DefaultInstructions, Instructions, default_instructions,
    read_instructions, read_instructions_file, strip_comments,
)
from .numbers import FoundNumber, configured_number_flags, configured_values, find_numbers
from .opening import (
    NO_SPEND_CAP, OpeningMessage, RunLimits, budget_line, compose_opening_message, repeat_sentence,
    run_limits_block, run_rules, sha256, task_text,
)
from .platform import RATIONALE_SCHEMA, RUN_RULES_VERSION
from .problems import FLAG, HARD_FAILURE, TextProblem
from .schema_words import (
    FieldRule, literal, rationale_problems, refusal_message, render_rules, rule_in_words, run_experiment_problems,
    schema_problems, schema_rules,
)
from .tools import argument_problems, experiment_argument_problems, tool_definitions
from .variables import RUNNER_VALUES, fill_runner_values, fill_variables, known_variables, variable_problems

__all__ = [
    "ANSWER_FORMAT", "DRAFT_NOTE", "EVALUATION", "FLAG", "HARD_FAILURE", "NO_SPEND_CAP", "RATIONALE_SCHEMA", "RUNNER_VALUES",
    "RUN_RULES_VERSION", "SECTIONS", "DefaultInstructions", "FieldRule", "FoundNumber", "Instructions",
    "OpeningMessage", "RunLimits", "TextProblem", "agent_limits", "answer_format_text", "argument_problems",
    "budget_line", "compose_opening_message", "configured_number_flags", "configured_values",
    "default_instructions", "describe_sections", "evaluation_text", "experiment_argument_problems",
    "experiments_section", "field_form", "fill_runner_values", "fill_variables", "find_numbers",
    "known_variables", "limits_not_shown", "limits_section", "literal", "missing_tools_named",
    "rationale_problems", "read_instructions", "read_instructions_file", "refusal_message", "render_rules",
    "repeat_sentence", "request_schema_for", "results", "rule_in_words", "run_experiment_problems",
    "run_limits_block", "run_rules", "schema_problems", "schema_rules", "sha256", "strip_comments", "task_text",
    "tool_definitions", "variable_problems",
]
