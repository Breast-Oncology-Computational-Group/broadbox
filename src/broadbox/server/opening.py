"""Opening a run, and reopening one after a restart (contract 7.5, 11.2, 11.4)."""

from __future__ import annotations

import dataclasses
import json
import os
import secrets
from pathlib import Path

from broadbox.runtime import Runtime, RuntimeOpenError, World, WorldError, open_runtime
from broadbox.text import RunLimits

from . import recording
from . import submission as answers
from .clock import SystemClock, stamp
from .lock import RunLock
from .platform import EVALUATION_SECRET_FILE, FAULT_LIMIT, SLOW_REPLY_SECONDS
from .server import BoxServer, new_run_id
from .store import SCHEMA_VERSION, Store, dtext, dumps

DATABASE = "box.sqlite"
SECRET_FROM_HOST = "host"                       # the caller gave the host's seed secret
SECRET_GENERATED = "generated_for_this_run"     # none was given: a random one, kept under `host/`
PURPOSES = ("standard", "validation_no_experiments", "validation_full_budget", "pilot", "creator_local", "trial",
            "day2_team", "public_gateway")


class RunOpenError(RuntimeError):
    """A run that cannot start or be reopened. `problems` holds the sandbox's problems, when those are why."""

    def __init__(self, message, problems=()):
        super().__init__(message)
        self.problems = list(problems)


def _runtime(sandbox, task, variant, backend, store, host_secret, run_dir, gpus=None, image=None):
    if isinstance(sandbox, Runtime):
        return sandbox, False
    options = {"gpus": gpus} if gpus and backend != "inline" else {}
    if image and backend == "docker":
        options["image"] = image
    try:
        rt = open_runtime(sandbox, task, variant, backend,
                          store=store if store is not None else Path(run_dir) / "host" / "worlds",
                          host_secret=host_secret, **options)
    except RuntimeOpenError as e:
        raise RunOpenError(str(e), e.problems) from None
    return rt, True


def _take_lock(run_dir, clock) -> RunLock:
    """The run lock, or `RunOpenError` in plain words when another box server holds it."""
    lock = RunLock(run_dir)
    if not lock.acquire(stamp(clock.now())):
        who = lock.holder()
        by = f" (process {who['pid']} on {who.get('host')}, since {who.get('since')})" if who.get("pid") else ""
        raise RunOpenError(f"Another box server is serving the run in `{run_dir}`{by}. A run has one live box "
                           "server at a time, so that two of them can never charge the same budget. Stop that one "
                           "first, then try again.")
    return lock


def _new_secret(run_dir) -> bytes:
    """A random secret for this run's evaluation seeds, kept only under `host/` (10.7)."""
    secret = secrets.token_bytes(32)
    path = Path(run_dir) / "host" / EVALUATION_SECRET_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(secret.hex() + "\n", encoding="ascii")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return secret


def _stored_secret(run_dir) -> bytes | None:
    try:
        return bytes.fromhex((Path(run_dir) / "host" / EVALUATION_SECRET_FILE).read_text(encoding="ascii").strip())
    except (OSError, ValueError):
        return None


def _check_sandbox(rt) -> None:
    if rt.problems:
        raise RunOpenError("The sandbox has problems, so no run starts on it: "
                           + " ".join(p.message for p in rt.problems[:5]), rt.problems)
    variant = rt.variant
    for name, f in variant.final_submission.fields.items():
        if f.type not in answers.BUILT_TYPES:
            raise RunOpenError(f"The final-submission field `{name}` has the type `{f.type}`, which this version "
                               "does not build.")
    if variant.budget is None:
        raise RunOpenError("The variant sets no `budget`.")
    if variant.budget > 0 and "oracle" not in rt.functions:
        raise RunOpenError("The variant has an experiment budget and the sandbox has no `oracle`.")


def open_run(sandbox, *, run_dir, task: str = "default", variant: str = "default", world: World | None = None,
             seed: int | None = None, lab_dir=None, limits: RunLimits | None = None, clock=None,
             backend: str = "worker", store=None, host_secret: bytes | None = None, purpose: str = "creator_local",
             opening_message=None, identity: dict | None = None, fault_limit: int | None = FAULT_LIMIT,
             scoring_version=1, run_id: str | None = None, world_set: str | None = None,
             source: str = "local", executor: str | None = None, executor_image: str | None = None,
             allow_local_executor: bool = False, reply_seconds: float | None = SLOW_REPLY_SECONDS,
             gpus: str | None = None) -> BoxServer:
    """Start one run and return its box server.

    - `sandbox`: a sandbox folder, or an open `Runtime` (then `task`, `variant`, `backend`, `store` and
      `host_secret` are the runtime's own, and the caller closes it).
    - `world`, or `seed`: the stored world to play, or the seed of one to build or find in the runtime's store.
      A sandbox with one fixed world takes neither.
    - `run_dir`: an empty folder for this run. `lab_dir`: the folder the runner mounts read-only at `lab/` in
      the agent's working directory (default `<run_dir>/lab`).
    - `limits`: the six values of contract 12.5 (`broadbox.text.RunLimits`). `run_minutes` is the run's
      wall-clock limit; without one, `time.left_min` is `null` and the run never ends on time.
    - `clock`: an object with `now()`; default the system clock.
    - `purpose`: the run record's `purpose` (11.4). On `creator_local` the agent is shown every result after the
      lock (9.7).
    - `opening_message`: a `broadbox.text.OpeningMessage`; its two digests go into the run record.
    - `identity`: the runner's own groups of the run record (`agent`, `launched_by`, ...).
    - `fault_limit`: sandbox faults in a row that end the run with `sandbox_error`; None for no limit.
    - `host_secret`: the host's seed secret, from which the evaluation seeds are derived (10.7). Without one
      (and with none on the runtime) the run draws its own at random and keeps it in `host/evaluation.secret`,
      so no agent can work out the seeds in advance; the records say which, never the value.
    - `executor`, `executor_image`: where a program answer runs (8.7): `docker` (a fresh container per request,
      in `executor_image` or the default executor image) or `local` (a plain process, no isolation; only for
      `purpose: creator_local`). Default: `docker` with the `docker` backend, else `local`.
    - `allow_local_executor`: for `broadbox check` only. It opens its probe runs with other purposes
      (`standard`, to see what a real run shows) and runs the `local` executor in quick mode, so it skips the
      rule above. Never set it for a run an agent plays.
    - `reply_seconds`: how long a `run_experiment` call waits for its report before it replies `state: running`
      and the measurement goes on (7.5; 30 seconds). None makes every call wait for its report, as `broadbox
      check` does.
    - `gpus`: the GPUs the sandbox's code may use (`all`, `1`, `device=0`), for the `worker` and `docker`
      backends; recorded in the run record. Ignored when `sandbox` is an open `Runtime` (open it with `gpus`).

    The returned box server holds the run lock until `shutdown()`: a run has exactly one live box server.
    Raises `RunOpenError` when another one is serving this run folder.
    """
    if purpose not in PURPOSES:
        raise ValueError(f"`{purpose}` is not a run purpose; use one of: " + ", ".join(PURPOSES))
    run_dir = Path(run_dir)
    database = run_dir / "host" / DATABASE
    clock = clock or SystemClock()
    lock = _take_lock(run_dir, clock)
    rt, owned, db = None, False, None
    try:
        if database.exists():
            raise RunOpenError(f"`{run_dir}` already holds a run; use `reopen_run`.")
        rt, owned = _runtime(sandbox, task, variant, backend, store, host_secret, run_dir, gpus)
        _check_sandbox(rt)
        if world is None:
            try:
                world = rt.build_world(seed, source=source, world_set=world_set)
            except (WorldError, ValueError) as e:
                raise RunOpenError(f"The world could not be built: {e}") from None
        try:
            # The run-start lookup of 11.2: the stored hidden state still matches its digest, and every
            # declared held-out set was committed with the world record, before this run.
            world = rt.load_world(world.world_id)
        except WorldError as e:
            raise RunOpenError(f"The world failed the run-start lookup: {e}") from None
        if world.record.get("source") == "official" and world.record.get("status") != "active":
            raise RunOpenError("An official run starts only on an active world.")
        for name in answers.declared_lists(rt.variant):
            if not isinstance(world.public.get(name), list):
                raise RunOpenError(f"A final-submission field points at `public:{name}`, and this world's public "
                                   "description has no list of that name.")
        started = stamp(clock.now())
        if not world.record.get("first_run_at"):
            world.record["first_run_at"] = started
            rt.store.save(world)
        lab_dir = Path(lab_dir) if lab_dir is not None else run_dir / "lab"
        limit_values = dataclasses.asdict(limits or RunLimits())
        opening = None
        if opening_message is not None:
            opening = {"instructions_digest": opening_message.instructions_digest,
                       "opening_message_digest": opening_message.opening_message_digest,
                       "run_rules_version": opening_message.run_rules_version}
        executor_kind = None
        if rt.variant.final_submission.program_fields:
            from . import programs

            executor_kind = executor or programs.default_kind(rt.backend.name)
            if executor_kind not in programs.EXECUTOR_KINDS:
                raise ValueError(f"unknown executor {executor_kind!r}: use local or docker")
            if not allow_local_executor:
                try:
                    programs.check_allowed(executor_kind, purpose)
                except programs.ExecutorRefused as e:
                    raise RunOpenError(str(e)) from None
        secret = host_secret if host_secret is not None else rt.host_secret
        secret_source = SECRET_FROM_HOST
        if secret is None:
            # No host secret: evaluation seeds must still be unknown to the agent, so this run gets its own.
            secret, secret_source = _new_secret(run_dir), SECRET_GENERATED
        settings = {"sandbox_dir": str(rt.folder), "backend": rt.backend.name, "lab_dir": str(lab_dir),
                    "limits": limit_values, "purpose": purpose, "fault_limit": fault_limit,
                    "scoring_version": scoring_version, "opening": opening, "identity": identity or {},
                    "evaluation_secret": secret_source, "executor": executor_kind, "executor_image": executor_image,
                    "reply_seconds": reply_seconds, "gpus": getattr(rt.backend, "gpus", None),
                    "image": getattr(rt.backend, "image", None)}
        db = Store(database)
        with db.tx() as conn:
            conn.execute(
                "INSERT INTO run (id, schema_version, run_id, world_id, task, variant, config_digest, settings, "
                "budget, started_at) VALUES (1,?,?,?,?,?,?,?,?,?)",
                (SCHEMA_VERSION, run_id or new_run_id(), world.world_id, rt.task, rt.variant.name,
                 rt.variant.config_digest, dumps(settings), dtext(rt.variant.budget), started))
        server = BoxServer(runtime=rt, world=world, store=db, lab_dir=lab_dir, run_dir=run_dir, clock=clock,
                           owns_runtime=owned, host_secret=secret, lock=lock)
        server._sync_lab()
        recording.write_configuration(server)
        server.write_records()
        server.publish_state()
        return server
    except BaseException:
        if db is not None:
            db.close()
        lock.release()
        if owned:
            rt.close()
        raise


def reopen_run(run_dir, sandbox=None, *, clock=None, backend: str | None = None, store=None,
               host_secret: bytes | None = None) -> BoxServer:
    """Open the box server of a run that already exists in `run_dir`, as after a restart.

    Raises `RunOpenError` when another box server is still serving the run: a run has exactly one live box
    server, and this one holds the run lock until `shutdown()`. Under that lock, a log row still `running` is
    one whose box server stopped between the two writes: it is marked `abandoned` and its reservation is
    released (7.5). Nothing was charged for it and no result was sent. The lab folder and
    the records are written again from the database. `sandbox` is the sandbox folder or an open `Runtime`;
    by default the folder the run was opened on. The world comes from the store by its id, so the store must
    be the one the run started with (by default `<run_dir>/host/worlds`).
    """
    run_dir = Path(run_dir)
    database = run_dir / "host" / DATABASE
    if not database.is_file():
        raise RunOpenError(f"`{run_dir}` holds no run.")
    clock = clock or SystemClock()
    lock = _take_lock(run_dir, clock)
    rt, owned, db = None, False, None
    try:
        db = Store(database)
        row = db.run()
        if row is None:
            raise RunOpenError(f"`{run_dir}` holds a database with no run in it.")
        settings = json.loads(row["settings"])
        rt, owned = _runtime(sandbox if sandbox is not None else settings["sandbox_dir"], row["task"],
                             row["variant"], backend or settings.get("backend") or "worker", store, host_secret,
                             run_dir, settings.get("gpus"), settings.get("image"))
        if rt.variant.config_digest != row["config_digest"]:
            raise RunOpenError("The sandbox's effective configuration changed since this run started, so the run "
                               "cannot continue on it.")
        try:
            world = rt.load_world(row["world_id"])
        except WorldError as e:
            raise RunOpenError(f"The run's world could not be loaded: {e}") from None
        secret = host_secret if host_secret is not None else rt.host_secret
        if secret is None:
            secret = _stored_secret(run_dir)
            if secret is None and settings.get("evaluation_secret") == SECRET_FROM_HOST:
                raise RunOpenError("This run was opened with a host secret. Give the same `host_secret` to reopen "
                                   "it, so its evaluation uses the seeds it was promised.")
            if secret is None:
                raise RunOpenError(f"The run's evaluation secret is missing from `{run_dir / 'host'}`, so its "
                                   "evaluation seeds cannot be derived.")
        server = BoxServer(runtime=rt, world=world, store=db, lab_dir=settings["lab_dir"], run_dir=run_dir,
                           clock=clock, owns_runtime=owned, host_secret=secret, lock=lock)
        # Only here, under the run lock and before any call, is a `running` row known to be stale (7.5).
        server.recover()
        return server
    except BaseException:
        if db is not None:
            db.close()
        lock.release()
        if owned:
            rt.close()
        raise
