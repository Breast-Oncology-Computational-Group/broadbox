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
    def read(cls, folder, variant: str, *, fields: dict | None = None, public: dict | None = None) -> "Examples":
        """`fields` (the variant's final-submission fields) and `public` (a world's public description) let the
        files of fields handed in as files be read from `examples/submission/` into `submission`."""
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
        ex._read_submission_files(fields or {}, public or {})
        refused = example_path(folder, variant, REFUSED)
        if refused.is_dir():
            for path in sorted(refused.glob("*.json")):
                rel = path.relative_to(Path(folder)).as_posix()
                try:
                    ex.refused.append((rel, json.loads(path.read_text(encoding="utf-8"))))
                except (ValueError, UnicodeDecodeError, OSError):
                    ex.problems.append((rel, f"`{rel}` is not valid JSON."))
        return ex

    def program_path(self, f) -> Path:
        """The example program of a `program` field (8.7): `examples/<variant>/submission/<folder>/` when it
        exists, else `examples/submission/<folder>/`, which may not exist either."""
        return example_path(self.folder, self.variant, f"{SUBMISSION_FILES}/{f.folder_name}")

    def _read_submission_files(self, fields: dict, public: dict) -> None:
        """The example's files (8.5), one per field handed in as a file, read as the box server reads an agent's:
        `examples/submission/<file>`, or a variant's own `examples/<variant>/submission/<file>`. A `file` field
        keeps the path, as a `formats.FileRef`; creator code receives that file's frozen copy. A `program` field
        holds the example program's folder as a `Path`, which `server.stage_answer` copies to `submission/`."""
        from broadbox.server import formats

        files = {n: f for n, f in fields.items() if f.delivered_as_file}
        if not files:
            return
        found = {}
        for name, f in files.items():
            if f.type == "program":
                if self.program_path(f).is_dir():
                    found[name] = self.program_path(f)
                continue
            path = example_path(self.folder, self.variant, f"{SUBMISSION_FILES}/{f.file_name}")
            if not path.is_file():
                continue
            rel = path.relative_to(self.folder).as_posix()
            if f.type == "file":
                found[name] = formats.FileRef(path)
                continue
            value, problems, _ = formats.read(f, path.read_bytes(), public)
            if problems:
                first = problems[0]
                self.problems.append((rel, f"`{rel}` cannot be read as the agent's file would be: {first['rule']} "
                                           f"(got {first['got']})."))
                continue
            found[name] = value
        if found:
            self.submission = {**(self.submission if isinstance(self.submission, dict) else {}), **found}



SUBMISSION_FILES = "submission"


@dataclass
class CheckWorld:
    label: str
    seed: int | None
    world: object          # broadbox.runtime.World
    scorer: object = None  # check.scoring.Scorer
    program_runs: dict = field(default_factory=dict)   # check.programs.ProgramRun by the answer's key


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
    # A3's reports, kept for A4: (world label, canonical request) -> (the request as sent, the report's canonical
    # JSON), in the order sent
    oracle_reports: dict = field(default_factory=dict)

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
    executor_image: str | None = None  # the executor image's tag, built in full mode for a program answer (B11)
    config_broken: bool = False
    pending_budget: object = None    # static.PendingBudget: no `budget` written yet, Budget line not sure or blank
    tmp: tempfile.TemporaryDirectory | None = None
    several_tasks: bool = False
    gpus: str | None = None          # `--gpus`: the GPUs the sandbox's code may use (full mode)
    several_variants: bool = False
    timings: list = field(default_factory=list)      # [variant or None, test ids, stage, seconds] per stage run
    only: frozenset | None = None    # `--only`: the tests of a partial run; None for a complete run
    depth: str = "standard"          # `--depth`: `standard`, or `light` for fewer requests and guesses
    call_seconds: dict = field(default_factory=lambda: {"experiment": [0.0, 0]})  # [total seconds, calls]

    def sample(self, key: str):
        """A count from the policy's `sampling`, or its value for this run's depth (`sampling.depth`)."""
        value = self.policy.sampling[key]
        if self.depth != "standard":
            value = self.policy.sampling.get("depth", {}).get(self.depth, {}).get(key, value)
        return value

    def scratch(self, name: str) -> Path:
        if self.tmp is None:
            self.tmp = tempfile.TemporaryDirectory(prefix="broadbox-check-")
        path = Path(self.tmp.name) / name
        n = 0
        while path.exists():
            n += 1
            path = Path(self.tmp.name) / f"{name}-{n}"
        return path

    def open_options(self) -> dict:
        """What every run `check` opens passes to `open_run` about program answers (8.7): with Docker, the
        `docker` executor in the executor image built for this run; otherwise the `local` executor, which the box
        server refuses on any run but a creator's own unless the caller is `check`."""
        out = {"allow_local_executor": True, "reply_seconds": None}   # every probe call waits for its report
        if self.backend == "docker":
            out.update(executor="docker", executor_image=self.executor_image)
        return out

    def runtime_options(self) -> dict:
        """What every runtime `check` opens passes to `open_runtime`: the image (docker) and the GPUs."""
        out = {"image": self.image_tag} if self.backend == "docker" and self.image_tag else {}
        if self.gpus and self.backend != "inline":
            out["gpus"] = self.gpus
        return out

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
