"""The box server: the one program every agent talks to in every sandbox (contract 7, 8, 9.7, 10.5, 11).

    from broadbox.server import open_run, reopen_run, run_strategy

`open_run(...)` returns a `BoxServer` for one run: the six tools as methods, each taking the raw arguments of
an MCP call and returning a `ToolResult`. See `AGENTS.md` in this folder.
"""

from .clock import ManualClock, SystemClock
from .envelope import ToolResult
from .opening import RunOpenError, open_run, reopen_run
from .server import BoxServer, RunStateError
from .strategy_box import StrategyBox, StrategyOutcome, run_strategy

__all__ = [
    "BoxServer", "ManualClock", "RunOpenError", "RunStateError", "StrategyBox", "StrategyOutcome", "SystemClock",
    "ToolResult", "open_run", "reopen_run", "run_strategy",
]
