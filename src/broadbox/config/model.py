"""The sandbox as later modules see it: a sandbox has tasks, a task has variants, and each variant carries its
effective configuration (a plain dict) and typed views of the parts used most.

Every typed view is built from `Variant.effective`, so the two never disagree. Treat every object as read-only;
`derive` makes a changed copy of a variant.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field, replace
from decimal import Decimal
from pathlib import Path
from typing import Mapping

from .canonical import digest
from .problems import HARD_FAILURE, Problem


def _names(value) -> tuple[str, ...]:
    return (value,) if isinstance(value, str) else tuple(value or ())


def _dec(value) -> Decimal | None:
    if value is None:
        return None
    return value if isinstance(value, Decimal) else Decimal(value)


@dataclass(frozen=True)
class Replay:
    table: str
    key_columns: tuple[str, ...]
    value_columns: tuple[str, ...]
    replicate_column: str | None
    group_column: str | None
    descriptions: dict


@dataclass(frozen=True)
class OracleModel:
    trained_on: str | None
    heldout_accuracy: str | None
    heldout_in_training: str | None
    valid_range: str | None
    out_of_range: str | None


@dataclass(frozen=True)
class Oracle:
    kind: str | None
    replay: Replay | None
    gap_rule: str | None
    model: OracleModel | None


# File answers (contract 8.5, pilot numbers). A `file` field may set its own cap with `max_mib`, up to the
# ceiling; every other cap is the platform's.
SUBMISSION_FOLDER = "submission"
FILE_MIB = 20                 # one file as stored
FILE_EXPANDED_MIB = 64        # one gzip file after decompression
STAGE_FILES_MIB = 64          # all files of one stage together
FILE_MIB_CEILING = 256        # the most a `file` field's `max_mib` may raise its cap to
TABLE_MAX_ROWS = 100_000      # a `table` field's rows when it declares no `max_rows`
MIB = 1024 * 1024

# Program answers (contract 8.7). The defaults are the contract's resource policy; the ceilings are BroadBox's
# (proposed in 8.7: 4 CPUs, 8 GiB, 600 seconds per request, 2 hours per evaluation; the others are this
# version's). One program folder: at most `artifact_mib` in all, `file_mib` per file, and these counts.
# `output_mib`, the most one prediction may send back, is not in the contract, which names an output cap without
# an entry; 128 MiB holds physim's largest prediction (about 114 MiB of float64).
EXECUTOR_DEFAULTS = {"cpus": 1, "memory_gib": 1, "cpu_seconds": 20, "wall_seconds": 30, "artifact_mib": 64,
                     "file_mib": 20, "output_mib": 128, "isolation": "per_request", "scoring_timeout_seconds": 7200}
EXECUTOR_CEILINGS = {"cpus": 4, "memory_gib": 8, "cpu_seconds": 2400, "wall_seconds": 600, "artifact_mib": 256,
                     "file_mib": 256, "output_mib": 512, "scoring_timeout_seconds": 7200}
PROGRAM_MAX_FILES = 10_000
PROGRAM_MAX_DEPTH = 20

# These types are always files; `text`, `values` and `request` are files with
# `"as": "file"`. The formats BroadBox reads for each type, the first being the default suffix of the file name.
ALWAYS_FILE_TYPES = ("set", "table", "file", "program")
AS_FILE_TYPES = ("values", "text", "request")
FILE_FORMATS = {
    "values": (".csv", ".json", ".npy"),
    "set": (".jsonl", ".json", ".txt"),
    "table": (".csv", ".jsonl", ".json"),
    "text": (".md", ".txt"),
    "request": (".json",),
}


@dataclass(frozen=True)
class Experiment:
    price: Decimal | None
    request_schema: dict | None
    report_schema: dict | None
    limit: int | None
    minimum: int
    max_seconds: Decimal
    one_at_a_time: bool = False
    # Prices that depend on the request (`cost` in `public.py`): its rule in words, from the docstring of `cost`
    # (`derive`). `None` when every experiment has the fixed `price`; `""` when `cost` has no docstring (F2).
    price_rule: str | None = None

    @property
    def prices_vary(self) -> bool:
        return self.price_rule is not None


@dataclass(frozen=True)
class Field:
    name: str
    type: str | None
    description: str | None
    role: str
    required: bool
    declaration: dict

    @property
    def min(self) -> Decimal | None:
        return _dec(self.declaration.get("min"))

    @property
    def max(self) -> Decimal | None:
        return _dec(self.declaration.get("max"))

    @property
    def keys(self) -> tuple[str, ...]:
        return tuple(self.declaration.get("keys", ()))

    @property
    def scored(self) -> bool:
        return self.role == "scored"

    @property
    def delivered_as_file(self) -> bool:
        """Whether the agent hands this field in as a file under `submission/` (8.5)."""
        return self.type in ALWAYS_FILE_TYPES or (self.type in AS_FILE_TYPES and self.declaration.get("as") == "file")

    @property
    def folder_name(self) -> str | None:
        """A `program` field's folder in `submission/`: the declared `folder`, else the field's name (8.7)."""
        if self.type != "program":
            return None
        return self.declaration.get("folder") or self.name

    @property
    def file_name(self) -> str | None:
        """The file's name in `submission/`: the declared `file`, or the field's name with its type's default
        suffix (a `file` field: its `suffix`, if any). None for a field handed in inline, and for a `program`,
        which is a folder (`folder_name`)."""
        if not self.delivered_as_file or self.type == "program":
            return None
        if self.declaration.get("file"):
            return self.declaration["file"]
        if self.type == "file":
            return self.name + (self.declaration.get("suffix") or "")
        return self.name + FILE_FORMATS.get(self.type, ("",))[0]


@dataclass(frozen=True)
class FinalSubmission:
    fields: dict  # name -> Field, in file order

    @property
    def scored_fields(self) -> dict:
        return {n: f for n, f in self.fields.items() if f.scored}

    @property
    def file_fields(self) -> dict:
        """The fields handed in as one file each under `submission/` (8.5); a `program` is a folder."""
        return {n: f for n, f in self.fields.items() if f.delivered_as_file and f.type != "program"}

    @property
    def program_fields(self) -> dict:
        """The fields handed in as a folder of code under `submission/` (8.7)."""
        return {n: f for n, f in self.fields.items() if f.type == "program"}


@dataclass(frozen=True)
class Result:
    name: str
    meaning: str | None
    direction: str | None
    role: str | None
    method: str
    truth: str | None
    reads: tuple[str, ...]
    over: str | tuple[str, ...] | None
    from_report: str | None
    measure: str | None
    per: tuple[str, ...]
    column: str | None
    k: int | None
    ties_within: Decimal | None
    declaration: dict
    within: tuple[str, ...] = ()
    range: tuple | None = None          # (low, high) as declared, None for an open end; None when not declared
    when_missing: str | None = None     # `worst`: a missing or invalid answer counts as the worst end (10.6)

    @property
    def worst(self):
        """The worst end of `range` for this result's direction (the low end when higher is better), or None."""
        if self.range is None or self.direction not in ("higher", "lower"):
            return None
        return self.range[0] if self.direction == "higher" else self.range[1]


@dataclass(frozen=True)
class HeldOutSet:
    name: str
    mode: str | None
    kind: str | None
    cases: object
    same_case: tuple[str, ...] | None
    unit: str | None
    order: str
    declaration: dict


@dataclass(frozen=True)
class Framing:
    origin: str | None
    context: str | None


@dataclass(frozen=True)
class FinalEvaluation:
    seeds: int
    hardware: str
    max_minutes: Decimal
    settings: dict | None
    reference_kind: str | None
    reference_replicates: str


@dataclass(frozen=True)
class Executor:
    """The resource policy of a program answer (8.7): one for the run check and for scoring."""

    cpus: Decimal
    memory_gib: Decimal
    cpu_seconds: Decimal
    wall_seconds: Decimal
    artifact_mib: Decimal
    file_mib: Decimal
    output_mib: Decimal
    isolation: str
    scoring_timeout_seconds: Decimal

    @classmethod
    def from_entry(cls, entry: dict | None) -> "Executor":
        values = {**EXECUTOR_DEFAULTS, **(entry or {})}
        return cls(**{k: (values[k] if k == "isolation" else Decimal(str(values[k])))
                      for k in cls.__dataclass_fields__})

    def to_dict(self) -> dict:
        return {k: (getattr(self, k) if k == "isolation" else _plain_number(getattr(self, k)))
                for k in self.__dataclass_fields__}


def _plain_number(value: Decimal):
    return int(value) if value == value.to_integral_value() else float(value)


@dataclass(frozen=True)
class Variant:
    name: str
    task: str
    settings: dict
    budget: Decimal | None
    oracle: Oracle
    experiment: Experiment
    final_submission: FinalSubmission
    results: tuple[Result, ...]
    held_out: dict  # name -> HeldOutSet
    repeats: str
    framing: Framing
    instructions: str
    web_access: object
    giveaway_words: tuple[str, ...]
    told_hints: tuple[str, ...]
    elsewhere: dict
    headline: str | None
    final_evaluation: FinalEvaluation
    results_to_agent: str
    config_digest: str
    written: Mapping[str, str]  # entry path -> JSON path where the file wrote it
    public_lists: Mapping[str, object] = field(default_factory=dict)
    _effective: dict = field(default_factory=dict, repr=False, compare=False)

    @property
    def effective(self) -> dict:
        """The effective configuration (section 5.1): a fresh copy, holding ints and Decimals as numbers."""
        return copy.deepcopy(self._effective)

    @property
    def sandbox_network(self):
        """`false`, or `{"reason": ...}`: the sandbox's own code may reach the network (package AGENTS.md)."""
        return self._effective.get("sandbox_network", False)

    @property
    def executor(self) -> Executor:
        """The `executor` policy with the contract's defaults filled in (8.7)."""
        return Executor.from_entry(self._effective.get("executor"))

    @property
    def failed_request(self) -> str:
        return self._effective.get("final_evaluation", {}).get("failed_request", "invalid")

    @property
    def one_shot(self) -> bool:
        return self.budget is not None and self.budget == 0

    @property
    def report_is_evaluation(self) -> bool:
        """The oracle's report on a scored `request` field is the evaluation (section 10.1)."""
        return any(f.type == "request" and f.scored for f in self.final_submission.fields.values())

    def result(self, name: str) -> Result:
        for r in self.results:
            if r.name == name:
                return r
        raise KeyError(name)


@dataclass(frozen=True)
class Task:
    name: str
    variants: tuple[Variant, ...]

    def variant(self, name: str) -> Variant:
        for v in self.variants:
            if v.name == name:
                return v
        raise KeyError(name)


@dataclass(frozen=True)
class Sandbox:
    name: str | None
    authors: tuple[str, ...]
    folder: Path | None
    tasks: tuple[Task, ...]
    check_notes: tuple[dict, ...]
    raw: dict = field(repr=False, compare=False)

    def task(self, name: str = "default") -> Task:
        for t in self.tasks:
            if t.name == name:
                return t
        raise KeyError(name)

    @property
    def variants(self) -> tuple[Variant, ...]:
        """Every variant of every task, in file order."""
        return tuple(v for t in self.tasks for v in t.variants)

    def with_variant(self, variant: Variant) -> "Sandbox":
        """A copy in which the variant of the same task and name is replaced, as after `derive`."""
        tasks = []
        for t in self.tasks:
            if t.name == variant.task:
                t = replace(t, variants=tuple(variant if v.name == variant.name else v for v in t.variants))
            tasks.append(t)
        return replace(self, tasks=tuple(tasks))


@dataclass(frozen=True)
class ReadResult:
    sandbox: Sandbox | None
    problems: tuple[Problem, ...]

    @property
    def ok(self) -> bool:
        return self.sandbox is not None and not self.hard_failures

    @property
    def hard_failures(self) -> tuple[Problem, ...]:
        return tuple(p for p in self.problems if p.severity == HARD_FAILURE)

    def __iter__(self):
        return iter((self.sandbox, list(self.problems)))


def build_variant(task: str, name: str, effective: dict, written: Mapping[str, str],
                  public_lists: Mapping | None = None) -> Variant:
    """The typed variant for an effective configuration. Used by the reader and by `derive`."""
    eff = effective
    oracle_d = eff.get("oracle", {})
    replay_d = oracle_d.get("replay")
    model_d = oracle_d.get("model")
    oracle = Oracle(
        kind=oracle_d.get("kind"),
        replay=Replay(
            table=replay_d.get("table"), key_columns=tuple(replay_d.get("key_columns", ())),
            value_columns=tuple(replay_d.get("value_columns", ())),
            replicate_column=replay_d.get("replicate_column"), group_column=replay_d.get("group_column"),
            descriptions=dict(replay_d.get("descriptions", {})),
        ) if isinstance(replay_d, dict) else None,
        gap_rule=oracle_d.get("gap_rule"),
        model=OracleModel(**{k: model_d.get(k) for k in OracleModel.__dataclass_fields__})
        if isinstance(model_d, dict) else None,
    )
    exp_d = eff.get("experiment", {})
    experiment = Experiment(
        price=_dec(exp_d.get("price")), price_rule=exp_d.get("price_rule"), request_schema=exp_d.get("request_schema"),
        report_schema=exp_d.get("report_schema"), limit=exp_d.get("limit"), minimum=exp_d.get("minimum", 0),
        max_seconds=_dec(exp_d.get("max_seconds")), one_at_a_time=bool(exp_d.get("one_at_a_time", False)),
    )
    fields = {}
    for fname, decl in eff.get("final_submission", {}).get("fields", {}).items():
        fields[fname] = Field(name=fname, type=decl.get("type"), description=decl.get("description"),
                              role=decl.get("role", "scored"), required=decl.get("required", True),
                              declaration=decl)
    results = []
    for decl in eff.get("results", []):
        per = decl.get("per")
        over = decl.get("over")
        results.append(Result(
            name=decl.get("name"), meaning=decl.get("meaning"), direction=decl.get("direction"),
            role=decl.get("role"), method=decl.get("method", "computed"), truth=decl.get("truth"),
            reads=tuple(decl.get("reads", ())), over=tuple(over) if isinstance(over, list) else over,
            from_report=decl.get("from_report"), measure=decl.get("measure"),
            per=(per,) if isinstance(per, str) else tuple(per or ()), column=decl.get("column"),
            within=_names(decl.get("within")),
            k=decl.get("k"), ties_within=_dec(decl.get("ties_within")), declaration=decl,
            range=tuple(decl["range"]) if isinstance(decl.get("range"), list) else None,
            when_missing=decl.get("when_missing"),
        ))
    held = {}
    for sname, decl in eff.get("held_out", {}).items():
        same = decl.get("same_case")
        held[sname] = HeldOutSet(name=sname, mode=decl.get("mode"), kind=decl.get("kind"), cases=decl.get("cases"),
                                 same_case=tuple(same) if same is not None else None, unit=decl.get("unit"),
                                 order=decl.get("order", "sorted"), declaration=decl)
    fe = eff.get("final_evaluation", {})
    ref = fe.get("reference", {})
    return Variant(
        name=name, task=task, settings=eff.get("settings", {}), budget=_dec(eff.get("budget")), oracle=oracle,
        experiment=experiment, final_submission=FinalSubmission(fields=fields), results=tuple(results),
        held_out=held, repeats=eff.get("repeats", "same"),
        framing=Framing(origin=eff.get("framing", {}).get("origin"), context=eff.get("framing", {}).get("context")),
        instructions=eff.get("instructions", "instructions.md"), web_access=eff.get("web_access", False),
        giveaway_words=tuple(eff.get("giveaway_words", ())), told_hints=tuple(eff.get("told", {}).get("hints", ())),
        elsewhere=dict(eff.get("elsewhere", {})), headline=eff.get("headline"),
        final_evaluation=FinalEvaluation(
            seeds=fe.get("seeds", 1), hardware=fe.get("hardware", "cpu"), max_minutes=_dec(fe.get("max_minutes")),
            settings=fe.get("settings"), reference_kind=ref.get("kind"),
            reference_replicates=ref.get("replicates", "mean"),
        ),
        results_to_agent=eff.get("results_to_agent", "after_lock"), config_digest=digest(eff),
        written=dict(written), public_lists=dict(public_lists or {}), _effective=copy.deepcopy(eff),
    )


def derive(variant: Variant, *, request_schema=None, report_schema=None, public_lists=None,
           price_rule=None) -> Variant:
    """A copy of a variant with the entries the replay kit (or `check`) derives filled in.

    `request_schema` and `report_schema` become `experiment.request_schema` and `experiment.report_schema` of
    the effective configuration, so `config_digest` changes with them. `public_lists` are lists of the public
    description (`public:dose`, `public:held_out_compounds`); they are not entries of `sandbox.json`, so they go
    to `variant.public_lists` and leave the digest unchanged. An argument left as None changes nothing.
    `price_rule`: `public.py` defines `cost`, so prices depend on the request. The fixed `experiment.price`
    leaves the effective configuration and `experiment.price_rule` holds the rule in words (`""` without one).
    """
    eff = variant.effective
    exp = eff.setdefault("experiment", {})
    if price_rule is not None:
        exp.pop("price", None)
        exp["price_rule"] = price_rule
    if request_schema is not None:
        exp["request_schema"] = copy.deepcopy(request_schema)
    if report_schema is not None:
        exp["report_schema"] = copy.deepcopy(report_schema)
    lists = dict(variant.public_lists)
    if public_lists:
        lists.update(public_lists)
    return build_variant(variant.task, variant.name, eff, variant.written, lists)
