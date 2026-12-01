"""Platform numbers the agent is told (contract 7.16 and the change of 2026-11-18).

They are BroadBox's own and the same in every sandbox, so they are not entries of `sandbox.json`. Every other
number in generated text comes from the variant's effective configuration.
"""

from broadbox.config.model import (  # noqa: F401 - the file-answer numbers (8.5) live with the configuration
    FILE_EXPANDED_MIB,
    FILE_MIB,
    FILE_MIB_CEILING,
    MIB,
    STAGE_FILES_MIB,
    SUBMISSION_FOLDER,
    TABLE_MAX_ROWS,
)

# Version 4 (2026-12-01): the sentence on slow experiments, `state: running` and `finished` (decision D24).
# Version 5 (2026-12-01): the notebook block's heading is "Notebook", not "Notebook and reasoning". With that
# heading Claude Opus 5.5 at effort max refused the first request on every starter example (stop reason refusal,
# category reasoning_extraction, on Vertex AI); the same requests with the heading "Notebook" were answered
# (overnight smoke test; replays: 3 of 3 refused with the old heading, 4 of 4 answered with the new).
RUN_RULES_VERSION = 5
SLOW_REPLY_SECONDS = 30          # a `run_experiment` call still measuring after this replies `running` (7.5)
STATUS_WAIT_SECONDS = 240        # the longest `wait_seconds` of `status` (7.11)
RATIONALE_MIN_CHARS = 1
RATIONALE_MAX_CHARS = 4000
NOTEBOOK_ENTRY_CHARS = 20000
TYPED_LIMIT = "8 KB"
GOT_CHARS = 80

TOOLS = ("describe", "run_experiment", "status", "write_notebook", "check_submission", "submit")

RATIONALE_SCHEMA = {
    "type": "string", "minLength": RATIONALE_MIN_CHARS, "maxLength": RATIONALE_MAX_CHARS,
    "description": "Why you run this experiment and what you expect it to show.",
}
