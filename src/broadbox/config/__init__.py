"""Reads `sandbox.json` (contract section 5): a sandbox with tasks and variants, exact decimals, unknown and
contradictory entries as structured problems, and each variant's effective configuration with its digest.

See `AGENTS.md` in this folder for the API and the deliberate differences from the contract.
"""

from .canonical import canonical_json, digest, parse_json
from .entries import VARIANT_ENTRIES, availability, entry_paths
from .external import (
    function_problems,
    private_variants_problems,
    reference_file_problems,
    required_functions,
)
from .model import (
    Executor,
    Experiment,
    Field,
    FinalEvaluation,
    FinalSubmission,
    Framing,
    HeldOutSet,
    Oracle,
    OracleModel,
    ReadResult,
    Replay,
    Result,
    Sandbox,
    Task,
    Variant,
    derive,
)
from .pointers import (
    PointerError,
    PrivatePointer,
    PublicPointer,
    parse_pointer,
    resolve_private,
    resolve_public,
    substitute_public,
)
from .problems import HARD_FAILURE, KINDS, NOT_AVAILABLE, Problem
from .reader import FILE_NAME, read_sandbox, read_sandbox_data, read_sandbox_text
from .rubric import Rubric, RubricQuestion, read_rubric, rubric_problems

__all__ = [
    "FILE_NAME", "HARD_FAILURE", "KINDS", "NOT_AVAILABLE", "VARIANT_ENTRIES", "Executor", "Experiment", "Field",
    "FinalEvaluation", "FinalSubmission", "Framing", "HeldOutSet", "Oracle", "OracleModel", "PointerError",
    "PrivatePointer", "Problem", "PublicPointer", "ReadResult", "Replay", "Result", "Rubric", "RubricQuestion",
    "Sandbox", "Task", "Variant", "availability", "canonical_json", "derive", "digest", "entry_paths",
    "function_problems", "parse_json", "parse_pointer", "private_variants_problems", "read_rubric", "read_sandbox",
    "read_sandbox_data", "read_sandbox_text", "reference_file_problems", "required_functions", "resolve_private",
    "resolve_public", "rubric_problems", "substitute_public",
]
