"""The one facade the box server and `check` use. See `AGENTS.md` in this folder."""

from __future__ import annotations

import hashlib
import hmac
import json
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

from broadbox.config import (
    NOT_AVAILABLE,
    Problem,
    canonical_json,
    derive,
    flatten_by_stage,
    function_problems,
    nest_by_stage,
    parse_json,
    read_sandbox,
    resolve_private,
    substitute_public,
)
from broadbox.config.pointers import PrivatePointer, parse_pointer
from broadbox.text.creator import filled_variant

from . import wire
from .backends import make_backend
from .core import PUBLIC_FUNCTIONS
from .examples import example_path
from .heldout import (
    HeldOutError,
    HeldOutMatcher,
    HeldOutSet,
    duplicate_key_problems,
    load_case_file,
    number_cases,
    plain_inputs,
)
from .outcomes import (
    Evaluation,
    Fault,
    PendingReport,
    Problems,
    Quote,
    Refusal,
    Report,
    result_value,
)
from .worlds import (
    RESERVED,
    World,
    WorldError,
    WorldStore,
    hidden_digest,
    make_record,
    normalise_hidden,
    normalise_public,
    tree_digest,
    verify,
)

# Decimal places a float returned by `cost` is rounded to (an int or a Decimal price stays exact).
COST_DECIMALS = 9

PUBLIC_LIMIT_SECONDS = 2.0
# A sandbox with a recorded table and its own `evaluate` whose answer the kit cannot form a reference answer for.
REFERENCE_FILE_FIX = ("`sandbox.py` already defines `evaluate`, so write the reference answer yourself in "
                      "`private/reference.json`: the scored fields of a final submission that the evaluation should "
                      "rate best, in the same form as an answer (keyed by case ids for a listed held-out set).")
INSTANCES_LIMIT_SECONDS = 300.0



def cost_rule(folder) -> str:
    """The price rule in words, for prices set by `cost(request, public)` in `public.py`: the function's docstring
    with its lines joined (public code, read without running it). `""` when it has none, which test F2 fails:
    the agent must be told how prices are set (package AGENTS.md, 2026-12-01)."""
    import ast

    try:
        tree = ast.parse((Path(folder) / "public.py").read_text(encoding="utf-8"))
    except (OSError, SyntaxError, ValueError):
        return ""
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == "cost":
            return " ".join((ast.get_docstring(node) or "").split())
    return ""

class RuntimeOpenError(RuntimeError):
    """The sandbox cannot be opened at all (no readable `sandbox.json`, or no such task or variant)."""

    def __init__(self, message, problems=()):
        super().__init__(message)
        self.problems = list(problems)


@dataclass
class Call:
    """What the box server passes with one `oracle` or `evaluate` call. Serialisable with `to_dict`.

    - `mode`: `experiment` for a call the agent caused, `final` for a call after the lock.
    - `log`: this run's charged experiments, in order: `{experiment, request, rationale, notes, report, cost}`.
      Creator code (`oracle` and `evaluate`) receives the items without `rationale` and `notes`.
    - `counts`: the run's noise counts, `{key_id: earlier charged draws}` (the `draws` of charged reports,
      summed). Only `repeats: fresh` experiment calls read them.
    - `stage`: the current stage's name. `overlap`: per secret set, the ids the run also measured (final only).
    - `evaluation_seed`: the evaluation seed of a final-mode call (default 0).
    - `settings`: `context.settings` for a final-mode call; None means `final_evaluation.settings`.
    - `exclude`: `{set name: [case ids]}` removed from `hidden["held_out"]` (the second call for a secret set).
    - `result_set`: a wet task's loaded results file, handed to `evaluate` as `hidden["result_set"]` (10.3,
      14.1). None when no results are loaded; `evaluate` is then not asked for the measured results.
    - `files_dir`: the host path of a read-only folder of frozen `.npy` files, for a final-mode call (`evaluate`,
      final-mode `oracle`): each `wire.ArrayFile` in the call's arguments reaches creator code as the array in
      that folder, read-only and memory-mapped (8.7). Ignored in experiment mode.
    """

    mode: str = "experiment"
    log: list = field(default_factory=list)
    counts: dict = field(default_factory=dict)
    stage: str | None = None
    overlap: dict | None = None
    evaluation_seed: int | None = None
    settings: object = None
    exclude: dict = field(default_factory=dict)
    result_set: object = None
    files_dir: str | None = None

    def to_dict(self) -> dict:
        return {"mode": self.mode, "log": list(self.log), "counts": dict(self.counts), "stage": self.stage,
                "overlap": self.overlap, "evaluation_seed": self.evaluation_seed, "settings": self.settings,
                "exclude": dict(self.exclude), "result_set": self.result_set,
                "files_dir": None if self.files_dir is None else str(self.files_dir)}

    @classmethod
    def from_dict(cls, d: dict) -> Call:
        return cls(**{k: d[k] for k in cls.__dataclass_fields__ if k in d})


@dataclass(frozen=True)
class Reference:
    """The reference answer of a world, in the shape `evaluate` receives (scored fields only).

    `ceiling` (replay kit only): per result, the score one replicate earns against the others.
    """

    answer: dict
    kind: str | None
    ceiling: dict = field(default_factory=dict)


def evaluation_seeds(secret: bytes, world_set: str, scoring_version, count: int) -> list[int]:
    """BroadBox's evaluation seeds (10.7): from the host secret, the world set, the scoring version and the
    seed's index; the same for every submission of a benchmark condition."""
    out = []
    for i in range(count):
        mac = hmac.new(secret, canonical_json(["evaluation", world_set, scoring_version, i]).encode(), hashlib.sha256)
        out.append(int.from_bytes(mac.digest()[:8], "big") >> 1)
    return out


def canonical_request(request, schema=None) -> str:
    """A request's canonical form (7.8): keys sorted, numbers in one form, `unordered: true` lists sorted.
    Notes and the rationale are separate arguments and never part of it."""
    return canonical_json(_sort_unordered(request, schema or {}))


def _sort_unordered(value, schema):
    if isinstance(value, wire.ArrayFile):
        return wire.to_plain(value)
    if isinstance(value, dict):
        props = schema.get("properties", {}) if isinstance(schema, dict) else {}
        return {k: _sort_unordered(v, props.get(k, {})) for k, v in value.items()}
    if isinstance(value, list):
        items = schema.get("items", {}) if isinstance(schema, dict) else {}
        out = [_sort_unordered(v, items) for v in value]
        if isinstance(schema, dict) and schema.get("unordered"):
            out.sort(key=canonical_json)
        return out
    return value


def _strip_log(log) -> list:
    """`context.log` as creator code sees it, in `oracle` and `evaluate` alike: never the agent's `rationale` or
    `notes`. The agent's reasoning is reviewed by people and never judged by code (change 1 of 2026-11-18)."""
    out = []
    for item in log or ():
        if isinstance(item, dict):
            item = {k: v for k, v in item.items() if k not in ("notes", "rationale")}
        out.append(item)
    return out


def _seconds(value, default) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return float(default)


class Runtime:
    """Creator code (or the replay kit) of one sandbox, task and variant, behind one backend."""

    def __init__(self, folder, task="default", variant="default", backend="inline", *, store=None,
                 host_secret: bytes | None = None, image_digest: str | None = None, **backend_options):
        self.folder = Path(folder).resolve()
        read = read_sandbox(self.folder)
        if read.sandbox is None:
            raise RuntimeOpenError("sandbox.json cannot be read", read.problems)
        self.sandbox = read.sandbox
        self.problems: list[Problem] = list(read.problems)
        try:
            self.base_variant = self.sandbox.task(task).variant(variant)
        except KeyError:
            raise RuntimeOpenError(f"no variant `{variant}` in task `{task}`", self.problems) from None
        self.task = task
        self.store = store if isinstance(store, WorldStore) else WorldStore(store)
        self.host_secret = host_secret
        self.image_digest = image_digest
        self.backend = make_backend(backend, self.folder, task, variant, **backend_options)
        self.private_settings = self._private_settings(variant)
        sandbox_hello = self.backend.hello("sandbox")
        public_hello = self.backend.hello("public") if backend != "inline" else {}
        self.functions = frozenset(sandbox_hello.get("functions", ())) | frozenset(
            f for f in public_hello.get("functions", ()) if f in PUBLIC_FUNCTIONS)
        self.supplied = {**public_hello.get("supplied", {}), **sandbox_hello.get("supplied", {})}
        for where, detail in {**public_hello.get("load_faults", {}), **sandbox_hello.get("load_faults", {})}.items():
            last = detail.strip().splitlines()[-1] if detail.strip() else ""
            self.problems.append(Problem("invalid_value", where, f"`{where}` could not be loaded: {last}",
                                         test="A3"))
        creator = {f for f, src in self.supplied.items() if src in ("sandbox.py", "public.py")}
        if self.base_variant.oracle.replay is not None:
            creator.add("oracle")
        self.creator_functions = frozenset(creator)
        self.problems += function_problems(self.sandbox, creator)
        self.kit = self._open_kit()
        self._static_sets = self._resolve_static_sets()
        # Creator text with its variables filled (broadbox.text.creator); effective config and digest unchanged.
        self.variant = filled_variant(self._derive())

    # --- opening -------------------------------------------------------------------------------------------

    def _private_settings(self, variant) -> dict:
        path = self.folder / "private" / "variants.json"
        if not path.is_file():
            return {}
        try:
            data = parse_json(path.read_text(encoding="utf-8"))
        except ValueError:
            self.problems.append(Problem("malformed_json", "private/variants.json", "`private/variants.json` is not "
                                                                                    "valid JSON."))
            return {}
        own = data.get(variant) if isinstance(data, dict) else None
        return {k: v for k, v in own.items() if k != "framing"} if isinstance(own, dict) else {}

    def _open_kit(self):
        if self.base_variant.oracle.replay is None:
            return None
        from broadbox.replay.kit import KitError, ReplayKit
        from broadbox.replay.table import read_table

        replay = self.base_variant.oracle.replay
        try:
            path = resolve_private(replay.table, self.folder, self.base_variant.name)
            kit = ReplayKit(self.base_variant, read_table(path), sandbox_name=self.sandbox.name, task=self.task)
        except (OSError, KitError, ValueError) as e:
            self.problems.append(Problem("invalid_value", "oracle.replay.table", f"The replay kit cannot read the "
                                                                               f"table: {e}"))
            return None
        for message in kit.problems:
            self.problems.append(Problem("invalid_value", "oracle.replay", message))
        if self.supplied.get("evaluate") == "sandbox.py":
            # 5.8: a sandbox's own `evaluate` replaces the kit's for every result, so a `measure` beside it is
            # never used; a result relying on it would come back "left out" on every answer.
            written = self.base_variant.written.get("results", "results")
            for i, r in enumerate(self.base_variant.results):
                if r.method == "computed" and r.measure:
                    self.problems.append(Problem(
                        "contradiction", f"{written}[{i}].measure",
                        f"`sandbox.py` defines `evaluate`, which replaces the replay kit's for every result "
                        f"(contract 5.8), so the `measure` of the result `{r.name}` is never used. Either return "
                        f"`{r.name}` from your `evaluate` and remove its `measure`, or remove `evaluate` from "
                        "`sandbox.py` so the kit computes every result (each then needs a `measure`)."))
        if self.supplied.get("evaluate") == "replay kit":
            try:
                slots = kit.slots()
            except KitError as e:
                self.problems.append(Problem("invalid_value", "final_submission.fields",
                                             f"{e} {e.fix}" if getattr(e, "fix", None) else str(e)))
            else:
                answered = {c for s in slots for c in s.columns}
                written = self.base_variant.written.get("results", "results")
                for i, r in enumerate(self.base_variant.results):
                    for col in r.within:
                        if col in kit.key_columns and col not in answered:
                            self.problems.append(Problem(
                                "invalid_value", f"{written}[{i}].within",
                                f"`within` names `{col}`, but the answer has no key for `{col}`: it gives one "
                                f"number over every `{col}`, so there are no groups of `{col}` to compare inside. "
                                "Name a column the answer's keys cover ("
                                + ", ".join(f"`{c}`" for c in sorted(answered)) + "), or remove `within`."))
        return kit

    def example_requests(self) -> list:
        path = example_path(self.folder, self.base_variant.name, "request.json")
        if not path.is_file():
            return []
        try:
            data = parse_json(path.read_text(encoding="utf-8"))
        except ValueError:
            return []
        return [d for d in (data if isinstance(data, list) else [data]) if isinstance(d, dict)]

    def _resolve_static_sets(self) -> dict:
        """Sets that do not depend on the world: a `{"pick": n}` and a `private:` file."""
        from broadbox.replay.kit import KitError

        out = {}
        for name, decl in self.base_variant.held_out.items():
            try:
                if isinstance(decl.cases, dict) and "pick" in decl.cases:
                    if decl.mode != "listed":
                        raise HeldOutError(f"`held_out.{name}`: a pick in secret mode is not built; "
                                           f"{NOT_AVAILABLE}.")
                    if self.kit is None:
                        raise HeldOutError(f"`held_out.{name}` draws with `pick`, which needs the replay kit.")
                    cases, record = self.kit.pick(name, decl.same_case, int(decl.cases["pick"]),
                                                  self.example_requests())
                    s = HeldOutSet(name, decl.mode, decl.kind, tuple(decl.same_case or ()), decl.unit, "pick",
                                   pick=record)
                elif isinstance(parse_pointer(decl.cases), PrivatePointer):
                    path = resolve_private(decl.cases, self.folder, self.base_variant.name)
                    try:
                        cases = self._case_file(name, decl, path)
                    except HeldOutError as e:
                        raise HeldOutError(f"{e} {self._case_example(decl)}") from None
                    s = HeldOutSet(name, decl.mode, decl.kind, tuple(decl.same_case or ()), decl.unit, "private")
                else:
                    continue
                s.cases = number_cases(name, cases, decl.order)
                dups = duplicate_key_problems(name, s.same_case, s.cases)
                if dups:
                    raise HeldOutError(" ".join(dups))
                out[name] = s
            except (HeldOutError, KitError, OSError, ValueError) as e:
                self.problems.append(Problem("invalid_value", f"held_out.{name}.cases", str(e), test="E5"))
        return out

    def _case_file(self, name, decl, path) -> list:
        """The cases of a `private:` held-out file, in the forms a creator writes (5.6). Raises `HeldOutError`
        listing every problem in plain words."""
        raw = load_case_file(path)
        if self.kit is not None:
            cases, problems = self.kit.normalise_cases(name, decl.same_case, raw)
        else:
            fields = ((self.base_variant.experiment.request_schema or {}).get("properties") or {})
            cases, problems = plain_inputs(raw, fields), []
            for i, c in enumerate(cases, 1):
                if not isinstance(c, dict) or "input" not in c:
                    problems.append(f"Case {i} is not a case: write it as an object with `input` and `truth`.")
        if problems:
            shown = problems[:10] + ([f"... and {len(problems) - 10} more."] if len(problems) > 10 else [])
            raise HeldOutError(f"The held-out set `{name}` in `private/{path.name}` has {len(problems)} "
                               f"problem{'s' if len(problems) > 1 else ''}: " + " ".join(shown))
        return cases

    def _case_example(self, decl) -> str:
        """One correct case for this sandbox, for a message to its creator."""
        if self.kit is not None:
            try:
                example = self.kit.example_case(decl.same_case)
            except Exception:  # noqa: BLE001 - an example is a courtesy; a broken table has its own problem
                return ""
            text = json.dumps(wire.to_plain(example))
            return (f"One correct case for this sandbox: {text}. The `truth` may be one number, a list of "
                    "replicates, or left out, and the replay kit then takes it from the table.")
        fields = decl.same_case or list((self.base_variant.experiment.request_schema or {})
                                         .get("properties") or {})
        inp = ", ".join(f'"{f}": ...' for f in fields)
        return (f"One correct case: {{\"input\": {{{inp}}}, \"truth\": <what evaluate compares with>}}, in a "
                "JSON list.")

    def _derive(self):
        lists = {}
        request_schema = report_schema = None
        if self.kit is not None:
            lists.update(self.kit.public_lists())
            request_schema, report_schema = self.kit.request_schema(), self.kit.report_schema()
        listed = {n: s for n, s in self._static_sets.items() if s.listed}
        for name, s in listed.items():
            lists[name] = s.public_list()
        if self.kit is not None:
            lists.update(self.kit.cells_lists({n: s.cases for n, s in listed.items()}))
        lists = normalise_public(lists)
        price_rule = cost_rule(self.folder) if "cost" in self.functions else None
        return derive(self.base_variant, request_schema=request_schema, report_schema=report_schema,
                      public_lists=lists, price_rule=price_rule)

    # --- what the configuration and the code hold ---------------------------------------------------------

    @property
    def has_instances(self) -> bool:
        return "instances" in self.functions

    @property
    def ok(self) -> bool:
        return not self.problems

    def request_schema(self) -> dict | None:
        """The request schema as served: derived by the kit, `public:<name>` values substituted."""
        schema = self.variant.experiment.request_schema
        return substitute_public(schema, self.variant.settings) if schema is not None else None

    def merged_variant(self) -> dict:
        """`context.variant` and the `variant` argument of `instances`: public and hidden settings merged."""
        merged = {**self.variant.settings, **self.private_settings}
        if len(self.sandbox.tasks) > 1:
            merged["task"] = self.task
        return merged

    def information_classes(self) -> dict | None:
        return self.kit.information_classes() if self.kit is not None else None

    # --- worlds --------------------------------------------------------------------------------------------

    def build_world(self, seed: int | None = None, *, source="local", world_set=None, slot=0,
                    verify_twice=True) -> World:
        """Build a world, or return the stored one with the same identity (6.5, 11.2).

        With `instances`, `seed` is required and the build is made twice and compared (a mismatch is refused).
        Without it, the one fixed world of the variant is loaded from `public.json` and the private upload.
        Raises `WorldError` when the world cannot be built.
        """
        if self.has_instances and seed is None:
            raise ValueError("this sandbox builds its worlds with `instances`, so a seed is required")
        if not self.has_instances and seed is not None:
            raise ValueError("this sandbox has one fixed world per variant; it takes no seed")
        world_set = world_set or ("ws_fixed_v1" if seed is None else "ws_local")
        identity_fields = {
            "sandbox": self.sandbox.name, "task": self.task, "variant": self.variant.name, "seed": seed,
            "source": source, "world_set": world_set, "slot": slot, "image_digest": self.image_digest,
            "code_digest": tree_digest(self.folder, skip=("private", "strategies", "examples", "local", ".git")),
            "private_upload_digest": tree_digest(self.folder / "private"),
        }
        identity = hashlib.sha256(canonical_json(identity_fields).encode("utf-8")).hexdigest()
        stored = self.store.find(identity)
        if stored is not None:
            verify(stored, self.variant.held_out)
            return stored
        if self.has_instances:
            public, hidden = self._instances(seed, verify_twice)
        else:
            public, hidden = self._fixed_public(), {}
        sets = self._world_sets(hidden)
        if sets:
            hidden["held_out"] = {n: s.cases for n, s in sets.items()}
        if not self.has_instances:
            reference = self._reference_file()
            if reference is not None:
                hidden["reference"] = reference
            elif self.kit is not None and sets:
                try:
                    hidden["reference"] = self.kit.reference({n: s.cases for n, s in sets.items()})
                except Exception as e:  # noqa: BLE001
                    # With the sandbox's own `evaluate`, the kit's scoring is not used, so "write `evaluate`"
                    # would be wrong: the reference answer is then the creator's file.
                    own = self.supplied.get("evaluate") == "sandbox.py"
                    fix = REFERENCE_FILE_FIX if own else getattr(e, "fix", None)
                    raise WorldError(f"The replay kit cannot form the reference answer: {str(e).rstrip('.')}.",
                                     fix=fix, where="private/reference.json" if own else None) from None
        description = dict(public)
        description.update(self.variant.public_lists)
        for name, s in sets.items():
            if s.listed and name not in self._static_sets:
                description[name] = s.public_list()
        description = normalise_public(description)
        hidden = normalise_hidden(hidden)
        record = make_record(sandbox=self.sandbox.name, task=self.task, variant=self.variant.name, seed=seed,
                             source=source, world_set=world_set, slot=slot, image_digest=self.image_digest,
                             code_digest=identity_fields["code_digest"],
                             private_upload_digest=identity_fields["private_upload_digest"], hidden=hidden,
                             public=description, held_out_sets=sets, host_secret=self.host_secret)
        record["identity"] = identity
        world = World(record["world_id"], description, record, hidden)
        self.store.save(world)
        return world

    def load_world(self, world_id: str) -> World:
        """A stored world, after the run-start lookup (11.2): digest unchanged, every held-out set committed."""
        world = self.store.load(world_id)
        verify(world, self.variant.held_out)
        return world

    def _instances(self, seed, verify_twice=True):
        outcomes = []
        for _ in range(2 if verify_twice else 1):
            out = self.backend.call("sandbox", "instances", {"seed": int(seed), "variant": self._plain(
                self.merged_variant())}, {}, INSTANCES_LIMIT_SECONDS)
            if out.get("kind") != "return":
                raise WorldError("`instances` failed, so the world was not built.", out.get("detail", ""))
            outcomes.append(wire.restore(out["value"]))
        if len(outcomes) == 2 and hidden_digest(outcomes[0]["hidden"]) != hidden_digest(outcomes[1]["hidden"]):
            raise WorldError("`instances` built two different worlds from the same seed, so the build is refused "
                             "(test A2). Take every random choice from the seed.")
        return outcomes[0]["public"], outcomes[0]["hidden"]

    def _fixed_public(self) -> dict:
        path = self.folder / "public.json"
        if not path.is_file():
            return {}
        try:
            data = parse_json(path.read_text(encoding="utf-8"))
        except ValueError as e:
            raise WorldError(f"`public.json` is not valid JSON: {e}") from None
        if not isinstance(data, dict):
            raise WorldError("`public.json` must hold one JSON object.")
        return data

    def _reference_file(self):
        for rel in (f"{self.variant.name}/reference.json", "reference.json"):
            path = resolve_private(rel, self.folder, self.variant.name)
            if path.is_file():
                try:
                    return json.loads(path.read_text(encoding="utf-8"))
                except ValueError as e:
                    raise WorldError(f"`private/{rel}` is not valid JSON: {e}") from None
        return None

    def _world_sets(self, hidden) -> dict:
        sets = {}
        built = hidden.get("held_out") if isinstance(hidden.get("held_out"), dict) else {}
        for name, decl in self.variant.held_out.items():
            if name in self._static_sets:
                sets[name] = self._static_sets[name]
                continue
            from_instances = decl.cases == "instances" or (decl.cases is None and self.has_instances)
            if not from_instances:
                raise WorldError(f"The held-out set `{name}` could not be resolved; see the problems of `check`.")
            if name not in built:
                raise WorldError(f"`instances` returned no cases for the held-out set `{name}` under "
                                 f"hidden[\"held_out\"][\"{name}\"].")
            try:
                cases = number_cases(name, built[name], decl.order)
            except HeldOutError as e:
                raise WorldError(str(e)) from None
            dups = duplicate_key_problems(name, tuple(decl.same_case or ()), cases)
            if dups:
                raise WorldError(" ".join(dups))
            sets[name] = HeldOutSet(name, decl.mode, decl.kind, tuple(decl.same_case or ()), decl.unit, "instances",
                                    cases=cases)
        return sets

    def public(self, world: World) -> dict:
        """`public` as the public-only functions receive it and `describe` shows it (5.1, 6.6): the world's
        public description, the variant's public settings, and `task`."""
        return {**world.public, **self.variant.settings, "task": self.task}

    def held_out(self, world: World) -> dict:
        """Each declared set with its cases (host only: the cases hold the truths)."""
        out = {}
        stored = world._hidden.get("held_out") or {}
        for name, decl in self.variant.held_out.items():
            entry = world.record["held_out"].get(name, {})
            out[name] = HeldOutSet(name, decl.mode, decl.kind, tuple(decl.same_case or ()), decl.unit,
                                   entry.get("source", ""), cases=list(stored.get(name, [])), pick=entry.get("pick"))
        return out

    def matcher(self, world: World) -> HeldOutMatcher:
        """The same-case matcher of the listed sets, from public information only."""
        return HeldOutMatcher(self.variant, world.public, self.request_schema())

    def reference(self, world: World) -> Reference | None:
        answer = world._hidden.get("reference")
        if answer is None:
            return None
        ceiling = {}
        if self.kit is not None and world._hidden.get("held_out"):
            try:
                ceiling = self.kit.ceiling(world.hidden["held_out"])
            except Exception:  # noqa: BLE001 - a ceiling that cannot be computed is left out
                ceiling = {}
        return Reference(answer=json.loads(json.dumps(answer)), kind=self.variant.final_evaluation.reference_kind,
                         ceiling=ceiling)

    def invalid_examples(self, world: World) -> list:
        """The requests the replay kit derives that must be refused (5.8), one of each kind."""
        if self.kit is None:
            return []
        listed = {n: s.cases for n, s in self.held_out(world).items() if s.listed}
        examples = self.example_requests()
        return self.kit.invalid_examples(examples[0] if examples else None, listed)

    def strategies(self) -> list:
        from broadbox.strategy import discover

        return discover(self.folder, kit=self.kit)

    def strategy_availability(self) -> dict:
        """For each of the replay kit's strategies: None when it applies to this variant, else why not in plain
        words (so `check` can mark gate 1 unchecked with the reason). Empty without the kit."""
        if self.kit is None:
            return {}
        from broadbox.replay.strategies import strategy_availability

        return strategy_availability(self.kit)

    def canonical_request(self, request) -> str:
        return canonical_request(request, self.request_schema())

    def sample_result_set(self) -> str | None:
        """A wet sandbox's sample results, as `evaluate` reads them from `hidden["result_set"]`: the text of
        `private/sample_results.<ext>`, as it is (14.1). None when the sandbox has no such file. Raises
        `ValueError` when it has several, or when the file is not UTF-8 text."""
        found = sorted(p for p in (self.folder / "private").glob("sample_results.*") if p.is_file())
        if not found:
            return None
        if len(found) > 1:
            raise ValueError("The private upload holds several sample results files ("
                             + ", ".join(f"`private/{p.name}`" for p in found) + "); keep exactly one.")
        try:
            return found[0].read_text(encoding="utf-8")
        except UnicodeDecodeError:
            raise ValueError(f"`private/{found[0].name}` is not UTF-8 text.") from None

    # --- calls ---------------------------------------------------------------------------------------------

    @staticmethod
    def _plain(value):
        return wire.to_plain(value)

    def _hidden_for(self, world: World, function: str, mode: str, call: Call, state=None) -> dict:
        full = world._hidden
        if state is not None:
            base = {k: v for k, v in state.items() if k not in RESERVED}
        else:
            base = {k: v for k, v in full.items() if k not in RESERVED}
        if function == "evaluate":
            keep = RESERVED
        elif mode == "final":
            keep = ("held_out",)
        else:
            keep = ()
        out = dict(base)
        for k in keep:
            if k in full:
                out[k] = full[k]
        if "held_out" in out and call.exclude:
            out["held_out"] = {n: [c for c in cases if c.get("id") not in set(call.exclude.get(n, ()))]
                               for n, cases in out["held_out"].items()}
        if function == "evaluate" and call.result_set is not None:
            out["result_set"] = call.result_set
        return out

    def _context(self, world: World, call: Call, *, request=None) -> dict:
        settings = call.settings
        if call.mode == "final" and settings is None:
            settings = self.variant.final_evaluation.settings
        ctx = {
            "variant": self.merged_variant(), "task": self.task, "mode": call.mode,
            "settings": settings if call.mode == "final" else None,
            "log": _strip_log(call.log), "stage": call.stage,
            "overlap": call.overlap if call.mode == "final" else None,
            "repeats": self.variant.repeats, "noise_key": world.noise_key.hex(),
            "counts": dict(call.counts), "evaluation_seed": call.evaluation_seed,
        }
        if request is not None:
            ctx["request_key"] = self.canonical_request(request)
        if call.mode == "final" and call.files_dir is not None:
            ctx["files_dir"] = str(Path(call.files_dir).resolve())
        return wire.to_plain(ctx)

    def oracle(self, world: World, request, call: Call | None = None, *, state=None):
        """One `oracle` call. Returns `Report`, `Refusal`, `PendingReport` or `Fault`; never raises.

        `state` is the run's current hidden state (without reserved parts) for a world that changes; by default
        the world's stored state. In experiment mode `hidden` has no reserved parts; in final mode it has
        `held_out` (6.6).
        """
        call = call or Call()
        if "oracle" not in self.functions:
            return Fault("not_defined", "this sandbox has no `oracle`", "oracle")
        try:
            hidden = wire.hidden_to_plain(self._hidden_for(world, "oracle", call.mode, call, state))
            args = {"request": wire.to_plain(request), "hidden": hidden}
            ctx = self._context(world, call, request=request)
        except wire.WireError as e:
            return Fault("bad_return", f"the call's arguments are not JSON: {e}", "oracle")
        if call.mode == "final":
            channel, limit = "evaluation", _seconds(self.variant.final_evaluation.max_minutes, 10) * 60
        else:
            channel, limit = "sandbox", _seconds(self.variant.experiment.max_seconds, 60)
        out = self.backend.call(channel, "oracle", args, ctx, limit)
        kind = out.get("kind")
        if kind == "report":
            cost = out.get("cost")
            return Report(report=wire.restore(out["report"]),
                          cost=None if cost is None else Decimal(repr(cost)) if isinstance(cost, float)
                          else Decimal(cost),
                          hidden=wire.restore(out["hidden"]) if out.get("hidden") is not None else None,
                          draws=dict(out.get("draws") or {}) if call.mode == "experiment" else {})
        if kind == "refused":
            return Refusal(list(out.get("problems") or []))
        if kind == "pending":
            return PendingReport(out.get("reference"))
        return Fault(out.get("reason", "crashed"), out.get("detail", ""), "oracle")

    def evaluate(self, world: World, submission, call: Call | None = None):
        """One `evaluate` call (one evaluation seed). Returns `Evaluation` or `Fault`; never raises.

        Only computed results are expected; a judged result is never asked of `evaluate`, and a task whose
        every result is judged calls nothing.
        """
        call = call or Call(mode="final")
        if call.mode != "final":
            call = Call(**{**call.__dict__, "mode": "final"})
        computed = [r for r in self.variant.results if r.method == "computed"]
        if not computed:
            return Evaluation({})
        if "evaluate" not in self.functions:
            return Fault("not_defined", "this sandbox has no `evaluate`", "evaluate")
        scored_names = {n for n, f in self.variant.final_submission.fields.items() if f.scored}
        submission = flatten_by_stage(self.variant, submission)
        if isinstance(submission, dict) and self.variant.final_submission.fields:
            submission = {k: v for k, v in submission.items() if k in scored_names}
            # With stages the answer is keyed by stage name, each holding its own fields (8.6 rule 7); a stage
            # that was never locked is absent.
            submission = nest_by_stage(self.variant, submission)
        hidden = self._hidden_for(world, "evaluate", "final", call)
        try:
            args = {"hidden": wire.hidden_to_plain(hidden), "submission": wire.to_plain(submission)}
            ctx = self._context(world, call)
        except wire.WireError as e:
            return Fault("bad_return", f"the call's arguments are not JSON: {e}", "evaluate")
        limit = _seconds(self.variant.final_evaluation.max_minutes, 10) * 60
        out = self.backend.call("evaluation", "evaluate", args, ctx, limit)
        if out.get("kind") != "return":
            return Fault(out.get("reason", "crashed"), out.get("detail", ""), "evaluate")
        returned = out["value"]["results"]
        problems = list(out["value"].get("problems") or [])
        declared = {r.name for r in computed}
        undeclared = sorted(set(returned) - declared)
        results = {}
        for r in computed:
            if undeclared:
                results[r.name] = result_value({"status": "evaluation_error",
                                                "reason": "`evaluate` returned undeclared names: "
                                                + ", ".join(undeclared)})
            elif r.name not in returned:
                results[r.name] = result_value({
                    "status": "evaluation_error",
                    "reason": f"`evaluate` left it out: it returned no value for the declared result `{r.name}`. "
                              "`evaluate` returns a value for every declared computed result"})
            else:
                value = dict(returned[r.name])
                over = r.over if isinstance(r.over, str) else None
                if value.get("status") == "scored" and value.get("n") is None and value.get("of") is None \
                        and over in (hidden.get("held_out") or {}):
                    value["of"] = value["n"] = len(hidden["held_out"][over])
                results[r.name] = result_value(value)
        if undeclared:
            problems.append("undeclared result names: " + ", ".join(undeclared))
        return Evaluation(results, out["value"].get("per_case"), tuple(problems))

    def cost(self, request, public: dict):
        """The quote: `cost(request, public)`, or `experiment.price` when `public.py` has no `cost`."""
        if "cost" not in self.functions:
            price = self.variant.experiment.price
            return Quote(price if price is not None else Decimal(1), "price")
        out = self._public_call("cost", {"request": request, "public": public})
        if isinstance(out, (Fault, Problems)):
            return out
        value = out
        if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
            return Fault("bad_return", "`cost` returned something other than a number", "cost")
        if isinstance(value, float):
            if value != value or value in (float("inf"), float("-inf")):
                return Fault("bad_return", "`cost` returned a number that is not finite", "cost")
            # A float price is rounded to COST_DECIMALS places, so 0.1 * 3 quotes 0.3, not 0.30000000000000004,
            # and prices that add up to the budget fit it (code review, 2026-12-01).
            price = Decimal(f"{value:.{COST_DECIMALS}f}")
            price = price.quantize(Decimal(1)) if price == price.to_integral_value() else price.normalize()
        else:
            price = Decimal(value)
        if not price.is_finite():
            return Fault("bad_return", "`cost` returned a number that is not finite", "cost")
        if price < 0:
            return Fault("bad_return", "`cost` returned a negative price", "cost")
        return Quote(price, "cost")

    def validate_request(self, request, public: dict, history=(), notes=None):
        """The public rules of step 6 (7.5): the replay kit's own rules, then `validate_request`."""
        problems = []
        if self.kit is not None:
            problems += self.kit.validate_request(request, list(history))
        if "validate_request" in self.functions:
            args = {"request": request, "public": public, "history": list(history)}
            if notes is not None:
                args["notes"] = notes
            out = self._public_call("validate_request", args)
            if isinstance(out, Fault):
                return out
            problems += out.problems if isinstance(out, Problems) else list(out)
        return Problems(problems)

    def validate_submission(self, submission, public: dict, history=()):
        if "validate_submission" not in self.functions:
            return Problems([])
        out = self._public_call("validate_submission", {"submission": submission, "public": public,
                                                        "history": list(history)})
        if isinstance(out, Fault):
            return out
        return out if isinstance(out, Problems) else Problems(list(out))

    def validate_prediction(self, request, prediction, public: dict):
        """`validate_prediction(request, prediction, public)` on one prediction of a program answer (8.7), when a
        prediction's shape depends on its request. `prediction` is plain JSON: the caller replaces each numpy
        array with `{"shape": [...], "dtype": "float64"}` first. `Problems` (empty when not defined) or `Fault`."""
        if "validate_prediction" not in self.functions:
            return Problems([])
        out = self._public_call("validate_prediction", {"request": request, "prediction": prediction,
                                                        "public": public})
        if isinstance(out, Fault):
            return out
        return out if isinstance(out, Problems) else Problems(list(out))

    def _public_call(self, function, args):
        try:
            plain = wire.to_plain(args)
        except wire.WireError as e:
            return Fault("bad_return", f"the call's arguments are not JSON: {e}", function)
        out = self.backend.call("public", function, plain, {}, PUBLIC_LIMIT_SECONDS)
        kind = out.get("kind")
        if kind == "invalid_input":
            return Problems([out.get("message", "")])
        if kind != "return":
            return Fault(out.get("reason", "crashed"), out.get("detail", ""), function)
        return out["value"]

    def close(self) -> None:
        self.backend.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def open_runtime(folder, task="default", variant="default", backend="inline", **options) -> Runtime:
    """Open creator code for one sandbox folder, task and variant. `backend`: `inline`, `worker` or `docker`.

    Options: `store` (a folder or a `WorldStore`; default in memory), `host_secret` (bytes; keys the worlds'
    noise), `image_digest`, and backend options (`no_fork` for `worker`, `image` for `docker`, and `gpus` for
    both: `all`, `1` or `device=0`, which runs the calls that hold the model inside the worker's own process).
    """
    return Runtime(folder, task, variant, backend, **options)
