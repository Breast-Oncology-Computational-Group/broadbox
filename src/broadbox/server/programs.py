"""Program answers in the box server (contract 8.7): the run check before the lock, and phase 1 after the run
(predict where the truth is absent, then freeze). Phase 2, `evaluate` on the frozen predictions, is in
`evaluation.py`.

What the program receives as keyword arguments: the fields of one request, the field's fixed `arguments`, and,
when the field names a `seed_argument`, a whole number below 2**31 (numpy's legacy `np.random.seed` and
scikit-learn refuse larger seeds). Run-check seeds are fixed and public; scoring seeds come from the run's
evaluation secret and the case id, so the same case and run give the same call.

Everything about a hidden case stays on the host: the frozen predictions, their statuses and any error output
are written under the run folder's `host/`; only counts by status and a fingerprint reach the evaluation record.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from broadbox.config import canonical_json, digest
from broadbox.executor import Job, Outcome, Policy
from broadbox.executor.core import MARK
from broadbox.runtime import Fault
from broadbox.text import results as words
from broadbox.text import schema_problems

from . import lab as labfiles
from .clock import stamp
from .collect import materialize
from .envelope import plain

SEED_BITS = 31
EXECUTOR_KINDS = ("local", "docker")
UNISOLATED_PURPOSES = ("creator_local",)


class ExecutorRefused(RuntimeError):
    """The run asked for an executor this host may not use for it."""


def make_executor(kind: str, policy: Policy, image: str | None = None):
    if kind == "docker":
        from broadbox.executor.docker import DockerExecutor

        return DockerExecutor(policy, image=image)
    if kind == "local":
        from broadbox.executor.local import LocalExecutor

        return LocalExecutor(policy)
    raise ValueError(f"unknown executor {kind!r}: use local or docker")


def default_kind(backend: str) -> str:
    """The executor that matches a runtime backend: a container with the `docker` backend, else a local
    process."""
    return "docker" if backend == "docker" else "local"


def check_allowed(kind: str, purpose: str) -> None:
    """The `local` executor has no isolation: the program could read the hidden truths on this computer. It is
    allowed for `check` and for a creator's own runs only."""
    if kind == "local" and purpose not in UNISOLATED_PURPOSES:
        raise ExecutorRefused(f"A program answer on a run with purpose `{purpose}` needs the `docker` executor: "
                              "the `local` executor runs the program without isolation and is only for a "
                              "creator's own runs and `check`.")


def run_check_seed(index: int) -> int:
    h = hashlib.sha256(canonical_json(["run_check", index]).encode()).digest()
    return int.from_bytes(h[:8], "big") & ((1 << SEED_BITS) - 1)


def case_seed(secret: bytes, world_set: str, scoring_version, case_id: str) -> int:
    mac = hmac.new(secret, canonical_json(["program", world_set, scoring_version, case_id]).encode(), hashlib.sha256)
    return int.from_bytes(mac.digest()[:8], "big") & ((1 << SEED_BITS) - 1)


def kwargs_for(f, request: dict, seed: int) -> dict:
    out = dict(request)
    out.update(plain(f.declaration.get("arguments") or {}))
    if f.declaration.get("seed_argument"):
        out[f.declaration["seed_argument"]] = seed
    return plain(out)


# --- the checks of one prediction -----------------------------------------------------------------------------

def _arrays_as(value, how):
    """`value` with each array replaced: `"empty"` by [] (for the schema check), `"descriptor"` by
    {"shape", "dtype"} (for `validate_prediction`). Returns (value, paths of the arrays)."""
    paths: list = []

    def walk(v, path):
        if hasattr(v, "shape") and hasattr(v, "dtype"):
            paths.append(path)
            return [] if how == "empty" else {"shape": list(v.shape), "dtype": str(v.dtype)}
        if isinstance(v, dict):
            return {k: walk(x, path + (k,)) for k, x in v.items()}
        if isinstance(v, list):
            return [walk(x, path + (i,)) for i, x in enumerate(v)]
        return v

    return walk(value, ()), paths


def prediction_problems(server, f, request: dict, outcome: Outcome) -> list[str]:
    """Why a returned prediction is `invalid_output` (8.7 phase 1): it does not match the field's
    `prediction_schema` (by default the report format), or the sandbox's `validate_prediction` refuses it.
    A part returned as a numpy array is checked by BroadBox for numbers and finiteness; the schema does not look
    inside it, and `validate_prediction` receives its shape and dtype."""
    value = outcome.value()
    schema = f.declaration.get("prediction_schema") or server._report_schema
    problems: list[str] = []
    if schema:
        shown, paths = _arrays_as(value, "empty")
        problems += [f"{p['field']}: {p['rule']}"
                     for p in schema_problems(shown, schema, root="prediction", skip_paths=paths)]
    if not problems and hasattr(server.rt, "validate_prediction"):
        described, _ = _arrays_as(value, "descriptor")
        verdict = server.rt.validate_prediction(request, described, server._public)
        if isinstance(verdict, Fault):
            server._operator({"fault_id": verdict.fault_id, "tool": "executor", "function": verdict.function,
                              "reason": verdict.reason, "detail": verdict.detail})
            problems.append("`validate_prediction` failed; the prediction could not be checked")
        else:
            problems += [p if isinstance(p, str) else f"{p.get('field', '')}: {p.get('message', '')}"
                         for p in verdict.problems]
    return problems


def _judge(server, f, request, outcome: Outcome) -> Outcome:
    if outcome.ok:
        problems = prediction_problems(server, f, request, outcome)
        if problems:
            outcome.status, outcome.reason = "invalid_output", "the prediction does not match its format"
            outcome.error = "The prediction does not match its format: " + "; ".join(problems)[:1800]
            outcome.prediction, outcome.arrays = None, []
    return outcome


# --- what the program sees ------------------------------------------------------------------------------------

def stage_program(server, manifest: str, into: Path) -> Path:
    return materialize(server._files, manifest, into)


RUN_CHECK_VERSION = 2       # in the verdict's key: 2 since D34 (a seeded program must repeat itself), so a resumed
                             # run never reuses a verdict the older rule gave


def lab_snapshot(server) -> Path:
    """The lab folder rebuilt from the box server's own log (never the agent's copy, which it may have written
    to), once per log digest, readable by the container's user."""
    from .evaluation import _log_digest

    key = _log_digest(server).removeprefix("sha256:")[:16]
    folder = server.run_dir / "host" / "executor" / f"lab-{key}"
    if not folder.is_dir():
        tmp = folder.with_name(folder.name + f".{secrets.token_hex(4)}.part")
        server._write_lab(labfiles.LabFolder(tmp))
        for path in [tmp, *tmp.rglob("*")]:
            path.chmod(0o755 if path.is_dir() else 0o644)
        try:
            tmp.rename(folder)
        except OSError:
            shutil.rmtree(tmp, ignore_errors=True)
        # Only the snapshot of the current log is ever used again (the run check and phase 1 run in the queue,
        # one at a time), so older ones go: with files in reports, one snapshot per experiment would fill the disk.
        for old in folder.parent.glob("lab-*"):
            if old != folder and old.is_dir() and not old.name.endswith(".part"):
                shutil.rmtree(old, ignore_errors=True)
    return folder


def identity(server) -> dict:
    """Where the program runs: the executor's own description and the policy. The run check's verdict holds
    only for the same identity, and phase 1 refuses to run under another one."""
    out = dict(server._executor().describe())
    out["policy"] = server._executor().policy.to_dict()
    return out


# --- the run check ----------------------------------------------------------------------------------------------

@dataclass
class RunCheck:
    ok: bool
    notes: list = field(default_factory=list)
    problems: list = field(default_factory=list)
    record: dict = field(default_factory=dict)


def _mib_text(n) -> str:
    gib = 1024 * 1024 * 1024
    if n >= gib and n % gib == 0:
        return f"{n // gib:,} GiB"
    return f"{n / (1024 * 1024):,.0f} MiB"


def run_check(server, f, canonical_value: dict) -> RunCheck:
    """8.7, the run check: the candidate program on every example request under the scoring limits, and the
    first example once more with the same seed. Refused with `run_check_failed` when any example is not `ok`,
    and, when the field declares `seed_argument`, when the second call does not give the first one's output
    (decision 2026-11-26: the seed is how a program samples, so the same seed must give the same samples; a
    locked program run again, after a platform failure or on new cases, then gives the same predictions). A
    field without a seed only gets a note. The verdict is kept by the program's digest, the log's digest, the
    examples and the executor's identity."""
    from .evaluation import _log_digest

    examples = server.rt.example_requests()
    ident = identity(server)
    key = digest([RUN_CHECK_VERSION, canonical_value["manifest"], _log_digest(server), examples, ident])
    cache = server.run_dir / "host" / "executor" / "run_checks" / (key.removeprefix("sha256:") + ".json")
    if cache.is_file():
        record = json.loads(cache.read_text())
        return RunCheck(record["ok"], record["notes"], record["problems"], record)
    executor = server._executor()
    work = Path(tempfile.mkdtemp(prefix="broadbox-runcheck-"))
    try:
        program = stage_program(server, canonical_value["manifest"], work / "program")
        lab = lab_snapshot(server)
        runs = []
        for i, request in enumerate(examples):
            job = Job(program=program, folder=f.folder_name, entry=f.declaration["entry"],
                      kwargs=kwargs_for(f, request, run_check_seed(i)), lab=lab)
            runs.append(_judge(server, f, request, executor.run(job)))
        again = None
        if examples and runs[0].ok:
            job = Job(program=program, folder=f.folder_name, entry=f.declaration["entry"],
                      kwargs=kwargs_for(f, examples[0], run_check_seed(0)), lab=lab)
            again = _judge(server, f, examples[0], executor.run(job))
    finally:
        shutil.rmtree(work, ignore_errors=True)
    platform = [i for i, o in enumerate(runs) if o.status == "executor_error"]
    if platform:
        server._operator({"tool": "run_check", "reason": "executor_error",
                          "detail": "\n---\n".join(o.detail or "" for o in runs if o.detail)[:8000]})
    problems = []
    for i, o in enumerate(runs):
        if o.ok:
            continue
        p = words.file_problem(f, words.program_rule(f"a program that answers example request {i + 1} within "
                                                     "the limits"), f"{o.status}: {o.reason or ''}".strip(": "))
        if o.status != "executor_error" and o.error:
            p["error"] = o.error[-2000:]
        problems.append(p)
    same = again is not None and again.ok and again.prediction == runs[0].prediction \
        and again.arrays == runs[0].arrays
    seeded = bool(f.declaration.get("seed_argument"))
    if seeded and not problems and again is not None and not same and again.status != "executor_error":
        seed = f.declaration["seed_argument"]
        p = words.file_problem(f, words.program_rule(f"a program that gives the same output for the same `{seed}`: "
                                                     f"draw every random number from a generator started from "
                                                     f"`{seed}`, such as numpy.random.default_rng({seed})"),
                               "example request 1, called again with the same seed, gave different output"
                               + ("" if again.ok else f" ({again.status})"))
        if again.error:
            p["error"] = again.error[-2000:]
        problems.append(p)
    ok = bool(runs) and not problems
    notes = []
    if ok:
        slowest = max(o.seconds or 0 for o in runs)
        peak = max((o.peak_rss_bytes or 0) for o in runs)
        notes.append(f"Run check passed on {len(runs)} example request{'s' if len(runs) != 1 else ''}. Slowest: "
                     f"{slowest:.1f} of {float(executor.policy.wall_seconds):g} seconds. Peak memory: "
                     f"{_mib_text(peak)} of {_mib_text(executor.policy.memory_bytes)}.")
        if again is not None:
            notes.append("The same seed gave the same output." if same else
                         "The same seed gave different output on example request 1; your score comes from one "
                         "run per hidden case.")
        if ident.get("isolation") == "none":
            notes.append("The program ran on this computer without isolation (the local executor).")
    elif not examples:
        problems.append(words.file_problem(f, words.program_rule("a program BroadBox can test on example "
                                                                  "requests"), "this sandbox has none"))
    record = {"ok": ok, "notes": notes, "problems": problems, "key": key, "executor": ident,
              "runs": [o.summary() for o in runs], "at": stamp(server._now())}
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(plain(record)), encoding="utf-8")
    return RunCheck(ok, notes, problems, record)


# --- phase 1: predict and freeze ------------------------------------------------------------------------------

def _keep(folder: Path, data: bytes, suffix: str) -> str:
    sha = hashlib.sha256(data).hexdigest()
    target = folder / f"{sha}{suffix}"
    if not target.exists():
        tmp = folder / f".{sha}{suffix}.{secrets.token_hex(4)}.part"
        tmp.write_bytes(data)
        tmp.chmod(0o444)
        tmp.replace(target)
    return sha


def _freeze_entry(folder: Path, case_id: str, outcome: Outcome) -> dict:
    entry = {"id": case_id, **outcome.summary()}
    if outcome.ok:
        entry["prediction"] = _keep(folder, outcome.prediction, ".json")
        entry["arrays"] = [_keep(folder, a, ".npy") for a in outcome.arrays]
    if outcome.error:
        entry["error"] = outcome.error[-2000:]
    if outcome.detail:
        entry["detail"] = outcome.detail[-4000:]
    return entry


def predictions_folder(server) -> Path:
    folder = server.run_dir / "host" / "predictions"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _sentinel(server, f, executor, lab) -> Outcome | None:
    """8.7: the sandbox's own example program on its first example request, before and after an evaluation. A
    failure makes the whole evaluation the platform's. None when the sandbox has no example program."""
    from broadbox.runtime.examples import example_path

    examples = server.rt.example_requests()
    source = Path(example_path(server.rt.folder, server.variant.name, f"submission/{f.folder_name}"))
    if not examples or not source.is_dir():
        return None
    work = Path(tempfile.mkdtemp(prefix="broadbox-sentinel-"))
    try:
        program = work / "program"
        shutil.copytree(source, program, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        for path in [program, *program.rglob("*")]:
            path.chmod(0o755 if path.is_dir() else 0o644)
        job = Job(program=program, folder=f.folder_name, entry=f.declaration["entry"],
                  kwargs=kwargs_for(f, examples[0], run_check_seed(0)), lab=lab)
        return _judge(server, f, examples[0], executor.run(job))
    finally:
        shutil.rmtree(work, ignore_errors=True)


def phase_one(server, f, canonical_value: dict, locked_identity: dict | None, *, retry: bool = False) -> dict:
    """Run the frozen program once per case input of the set it predicts, and write the freeze record (host
    only). Written once: a later call returns it, and with `retry=True` runs again only the requests that ended
    `executor_error`. Returns the freeze record."""
    folder = predictions_folder(server)
    record_path = folder / f"freeze-{canonical_value['manifest'].removeprefix('sha256:')[:24]}.json"
    existing = json.loads(record_path.read_text()) if record_path.is_file() else None
    if existing is not None and not (retry and existing["statuses"].get("executor_error")):
        return existing
    set_name = f.declaration["predicts"]
    held = server.rt.held_out(server.world)[set_name]
    inputs = [(c["id"], c["input"]) for c in held.cases]
    ident = identity(server)
    entries: dict = {e["id"]: e for e in (existing or {}).get("entries", [])}
    platform_reason = None
    if locked_identity is not None and _comparable(locked_identity) != _comparable(ident):
        platform_reason = "the executor differs from the one that ran the check before the lock"
    executor = server._executor()
    lab = lab_snapshot(server)
    sentinels = {}
    if platform_reason is None:
        before = _sentinel(server, f, executor, lab)
        sentinels["before"] = before.summary() if before else None
        if before is not None and not before.ok:
            platform_reason = "the sandbox's example program failed in the executor before scoring"
    work = Path(tempfile.mkdtemp(prefix="broadbox-predict-"))
    settings = server._settings
    try:
        program = stage_program(server, canonical_value["manifest"], work / "program")
        for case_id, request in inputs:
            old = entries.get(case_id)
            if old is not None and old["status"] != "executor_error":
                continue
            if platform_reason is not None:
                entries[case_id] = {"id": case_id, "status": "executor_error", "reason": platform_reason,
                                    "attempts": 0}
                continue
            seed = case_seed(server._host_secret, server.world.record["world_set"], settings["scoring_version"],
                             case_id)
            job = Job(program=program, folder=f.folder_name, entry=f.declaration["entry"],
                      kwargs=kwargs_for(f, request, seed), lab=lab)
            entries[case_id] = _freeze_entry(folder, case_id, _judge(server, f, request, executor.run(job)))
    finally:
        shutil.rmtree(work, ignore_errors=True)
    if platform_reason is None:
        after = _sentinel(server, f, executor, lab)
        sentinels["after"] = after.summary() if after else None
        if after is not None and not after.ok:
            for case_id, _ in inputs:
                if entries[case_id]["status"] != "ok":
                    entries[case_id] = {"id": case_id, "status": "executor_error", "attempts": 0,
                                        "reason": "the sandbox's example program failed in the executor after "
                                                  "scoring"}
    ordered = [entries[case_id] for case_id, _ in inputs]
    statuses: dict = {}
    for e in ordered:
        statuses[e["status"]] = statuses.get(e["status"], 0) + 1
    frozen = [[e["id"], e["status"], e.get("prediction"), e.get("arrays", [])] for e in ordered]
    record = {"frozen_at": stamp(server._now()), "field": f.name, "set": set_name, "requests": len(ordered),
              "statuses": statuses, "program": canonical_value["manifest"],
              "predictions_digest": digest(frozen), "executor": ident, "sentinel": sentinels,
              "entries": ordered, "supersedes": existing["frozen_at"] if existing else None}
    tmp = record_path.with_name(record_path.name + ".part")
    tmp.write_text(json.dumps(plain(record)), encoding="utf-8")
    tmp.replace(record_path)
    return record


def _comparable(ident: dict) -> dict:
    return {k: ident.get(k) for k in ("backend", "isolation", "image_id", "architecture", "python", "policy")}


def submission_value(server, record: dict):
    """What `evaluate` receives for the program field (8.7 phase 2): the cases in set order, each with its id and
    status and, when `ok`, the frozen prediction, its numpy arrays as read-only arrays from the frozen files."""
    from broadbox.runtime.wire import ArrayFile

    folder = predictions_folder(server)
    out = []
    for e in record["entries"]:
        item = {"id": e["id"], "status": e["status"]}
        if e["status"] == "ok":
            arrays = [ArrayFile(f"{sha}.npy") for sha in e.get("arrays", [])]
            data = json.loads((folder / f"{e['prediction']}.json").read_text(encoding="utf-8"))
            item["prediction"] = _with_arrays(data, arrays)
        out.append(item)
    return out


def _with_arrays(value, arrays):
    if isinstance(value, dict):
        if set(value) == {MARK} and isinstance(value[MARK], int) and 0 <= value[MARK] < len(arrays):
            return arrays[value[MARK]]
        return {k: _with_arrays(v, arrays) for k, v in value.items()}
    if isinstance(value, list):
        return [_with_arrays(v, arrays) for v in value]
    return value


def evaluation_summary(server, record: dict) -> dict:
    """What the evaluation record may hold of phase 1: counts by status, a fingerprint, where it ran."""
    ex = record["executor"]
    return {"field": record["field"], "set": record["set"], "requests": record["requests"],
            "statuses": record["statuses"], "frozen_at": record["frozen_at"],
            "predictions_fingerprint": "fp:" + hmac.new(server._host_secret, record["predictions_digest"].encode(),
                                                        hashlib.sha256).hexdigest(),
            "executor": {k: ex.get(k) for k in ("backend", "isolation", "image_id", "architecture")}}

