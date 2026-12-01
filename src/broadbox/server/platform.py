"""The platform numbers of contract 7.16 and 8.5 that the box server applies. One set for every sandbox; all are
the contract's pilot estimates. The numbers the agent is told in words live in `broadbox.text.platform`.
"""

from __future__ import annotations

from broadbox import __version__
from broadbox.config import digest
from broadbox.text.platform import (
    GOT_CHARS,
    NOTEBOOK_ENTRY_CHARS,
    RATIONALE_MAX_CHARS,
    RUN_RULES_VERSION,
    SLOW_REPLY_SECONDS,
    STATUS_WAIT_SECONDS,
)
from broadbox.text.tools import REQUEST_ID_CHARS

BOX_SERVER_VERSION = __version__
CONTRACT_VERSION = "3.0"
RECORD_VERSION = 1

INLINE_LIMIT = 12_000            # characters of compact JSON in one tool result (7.15)
REFUSAL_LIMIT = 4_000            # a refusal or fault stays under this many characters (7.2)
PROBLEMS_SHOWN = 10              # problems shown; `problems_total` gives the full count
QUEUE_LIMIT = 32                 # calls of one run that may wait (7.5 step 2)
REFUSED_REQUEST_BYTES = 4_000    # stored size of a refused request, "4 KB" (7.9)
TYPED_LIMIT_BYTES = 8_000        # inline part of one check_submission or submit call, "8 KB" (8.5)
RECENT_EXPERIMENTS = 5           # `recent` in `status` (7.11)
SUMMARY_ITEMS = 3                # first items of a list in a report summary (7.15)
FAULT_LIMIT = 5                  # sandbox faults in a row that end a run with `sandbox_error` (not in 7.16)
INBOX_POLL_SECONDS = 1.0         # how often deliveries of pending experiments are looked for (14.2; not in 7.16)
AGGREGATE_MIN_CASES = 10         # a result over fewer cases is held until its key closes (9.7)
SIGNIFICANT_FIGURES = 3          # an aggregate result as shown (9.7)
# What one call may hold (7.2: any argument at all is answered, and in bounded time). Not in 7.16.
MAX_DIGITS = 40                  # digits of one number
MAX_EXPONENT = 400               # a number's size stays below 1e400 and above 1e-400
MAX_DEPTH = 32                   # levels of nesting
MAX_VALUES = 20_000              # values in one call's arguments
MAX_CHARACTERS = 2_000_000       # characters of text in one call's arguments, keys included

# The public secret `broadbox check` derives evaluation seeds from: its worlds and seeds are public by design
# (11.2, "a public, fixed check seed"). A run never falls back to it: without a host secret, `open_run` draws a
# random one for that run and keeps it under `host/`.
LOCAL_EVALUATION_SECRET = b"broadbox-local-evaluation"
EVALUATION_SECRET_FILE = "evaluation.secret"


def platform_numbers() -> dict:
    return {
        "inline_limit": INLINE_LIMIT, "refusal_limit": REFUSAL_LIMIT, "problems_shown": PROBLEMS_SHOWN,
        "got_chars": GOT_CHARS, "queue_limit": QUEUE_LIMIT, "notebook_entry_chars": NOTEBOOK_ENTRY_CHARS,
        "rationale_chars": RATIONALE_MAX_CHARS, "request_id_chars": REQUEST_ID_CHARS,
        "refused_request_bytes": REFUSED_REQUEST_BYTES, "typed_limit_bytes": TYPED_LIMIT_BYTES,
        "fault_limit": FAULT_LIMIT, "max_digits": MAX_DIGITS, "max_exponent": MAX_EXPONENT, "max_depth": MAX_DEPTH,
        "max_values": MAX_VALUES, "max_characters": MAX_CHARACTERS, "aggregate_min_cases": AGGREGATE_MIN_CASES,
        "significant_figures": SIGNIFICANT_FIGURES, "run_rules_version": RUN_RULES_VERSION,
        "slow_reply_seconds": SLOW_REPLY_SECONDS, "status_wait_seconds": STATUS_WAIT_SECONDS,
    }


def platform_numbers_digest() -> str:
    return digest(platform_numbers())
