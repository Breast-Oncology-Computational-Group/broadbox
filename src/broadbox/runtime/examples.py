"""Where a sandbox keeps its example files (contract 13.4), with one override per variant.

The files `request.json`, `report.json`, `submission.json` and the folder `refused/` sit directly under
`examples/`. A variant whose formats differ from the others keeps its own under `examples/<variant>/`: a file
or folder found there replaces the one under `examples/` for that variant only. This convention is an addition
to contract v3, which gives one `examples/` folder to a sandbox whose variants may have different formats.
"""

from __future__ import annotations

from pathlib import Path

EXAMPLES = "examples"
REFUSED = "refused"


def example_path(folder, variant: str | None, name: str) -> Path:
    """The path of one example file or folder for a variant: `examples/<variant>/<name>` when it exists,
    otherwise `examples/<name>` (which may not exist either)."""
    base = Path(folder) / EXAMPLES
    if variant and variant != REFUSED:
        own = base / variant / name
        if own.exists():
            return own
    return base / name


def relative_example(folder, variant: str | None, name: str) -> str:
    """The same path as text relative to the sandbox folder, for messages."""
    return example_path(folder, variant, name).relative_to(Path(folder)).as_posix()
