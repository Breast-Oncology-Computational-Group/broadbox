"""Loading and calling creator code or the replay kit, worlds, held-out sets (contract 6, 9, 11).

The facade is `open_runtime(...)`; see `AGENTS.md` in this folder. Names are loaded on first use so that
`from broadbox import private_file` in creator code stays light.
"""

_FACADE = {
    "open_runtime": "facade", "Runtime": "facade", "RuntimeOpenError": "facade", "Call": "facade",
    "Reference": "facade", "canonical_request": "facade", "evaluation_seeds": "facade",
    "Report": "outcomes", "Refusal": "outcomes", "PendingReport": "outcomes", "Fault": "outcomes",
    "Quote": "outcomes", "Problems": "outcomes", "Evaluation": "outcomes",
    "World": "worlds", "WorldStore": "worlds", "WorldError": "worlds",
    "HeldOutSet": "heldout", "HeldOutMatcher": "heldout", "Match": "heldout",
    "ResultValue": "api", "PrivateFileError": "api",
}

__all__ = list(_FACADE)  # noqa: PLE0605


def __getattr__(name):
    module = _FACADE.get(name)
    if module is None:
        raise AttributeError(f"module 'broadbox.runtime' has no attribute {name!r}")
    import importlib

    return getattr(importlib.import_module(f"broadbox.runtime.{module}"), name)
