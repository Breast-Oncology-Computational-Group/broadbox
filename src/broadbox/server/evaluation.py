"""The final evaluation of one run (contract 10.5), and what the agent may see of it after the lock (9.7).

It runs as its own step after the lock or the end of the run; `submit` never waits for it. Every declared result
gets exactly one status in every run, and a result without a number has no `value` at all: a missing answer is
`missing`, never 0 (10.6).
"""

from __future__ import annotations

import hashlib
import json
import math

from broadbox import records
from broadbox.config import digest
from broadbox.runtime import Call, Fault, Report, evaluation_seeds
from broadbox.text import schema_problems
from broadbox.text.results import RESULTS_PENDING, WITHHELD

from . import submission as answers
from .clock import stamp
from .envelope import plain
from .platform import AGGREGATE_MIN_CASES, SIGNIFICANT_FIGURES
from .server import RunStateError
from .store import dumps


def _sha(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def _log_digest(server) -> str:
    rows = server._store.all("SELECT number, request_digest, report_digest, cost FROM experiments "
                             "WHERE status = 'charged' ORDER BY number")
    return digest([[r["number"], r["request_digest"], r["report_digest"], r["cost"]] for r in rows])


def case_count(server, result) -> int | None:
    """The number of cases behind a result (9.7): the cases of the held-out set it is computed over, or, for a
    mechanism answer or a hidden setting, the compared cells of the fields it reads. None when the result has no
    key (a judged result, a completion check)."""
    if result.truth == "none" or result.role == "completion":
        return None
    held = server.world.shareable()["held_out"]
    over = result.over if isinstance(result.over, tuple) else (result.over,)
    counts = [held[name]["count"] for name in over if name in held]
    if counts:
        return min(counts)
    cells = 0
    for name in result.reads:
        f = server.variant.final_submission.fields.get(name)
        if f is None:
            continue
        d = f.declaration
        try:
            if f.type == "values":
                cells += answers._cells(f, server.world.public)
            elif f.type == "ranking":
                cells += len(answers.public_list(server.world.public, d.get("of")))
            elif f.type == "selection":
                cells += int(d.get("k") or 1)
            else:
                cells += 1
        except answers.ConfigurationError:
            cells += 1
    return cells or None


def _fault_reason(fault: Fault) -> str:
    return f"creator code failed in `{fault.function or 'evaluate'}` ({fault.reason}); fault {fault.fault_id}"


def _from_report(server, request, call, names) -> dict | Fault:
    """A one-round design (10.1): the oracle's report on the locked request, in final mode, is the evaluation.
    Each result is the report field its `from_report` names."""
    out = server.rt.oracle(server.world, request, call)
    if isinstance(out, Fault):
        return out
    if not isinstance(out, Report):
        return Fault("bad_return", f"`oracle` returned `{out.kind}` in final mode", "oracle")
    values = {}
    schema = server._report_schema
    mismatch = schema_problems(out.report, schema, root="report") if schema else []
    for r in server.variant.results:
        if r.name not in names:
            continue
        field = r.from_report or r.name
        value = out.report.get(field)
        if mismatch:
            values[r.name] = records.evaluation_error("the final-mode report does not match "
                                                      "`experiment.report_schema`")
        elif isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            values[r.name] = records.evaluation_error(f"the final-mode report has no finite number in `{field}`")
        else:
            values[r.name] = {"status": "scored", "value": float(value)}
    return values


def _compute(server, canonical: dict, *, result_set, held_back: set, decided: dict | None = None,
             programs: dict | None = None, files_dir=None) -> tuple[dict, dict]:
    """Steps 3 to 7 of 10.5 for the computed results: one call of creator code per evaluation seed, the check of
    what came back, and the mean over seeds. Returns (results by name, host-only detail). `decided` holds results
    BroadBox set itself (a program that failed requests, 8.7), which creator code is not asked for; `programs`
    holds each program field's frozen predictions, read from `files_dir`."""
    variant = server.variant
    decided = decided or {}
    computed = [r for r in variant.results if r.method == "computed"]
    names = [r.name for r in computed if r.name not in held_back and r.name not in decided]
    results = {name: {"status": "pending", "reason": "the lab's results are not loaded yet"} for name in held_back}
    results.update(decided)
    detail: dict = {"per_case": [], "problems": []}
    if not names:
        return results, detail
    settings = server._settings
    # The secret is the host's, or one drawn for this run and kept under `host/`: never a value an agent knows.
    seeds = evaluation_seeds(server._host_secret, server.world.record["world_set"],
                             settings["scoring_version"], int(variant.final_evaluation.seeds))
    scored = server._for_creator({n: v for n, v in canonical.items() if variant.final_submission.fields[n].scored},
                                 variant.final_submission.file_fields)
    scored.update({n: v for n, v in (programs or {}).items() if n in scored})
    per_seed = {name: [] for name in names}
    failed = None
    for seed in seeds:
        call = Call(mode="final", log=list(server._charged), evaluation_seed=seed, result_set=result_set,
                    **({"files_dir": str(files_dir)} if files_dir is not None else {}))
        if variant.report_is_evaluation:
            request = next(v for n, v in scored.items() if variant.final_submission.fields[n].type == "request")
            values = _from_report(server, request, call, names)
        else:
            out = server.rt.evaluate(server.world, scored, call)
            if isinstance(out, Fault):
                values = out
            else:
                values = {n: v.to_dict() for n, v in out.results.items()}
                detail["per_case"].append(out.per_case)
                detail["problems"].extend(out.problems)
        if isinstance(values, Fault):
            failed = values
            server._operator({"fault_id": values.fault_id, "tool": "evaluation", "function": values.function,
                              "reason": values.reason, "detail": values.detail})
            break
        for name in names:
            per_seed[name].append(values.get(name) or records.evaluation_error("creator code left it out"))
    for name in names:
        results[name] = records.evaluation_error(_fault_reason(failed)) if failed else records.combine(per_seed[name])
    return results, detail


def _programs(server, canonical: dict, entry: dict, *, retry: bool):
    """8.7, phase 1 for each program field that a computed result reads: run the frozen program on every case of
    the set it predicts and freeze the predictions, before any truth is read. Returns (results BroadBox decides
    itself, {field: what `evaluate` receives}, the folder of frozen arrays, {field: freeze record}).

    `failed_request: invalid` (the only one built): a request without a prediction makes every result reading
    the field `invalid`, with how many requests were answered, and creator code is not asked for it. A request
    still `executor_error` after its retries makes those results `evaluation_error`: the platform's fault, never
    scored, run again with `retry=True`."""
    from . import programs

    decided: dict = {}
    values: dict = {}
    frozen: dict = {}
    computed = [r for r in server.variant.results if r.method == "computed"]
    locked = (entry.get("run_checks") or {})
    for name, f in server.variant.final_submission.program_fields.items():
        readers = [r for r in computed if name in r.reads]
        if name not in canonical or not readers:
            continue
        record = programs.phase_one(server, f, canonical[name], (locked.get(name) or {}).get("executor"),
                                    retry=retry)
        frozen[name] = record
        statuses = record["statuses"]
        answered = statuses.get("ok", 0)
        if statuses.get("executor_error"):
            reason = (f"the executor could not run the program on {statuses['executor_error']} of "
                      f"{record['requests']} requests")
            server._operator({"tool": "evaluation", "function": "executor", "reason": "executor_error",
                              "detail": reason})
            for r in readers:
                decided[r.name] = records.evaluation_error(reason)
        elif answered < record["requests"]:
            for r in readers:
                decided.setdefault(r.name, {"status": "invalid",
                                            "reason": f"{answered} of {record['requests']} requests answered"})
        else:
            values[name] = programs.submission_value(server, record)
    files_dir = programs.predictions_folder(server) if frozen else None
    return decided, values, files_dir, frozen


def evaluate(server, *, result_set=None, sample: bool = False, retry: bool = False) -> dict:
    """Evaluate the run's final submission and return the evaluation record.

    - `result_set`: a wet task's loaded results, handed to `evaluate` as `hidden["result_set"]`. Without one,
      the measured results of a wet task stay `pending` and creator code is not asked for them (14.1).
    - `sample=True`: evaluate against the sandbox's sample results file, or against `result_set` as sample
      results. Every number is then labelled `sample_only`; the record is not the run's official evaluation and
      never reaches the agent or the run record (10.4, test G3).
    - `retry=True`: run again an evaluation that ended with an `evaluation_error`; the new record names the
      failed one in `supersedes`. Otherwise an evaluation that exists under the same key is returned as it is.
    """
    store, variant, world = server._store, server.variant, server.world
    run = store.run()
    if run["state"] == "open":
        raise RunStateError("the run is still open; the final evaluation runs after the lock or the end of the run")
    sub = store.one("SELECT * FROM submission WHERE stage = 'final'")
    entry = json.loads(sub["entry"])
    if sample and result_set is None:
        result_set = server.rt.sample_result_set()
        if result_set is None:
            raise RunStateError("this sandbox has no sample results file (`private/sample_results.<ext>`)")
    settings = server._settings
    shareable = world.shareable()
    set_digest = _sha(result_set) if isinstance(result_set, str) else (digest(result_set) if result_set is not None
                                                                       else None)
    key = records.evaluation_key(submission_digest=entry.get("digest"), log_digest=_log_digest(server),
                                 world_fingerprint=shareable["fingerprint"],
                                 scoring_version=settings["scoring_version"],
                                 hardware=variant.final_evaluation.hardware, result_set_digest=set_digest,
                                 sample=sample)
    official = not sample
    existing = store.one("SELECT * FROM evaluations WHERE key = ? ORDER BY rowid DESC LIMIT 1", (key,))
    supersedes = None
    if existing is not None:
        record = json.loads(existing["record"])
        errored = any(r.get("status") == "evaluation_error" for r in record["results"].values())
        if not (retry and errored):
            return record
        supersedes = record["id"]

    declared = {r.name: r for r in variant.results}
    detail: dict = {}
    program_records: dict = {}
    canonical = server.locked_submission()
    if entry["source"] == "none":
        # No submission: every result is `missing`, and creator code is not called (10.5 step 1, 10.6).
        reason = f"no final submission; the run ended with `{run['end_reason']}`"
        results = {name: {"status": "missing", "reason": reason} for name in declared}
    elif entry["validity"] != "valid" or canonical is None:
        results = {name: {"status": "invalid", "reason": "the collected answer failed the submission checks"}
                   for name in declared}
    else:
        wet = variant.oracle.kind == "wet"
        held_back = {r.name for r in variant.results
                     if r.method == "computed" and wet and r.truth == "measured" and result_set is None}
        decided, program_values, files_dir, program_records = _programs(server, canonical, entry, retry=retry)
        results, detail = _compute(server, canonical, result_set=result_set, held_back=held_back, decided=decided,
                                   programs=program_values, files_dir=files_dir)
        rubrics = server._rubrics()
        for r in variant.results:
            if r.method == "judged":
                rubric = rubrics.get(r.name)
                results[r.name] = {"status": "pending", "rubric_digest": rubric.digest if rubric else None,
                                   "judges": rubric.judges_per_submission if rubric else None, "judges_answered": 0}
            # What BroadBox knows itself (10.5 step 6): a result whose `reads` names an absent field is
            # `missing`, whatever creator code returned.
            absent = [f for f in r.reads if canonical.get(f) is None]
            if not r.reads and variant.stages:
                # A result left at the default `reads` reads every scored field, so every stage (8.6 rule 7).
                absent = [f"stage {s.name}" for s in variant.stages
                          if not any(k.startswith(s.name + ".") for k in canonical)]
            if absent:
                results[r.name] = {"status": "missing", "reason": "no answer in " + ", ".join(absent)}
    for name, r in declared.items():
        result = records.describe_result(results[name], r)
        cases = case_count(server, r)
        result["release_class"] = "aggregate"
        if cases is not None:
            result["cases"] = cases
            result["held"] = cases < AGGREGATE_MIN_CASES
        if sample and result.get("status") == "scored":
            result["sample_only"] = True
        results[name] = result

    record = records.evaluation_record(
        run_id=server.run_id, submission_digest=entry.get("digest"),
        benchmark_condition={"sandbox_version": None, "task": variant.task, "variant": variant.name,
                             "world_set": shareable["world_set"], "world_fingerprint": shareable["fingerprint"],
                             "held_out_version": {n: s["version"] for n, s in shareable["held_out"].items()}},
        scoring_version=settings["scoring_version"], hardware=variant.final_evaluation.hardware,
        seeds=int(variant.final_evaluation.seeds), submission_source=entry["source"],
        placeholder=entry.get("placeholder", "none"), results=plain(results), headline=variant.headline,
        result_set=None if set_digest is None else {"kind": "sample" if sample else "lab", "digest": set_digest},
        supersedes=supersedes)
    record["seed_secret"] = settings.get("evaluation_secret", "host")
    if program_records:
        from . import programs

        record["programs"] = {name: programs.evaluation_summary(server, r) for name, r in program_records.items()}
    host_detail = {k: v for k, v in detail.items() if v and any(x is not None for x in v)}
    with store.tx() as db:
        db.execute("INSERT INTO evaluations (id, key, official, at, record, detail) VALUES (?,?,?,?,?,?)",
                   (record["id"], key, 1 if official else 0, stamp(server._now()), dumps(record),
                    dumps(plain(host_detail)) if host_detail else None))
    records.write_json(server.run_dir / "evaluation" / f"{record['id']}.json", record)
    if host_detail:
        records.write_json(server.run_dir / "host" / "evaluation" / f"{record['id']}.detail.json", plain(host_detail))
    if official and canonical is not None and entry.get("validity") == "valid":
        _write_packets(server, canonical, record)
    server._write_records_safely()
    return record


def _write_packets(server, canonical: dict, record: dict) -> None:
    """Step 8 of 10.5: one packet per rubric for its judges, written to `judging/` in the run folder."""
    from .recording import timeline

    by_rubric: dict = {}
    for name, rubric in server._rubrics().items():
        by_rubric.setdefault(rubric.pointer, (rubric, []))[1].append(name)
    if not by_rubric:
        return
    spec_question = None
    try:
        from broadbox.spec import read_specification

        if (server.rt.folder / "SPECIFICATION.md").is_file():
            line = read_specification(server.rt.folder).line("A2", server.variant.name)
            spec_question = line.value if line is not None and line.answered else None
    except Exception:  # noqa: BLE001 - the packet is still useful without the question
        spec_question = None
    events = timeline(server)
    for rubric, names in by_rubric.values():
        fields = rubric.reads or tuple(server.variant.final_submission.fields)
        packet = records.judges_packet(
            results=names, rubric=plain(dict(rubric.raw)), rubric_digest=rubric.digest,
            rubric_pointer=rubric.pointer, question=spec_question,
            submission={f: plain(canonical.get(f)) for f in fields}, timeline=events)
        packet["evaluation_record"] = record["id"]
        records.write_json(server.run_dir / "judging" / f"{packet['packet_id']}.json", packet)


def _round(value: float) -> float:
    return float(f"{value:.{SIGNIFICANT_FIGURES}g}")


def released_to_agent(server):
    """What `status` adds as `results` after the final lock (7.11, 9.7), or None when it adds nothing.

    With `results_to_agent: after_lock`: `"pending"` until the evaluation has run; then each declared result's
    status and, for a scored aggregate result, its value at 3 significant figures. A result over fewer than 10
    cases is withheld until its key closes. On a creator's own run (`purpose: creator_local`) everything is
    shown, because the creator holds the key. Reasons are never sent: they may mention hidden things (10.3).
    """
    from .recording import latest_evaluation

    if server.variant.results_to_agent != "after_lock" or server._store.run()["state"] == "open":
        return None
    record = latest_evaluation(server)
    if record is None:
        return RESULTS_PENDING
    creator = server.purpose == "creator_local"
    out = {}
    for name, r in record["results"].items():
        view = {"status": r["status"]}
        if r["status"] == "scored":
            if r.get("held") and not creator:
                view["withheld"] = WITHHELD
            else:
                view["value"] = r["value"] if creator else _round(r["value"])
                for k in ("n", "of"):
                    if r.get(k) is not None:
                        view[k] = r[k]
        out[name] = view
    return out
