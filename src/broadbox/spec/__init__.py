"""The scientific specification (contract section 4): reading `SPECIFICATION.md`, test H1 (complete, and in
agreement with `sandbox.json`), the final-evaluation statement, the framing labels, the review sheet and the
ready status. See `AGENTS.md` in this folder for the API and the deliberate differences from the contract.
"""

from .budget import not_sure_budget
from .agreement import agreement_problems, completeness_problems, not_sure_problems
from .framing import (
    DESIGN_LABEL, JUDGED_LABEL, PREDICTION_LABEL, framing_label, framing_meaning, judged_only, one_round_kind, one_round_label,
    one_round_short, summary_label, variant_framing_label,
)
from .problems import FLAG, HARD_FAILURE, SpecProblem
from .reader import (
    SpecLine, Specification, read_hidden_notes, read_hidden_notes_text, read_specification,
    read_specification_text,
)
from .ready import plain_status, ready_status
from .review import (
    MainResultScores, NOT_MEASURED, ReviewFacts, ReviewSheet, TableSummary, range_words, result_range, review_sheet,
)
from .statement import final_evaluation_statement
from .template import BY_ID, LINES, LineSpec
from .words import format_number, join_and

__all__ = [
    "BY_ID", "DESIGN_LABEL", "FLAG", "HARD_FAILURE", "JUDGED_LABEL", "LINES", "LineSpec", "MainResultScores",
    "NOT_MEASURED", "PREDICTION_LABEL", "ReviewFacts", "ReviewSheet", "SpecLine", "SpecProblem", "Specification",
    "TableSummary", "agreement_problems", "completeness_problems", "final_evaluation_statement", "format_number",
    "framing_label", "framing_meaning", "join_and", "judged_only", "not_sure_problems", "one_round_kind", "one_round_label",
    "not_sure_budget", "one_round_short", "plain_status", "range_words", "read_hidden_notes", "read_hidden_notes_text",
    "read_specification", "read_specification_text", "ready_status", "result_range", "review_sheet", "summary_label",
    "variant_framing_label",
]
