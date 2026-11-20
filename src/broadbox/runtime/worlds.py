"""Worlds (hidden instances), the world record and its fingerprints (contract 6.5, 11.1, 11.2).

A world is built once and stored; every later call reads the stored copy. The whole world record is host only:
it holds the seed, the hidden state, plain digests and the random values behind the fingerprints.
`World.shareable()` is the part that may leave the host.
"""

from __future__ import annotations

import copy
import hashlib
import hmac
import json
import secrets
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from broadbox.config.canonical import canonical_json, digest, parse_json

RESERVED = ("held_out", "reference", "judge_questions")
# What `broadbox` commands write into a sandbox folder: `check`'s reports, run folders, and `pack`'s archives.
# None of it is the sandbox's code, so none of it enters a code digest, an image or an archive.
GENERATED_FOLDERS = (".broadbox", "runs")
ARCHIVE_SUFFIXES = (".public.tar.gz", ".private.tar.gz")
PART_MARK = "__broadbox_part__"


class WorldError(RuntimeError):
    """A world that cannot be built, or a stored world that fails the run-start lookup. Host-facing text."""

    def __init__(self, message, detail="", *, fix=None, where=None):
        super().__init__(message)
        self.detail = detail
        self.fix = fix          # what to change, when the message alone does not say
        self.where = where      # the file to change


def split_parts(hidden: dict) -> tuple[dict, dict]:
    """(the JSON part, {name: bytes}) of a hidden state; top-level bytes are named binary parts (6.5)."""
    json_part, parts = {}, {}
    for k, v in hidden.items():
        if isinstance(v, (bytes, bytearray)):
            parts[k] = bytes(v)
            json_part[k] = {PART_MARK: k}
        else:
            json_part[k] = v
    return json_part, parts


def hidden_digest(hidden: dict) -> str:
    """The plain SHA-256 over the canonical JSON and the SHA-256 of each binary part in name order (11.2)."""
    json_part, parts = split_parts(hidden)
    return digest({"json": json_part, "parts": {k: hashlib.sha256(parts[k]).hexdigest() for k in sorted(parts)}})


def fingerprint(random_value: bytes, content) -> str:
    """`fp:` + SHA-256 of a 256-bit random value followed by the canonical content (11.1)."""
    if isinstance(content, dict) and any(isinstance(v, (bytes, bytearray)) for v in content.values()):
        json_part, parts = split_parts(content)
        content = {"json": json_part, "parts": {k: hashlib.sha256(parts[k]).hexdigest() for k in sorted(parts)}}
    return "fp:" + hashlib.sha256(random_value + canonical_json(content).encode("utf-8")).hexdigest()


def tree_digest(folder: Path, skip=()) -> str | None:
    """A digest of every file under a folder, by relative path (the private upload digest; the code digest)."""
    folder = Path(folder)
    if not folder.is_dir():
        return None
    files = {}
    for path in sorted(p for p in folder.rglob("*") if p.is_file()):
        rel = path.relative_to(folder).as_posix()
        if rel.split("/")[0] in skip or "__pycache__" in rel.split("/"):
            continue
        if rel.split("/")[0] in GENERATED_FOLDERS or rel.endswith(ARCHIVE_SUFFIXES):
            continue
        files[rel] = hashlib.sha256(path.read_bytes()).hexdigest()
    return digest(files)


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def normalise_public(value):
    """The public description as JSON reads it: exact decimals for numbers with a fraction (as the config)."""
    return parse_json(canonical_json(value))


def normalise_hidden(hidden: dict) -> dict:
    """The hidden state as creator code receives it: plain floats; binary parts kept as bytes."""
    json_part, parts = split_parts(hidden)
    out = json.loads(canonical_json(json_part))
    for k, v in parts.items():
        out[k] = v
    return out


@dataclass
class World:
    """One built world. `public` is the public description; the rest is host only."""

    world_id: str
    public: dict
    record: dict = field(repr=False)
    _hidden: dict = field(repr=False)

    @property
    def hidden(self) -> dict:
        """The whole stored hidden state (a copy), with the reserved parts."""
        return copy.deepcopy(self._hidden)

    @property
    def task(self) -> str:
        return self.record["task"]

    @property
    def variant(self) -> str:
        return self.record["variant"]

    @property
    def noise_key(self) -> bytes:
        return bytes.fromhex(self.record["noise_key"])

    def shareable(self) -> dict:
        """What may leave the host (11.1): fingerprints, digests of public content, versions, status."""
        r = self.record
        return {"world_id": r["world_id"], "task": r["task"], "variant": r["variant"],
                "world_set": r["world_set"], "slot": r["slot"], "source": r["source"],
                "fingerprint": r["fingerprint"], "public_digest": r["public_digest"],
                "held_out": {n: {k: s[k] for k in ("mode", "version", "count", "fingerprint")}
                             for n, s in r["held_out"].items()},
                "status": r["status"], "disclosure": r["disclosure"]}

    def __repr__(self):
        return f"World(world_id={self.world_id!r}, task={self.task!r}, variant={self.variant!r})"


def make_record(*, sandbox, task, variant, seed, source, world_set, slot, image_digest, code_digest,
                private_upload_digest, hidden, public, held_out_sets, host_secret: bytes | None) -> dict:
    world_id = "w_" + secrets.token_hex(6)
    r = secrets.token_bytes(32)
    if host_secret:
        noise_key = hmac.new(host_secret, ("noise:" + world_id).encode("utf-8"), hashlib.sha256).digest()
    else:
        noise_key = secrets.token_bytes(32)
    held = {}
    for name, s in held_out_sets.items():
        rs = secrets.token_bytes(32)
        entry = {"mode": s.mode, "version": 1, "count": len(s.cases), "source": s.source,
                 "digest": digest(s.cases), "fingerprint": fingerprint(rs, s.cases), "random": rs.hex()}
        if s.pick is not None:
            entry["pick"] = s.pick
        held[name] = entry
    return {
        "world_id": world_id, "sandbox": sandbox, "sandbox_version": None, "task": task, "variant": variant,
        "world_set": world_set, "slot": slot, "source": source,
        "image_digest": image_digest, "code_digest": code_digest, "private_upload_digest": private_upload_digest,
        "seed": seed, "hidden_state": None,
        "hidden_digest": hidden_digest(hidden), "public_digest": digest(public),
        "fingerprint": fingerprint(r, hidden), "fingerprint_random": r.hex(),
        "held_out": held, "noise_key": noise_key.hex(),
        "world_card": None, "result_set": None,
        "committed_at": now(), "first_run_at": None,
        "status": "active", "disclosure": "private", "changes": [],
    }


def verify(world: World, declared_sets) -> None:
    """The run-start lookup of 11.2, items 1 and 3: the stored hidden state still matches its digest, and every
    declared held-out set has a digest in the record."""
    if hidden_digest(world._hidden) != world.record["hidden_digest"]:
        raise WorldError(f"The stored hidden state of world {world.world_id} no longer matches its digest.")
    for name in declared_sets:
        entry = world.record["held_out"].get(name)
        if not entry or not entry.get("digest"):
            raise WorldError(f"World {world.world_id} has no committed digest for the held-out set `{name}`.")


class WorldStore:
    """Built worlds, by id and by identity. With no folder, kept in memory for the life of the store.

    On disk: `<folder>/<world_id>/record.json`, `hidden.json`, `public.json`, `parts/<name>.bin`.
    """

    def __init__(self, folder=None):
        self.folder = Path(folder) if folder is not None else None
        self._memory: dict[str, World] = {}
        if self.folder is not None:
            self.folder.mkdir(parents=True, exist_ok=True)

    def find(self, identity: str) -> World | None:
        for w in self._memory.values():
            if w.record.get("identity") == identity:
                return w
        if self.folder is None:
            return None
        for rec in sorted(self.folder.glob("*/record.json")):
            try:
                record = json.loads(rec.read_text(encoding="utf-8"))
            except ValueError:
                continue
            if record.get("identity") == identity:
                return self.load(record["world_id"])
        return None

    def save(self, world: World) -> None:
        self._memory[world.world_id] = world
        if self.folder is None:
            world.record["hidden_state"] = "memory"
            return
        base = self.folder / world.world_id
        (base / "parts").mkdir(parents=True, exist_ok=True)
        json_part, parts = split_parts(world._hidden)
        for name, data in parts.items():
            (base / "parts" / f"{name}.bin").write_bytes(data)
        world.record["hidden_state"] = str(base / "hidden.json")
        (base / "hidden.json").write_text(canonical_json(json_part), encoding="utf-8")
        (base / "public.json").write_text(canonical_json(world.public), encoding="utf-8")
        (base / "record.json").write_text(canonical_json(world.record), encoding="utf-8")

    def load(self, world_id: str) -> World:
        if world_id in self._memory:
            return self._memory[world_id]
        if self.folder is None or not (self.folder / world_id / "record.json").is_file():
            raise WorldError(f"No stored world {world_id}.")
        base = self.folder / world_id
        record = json.loads((base / "record.json").read_text(encoding="utf-8"))
        hidden = json.loads((base / "hidden.json").read_text(encoding="utf-8"))
        for k, v in list(hidden.items()):
            if isinstance(v, dict) and set(v) == {PART_MARK}:
                hidden[k] = (base / "parts" / f"{v[PART_MARK]}.bin").read_bytes()
        public = parse_json((base / "public.json").read_text(encoding="utf-8"))
        world = World(record["world_id"], public, record, hidden)
        self._memory[world_id] = world
        return world

