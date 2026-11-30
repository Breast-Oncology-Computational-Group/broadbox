"""BroadBox: build, check and run science sandboxes.

What creator code imports (contract 6.2 to 6.4): `InvalidInput`, `private_file`, `Result`, `Pending`, `File`,
`Refused`, and the helpers `scored`, `missing`, `invalid`, `not_comparable`, `abstained`, and `npz_bytes` (the
bytes of a `File` of arrays). The strategy decorator
is `broadbox.strategy.strategy`.
"""

from broadbox.runtime.api import (
    File,
    InvalidInput,
    Pending,
    Refused,
    Result,
    abstained,
    invalid,
    missing,
    not_comparable,
    npz_bytes,
    private_file,
    scored,
)

__version__ = "0.1.0"

__all__ = [
    "File", "InvalidInput", "Pending", "Refused", "Result", "__version__", "abstained", "invalid", "missing",
    "not_comparable", "npz_bytes", "private_file", "scored",
]
