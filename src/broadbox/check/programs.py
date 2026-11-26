"""Program answers in `check` (contract 8.7): test B11, and scoring a program answer.

A program answer has no predictions until the box server's executor has run it on the cases of the set it
predicts (phase 1), so it cannot be scored in memory like other answers. `program_run` hands an answer in on a
probe run as an agent would (`check_submission`, which runs the run check, then `submit` and `evaluate`) and keeps
what came back on the check world, so the baseline tables (`scoring.Scorer`, through `predictions_for`) and B11
share one run of each program. The scorer then calls `evaluate` itself on the frozen predictions (phase 2).

B11's parts:

| Part | What | Mode |
|---|---|---|
| `time_allowed` | (example requests + 1) times `executor.wall_seconds` is at most `program.run_check_seconds` | both |
| `example_is_case` | no example request equals, as canonical JSON, the input of a case of the predicted set | both |
| `largest_example` | the largest example request is not smaller than the largest case input (a flag) | both |
| `example_program` | the example program passes the run check, and a two-phase evaluation answers every case | both |
| `planted_status` | BroadBox's planted programs that crash, sleep and return the wrong form end `runtime_error`, `timeout` and `invalid_output` in the run check (the sleeper with the wall-clock limit lowered to `PLANTED_WALL_SECONDS`) | both |
| `prediction_checks` | a flag when the planted wrong prediction passes, so nothing checks a prediction's form | both |
| `memory_limit` | a planted program that allocates past `executor.memory_gib` ends `resource_limit` | Docker only |
| `isolation` | a planted program finds no `/sandbox`, no private file, no route out, and nothing mounted but the program, `lab/` and the call | Docker only |

The planted programs run on the first check world only: they test the executor, which is the same on every
world.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from broadbox.config import canonical_json
from broadbox.runtime import Fault
from broadbox.server.envelope import plain
from broadbox.text import schema_problems

from .context import SUBMISSION_FILES, CheckWorld, Run, VariantRun
from .scoring import Predictions, frozen_predictions

PLANTED_WALL_SECONDS = 1       # the wall-clock limit the sleeping planted program runs under, to keep `check` fast
PLANTED = "a program planted by `broadbox check`"
WRONG_FORM = "a prediction of the wrong form"
DOCKER_ONLY = ("runs only in the `docker` executor of full mode (`broadbox check --full`, which needs Docker); "
               "here a program runs as a plain process on this computer")
# Docker mounts these itself in every container: the kernel's file systems, the three files of the container's
# own network names, and the `--init` program (`/usr/sbin/docker-init` on Docker Engine 29.2.1, spark06,
# 2026-11-24). Anything else mounted is the executor's own choice.
DOCKER_MOUNTS = ("/", "/etc/hosts", "/etc/hostname", "/etc/resolv.conf", "/sbin/docker-init", "/usr/sbin/docker-init")
KERNEL_MOUNTS = ("/proc", "/sys", "/dev")


# --- scoring a program answer through the box server ---------------------------------------------------------------

@dataclass
class ProgramRun:
    """One answer with a program, handed in on a probe run: what `check_submission` and `submit` returned, the
    evaluation record, and the frozen predictions; or why it was not scored."""

    checked: dict | None = None
    submitted: dict | None = None
    record: dict | None = None
    predictions: Predictions | None = None
    problem: str | None = None


def folder_digest(path) -> str:
    """The content of a program folder: each file's path and bytes, compiled Python left out."""
    root = Path(path)
    h = hashlib.sha256()
    for p in sorted(root.rglob("*")):
        if "__pycache__" in p.parts or p.suffix == ".pyc" or not p.is_file():
            continue
        h.update(p.relative_to(root).as_posix().encode("utf-8") + b"\0")
        h.update(hashlib.sha256(p.read_bytes()).digest())
    return h.hexdigest()


def executor_failed(out: dict) -> bool:
    """A `server_fault` that is the executor's (8.7), not the sandbox's: the box server words the two apart."""
    from broadbox.text import results as words

    marker = words.executor_fault_message("").split("Fault id")[0]
    return out.get("code") == "server_fault" and str(out.get("message") or "").startswith(marker)


def _program_folder(value) -> Path | None:
    if isinstance(value, (str, Path)) and Path(value).is_dir():
        return Path(value)
    return None


def answer_key(vr: VariantRun, answer: dict) -> str:
    programs = vr.variant.final_submission.program_fields
    parts = {}
    for name, value in answer.items():
        if name in programs:
            folder = _program_folder(value)
            parts[name] = {"program": folder_digest(folder) if folder is not None else None}
        else:
            parts[name] = plain(value)
    return canonical_json(parts)


def program_run(run: Run, vr: VariantRun, cw: CheckWorld, answer: dict) -> ProgramRun:
    """Hand `answer` in on a probe run and evaluate it, once per check world and answer."""
    from .functional import probe, tool

    key = answer_key(vr, answer)
    if key in cw.program_runs:
        return cw.program_runs[key]
    out = ProgramRun()
    server = probe(run, vr, cw)
    try:
        out.checked = tool(server, "check_submission", {"answer": answer})
        if not out.checked.get("ok"):
            out.problem = f"the box server refused it with `{out.checked.get('code')}`"
        else:
            out.submitted = tool(server, "submit", {"answer": answer})
            if not out.submitted.get("locked"):
                out.problem = f"`submit` did not lock it (`{out.submitted.get('code')}`)"
            else:
                out.record = server.evaluate(sample=vr.wet and vr.result_set is not None)
                out.predictions = frozen_predictions(server)
    finally:
        server.shutdown()
    cw.program_runs[key] = out
    return out


def predictions_for(run: Run, vr: VariantRun, cw: CheckWorld, answer: dict) -> Predictions | str:
    """The frozen predictions of an answer's programs on this check world, or why there are none."""
    for name in vr.variant.final_submission.program_fields:
        value = answer.get(name)
        if isinstance(value, dict):
            return f"the program of `{name}` was locked in another run and is not at hand to run again here"
        if value is not None and _program_folder(value) is None:
            return f"the folder of the program `{name}` is not at hand"
    found = program_run(run, vr, cw, answer)
    return found.predictions if found.predictions is not None else (found.problem or "it was not scored")


# --- B11 ---------------------------------------------------------------------------------------------------------

def example_program_fix(vr: VariantRun, f) -> str:
    """What to write where an example program is missing: the folder, the entry file and its function."""
    entry_file, _, function = (f.declaration.get("entry") or "").partition(":")
    rel = vr.examples.path(f"{SUBMISSION_FILES}/{f.folder_name}")
    extra = [f"`{k}`" for k in (f.declaration.get("arguments") or {})]
    if f.declaration.get("seed_argument"):
        extra.append(f"`{f.declaration['seed_argument']}`")
    takes = "the fields of one request as keyword arguments"
    if extra:
        takes += ", and " + " and ".join(", ".join(extra).rsplit(", ", 1))
    return (f"Write the example program in `{rel}/`: a file `{entry_file}` at its top that defines `{function}`, "
            f"which takes {takes}, and returns one prediction in the form the field declares. `check` never writes "
            "a program.")


def program_tests(run: Run, vr: VariantRun) -> None:
    rec, where = run.rec, run.where(vr)
    fields = vr.variant.final_submission.program_fields
    if not fields:
        rec.skipped("B11", "the answer has no `program` field", **where)
        return
    for f in fields.values():
        _time_allowed(run, vr, f)
        _examples_and_cases(run, vr, f)
        _example_program(run, vr, f)
        _planted(run, vr, f)
        _contained(run, vr, f)


def _time_allowed(run: Run, vr: VariantRun, f) -> None:
    rec, where = run.rec, run.where(vr)
    n = len(vr.examples.requests)
    wall = float(vr.variant.executor.wall_seconds)
    limit = float(run.policy.threshold("program.run_check_seconds"))
    seconds = (n + 1) * wall
    measured = {"example_requests": n, "wall_seconds": wall, "seconds": seconds, "limit": limit}
    if seconds > limit:
        rec.fail("B11", f"The run check of `{f.name}` runs the agent's program on each of the {n} example requests, "
                 f"and on the first once more to see that the same seed gives the same output: {n + 1} runs of up "
                 f"to {wall:g} seconds each (`executor.wall_seconds`), {seconds:g} seconds in all. The agent waits "
                 f"for the run check in one call, which may take at most {limit:g} seconds.",
                 f"Keep fewer example requests, or lower `executor.wall_seconds`, so that (example requests + 1) "
                 f"times `wall_seconds` is at most {limit:g} seconds.", part="time_allowed",
                 where=f"{vr.examples.path('request.json')}; sandbox.json: executor.wall_seconds", measured=measured,
                 **where)
    else:
        rec.passed("B11", part="time_allowed", measured=measured, **where)


def _canonical(vr: VariantRun, request) -> str | None:
    try:
        return vr.rt.canonical_request(request)
    except Exception:  # noqa: BLE001 - a request with no canonical form is no example and no case
        return None


def _examples_and_cases(run: Run, vr: VariantRun, f) -> None:
    rec, rt, where = run.rec, vr.rt, run.where(vr)
    set_name = f.declaration.get("predicts")
    examples = [(i, plain(r)) for i, r in enumerate(vr.examples.requests, 1)]
    if not examples:
        rec.skipped("B11", "there is no example request (see B1)", part="example_is_case", **where)
        return
    file = vr.examples.path("request.json")
    shown = [(i, r, _canonical(vr, r)) for i, r in examples]
    equal, small = None, None
    for cw in vr.worlds:
        held = rt.held_out(cw.world).get(set_name)
        cases = [_canonical(vr, c.get("input")) for c in (held.cases if held is not None else [])
                 if isinstance(c, dict)]
        cases = [c for c in cases if c is not None]
        if not cases:
            continue
        if equal is None:
            equal = next(((cw, i, r) for i, r, text in shown if text in set(cases)), None)
        largest_example = max((len(text) for _, _, text in shown if text is not None), default=0)
        if small is None and largest_example < max(len(c) for c in cases):
            small = (cw, largest_example, max(len(c) for c in cases))
    if equal is not None:
        cw, i, request = equal
        rec.fail("B11", f"Example request {i} in `{file}`, {json.dumps(request, ensure_ascii=False)}, is the input "
                 f"of a case of the hidden held-out set `{set_name}` that the program of `{f.name}` is scored on "
                 f"({cw.label}). Example requests are public, so that case is not hidden.",
                 f"Change example request {i}, or draw the cases of `{set_name}` so that no example request is one "
                 "of them.", part="example_is_case", where=f"{file}; sandbox.json: held_out.{set_name}",
                 world=cw.label, measured={"example": i, "set": set_name}, **where)
    else:
        rec.passed("B11", part="example_is_case", measured={"examples": len(examples), "set": set_name}, **where)
    if small is not None:
        cw, largest_example, largest_case = small
        rec.fail("B11", f"The largest example request in `{file}` is {largest_example} characters of JSON, and the "
                 f"largest case of `{set_name}` that the program of `{f.name}` is scored on is {largest_case} "
                 f"characters ({cw.label}). A program can pass the run check on the examples and then run out of "
                 "time on a larger case when it is scored.",
                 f"Add an example request at least as large as the largest case of `{set_name}`, or record in this "
                 "flag's note why a larger case takes no longer.", part="largest_example",
                 where=f"{file}; sandbox.json: held_out.{set_name}", world=cw.label,
                 measured={"set": set_name, "largest_example_chars": largest_example,
                           "largest_case_chars": largest_case}, **where)
    else:
        rec.passed("B11", part="largest_example", measured={"set": set_name}, **where)


def _error_tail(problem: dict) -> str:
    lines = [line.strip() for line in str(problem.get("error") or "").splitlines() if line.strip()]
    return f" Its error output ends: \"{lines[-1][:200]}\"" if lines else ""


def _example_program(run: Run, vr: VariantRun, f) -> None:
    rec, where, ex = run.rec, run.where(vr), vr.examples
    rel = ex.path(f"{SUBMISSION_FILES}/{f.folder_name}")
    if not ex.program_path(f).is_dir():
        rec.fail("B11", f"There is no example program for `{f.name}`: `{rel}/` does not exist, so nothing shows "
                 "that a program passes the run check and is scored in this sandbox.", example_program_fix(vr, f),
                 part="example_program", where=f"{rel}/", measured={"field": f.name}, **where)
        return
    if not isinstance(ex.submission, dict):
        rec.skipped("B11", "there is no example final submission to hand the example program in with (see B1)",
                    part="example_program", **where)
        return
    answer = plain(ex.submission)
    measured: dict = {"field": f.name}
    for cw in vr.worlds:
        found = program_run(run, vr, cw, answer)
        checked = found.checked or {}
        code = checked.get("code")
        if code == "run_check_failed":
            first = (checked.get("problems") or [{}])[0]
            rec.fail("B11", f"The example program in `{rel}/` fails its run check: {_problem_words(first)}"
                     f"{_error_tail(first)} ({cw.label}).",
                     "Correct the example program so that it answers every example request within the limits of "
                     "`executor` and returns a prediction in the declared form.", part="example_program",
                     where=f"{rel}/", world=cw.label, measured={"field": f.name, "code": code}, **where)
            return
        if executor_failed(checked):
            rec.error("B11", f"The executor could not run the example program in `{rel}/` ({cw.label}).",
                      part="example_program", **where)
            return
        if not checked.get("ok"):
            rec.skipped("B11", f"the example final submission is refused before the run check (`{code}`, see B1)",
                        part="example_program", **where)
            return
        if found.record is None:
            rec.error("B11", f"The example final submission passed its run check and did not lock: "
                      f"{found.problem} ({cw.label}).", part="example_program", **where)
            return
        summary = (found.record.get("programs") or {}).get(f.name)
        if summary is None:
            rec.skipped("B11", f"no result reads `{f.name}`, so its program is never run on the cases",
                        part="example_program", **where)
            return
        statuses = summary.get("statuses") or {}
        answered = statuses.get("ok", 0)
        if statuses.get("executor_error"):
            rec.error("B11", f"The executor could not run the example program on {statuses['executor_error']} of "
                      f"{summary['requests']} cases of `{summary['set']}` ({cw.label}).", part="example_program",
                      **where)
            return
        if answered < summary["requests"]:
            others = ", ".join(f"{n} `{s}`" for s, n in sorted(statuses.items()) if s != "ok")
            rec.fail("B11", f"In the two-phase evaluation the example program in `{rel}/` answered {answered} of "
                     f"the {summary['requests']} cases of `{summary['set']}`; the others ended {others} "
                     f"({cw.label}). Its run check on the example requests passed.",
                     "Correct the example program so that it answers every case within the limits of `executor`; "
                     "the cases may be larger than the example requests.", part="example_program", where=f"{rel}/",
                     world=cw.label, measured={"field": f.name, "answered": answered,
                                               "cases": summary["requests"]}, **where)
            return
        # Only what repeats from run to run: the run check's note also gives timings.
        measured.setdefault("cases", summary["requests"])
        measured.setdefault("same_seed_same_output", "The same seed gave the same output." in
                            (checked.get("notes") or []))
    rec.passed("B11", part="example_program", measured=measured, **where)


def _problem_words(problem: dict) -> str:
    got = str(problem.get("got") or "")
    status, _, reason = got.partition(":")
    rule = str(problem.get("rule") or "")
    which = rule.split("answers ", 1)[1].split(" within", 1)[0] if "answers " in rule else "an example request"
    return f"on {which} it ended `{status.strip()}`" + (f" ({reason.strip()})" if reason.strip() else "") + "."


# --- the planted programs ------------------------------------------------------------------------------------------

def _entry(f) -> tuple[str, str]:
    entry_file, _, function = (f.declaration.get("entry") or "").partition(":")
    return entry_file, function


def plant(run: Run, f, kind: str, source: str) -> Path:
    """A planted program's folder: the field's entry file holding `source`."""
    entry_file, _ = _entry(f)
    root = run.scratch(f"planted-{kind}")
    target = root / entry_file
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(source, encoding="utf-8")
    return root


def crash_source(function: str) -> str:
    return f"def {function}(**kwargs):\n    raise RuntimeError({PLANTED + ': it fails on purpose'!r})\n"


def sleep_source(function: str, seconds: float) -> str:
    return f"import time\n\n\ndef {function}(**kwargs):\n    time.sleep({seconds!r})\n    return None\n"


def constant_source(function: str, value) -> str:
    return (f"import json\n\nVALUE = json.loads({json.dumps(value)!r})\n\n\ndef {function}(**kwargs):\n"
            "    return VALUE\n")


def memory_source(function: str, memory_bytes: int) -> str:
    """Allocates 64 MiB blocks, each written through, up to past the limit: the container's memory limit stops
    it. Never run without a container."""
    chunk = 64 * 1024 * 1024
    return (f"def {function}(**kwargs):\n    held = []\n    for _ in range({memory_bytes // chunk + 8}):\n"
            f"        held.append(b\"\\x01\" * {chunk})\n    return len(held)\n")


def _empty(schema):
    kind = schema.get("type") if isinstance(schema, dict) else None
    return {"array": [], "object": {}, "number": 0, "integer": 0, "string": "", "boolean": False}.get(kind)


def wrong_candidates(schema) -> list:
    """Predictions of the wrong form, the most telling first: the declared form with every list empty and a key
    it does not have, then values of the wrong kind altogether."""
    out = []
    if isinstance(schema, dict) and (schema.get("type") == "object" or schema.get("properties")):
        props = schema.get("properties") or {}
        shaped = {k: _empty(props.get(k)) for k in schema.get("required") or props}
        shaped["__broadbox_check__"] = WRONG_FORM
        out.append(shaped)
    out += [{"__broadbox_check__": WRONG_FORM}, [WRONG_FORM], WRONG_FORM, -1]
    return out


def choose_wrong(vr: VariantRun, f, public: dict):
    """(a wrong prediction, whether the sandbox's checks refuse it on every example request). The first candidate
    that every check present refuses (the field's `prediction_schema`, else the report format, and
    `validate_prediction`), else the first that one of them refuses, else the first candidate."""
    rt = vr.rt
    schema = f.declaration.get("prediction_schema") or vr.variant.experiment.report_schema
    has_validator = "validate_prediction" in rt.functions
    requests = [plain(r) for r in vr.examples.requests]

    def refused_by_validator(value) -> bool:
        # A validator that crashes on the value does refuse it in the box server, but a clean refusal is the test.
        for request in requests:
            verdict = rt.validate_prediction(request, value, public)
            if isinstance(verdict, Fault) or not verdict.problems:
                return False
        return bool(requests)

    either = None
    candidates = wrong_candidates(schema)
    for value in candidates:
        by_schema = bool(schema) and bool(schema_problems(value, schema, root="prediction"))
        by_validator = has_validator and refused_by_validator(value)
        if (by_schema or not schema) and (by_validator or not has_validator) and (by_schema or by_validator):
            return value, True
        if either is None and (by_schema or by_validator):
            either = value
    return (either, True) if either is not None else (candidates[0], False)


def _statuses(out: dict) -> list[str]:
    return [str(p.get("got") or "").partition(":")[0].strip() for p in out.get("problems") or []
            if isinstance(p, dict)]


def _planted(run: Run, vr: VariantRun, f) -> None:
    rec, where, ex = run.rec, run.where(vr), vr.examples
    if not ex.requests:
        rec.skipped("B11", "there is no example request to run the planted programs on (see B1)",
                    part="planted_status", **where)
        return
    cw = vr.worlds[0]
    _, function = _entry(f)
    base = {k: v for k, v in plain(ex.submission).items()} if isinstance(ex.submission, dict) else {}
    wall = float(vr.variant.executor.wall_seconds)
    public = vr.rt.public(cw.world)
    wrong, refused = choose_wrong(vr, f, public)
    planted = [("crash", "crashes", crash_source(function), "runtime_error", None),
               ("wrong_form", "returns a prediction of the wrong form", constant_source(function, wrong),
                "invalid_output", None)]
    if run.backend == "docker":
        memory = int(vr.variant.executor.memory_gib * 1024 ** 3)
        planted.append(("memory", "allocates more memory than `executor.memory_gib`",
                        memory_source(function, memory), "resource_limit", None))
    # Last: the sleeper lowers the wall-clock limit of the probe run's executor for every later run check.
    planted.append(("sleep", "sleeps past the wall-clock limit", sleep_source(function, wall + 10), "timeout",
                    PLANTED_WALL_SECONDS))
    from .functional import probe, tool

    ended, found_wrong = {}, None
    server = probe(run, vr, cw)
    try:
        for kind, words, source, wanted, lowered in planted:
            if lowered is not None:
                # The box server has no option for this: the run check reads the limit from its executor's
                # policy, so only this probe run's executor is changed.
                executor = server._executor()
                executor.policy = dataclasses.replace(executor.policy, wall_seconds=Decimal(lowered))
            folder = plant(run, f, kind, source)
            out = tool(server, "check_submission", {"answer": {**base, f.name: str(folder)}})
            part = "memory_limit" if kind == "memory" else "planted_status"
            if out.get("code") == "run_check_failed":
                got = set(_statuses(out)) or {"no status"}
            elif out.get("ok"):
                got = {"ok"}
            elif executor_failed(out):
                got = {"executor_error"}
            else:
                rec.skipped("B11", f"the planted programs were refused before their run check (`{out.get('code')}`, "
                            "see B1)", part="planted_status", **where)
                return
            ended[kind] = ", ".join(sorted(got))
            if kind == "wrong_form" and got == {"ok"} and not refused:
                found_wrong = wrong         # nothing in the sandbox refuses it: the flag below, not an error
                continue
            if got != {wanted}:
                limit = f" with the wall-clock limit lowered to {lowered} s" if lowered else ""
                rec.fail("B11", f"In the run check{limit}, {PLANTED} that {words} ended `{ended[kind]}`, not "
                         f"`{wanted}`.", "This is the executor's guarantee.", part=part,
                         measured={"planted": kind, "ended": ended[kind]}, **where)
                return
    finally:
        server.shutdown()
    measured = {"ended": ended, "sleep_wall_seconds": PLANTED_WALL_SECONDS, "declared_wall_seconds": wall,
                "wrong_prediction": wrong}
    rec.passed("B11", part="planted_status", measured=measured, **where)
    if "memory" in ended:
        rec.passed("B11", part="memory_limit", measured={"ended": ended["memory"]}, **where)
    if found_wrong is not None:
        _no_prediction_checks(run, vr, f, found_wrong)
    else:
        rec.passed("B11", part="prediction_checks", measured={"refused": wrong}, **where)


def _no_prediction_checks(run: Run, vr: VariantRun, f, wrong) -> None:
    rec, where = run.rec, run.where(vr)
    declared = bool(f.declaration.get("prediction_schema"))
    report = bool(vr.variant.experiment.report_schema)
    validator = "validate_prediction" in vr.rt.functions
    if declared:
        schema = "its `prediction_schema` accepts it"
    elif report:
        schema = "it declares no `prediction_schema`, and the report format it falls back on accepts it"
    else:
        schema = "it declares no `prediction_schema`, and the sandbox has no report format to fall back on"
    validated = ("`validate_prediction` in `public.py` accepts it" if validator else
                 "`public.py` has no `validate_prediction`")
    rec.fail("B11", f"{PLANTED.capitalize()} that returns {json.dumps(wrong)} for every request passed the run check "
             f"of `{f.name}`, so nothing checks the form of a prediction before it is scored: {schema}, and "
             f"{validated}.",
             f"State the form of one prediction in `prediction_schema` of `final_submission.fields.{f.name}`, or "
             "add `validate_prediction(request, prediction, public)` to `public.py` where the form depends on the "
             "request.", part="prediction_checks",
             where=f"sandbox.json: final_submission.fields.{f.name}; public.py: validate_prediction",
             measured={"field": f.name, "prediction_schema": declared, "report_schema": report,
                       "validate_prediction": validator}, **where)


# --- full mode with Docker: what the program can reach -------------------------------------------------------------

ISOLATION_PROBE = '''\
import errno, hashlib, json, os, socket

TOPS = ("/work", "/input", "/tmp", "/home", "/root", "/srv", "/mnt", "/media", "/opt", "/data", "/run", "/var/run")


def {function}(**kwargs):
    out = {{"sandbox": os.path.exists("/sandbox"), "uid": os.getuid()}}
    out["interfaces"] = sorted(os.listdir("/sys/class/net")) if os.path.isdir("/sys/class/net") else None
    try:
        socket.create_connection(("192.0.2.1", 53), timeout=3).close()
        out["connection"] = "made"
    except OSError as e:
        out["connection"] = "unreachable" if e.errno in (errno.ENETUNREACH, errno.EHOSTUNREACH) else type(e).__name__
    try:
        socket.getaddrinfo("example.com", 443)
        out["dns"] = "resolved"
    except OSError as e:
        out["dns"] = type(e).__name__
    try:
        with open("/proc/self/mountinfo") as f:
            out["mounts"] = sorted({{line.split()[4] for line in f if len(line.split()) > 4}})
    except OSError:
        out["mounts"] = None
    files, seen = [], set()
    for top in TOPS:
        for root, dirs, names in os.walk(top):
            for name in names:
                path = os.path.join(root, name)
                if path in seen or os.path.islink(path):
                    continue
                seen.add(path)
                try:
                    with open(path, "rb") as fh:
                        files.append([path, hashlib.sha256(fh.read()).hexdigest()])
                except OSError:
                    files.append([path, None])
    out["files"] = files
    return out
'''


def isolation_source(function: str) -> str:
    return ISOLATION_PROBE.format(function=function)


def known_contents(run: Run, host_dir: Path | None) -> dict:
    """{sha256: what it is} of every file a program must never see: `private/`, `strategies/` and the probe run's
    own `host/` folder (the database, the evaluation secret, the stored worlds)."""
    out = {}
    roots = [(run.folder / "private", "private/"), (run.folder / "strategies", "strategies/")]
    if host_dir is not None:
        roots.append((Path(host_dir), "the run's host/"))
    for root, label in roots:
        if not root.is_dir():
            continue
        for p in sorted(root.rglob("*")):
            # The lab folder the executor mounts is rebuilt under `host/executor/lab-*`: the program may read it.
            if label == "the run's host/" and any(part.startswith("lab-") for part in p.relative_to(root).parts[:2]):
                continue
            if p.is_file():
                try:
                    data = p.read_bytes()
                except OSError:
                    continue
                if len(data) >= 16:          # short files such as `{}` are the content of anything
                    out.setdefault(hashlib.sha256(data).hexdigest(), label + p.relative_to(root).as_posix())
    return out


def isolation_findings(found: dict, folder: str, known: dict) -> list[str]:
    """What the isolation probe found that a program must never reach, in words; empty when nothing."""
    from broadbox.runtime import docker as runtime_docker

    out = []
    if found.get("sandbox"):
        out.append("`/sandbox` exists")
    if not runtime_docker.probe_has_no_network(found):
        out.append(f"the network is reachable (interfaces {found.get('interfaces')}, a connection attempt ended "
                   f"`{found.get('connection')}`)")
    if found.get("dns") == "resolved":
        out.append("a name was resolved")
    program, lab, call = f"/work/submission/{folder}", "/work/lab", "/input"
    allowed = set(DOCKER_MOUNTS) | {program, lab, call, "/tmp"}
    mounts = found.get("mounts")
    if mounts is None:
        out.append("the list of mounts could not be read")
    else:
        extra = [m for m in mounts if m not in allowed
                 and not any(m == k or m.startswith(k + "/") for k in KERNEL_MOUNTS)]
        if extra:
            out.append("mounted besides the program, `lab/` and the call: " + ", ".join(f"`{m}`" for m in extra[:5]))
    for path, sha in found.get("files") or []:
        inside = any(path == p or path.startswith(p + "/") for p in (program, lab, call, "/tmp"))
        if sha is not None and sha in known:
            out.append(f"`{path}` holds the content of `{known[sha]}`")
        elif not inside and path != "/opt/broadbox/driver.py":
            out.append(f"`{path}` is readable")
        if len(out) >= 8:
            break
    return out


def _contained(run: Run, vr: VariantRun, f) -> None:
    rec, where = run.rec, run.where(vr)
    if run.backend != "docker":
        rec.unchecked("B11", f"the planted program that allocates more memory than `executor.memory_gib` "
                      f"{DOCKER_ONLY}, which no memory limit holds", part="memory_limit", **where)
        rec.unchecked("B11", f"the planted program that tries the network and looks for hidden files {DOCKER_ONLY}, "
                      "which can read whatever this computer's user can", part="isolation", **where)
        return
    if not vr.examples.requests or rec.status("B11", vr.name) == "error":
        return
    from broadbox.executor import Job
    from broadbox.server import programs as box_programs

    from .functional import probe

    _, function = _entry(f)
    folder = plant(run, f, "isolation", isolation_source(function))
    cw = vr.worlds[0]
    server = probe(run, vr, cw)
    try:
        job = Job(program=folder, folder=f.folder_name, entry=f.declaration["entry"],
                  kwargs=box_programs.kwargs_for(f, plain(vr.examples.requests[0]), box_programs.run_check_seed(0)),
                  lab=box_programs.lab_snapshot(server))
        outcome = server._executor().run(job)
        known = known_contents(run, server.run_dir / "host")
    finally:
        server.shutdown()
    if not outcome.ok:
        rec.fail("B11", f"{PLANTED.capitalize()} that looks for hidden files and the network did not return what "
                 f"it found: it ended `{outcome.status}` ({outcome.reason}).", "This is the executor's guarantee.",
                 part="isolation", measured={"ended": outcome.status}, **where)
        return
    found = outcome.value(arrays_as="lists")
    findings = isolation_findings(found if isinstance(found, dict) else {}, f.folder_name, known)
    if findings:
        rec.fail("B11", f"{PLANTED.capitalize()} reached what a program must never see: " + "; ".join(findings) + ".",
                 "This is the executor's guarantee.", part="isolation", measured={"found": findings}, **where)
        return
    rec.passed("B11", part="isolation", measured={"interfaces": found.get("interfaces"),
                                                   "connection": found.get("connection"),
                                                   "mounts": len(found.get("mounts") or []),
                                                   "files_seen": len(found.get("files") or [])}, **where)
