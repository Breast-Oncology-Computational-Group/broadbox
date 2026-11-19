"""The `context` object of contract 6.6, and how its random draws are keyed (6.6, 11.3).

A draw depends on three things: a key of the world (the world's noise key, host only), a key for what is
measured (the canonical request without notes, or the `name` passed to `context.rng(name)`), and a count `k`.

- Experiment mode, `repeats: fresh`: `k` is the number of earlier charged draws under that key in this run
  (passed in by the box server as `counts`) plus the draws this call has already taken under it.
- Experiment mode, `repeats: same`: `k` counts only the draws this call has taken, so the same request always
  gives the same draws.
- Final mode (`evaluate`, and `oracle` after the lock): the key of the world is replaced by the evaluation seed,
  and `k` counts only this call's draws.

The draw itself is `HMAC-SHA-256(key of the world, canonical JSON of [measurement key, k])`, cut to 63 bits.
`context.seed(name)` returns that number; `context.rng(name)` returns `numpy.random.default_rng(that number)`,
which seeds numpy's `SeedSequence` with it. Each call of either takes one draw.

The call reports the draws it took as `{key_id: count}`, where `key_id` is the first 32 hex digits of the SHA-256
of the measurement key. The box server adds them to its counts only when it charges the experiment.
"""

from __future__ import annotations

import hashlib
import hmac

from broadbox.config.canonical import canonical_json


def key_id(material: str) -> str:
    return hashlib.sha256(material.encode("utf-8")).hexdigest()[:32]


def request_material(canonical_request: str) -> str:
    return "request:" + canonical_request


def name_material(name) -> str:
    return "name:" + canonical_json(name)


class Context:
    """What creator code reads about the current call. The agent never sees it."""

    def __init__(self, *, variant=None, task="default", mode="experiment", settings=None, log=(), stage=None,
                 overlap=None, repeats="same", noise_key: bytes | None = None, request_key: str | None = None,
                 counts=None, evaluation_seed: int | None = None):
        self.variant = variant if variant is not None else {}
        self.task = task
        self.mode = mode
        self.settings = settings
        self.log = list(log)
        self.stage = stage
        self.overlap = overlap
        self._repeats = repeats
        self._noise_key = noise_key or b""
        self._request_key = request_key
        self._counts = dict(counts or {})
        self._evaluation_seed = evaluation_seed
        self._used: dict[str, int] = {}

    def __repr__(self):
        return f"Context(task={self.task!r}, mode={self.mode!r}, stage={self.stage!r})"

    @property
    def _fresh(self) -> bool:
        return self.mode == "experiment" and self._repeats == "fresh"

    @property
    def repeat_index(self) -> int:
        """How many earlier charged draws this run has made for this exact request (`repeats: fresh`)."""
        if not self._fresh or self._request_key is None:
            return 0
        return int(self._counts.get(key_id(request_material(self._request_key)), 0))

    def _key(self) -> bytes:
        if self.mode == "experiment":
            return self._noise_key
        return b"evaluation-seed:" + str(int(self._evaluation_seed or 0)).encode("ascii")

    def _material(self, name) -> str:
        if name is None:
            if self._request_key is None:
                return "call"
            return request_material(self._request_key)
        return name_material(name)

    def seed(self, name=None) -> int:
        """One draw, as a whole number from 0 to 2**63 - 1."""
        material = self._material(name)
        kid = key_id(material)
        k = self._used.get(kid, 0)
        if self._fresh:
            k += int(self._counts.get(kid, 0))
        self._used[kid] = self._used.get(kid, 0) + 1
        mac = hmac.new(self._key(), canonical_json([material, k]).encode("utf-8"), hashlib.sha256).digest()
        return int.from_bytes(mac[:8], "big") >> 1

    def rng(self, name=None):
        """One draw, as a `numpy.random.Generator`."""
        import numpy as np

        return np.random.default_rng(self.seed(name))

    def _draws(self) -> dict:
        """The draws this call took, for the box server's counts. Only charged `fresh` experiments use them."""
        return dict(self._used) if self._fresh else {}

    def _world_digest(self, material: str) -> bytes:
        """A fixed value of this world, for BroadBox's own code (the replay kit's replicate order)."""
        return hmac.new(self._key(), ("world:" + material).encode("utf-8"), hashlib.sha256).digest()
