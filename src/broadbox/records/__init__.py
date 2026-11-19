"""The records a run leaves (contract 11): the run record, the evaluation record, the reasoning record and the
judges' packet. The world record is written by `broadbox.runtime.worlds` when a world is built.

Pure functions over plain data. The box server (`broadbox.server`) holds the run and writes the files; see
`src/broadbox/server/AGENTS.md` for where each one lands.
"""

from .evaluation_record import STATUSES, combine, describe_result, evaluation_key
from .evaluation_record import error as evaluation_error
from .evaluation_record import record as evaluation_record
from .reasoning import judges_packet, reasoning_markdown, reasoning_record
from .run_record import (
    END_REASONS,
    evaluation_status,
    identity,
    outcome,
    read_json,
    result_class,
    world_part,
    write_json,
)
from .run_record import end as end_entry

__all__ = [
    "END_REASONS", "STATUSES", "combine", "describe_result", "end_entry", "evaluation_error", "evaluation_key",
    "evaluation_record", "evaluation_status", "identity", "judges_packet", "outcome", "read_json",
    "reasoning_markdown", "reasoning_record", "result_class", "world_part", "write_json",
]
