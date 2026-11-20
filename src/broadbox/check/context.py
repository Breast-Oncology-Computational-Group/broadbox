"""What one `check` run holds: the sandbox as read, the policy, the findings, and, for each variant, its
runtime, its check worlds and its example files.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from broadbox.config import canonical_json, parse_json
from broadbox.runtime.examples import REFUSED, example_path, relative_example

from .outcome import Recorder
from .policy import Policy
from .scoring import FaultLog

CHECK_NOISE_SECRET = b"broadbox-check-noise"


def world_label(seed) -> str:
    return "fixed" if seed is None else f"seed {seed}"


@dataclass
class Examples:
    """A variant's example files (contract 13.4), with the per-variant override of `broadbox.runtime.examples`.
    `problems` holds a sentence for each file that exists and cannot be read as JSON."""

    folder: Path
    variant: str
    requests: list = field(default_factory=list)
    report: object = None
    submission: object = None
    refused: list = field(default_factory=list)     # (relative path, request)
    problems: list = field(default_factory=list)    # (relative path, sentence)

    def path(self, name: str) -> str:
        return relative_example(self.folder, self.variant, name)

    @classmethod
    def read(cls, folder, variant: str) -> "Examples":
        ex = cls(Path(folder), variant)

        def load(name):
            path = example_path(folder, variant, name)
            if not path.is_file():
                return None
            try:
                return parse_json(path.read_text(encoding="utf-8"))
            except (ValueError, UnicodeDecodeError, OSError):
                ex.problems.append((ex.path(name), f"`{ex.path(name)}` is not valid JSON."))
                return None

        requests = load("request.json")
        if requests is not None:
            ex.requests = [r for r in (requests if isinstance(requests, list) else [requests])]
        ex.report = load("report.json")
        ex.submission = load("submission.json")
        refused = example_path(folder, variant, REFUSED)
        if refused.is_dir():
            for path in sorted(refused.glob("*.json")):
                rel = path.relative_to(Path(folder)).as_posix()
                try:
                    ex.refused.append((rel, json.loads(path.read_text(encoding="utf-8"))))
                except (ValueError, UnicodeDecodeError, OSError):
                    ex.problems.append((rel, f"`{rel}` is not valid JSON."))
        return ex


@dataclass
class CheckWorld:
    label: str
    seed: int | None
    world: object          # broadbox.runtime.World
    scorer: object = None  # check.scoring.Scorer


@dataclass
class VariantRun:
    """One variant of one task while it is being checked."""

    task: str
    name: str
    variant: object                 # the configuration's variant, with derived entries when the runtime opened
    rt: object = None               # broadbox.runtime.Runtime, or None when it could not be opened
    worlds: list = field(default_factory=list)
    examples: Examples | None = None
    blocked: str | None = None      # why no functional test can run on this variant
    wet: bool = False
    result_set: object = None       # a wet sandbox's sample results
    strategies: list = field(default_factory=list)
    strategy_runs: dict = field(default_factory=dict)   # (strategy name, world label) -> StrategyOutcome
    baselines: dict = field(default_factory=dict)       # result name -> list of per-world tables
    gates: dict = field(default_factory=dict)
    facts: dict = field(default_factory=dict)
    digests: dict = field(default_factory=dict)
    surface: list = field(default_factory=list)         # (where, text) pairs an agent could receive
    opening: object = None
    sheet: object = None
    not_tested: list = field(default_factory=list)
    human_baselines: list = field(default_factory=list)

    @property
    def key(self) -> tuple:
        return (self.task, self.name)

    @property
    def interactive(self) -> bool:
        return self.variant.budget is not None and self.variant.budget > 0

    @property
    def sends_requests(self) -> bool:
        """The agent sends requests: as experiments, or as a one-round design (13.4)."""
        return self.interactive or self.variant.report_is_evaluation


@dataclass
class Run:
    """One `check` run."""

    folder: Path
    policy: Policy
    mode: str                        # "quick" or "full"
    backend: str                     # "inline", "worker" or "docker"
    rec: Recorder
    sandbox: object = None
    spec: object = None
    hidden_notes: object = None
    variants: list = field(default_factory=list)
    faults: FaultLog = field(default_factory=FaultLog)
    drafts: list = field(default_factory=list)       # sentences about files `check` drafted or changed
    views: list = field(default_factory=list)        # sentences about files `check` writes on every run
    notices: list = field(default_factory=list)      # plain sentences printed under the header
    image_digest: str | None = None
    image_tag: str | None = None
    image_context: str | None = None
    image_files: list | None = None   # [path, sha256] under the image's /sandbox (E15)
    config_broken: bool = False
    pending_budget: object = None    # static.PendingBudget: no `budget` written yet, Budget line not sure or blank
    tmp: tempfile.TemporaryDirectory | None = None
    several_tasks: bool = False
    several_variants: bool = False

    def scratch(self, name: str) -> Path:
        if self.tmp is None:
            self.tmp = tempfile.TemporaryDirectory(prefix="broadbox-check-")
        path = Path(self.tmp.name) / name
        n = 0
        while path.exists():
            n += 1
            path = Path(self.tmp.name) / f"{name}-{n}"
        return path

    def where(self, vr: VariantRun) -> dict:
        """The `task` and `variant` of a finding: a sandbox with one task never shows the word (13.8)."""
        return {"task": vr.task if self.several_tasks else None, "variant": vr.name}

    def close(self) -> None:
        for vr in self.variants:
            if vr.rt is not None:
                try:
                    vr.rt.close()
                except Exception:  # noqa: BLE001
                    pass
        if self.tmp is not None:
            self.tmp.cleanup()
            self.tmp = None


def fix_noise(world, sandbox_name, task, variant, seed) -> None:
    """Give a check world a noise key that follows from its public check seed.

    The runtime keys a world's noise to its random id, which is right for a run and would make two `check` runs
    of one sandbox print different numbers for a noisy oracle. Contract 13.1 rule 1 asks for the same report
    from the same sandbox and policy file, so a check world's key is derived from what names it.
    """
    material = canonical_json(["check-world", sandbox_name, task, variant, seed]).encode("utf-8")
    world.record["noise_key"] = hmac.new(CHECK_NOISE_SECRET, material, hashlib.sha256).hexdigest()
