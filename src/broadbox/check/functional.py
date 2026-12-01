"""The tests that run creator code and the real box server on the check worlds (contract 13.7, level
`functional`): A2 to A8, A10, A11, B1, B2, B4, C7, D1, E2, E5, E6, E12, G3 and H2.

Experiments that go through the box server use a run opened for the test on a temporary folder, with the same
six tools an agent has. Tests that need to know why creator code failed call the runtime directly, which is what
the box server calls.
"""

from __future__ import annotations

import copy
import json
import math
import time
from pathlib import Path

import numpy as np

from broadbox.config import canonical_json
from broadbox.runtime import Call, Fault, PendingReport, Refusal, Report, RuntimeOpenError, WorldError, open_runtime
from broadbox.runtime.worlds import hidden_digest
from broadbox.server import RunOpenError, open_run, run_strategy
from broadbox.server import formats, report_files
from broadbox.server import submission as answers
from broadbox.server.formats import Unwritable
from broadbox.server.envelope import compact, plain
from broadbox.server.reading import exact
from broadbox.server.lab import experiment_folder
from broadbox.text import schema_problems

from .context import SUBMISSION_FILES, CheckWorld, Examples, Run, VariantRun, fix_noise, world_label
from .generate import GIVE_UP_AFTER, count_values, generate_valid
from .scoring import Scorer, evaluation_secret, fault_summary, frozen_predictions, value_of
from .static import config_problems

RATIONALE = "broadbox check: a scripted test request, with no reasoning behind it."
ENTRY = "broadbox check: a scripted test entry."

LAB_EXPERIMENT = experiment_folder(0)      # where a report's files sit, as the agent's paths name them


def tool(server, name: str, arguments: dict | None = None) -> dict:
    """One tool call's result. An answer held in memory is handed in as an agent would hand it in: the fields
    the declaration hands in as files are written to `submission/` first (8.5), and a program field's folder is
    copied to `submission/<folder>/` (8.7); a program value that is no folder on this computer is left out.
    Raises `formats.Unwritable` for a value the field's file format cannot express."""
    arguments = arguments or {}
    if name in ("check_submission", "submit") and isinstance(arguments.get("answer"), dict):
        parts = server.stage_parts(arguments["answer"])
        if parts is not None:
            # With stages a whole answer locks each remaining stage in order (check), or checks the current one.
            stages = server.remaining_stages()
            out = {}
            for stage in (stages[:1] if name == "check_submission" else stages):
                out = tool(server, name, {**arguments, "answer": parts.get(stage, {})})
                if name == "submit" and not out.get("locked"):
                    break
            return out
        answer = dict(arguments["answer"])
        for field_name in server._program_fields:
            value = answer.get(field_name)
            if value is not None and not (isinstance(value, (str, Path)) and Path(value).is_dir()):
                answer[field_name] = None
        arguments = {**arguments, "answer": server.stage_answer(answer)}
    return getattr(server, name)(arguments).content


def probe(run: Run, vr: VariantRun, cw: CheckWorld, *, purpose: str = "creator_local", notebook: bool = True):
    """A fresh run on a check world, for one test. The caller shuts it down."""
    server = open_run(vr.rt, run_dir=run.scratch("run"), world=cw.world, purpose=purpose,
                      host_secret=evaluation_secret(vr.rt), **run.open_options())
    if notebook:
        tool(server, "write_notebook", {"entry": ENTRY})
    return server


def _json(value) -> str:
    text = canonical_json(value)
    return text if len(text) <= 160 else text[:157] + "..."


def _problem_text(content: dict) -> str:
    bits = []
    for p in (content.get("problems") or [])[:3]:
        bits.append(f"{p.get('field')}: {p.get('rule')} (got {p.get('got')})" if isinstance(p, dict) else str(p))
    return "; ".join(bits) or str(content.get("message", ""))


# --- opening a variant, and A2 ---------------------------------------------------------------------------

def open_variant(run: Run, task: str, variant, reader_problems) -> VariantRun:
    vr = VariantRun(task=task, name=variant.name, variant=variant)
    vr.examples = Examples.read(run.folder, variant.name)
    vr.wet = variant.oracle.kind == "wet"
    options = run.runtime_options()
    try:
        vr.rt = open_runtime(run.folder, task, variant.name, backend=run.backend, **options)
    except RuntimeOpenError as e:
        vr.blocked = f"the sandbox could not be opened: {e}"
        return vr
    except Exception as e:  # noqa: BLE001 - a backend that cannot start is BroadBox's problem
        run.rec.error("A3", f"The `{run.backend}` backend could not start: {type(e).__name__}.", **run.where(vr))
        vr.blocked = "the runtime could not start (see A3)"
        return vr
    vr.variant = vr.rt.variant
    known = {(str(p.path), p.message) for p in reader_problems}
    own = [p for p in vr.rt.problems if (str(p.path), p.message) not in known]
    if any(p.test == "A3" for p in own):
        # A file that does not load defines no function; "the function is missing" would only repeat it.
        own = [p for p in own if p.test == "A3" or "does not define it" not in p.message]
    if own:
        config_problems(run, own)
    if vr.rt.problems:
        ids = sorted({p.test or "H5" for p in vr.rt.problems})
        vr.blocked = "the sandbox has problems that stop every run (see " + ", ".join(ids) + ")"
    try:
        vr.strategies = vr.rt.strategies()
    except Exception:  # noqa: BLE001
        vr.strategies = []
    schema = vr.rt.request_schema()
    if schema and vr.sends_requests:
        vr.facts["possible_requests"] = _possible_requests(vr, schema)
    if vr.rt.kit is not None:
        cols = vr.rt.kit.entity_columns()
        vr.facts["specimens"] = len({k[: len(cols)] for k in vr.rt.kit.cells}) if len(cols) == 1 and \
            cols[0] == vr.rt.kit.key_columns[0] else None
        if vr.facts["specimens"] is None and len(cols) == 1:
            vr.facts["specimens"] = len(vr.rt.kit.values.get(cols[0], ()))
    return vr


def _possible_requests(vr: VariantRun, schema) -> int | None:
    """Every different request the format allows. For a recorded table: the conditions that were measured."""
    if vr.rt.kit is not None:
        return len(vr.rt.kit.cells)
    return count_values(schema)


def build_worlds(run: Run, vr: VariantRun) -> None:
    """Test A2, and the check worlds every later test uses."""
    rec, rt, where = run.rec, vr.rt, run.where(vr)
    seeds = run.policy.check_seeds(run.mode) if rt.has_instances else [None]
    digests = {}
    for seed in seeds:
        label = world_label(seed)
        try:
            world = rt.build_world(seed)
        except (WorldError, ValueError) as e:
            detail = getattr(e, "detail", "")
            if detail:
                run.faults.add(f"A2, {label}", Fault("exception", detail, "instances"))
                summary = fault_summary(Fault("exception", detail, "instances"), run.folder)
                message = f"{str(e).rstrip('.')}: {summary} ({label})."
            else:
                message = f"{e} ({label})"
            fix = getattr(e, "fix", None) or (
                "Make `instances` return {\"public\": ..., \"hidden\": ...} of plain JSON values for every "
                "seed, and take every random choice from the seed." if rt.has_instances
                else "Correct the file named in the message.")
            place = getattr(e, "where", None) or ("sandbox.py: instances" if rt.has_instances
                                                  else "private/, public.json")
            rec.fail("A2", message, fix, where=place, world=label, measured={"seed": seed}, **where)
            vr.blocked = "a check world could not be built (see A2)"
            return
        fix_noise(world, run.sandbox.name, vr.task, vr.name, seed)
        rt.store.save(world)
        digests[label] = hidden_digest(world._hidden)
        vr.worlds.append(CheckWorld(label, seed, world))
    if rt.has_instances and len(seeds) > 1 and len(set(digests.values())) < len(digests):
        same = [a for a in digests if list(digests.values()).count(digests[a]) > 1]
        rec.fail("A2", f"`instances` built the same hidden state for different seeds ({', '.join(same)}).",
                 "Draw the hidden state from the seed, so that each seed gives another hidden instance.",
                 where="sandbox.py: instances", measured={"identical_worlds": same}, **where)
        vr.blocked = "the check worlds are not different hidden instances (see A2)"
        return
    if run.mode == "full" and rt.has_instances:
        # The same seeds in a second, fresh worker (in a container, with Docker): the same worlds again.
        try:
            other = open_runtime(run.folder, vr.task, vr.name, backend=run.backend, **run.runtime_options())
            try:
                for cw in vr.worlds:
                    again = other.build_world(cw.seed)
                    if hidden_digest(again._hidden) != digests[cw.label]:
                        rec.fail("A2", f"A second, fresh process built another world from the same seed "
                                 f"({cw.label}).", "Take every random choice of `instances` from the seed, and "
                                 "keep nothing between calls.", where="sandbox.py: instances", world=cw.label,
                                 **where)
                        vr.blocked = "worlds differ between two fresh processes (see A2)"
                        return
            finally:
                other.close()
        except (RuntimeOpenError, WorldError) as e:
            rec.error("A2", f"The second build could not run: {e}", **where)
            return
    missing = [n for n in answers.declared_lists(vr.variant)
               if not isinstance(vr.worlds[0].world.public.get(n), list)]
    if missing:
        for name in missing:
            field = next(f.name for f in vr.variant.final_submission.fields.values()
                         if name in [answers.list_name(k) for k in list(f.declaration.get("keys", ()))
                                     + [f.declaration.get(x) for x in ("from", "of") if f.declaration.get(x)]])
            rec.fail("H5", f"The final-submission field `{field}` points at `public:{name}`, and the public "
                     "description has no list of that name.",
                     f"Add the list `{name}` to `public.json`, or to the `public` part that `instances` returns, "
                     "or correct the name.", where=f"sandbox.json: final_submission.fields.{field}",
                     measured={"list": name}, **where)
        vr.blocked = "an answer field points at a public list that does not exist (see H5)"
        return
    rec.passed("A2", measured={"worlds": len(vr.worlds), "seeds": [cw.seed for cw in vr.worlds]}, **where)
    if vr.wet:
        try:
            vr.result_set = rt.sample_result_set()
        except ValueError as e:
            rec.fail("G3", str(e), "Keep exactly one sample results file, `private/sample_results.<ext>`, as "
                     "UTF-8 text.", where="private/", **where)
    for cw in vr.worlds:
        cw.scorer = Scorer(rt, cw.world, result_set=vr.result_set, faults=run.faults,
                           where=f"{vr.name}, {cw.label}", programs=_program_hook(run, vr, cw))


def _program_hook(run: Run, vr: VariantRun, cw: CheckWorld):
    """How `Scorer` gets the predictions of a program answer on this world: through the box server's phase 1."""
    if not vr.variant.final_submission.program_fields:
        return None
    from .programs import predictions_for

    return lambda answer: predictions_for(run, vr, cw, answer)


# --- requests for the tests ---------------------------------------------------------------------------------

def _on(run: Run, vr: VariantRun, cw: CheckWorld) -> str:
    """" for `variant` on check world X", leaving out what the sandbox does not have."""
    return ((f" for `{vr.name}`" if run.several_variants else "")
            + (f" on check world {cw.label}" if len(vr.worlds) > 1 else ""))


def valid_requests(run: Run, vr: VariantRun, cw: CheckWorld, count: int, seed: int = 0) -> list:
    """Generated requests that pass the format, the public rules and the held-out rule on this world. A world on
    which a first attempt drew `GIVE_UP_AFTER` requests and none passed is not tried again in this run, and the
    report says that only the example requests were used (2026-11-25)."""
    rt = vr.rt
    schema = rt.request_schema()
    if not schema:
        return []
    given_up = vr.facts.setdefault("generation_given_up", {})
    if cw.label in given_up:
        return []
    public = rt.public(cw.world)
    matcher = rt.matcher(cw.world)

    def accept(request) -> bool:
        verdict = rt.validate_request(exact(request), public, [])
        if isinstance(verdict, Fault) or not verdict.ok:
            return False
        return not matcher.match(exact(request))

    rng = np.random.default_rng([seed, cw.seed or 0, 20261118])
    stats: dict = {}
    found = generate_valid(schema, rng, count, accept=accept, stats=stats)
    if not found and stats["drawn"] >= GIVE_UP_AFTER:
        given_up[cw.label] = stats
        why = (f"{stats['refused']} were refused by the sandbox's rules (`validate_request` or the held-out rule)"
               if stats["refused"] else "none passed the request format")
        line = (f"`check` could not generate a valid request{_on(run, vr, cw)}: of {stats['drawn']} drawn from the "
                f"request format, {why}. The tests that use generated requests (A3, A4, A5, A10, E1, E2) used the "
                "example requests only. More example requests in `examples/` widen them.")
        if line not in vr.not_tested:
            vr.not_tested.append(line)
    return found


def _mode(vr: VariantRun) -> str:
    return "experiment" if vr.interactive else "final"


def _oracle(vr: VariantRun, cw: CheckWorld, request, counts=None):
    started = time.perf_counter()
    out = vr.rt.oracle(cw.world, plain(request), Call(mode=_mode(vr), counts=dict(counts or {})))
    return out, time.perf_counter() - started


# --- A3, A7, A8, A10, A11, H2: what `oracle` returns ---------------------------------------------------------

def _form(value, schema=None):
    """The form of a report: types and keys, no values. A map with free keys keeps only its value types."""
    if isinstance(value, bool):
        return "true or false"
    if isinstance(value, (int, float)) or type(value).__name__ == "Decimal":
        return "number"
    if isinstance(value, str):
        return "text"
    if value is None:
        return "null"
    if isinstance(value, list):
        items = (schema or {}).get("items") if isinstance(schema, dict) else None
        kinds = sorted({canonical_json(_form(v, items)) for v in value})
        return {"list of": [json.loads(k) for k in kinds]}
    if isinstance(value, dict):
        props = (schema or {}).get("properties") if isinstance(schema, dict) else None
        free = isinstance(schema, dict) and not props and schema.get("additionalProperties") not in (None, False)
        if free:
            extra = schema.get("additionalProperties")
            kinds = sorted({canonical_json(_form(v, extra if isinstance(extra, dict) else None))
                            for v in value.values()})
            return {"map of": [json.loads(k) for k in kinds]}
        return {k: _form(v, (props or {}).get(k)) for k, v in sorted(value.items())}
    return type(value).__name__


def _form_words(form) -> str:
    return canonical_json(form).replace('"', "")


def oracle_tests(run: Run, vr: VariantRun) -> None:
    rec, rt, where = run.rec, vr.rt, run.where(vr)
    ids = ("A3", "A7", "A8", "A10", "H2") + (("A11",) if run.mode == "full" else ())
    if not vr.sends_requests or "oracle" not in rt.functions:
        reason = "this variant has no experiments and no oracle to call"
        for test in ids:
            rec.skipped(test, reason, **where)
        return
    ex = vr.examples
    report_schema = vr.variant.experiment.report_schema
    n_generated = run.sample("generated_requests")
    crashes, mismatches, refusals, h2_bad, pending = [], [], 0, [], 0
    largest, slowest, calls = 0, 0.0, 0
    reports_by_request: dict = {}
    bulk_fields = vr.variant.effective.get("experiment", {}).get("bulk_fields") or ()
    max_seconds = float(vr.variant.experiment.max_seconds or 60)
    slow = []
    for cw in vr.worlds:
        requests = [("example", r) for r in ex.requests] + [("generated", r)
                                                            for r in valid_requests(run, vr, cw, n_generated)]
        if vr.facts.get("timed_out"):
            break
        for kind, request in requests:
            out, seconds = _oracle(vr, cw, request)
            calls += 1
            run.call_seconds["experiment"][0] += seconds
            run.call_seconds["experiment"][1] += 1
            slowest = max(slowest, seconds)
            if seconds > max_seconds:
                slow.append((cw.label, request, seconds))
            if isinstance(out, Fault):
                run.faults.add(f"A3, {vr.name}, {cw.label}, request {_json(request)}", out)
                crashes.append((cw.label, kind, request, fault_summary(out, run.folder)))
                if out.reason == "timeout":
                    # Every further call could wait for the whole time limit again; one is enough to report.
                    vr.facts["timed_out"] = True
                    break
                continue
            if isinstance(out, Refusal):
                refusals += 1
                if kind == "example":
                    h2_bad.append((cw.label, f"`oracle` refused the example request {_json(request)} with "
                                             "`Refused`"))
                continue
            if isinstance(out, PendingReport):
                # Measured outside the sandbox (14.2): its report is delivered later, so there is nothing to check.
                pending += 1
                continue
            if not isinstance(out, Report):
                crashes.append((cw.label, kind, request, f"`oracle` returned `{out.kind}`, which is not available "
                                                         "in this version"))
                continue
            # The report format describes what `oracle` returned, each `File` read as its path. What the agent
            # receives also has each declared bulk field as a file (report_files.bulk), as the box server does.
            report = report_files.with_paths(out.report, LAB_EXPERIMENT) if out.files else out.report
            problems = []
            try:
                delivered = report_files.bulk(out.report, bulk_fields)
                problems += [{"field": "report", "rule": p}
                             for p in report_files.problems(report_files.files_in(delivered))]
            except report_files.BulkError as e:
                delivered = out.report
                problems.append({"field": "report", "rule": f"a bulk field cannot be written as its format says: {e}"})
            largest = max(largest, len(compact(plain(report_files.with_paths(delivered, LAB_EXPERIMENT)))))
            # Compared with the files' contents (their digests), never with their paths alone (A10).
            text = compact(plain(out.report))
            reports_by_request.setdefault(canonical_json(request), {})[cw.label] = text
            vr.oracle_reports.setdefault((cw.label, canonical_json(request)),
                                         (request, canonical_json(plain(out.report))))
            problems += schema_problems(report, report_schema, root="report") if report_schema else []
            if problems:
                p = problems[0]
                mismatches.append((cw.label, kind, request,
                                   f"{p.get('field')}: {p.get('rule')}" if isinstance(p, dict) else str(p)))
            # `examples/report.json` is the report of the first example request; a program sandbox lists more.
            if kind == "example" and ex.report is not None and request is ex.requests[0]:
                real, shown = _form(report, report_schema), _form(plain(ex.report), report_schema)
                if real != shown:
                    h2_bad.append((cw.label, f"the report has the form {_form_words(real)}, and the example "
                                             f"report has the form {_form_words(shown)}"))
    measured = {"requests_tried": calls, "worlds": len(vr.worlds)}
    if crashes:
        first = crashes[0]
        rec.fail("A3", f"`oracle` failed on {len(crashes)} of {calls} valid requests. First: {first[3]}, on the "
                 f"{first[1]} request {_json(first[2])} ({first[0]}).",
                 "Make `oracle` return a report for every request the format and the public rules accept; a "
                 "request that should not run is refused by the request format or by `validate_request`, never "
                 "by an exception. The full traceback is in `.broadbox/check-faults.log`.",
                 where="sandbox.py: oracle" if rt.supplied.get("oracle") == "sandbox.py" else "oracle.replay",
                 measured={**measured, "failed": len(crashes), "first_request": plain(first[2]),
                           "failure": first[3]}, **where)
    else:
        rec.passed("A3", measured={**measured, "refused_by_oracle": refusals, "pending": pending}, **where)
    if mismatches:
        first = mismatches[0]
        rec.fail("A7", f"{len(mismatches)} of {calls} reports do not match the report format. First: "
                 f"{first[3]}, for the {first[1]} request {_json(first[2])} ({first[0]}).",
                 "Change `oracle` so that every report has the declared form, or correct "
                 "`experiment.report_schema`. A report that does not match is a fault for the agent, never a "
                 "report.", where="sandbox.json: experiment.report_schema; sandbox.py: oracle",
                 measured={**measured, "mismatched": len(mismatches), "first": first[3]}, **where)
    elif not report_schema:
        rec.unchecked("A7", "the sandbox has no report format (`experiment.report_schema`) and no example report "
                      "to draft one from", **where)
    elif crashes and len(crashes) == calls:
        rec.skipped("A7", "no report was returned (see A3)", **where)
    else:
        rec.passed("A7", measured=measured, **where)

    limit = run.policy.threshold("report.inline_limit_chars")
    vr.facts["largest_report_chars"], vr.facts["slowest_experiment_s"] = largest, round(slowest, 3)
    inline = "delivered inline" if largest <= limit - 600 else \
        f"too large to deliver inline (the limit is {limit} characters); the agent gets a summary and a file"
    rec.info("A8", f"Largest report: {largest} characters, {inline}. Slowest experiment: {slowest:.2f} seconds.",
             measured={"largest_report_chars": largest, "slowest_experiment_s": round(slowest, 3)}, **where)
    if run.mode == "full":
        if slow:
            w, request, seconds = slow[0]
            rec.fail("A11", f"{len(slow)} experiment(s) ran past `experiment.max_seconds` ({max_seconds:g} "
                     f"seconds). First: {_json(request)} took {seconds:.1f} seconds ({w}).",
                     "Make one experiment faster, or raise `experiment.max_seconds`.",
                     where="sandbox.json: experiment.max_seconds; sandbox.py: oracle",
                     measured={"slowest_s": round(slowest, 2), "max_seconds": max_seconds}, **where)
        else:
            rec.passed("A11", measured={"slowest_s": round(slowest, 3), "max_seconds": max_seconds}, **where)

    # A10: do reports carry information about the hidden state at all?
    distinct_worlds = any(len(set(by_world.values())) > 1 for by_world in reports_by_request.values())
    all_reports = {t for by_world in reports_by_request.values() for t in by_world.values()}
    differ = distinct_worlds if len(vr.worlds) > 1 else len(all_reports) > 1
    vr.facts["reports_differ"] = differ
    if not reports_by_request:
        rec.skipped("A10", "no report was returned (see A3)", **where)
    elif len(vr.worlds) == 1 and len(reports_by_request) < 2:
        rec.unchecked("A10", "only one request returned a report, so there is nothing to compare it with: no "
                      "other valid request could be generated from the request format", **where)
    elif not differ and len(vr.worlds) > 1:
        rec.fail("A10", f"No request returned a different report in another check world ({len(reports_by_request)} "
                 f"requests, each tried in {len(vr.worlds)} worlds): what an experiment returns does not depend on "
                 "the hidden system, so experiments cannot tell the agent which system it has.",
                 "Usually `oracle` does not read its `hidden` argument, or `instances` returns the same hidden "
                 "system for every seed. Make each report depend on the hidden system.",
                 where="sandbox.py: oracle", question_words={"what": "which hidden system it was run on"},
                 measured={"reports_differ": False, "requests": len(reports_by_request),
                           "worlds": len(vr.worlds)}, **where)
    elif not differ:
        rec.fail("A10", f"Every request returned the same report ({len(reports_by_request)} different requests "
                 "tried): what an experiment returns does not depend on what is asked, so experiments cannot "
                 "teach the agent anything.",
                 "Usually `oracle` does not read its `request` argument. Make each report depend on the request.",
                 where="sandbox.py: oracle", question_words={"what": "what was asked"},
                 measured={"reports_differ": False, "requests": len(reports_by_request)}, **where)
    else:
        rec.passed("A10", measured={"requests": len(reports_by_request), "distinct_reports": len(all_reports)},
                   **where)

    # H2: the example request runs and its report has the form of the example report.
    if not ex.requests or ex.report is None:
        missing = ex.path("request.json") if not ex.requests else ex.path("report.json")
        rec.fail("H2", f"`{missing}` is missing, so the specification's example cannot be run.",
                 f"Write the scientist's Example line down as `{ex.path('request.json')}` and "
                 f"`{ex.path('report.json')}` (the report's numbers are invented; only its form matters).",
                 where=missing, **where)
    elif h2_bad:
        w, text = h2_bad[0]
        rec.fail("H2", f"On the example request, {text} ({w}).",
                 f"Correct `{ex.path('report.json')}` so that it has the form of a real report, or correct "
                 "`oracle`; then check the specification's Example line with the scientist.",
                 where=f"{ex.path('report.json')}; SPECIFICATION.md (`Example`)",
                 measured={"worlds_with_another_form": len(h2_bad)}, **where)
    elif any(k == "example" for _, k, _, _ in crashes):
        rec.skipped("H2", "`oracle` failed on the example request (see A3)", **where)
    else:
        rec.passed("H2", **where)


# --- A4: repeatability ---------------------------------------------------------------------------------------

def repeatability(run: Run, vr: VariantRun) -> None:
    rec, rt, where = run.rec, vr.rt, run.where(vr)
    problems = []
    tried = 0
    if vr.sends_requests and "oracle" in rt.functions:
        for i, cw in enumerate(vr.worlds):
            other = vr.worlds[(i + 1) % len(vr.worlds)]
            # A3 already sent its requests on this world, followed by many other calls: one fresh call of each of
            # its first four, compared with A3's report, tests both that the same inputs give the same report and
            # that nothing is kept between calls (2026-11-25; it used to make four or five calls per request).
            earlier = [kept for key, kept in vr.oracle_reports.items()
                       if key[0] == cw.label][:run.sample("repeat_requests")]
            for request, text in earlier:
                later, _ = _oracle(vr, cw, request)
                tried += 1
                if isinstance(later, Report) and canonical_json(plain(later.report)) != text:
                    problems.append((cw.label, f"`oracle` gave two different reports for the same request "
                                               f"{_json(request)} with the same inputs", "sandbox.py: oracle"))
            requests = [] if earlier else list(vr.examples.requests[:1]) + valid_requests(run, vr, cw, 3, seed=4)
            for request in requests:
                # The same call three times: twice in a row, then again after calls on another world (or, with
                # one fixed world, after other requests).
                first, _ = _oracle(vr, cw, request)
                again, _ = _oracle(vr, cw, request)
                if len(vr.worlds) > 1:
                    _oracle(vr, other, (vr.examples.requests[:1] or [request])[0])
                else:
                    for extra in valid_requests(run, vr, cw, 2, seed=5):
                        _oracle(vr, cw, extra)
                later, _ = _oracle(vr, cw, request)
                tried += 1
                reports = {canonical_json(plain(x.report)) for x in (first, again, later) if isinstance(x, Report)}
                if len(reports) > 1:
                    problems.append((cw.label, f"`oracle` gave two different reports for the same request "
                                               f"{_json(request)} with the same inputs", "sandbox.py: oracle"))
    answer = _an_answer(vr)
    if answer is not None:
        for cw in vr.worlds:
            scores = [cw.scorer.score(answer) for _ in range(run.sample("repeat_scorings"))]
            for r in cw.scorer.computed:
                values = {canonical_json(s.get(r.name, {}).get("per_seed") or s.get(r.name, {}).get("status"))
                          for s in scores}
                if len(values) > 1:
                    which = "`oracle` in final mode" if vr.variant.report_is_evaluation else "`evaluate`"
                    problems.append((cw.label, f"{which} gave different values of `{r.name}` for the same answer "
                                               "and the same evaluation seed",
                                     "sandbox.py: " + ("oracle" if vr.variant.report_is_evaluation else "evaluate")))
    if problems:
        w, text, place = problems[0]
        rec.fail("A4", f"{text} ({w}).",
                 "Keep nothing between calls, and take every random choice from `context.rng()` or "
                 "`context.seed()`, so that the same world, request and inputs always give the same result.",
                 where=place, measured={"differences": len(problems), "requests_tried": tried}, **where)
    else:
        rec.passed("A4", measured={"requests_tried": tried}, **where)


def _an_answer(vr: VariantRun):
    """An answer to score twice: the example final submission, or nothing when there is none."""
    sub = vr.examples.submission if vr.examples is not None else None
    return plain(sub) if isinstance(sub, dict) else None


# --- B1: the examples pass ------------------------------------------------------------------------------------

def key_mismatches(vr: VariantRun, public: dict, submission: dict) -> list[tuple[str, str, bool]]:
    """Where an example answer names items that a public list does not hold, or leaves out items it holds:
    (field, list name, the list is a held-out set that BroadBox picks). The usual cause is a list that changed
    after the example was written."""
    out = []
    fields = vr.variant.final_submission.fields

    def picked(name: str) -> bool:
        decl = vr.variant.held_out.get(name)
        return decl is not None and isinstance(decl.cases, dict) and "pick" in decl.cases

    for name, f in fields.items():
        value, d = submission.get(name), f.declaration
        try:
            if f.type == "values":
                level = [value]
                for key in d.get("keys", ()):
                    listed = {answers.item_key(i) for i in answers.public_list(public, key)}
                    nodes = [n for n in level if isinstance(n, dict)]
                    given = {str(k) for n in nodes for k in n}
                    if nodes and (given - listed or any(listed - {str(k) for k in n} for n in nodes)):
                        out.append((name, answers.list_name(key), picked(answers.list_name(key))))
                    level = [v for n in nodes for v in n.values()]
            elif f.type in ("selection", "ranking", "choice"):
                key = d.get("of") if f.type == "ranking" else d.get("from")
                listed = {answers.item_key(i) for i in answers.public_list(public, key)}
                given = value if isinstance(value, list) else [value]
                names = {answers.item_key(v) for v in given if not isinstance(v, (dict, list)) or (
                    isinstance(v, dict) and "id" in v)}
                if names - listed or (f.type == "ranking" and listed - names):
                    out.append((name, answers.list_name(key), picked(answers.list_name(key))))
        except (answers.ConfigurationError, TypeError, ValueError):
            continue
    return out


def _example_fix(run: Run, vr: VariantRun, public: dict, file: str) -> str:
    """What to do about an example final submission that is refused."""
    shared = file == "examples/submission.json" and len(run.variants) > 1
    own = f" A variant whose answer has other keys keeps its own example in `examples/{vr.name}/submission.json`."
    found = key_mismatches(vr, public, plain(vr.examples.submission))
    if not found:
        return "Correct the example so that it is a valid answer for this variant." + own
    field, name, was_picked = found[0]
    text = f"The keys of `{field}` in the example do not match the public list `{name}` as it is now."
    if was_picked:
        text += (" BroadBox picks the held-out cases from the sandbox's `name`, so the list changed when the name "
                 "changed.")
    if shared:
        return (text + f" If the example still fits another variant, write this variant's own example in "
                f"`examples/{vr.name}/submission.json`; otherwise rewrite `{file}` for the list as it is now.")
    return (text + f" Rewrite the example answer for the list as it is now, or delete `{file}` and run `check` "
            "again, which drafts a new one with placeholder values.")



def examples_pass(run: Run, vr: VariantRun) -> None:
    rec, rt, where, ex = run.rec, vr.rt, run.where(vr), vr.examples
    failed = False
    for file, sentence in ex.problems:
        rec.fail("B1", sentence, "Correct the file so that it holds valid JSON.", where=file, **where)
        failed = True
    if vr.sends_requests and not ex.requests and not any(f.endswith("request.json") for f, _ in ex.problems):
        rec.fail("B1", f"`{ex.path('request.json')}` is missing.",
                 "Add one example request (or a list of them, one per kind of experiment), written from the "
                 "specification's Example line.", where=ex.path("request.json"), **where)
        failed = True
    # A program cannot be drafted (8.7): the example program is the creator's to write.
    from .programs import example_program_fix, executor_failed

    fields = vr.variant.final_submission.fields
    missing_programs = [f for f in vr.variant.final_submission.program_fields.values()
                        if not ex.program_path(f).is_dir()]
    for f in missing_programs:
        rel = ex.path(f"{SUBMISSION_FILES}/{f.folder_name}")
        rec.fail("B1", f"There is no example program for `{f.name}`: `{rel}/` does not exist, so the example final "
                 "submission cannot be handed in.", example_program_fix(vr, f), where=f"{rel}/",
                 measured={"field": f.name}, **where)
        failed = True
    programs_only = bool(fields) and all(f.type == "program" for f in fields.values())
    if missing_programs and programs_only:
        pass    # the answer is its programs alone, and the missing ones are named above
    elif ex.submission is None and not any(f.endswith("submission.json") for f, _ in ex.problems):
        why = vr.facts.get("no_example_draft")
        rec.fail("B1", f"`{ex.path('submission.json')}` is missing" + (f", and `check` could not draft it: {why}."
                                                                         if why else "."),
                 "Add one example final submission in the answer format, with invented values." if why else
                 "Run `broadbox check` without `--no-write`, which drafts one with placeholder values, or add one "
                 "example final submission in the answer format yourself.",
                 where=ex.path("submission.json"), **where)
        failed = True
    elif not isinstance(ex.submission, dict) and ex.submission is not None:
        rec.fail("B1", f"`{ex.path('submission.json')}` does not hold one JSON object.",
                 "Write the example final submission as one object with a key for each answer field.",
                 where=ex.path("submission.json"), **where)
        failed = True
    # B1 asks only whether each example request is accepted: after the first real report, that report stands in
    # for `oracle`'s reply, and A3 runs every example for real (2026-11-25).
    injector = _Injector(rt.backend)
    rt.backend = injector
    try:
        _examples_through_server(run, vr, ex, rt, injector, where, missing_programs, failed)
    finally:
        rt.backend = injector.inner


def _examples_through_server(run, vr, ex, rt, injector, where, missing_programs, failed: bool) -> None:
    from .programs import executor_failed

    rec = run.rec
    for cw in vr.worlds:
        server = probe(run, vr, cw)
        try:
            for request in ex.requests:
                if vr.interactive:
                    injector.next = injector.stand_in()
                    out = tool(server, "run_experiment", {"request": plain(request), "rationale": RATIONALE})
                    injector.next = None
                    if out.get("ok") or out.get("code") == "server_fault":
                        continue   # a fault is creator code failing, which A3 reports with its cause
                    code, text = out.get("code"), _problem_text(out)
                else:
                    schema = rt.request_schema() or {"type": "object"}
                    found = schema_problems(exact(plain(request)), schema, root="request")
                    verdict = rt.validate_request(exact(plain(request)), rt.public(cw.world), [])
                    rules = [] if isinstance(verdict, Fault) else list(verdict.problems)
                    if not found and not rules:
                        continue
                    code = "invalid_request"
                    text = _problem_text({"problems": found}) if found else "; ".join(
                        p if isinstance(p, str) else str(p.get("message")) for p in rules)
                failed = True
                if code == "held_out":
                    rec.fail("B1", f"The example request {_json(request)} is refused, because it names a held-out "
                             f"case: {text} ({cw.label}).",
                             "Choose an example the agent can run: one that names no held-out case.",
                             where=ex.path("request.json"), world=cw.label, measured={"code": code}, **where)
                else:
                    rec.fail("B1", f"The example request {_json(request)} is refused with `{code}`: {text} "
                             f"({cw.label}).", "Correct the example request, or the request format, so that the "
                             "specification's own example is a valid request.",
                             where=f"{ex.path('request.json')}; sandbox.json: experiment.request_schema",
                             world=cw.label, measured={"code": code}, **where)
            if isinstance(ex.submission, dict) and not missing_programs:
                out = tool(server, "check_submission", {"answer": plain(ex.submission)})
                if not out.get("ok") and out.get("code") != "server_fault":
                    failed = True
                    total = out.get("problems_total") or len(out.get("problems") or [])
                    mismatched = key_mismatches(vr, cw.world.public, plain(ex.submission))
                    rec.fail("B1", f"The example final submission is refused with `{out.get('code')}` "
                             f"({total} problem(s)). First: {_problem_text(out)} ({cw.label}).",
                             _example_fix(run, vr, cw.world.public, ex.path("submission.json")),
                             where=f"{ex.path('submission.json')}; sandbox.json: final_submission.fields",
                             world=cw.label,
                             measured={"code": out.get("code"), "problems": total,
                                       "keys_not_in_list": [f"{field}: {name}" for field, name, _ in mismatched]},
                             **where)
                elif executor_failed(out):
                    failed = True
                    rec.error("B1", f"BroadBox's executor could not run the example program ({cw.label}).",
                              world=cw.label, **where)
                elif out.get("code") == "server_fault":
                    failed = True
                    rec.fail("B1", f"A validator of the sandbox failed on the example final submission "
                             f"({cw.label}).", "Make `validate_submission` return a list of problems for every "
                             "answer; the traceback is in `.broadbox/check-faults.log`.",
                             where="public.py: validate_submission", world=cw.label, **where)
        finally:
            server.shutdown()
        if failed:
            break
    if not failed:
        rec.passed("B1", **where)


# --- A5: repeats, replay and lists whose order does not matter ------------------------------------------------

def _lists(request, schema, path="request"):
    """(path, list, marked unordered) for every list in a request with two or more different items."""
    if isinstance(request, dict):
        props = (schema or {}).get("properties", {}) if isinstance(schema, dict) else {}
        for k, v in request.items():
            yield from _lists(v, props.get(k, {}), f"{path}.{k}")
    elif isinstance(request, list):
        items = (schema or {}).get("items", {}) if isinstance(schema, dict) else {}
        if len({canonical_json(x) for x in request}) > 1:
            yield path, request, bool(isinstance(schema, dict) and schema.get("unordered"))
        for i, v in enumerate(request):
            yield from _lists(v, items, f"{path}[{i}]")


def _reversed_at(request, target, path="request"):
    if path == target and isinstance(request, list):
        return request[::-1]
    if isinstance(request, dict):
        return {k: _reversed_at(v, target, f"{path}.{k}") for k, v in request.items()}
    if isinstance(request, list):
        return [_reversed_at(v, target, f"{path}[{i}]") for i, v in enumerate(request)]
    return request


def repeats(run: Run, vr: VariantRun) -> None:
    rec, rt, where = run.rec, vr.rt, run.where(vr)
    if not vr.interactive or not vr.examples.requests:
        rec.skipped("A5", "this variant has no experiments" if not vr.interactive
                    else "there is no example request (see B1)", **where)
        return
    declared = vr.variant.repeats
    request = plain(vr.examples.requests[0])
    failed = False
    for cw in vr.worlds:
        server = probe(run, vr, cw)
        log = []
        try:
            first = tool(server, "run_experiment", {"request": request, "rationale": RATIONALE})
            if not first.get("ok"):
                rec.skipped("A5", "the example request did not return a report (see A3 and B1)", **where)
                return
            second = tool(server, "run_experiment", {"request": request, "rationale": RATIONALE})
            log = [(request, first.get("report"))]
            if declared == "same":
                if not (second.get("ok") and second.get("repeat_of") == first.get("experiment")
                        and second.get("cost") == 0 and second.get("report") == first.get("report")):
                    rec.error("A5", "With `repeats: same`, the box server did not return the earlier report at "
                              f"no charge for a repeated request ({cw.label}).", part="repeats", **where)
                    failed = True
            else:
                run_count = (second.get("budget") or {}).get("experiments_run")
                if not second.get("ok") or run_count != 2:
                    rec.fail("A5", f"With `repeats: fresh`, a repeated request was not run and charged again "
                             f"({cw.label}): {second.get('code') or 'no new experiment'}.",
                             "Check the rule that refuses the repeat, or set `repeats` to `same`.", part="repeats",
                             where="sandbox.json: repeats", world=cw.label, **where)
                    failed = True
                else:
                    log.append((request, second.get("report")))
                out, _ = _oracle(vr, cw, request)
                if isinstance(out, Report) and not out.draws:
                    rec.fail("A5", "`repeats` is `fresh`, and `oracle` took no random draw from `context` for the "
                             f"example request ({cw.label}). A repeat would be charged for a report whose noise "
                             "BroadBox cannot count.",
                             "Draw the noise from `context.rng()` or `context.seed()`, or set `repeats` to `same` "
                             "if a repeated experiment gives the same result.", part="repeats",
                             where="sandbox.py: oracle; sandbox.json: repeats", world=cw.label,
                             measured={"draws": 0}, **where)
                    failed = True
            for extra in valid_requests(run, vr, cw, 3, seed=6):
                out = tool(server, "run_experiment", {"request": plain(extra), "rationale": RATIONALE})
                if out.get("ok") and not out.get("repeat_of"):
                    log.append((plain(extra), out.get("report")))
        finally:
            server.shutdown()
        # Replaying the run's log on a fresh run of the same world reproduces every report.
        replay = probe(run, vr, cw)
        try:
            for sent, report in log:
                out = tool(replay, "run_experiment", {"request": sent, "rationale": RATIONALE})
                if not out.get("ok") or canonical_json(out.get("report")) != canonical_json(report):
                    rec.fail("A5", f"Replaying a run's experiments did not reproduce the report of {_json(sent)} "
                             f"({cw.label}).", "Keep nothing between calls of `oracle` and take every random "
                             "choice from `context`, so that a run can be replayed from its log.", part="repeats",
                             where="sandbox.py: oracle", world=cw.label, **where)
                    failed = True
                    break
        finally:
            replay.shutdown()
        if failed:
            break
    # A list sent in another order returns the same report, and is not marked `unordered`.
    cw = vr.worlds[0]
    schema = rt.request_schema()
    flagged = []
    for path, _, unordered in _lists(request, schema):
        if unordered:
            continue
        a, _ = _oracle(vr, cw, request)
        b, _ = _oracle(vr, cw, _reversed_at(request, path))
        if isinstance(a, Report) and isinstance(b, Report) \
                and canonical_json(plain(a.report)) == canonical_json(plain(b.report)):
            flagged.append(path)
    if flagged:
        rec.fail("A5", f"The report of the example request is the same when the list `{flagged[0]}` is sent in "
                 "reverse order, and the list is not marked `unordered`. The two orders count as two different "
                 "experiments, and each is charged.",
                 f"If the order carries no meaning, add `\"unordered\": true` to `{flagged[0]}` in the request "
                 "format; otherwise say what the order means in this flag's note.", part="permuted_list",
                 where="sandbox.json: experiment.request_schema", measured={"lists": flagged}, **where)
    if not failed and not flagged:
        rec.passed("A5", measured={"repeats": declared}, **where)


# --- A6: charging and refusals ---------------------------------------------------------------------------------

def one_at_a_time(run: Run, vr: VariantRun) -> None:
    """A14 (decision D24): with `experiment.one_at_a_time`, a second example request sent while a slow first one
    runs is refused, free, with `experiment_running`, and accepted once the first is stored. The first is made
    slow by holding its measurement (the box server's test hook) and answering `running` at once."""
    import threading

    rec, where, ex = run.rec, run.where(vr), vr.examples
    if not vr.variant.experiment.one_at_a_time:
        rec.skipped("A14", "`experiment.one_at_a_time` is off in this variant", **where)
        return
    if not vr.sends_requests or not vr.interactive or not ex.requests:
        rec.skipped("A14", "the agent sends no experiments one after another in this variant", **where)
        return
    cw = vr.worlds[0]
    first_request = plain(ex.requests[0])
    second_request = plain(ex.requests[1] if len(ex.requests) > 1 else ex.requests[0])
    server = open_run(vr.rt, run_dir=run.scratch("run"), world=cw.world, purpose="creator_local",
                      host_secret=evaluation_secret(vr.rt), **{**run.open_options(), "reply_seconds": 0})
    gate = threading.Event()
    server._measure_gate = gate
    try:
        tool(server, "write_notebook", {"entry": ENTRY})
        first = tool(server, "run_experiment", {"request": first_request, "rationale": RATIONALE})
        if not (first.get("ok") and first.get("state") == "running"):
            rec.fail("A14", "The first example request did not stay running while held: "
                     f"{_problem_text(first)}.", "Send the example request in `examples/request.json` that the "
                     "sandbox accepts.", where="examples/request.json", **where)
            return
        before = tool(server, "status")["budget"]
        second = tool(server, "run_experiment", {"request": second_request, "rationale": RATIONALE})
        refused = second.get("ok") is False and second.get("code") == "experiment_running" \
            and second.get("charged") is False and second.get("budget") == before
        gate.set()
        for _ in range(50):
            if not tool(server, "status", {"wait_seconds": 5})["running"]:
                break
        third = tool(server, "run_experiment", {"request": second_request, "rationale": RATIONALE})
        accepted = third.get("ok") is True or third.get("code") not in (None, "experiment_running")
        if refused and accepted:
            rec.passed("A14", measured={"refused_while_running": True, "accepted_after": True}, **where)
        else:
            rec.fail("A14", "With `experiment.one_at_a_time`, a request sent while another experiment ran was "
                     + ("not refused with `experiment_running`" if not refused else "still refused after the first "
                        "experiment was stored") + f": {_problem_text(second if not refused else third)}.",
                     "This is BroadBox's own rule; send the check report to BroadBox.",
                     where="sandbox.json: experiment.one_at_a_time", **where)
    finally:
        gate.set()
        server.shutdown()


def charging(run: Run, vr: VariantRun) -> None:
    rec, rt, where, ex = run.rec, vr.rt, run.where(vr), vr.examples
    if not vr.sends_requests:
        rec.skipped("A6", "the agent sends no requests in this variant", **where)
        return
    cw = vr.worlds[0]
    invalid = [(file, plain(request), None, 0) for file, request in ex.refused]
    try:
        invalid += [(f"the replay kit's derived example ({e.kind})", plain(e.request), e.code, e.reads_before)
                    for e in rt.invalid_examples(cw.world)]
    except Exception:  # noqa: BLE001 - the kit could not derive them; its own tests cover that
        pass
    failed = False
    request_field = next((n for n, f in vr.variant.final_submission.fields.items() if f.type == "request"), None)
    server = probe(run, vr, cw)
    try:
        before = tool(server, "status")["budget"]
        for file, request, expected, reads_before in invalid:
            if vr.interactive:
                for _ in range(reads_before):
                    tool(server, "run_experiment", {"request": request, "rationale": RATIONALE})
                made = tool(server, "status")["budget"]["experiments_run"]
                result = server.run_experiment({"request": request, "rationale": RATIONALE})
                out = result.content
                after = tool(server, "status")["budget"]["experiments_run"]
                refused = (not out.get("ok")) and out.get("code") in ("invalid_request", "held_out") \
                    and result.is_error and after == made
            else:
                if request_field is None or not isinstance(ex.submission, dict):
                    continue
                answer = server.stage_answer({**plain(ex.submission), request_field: request})
                result = server.check_submission({"answer": answer})
                out = result.content
                refused = (not out.get("ok")) and out.get("code") == "invalid_submission"
            if refused and (expected is None or out.get("code") == expected or not vr.interactive):
                continue
            failed = True
            if out.get("ok"):
                what = "was run and charged" if vr.interactive else "was accepted as a design"
            elif out.get("code") == "server_fault":
                what = "reached creator code, which failed on it (the agent gets `server_fault`, with no reason)"
            else:
                what = f"was refused with `{out.get('code')}`" + (f", not `{expected}`" if expected else "")
            if file.startswith("the replay kit"):
                rec.error("A6", f"{file}, {_json(request)}, {what}.", part="invalid_examples", **where)
            else:
                rec.fail("A6", f"The request in `{file}`, {_json(request)}, must be refused, and it {what}.",
                         "Put the rule this example breaks into the request format "
                         "(`experiment.request_schema`) or into `validate_request` in `public.py`. An invalid "
                         "request is refused at no charge and never gets a report, also not one that says "
                         "\"error\".", part="invalid_examples",
                         where=f"{file}; sandbox.json: experiment.request_schema",
                         measured={"ended_as": "charged" if out.get("ok") else out.get("code")}, **where)
        # Guarantees of the box server: malformed calls are refused free and count toward no limit.
        if vr.interactive:
            made = tool(server, "status")["budget"]
            for arguments in ("not an object", {"request": 5, "rationale": RATIONALE}, {"request": {}},
                              {"rationale": RATIONALE}, {"request": {"__no_such_field__": 1}, "rationale": RATIONALE}):
                result = server.run_experiment(arguments)
                out = result.content
                if out.get("ok") or not result.is_error or out.get("charged") is not False:
                    rec.error("A6", f"A malformed call ({_json(arguments)}) was not refused free as an error "
                              "result.", part="charging", **where)
                    failed = True
            if tool(server, "status")["budget"] != made:
                rec.error("A6", "Refused calls changed the budget or the count of experiments.",
                          part="refused_calls_uncounted", **where)
                failed = True
            if ex.requests:
                spent = tool(server, "status")["budget"].get("experiments_run", 0)
                out = tool(server, "run_experiment", {"request": plain(ex.requests[0]), "rationale": RATIONALE})
                now = tool(server, "status")["budget"].get("experiments_run", 0)
                if out.get("ok") and not out.get("repeat_of") and now != spent + 1:
                    rec.error("A6", "One charged experiment moved the count of experiments by another number "
                              "than one.", part="charging", **where)
                    failed = True
        del before
    finally:
        server.shutdown()
    if failed:
        return
    if not ex.refused and rt.kit is None:
        rec.unchecked("A6", "there are no invalid example requests (`examples/refused/`), so the rules the "
                      "specification states for requests were not tested; the box server's own guarantees passed",
                      part="invalid_examples", **where)
    else:
        rec.passed("A6", measured={"invalid_examples": len(invalid)}, **where)


# --- B2: near-miss submissions --------------------------------------------------------------------------------

def near_misses(vr: VariantRun, public: dict) -> list[tuple[str, dict]]:
    """Answers that break exactly one rule of the declaration, built from the example final submission."""
    base = plain(vr.examples.submission)
    fields = vr.variant.final_submission.fields
    out = [("with a field that the answer format does not have", {**base, "__no_such_field__": 1})]
    for name, f in fields.items():
        if name not in base:
            continue
        d, value = f.declaration, base[name]
        if f.required:
            out.append((f"without the required field `{name}`", {k: v for k, v in base.items() if k != name}))

        def with_value(new, name=name):
            return {**base, name: new}

        if f.type == "values" and isinstance(value, dict) and value:
            first = next(iter(value))
            out.append((f"with one key of `{name}` missing", with_value({k: v for k, v in value.items()
                                                                         if k != first})))
            out.append((f"with an unknown key in `{name}`", with_value({**value, "__no_such_key__": value[first]})))

            def leaf(node, new):
                if isinstance(node, dict) and node:
                    k = next(iter(node))
                    return {**node, k: leaf(node[k], new)}
                return new

            out.append((f"with text in place of a number in `{name}`", with_value(leaf(value, "not a number"))))
            if d.get("max") is not None:
                out.append((f"with a value of `{name}` above its maximum",
                            with_value(leaf(value, float(d["max"]) + 1))))
            if d.get("min") is not None:
                out.append((f"with a value of `{name}` below its minimum",
                            with_value(leaf(value, float(d["min"]) - 1))))
        elif f.type == "number":
            out.append((f"with text in place of the number `{name}`", with_value("not a number")))
            if d.get("max") is not None:
                out.append((f"with `{name}` above its maximum", with_value(float(d["max"]) + 1)))
            if d.get("min") is not None:
                out.append((f"with `{name}` below its minimum", with_value(float(d["min"]) - 1)))
        elif f.type == "text":
            out.append((f"with a number in place of the text `{name}`", with_value(5)))
            if d.get("max_chars") is not None:
                out.append((f"with `{name}` longer than allowed", with_value("x" * (int(d["max_chars"]) + 1))))
        elif f.type in ("selection", "ranking") and isinstance(value, list) and value:
            out.append((f"with one item of `{name}` missing", with_value(value[1:])))
            out.append((f"with an item of `{name}` given twice", with_value(value[:-1] + [value[0]])
                        if len(value) > 1 else with_value(value + value)))
            out.append((f"with an unknown item in `{name}`", with_value(value[:-1] + ["__no_such_item__"])))
        elif f.type == "choice":
            out.append((f"with an unknown item as `{name}`", with_value("__no_such_item__")))
        elif f.type == "set" and isinstance(value, list):
            out.append((f"with `{name}` not a list", with_value("not a list")))
            if d.get("count") is not None:
                out.append((f"with one member of `{name}` missing", with_value(value[1:])))
        elif f.type == "table" and isinstance(value, list) and value and isinstance(value[0], dict):
            columns = d.get("columns") or {}
            row, rest = value[0], value[1:]
            if row:
                first = next(iter(row))
                out.append((f"with a row of `{name}` missing the column `{first}`",
                            with_value([{k: v for k, v in row.items() if k != first}] + rest)))
            out.append((f"with a row of `{name}` holding an unknown column",
                        with_value([{**row, "__no_such_column__": "x"}] + rest)))
            for column, spec in columns.items():
                kind = (spec or {}).get("type")
                if kind == "number":
                    out.append((f"with text in the number column `{column}` of `{name}`",
                                with_value([{**row, column: "not a number"}] + rest)))
                elif kind == "choice":
                    out.append((f"with an unknown value in the column `{column}` of `{name}`",
                                with_value([{**row, column: "__no_such_item__"}] + rest)))
            if d.get("max_rows") is not None and int(d["max_rows"]) <= 10_000:
                out.append((f"with more rows of `{name}` than allowed",
                            with_value(value + [row] * (int(d["max_rows"]) + 1 - len(value)))))
        elif f.type == "request" and isinstance(value, dict):
            out.append((f"with an unknown field inside `{name}`", with_value({**value, "__no_such_field__": 1})))
            if value:
                first = next(iter(value))
                out.append((f"with `{first}` missing inside `{name}`",
                            with_value({k: v for k, v in value.items() if k != first})))
    return out


def near_miss_test(run: Run, vr: VariantRun) -> None:
    rec, where = run.rec, run.where(vr)
    if not isinstance(vr.examples.submission, dict):
        rec.skipped("B2", "there is no example final submission to build near-misses from (see B1)", **where)
        return
    cw = vr.worlds[0]
    server = probe(run, vr, cw)
    accepted, tried = [], 0
    try:
        ok = tool(server, "check_submission", {"answer": plain(vr.examples.submission)})
        if not ok.get("ok"):
            rec.skipped("B2", "the example final submission is refused (see B1)", **where)
            return
        misses = near_misses(vr, cw.world.public)
        for words, answer in misses:
            try:
                out = tool(server, "check_submission", {"answer": answer})
            except Unwritable:
                continue        # a near-miss its field's file format cannot express: no agent can send it
            tried += 1
            if out.get("ok"):
                accepted.append(words)
        last = tool(server, "submit", {"answer": misses[0][1]})
        locked = tool(server, "status").get("stage_locked")
        if last.get("ok") or last.get("locked") or locked:
            rec.error("B2", "A refused final submission locked the run.", part="never_locks", **where)
            return
    finally:
        server.shutdown()
    if accepted:
        rec.fail("B2", f"{len(accepted)} of {tried} near-miss answers were accepted. First: an answer "
                 f"{accepted[0]}.", "Tighten the declaration of that field in `final_submission.fields`, or add "
                 "the rule to `validate_submission` in `public.py`, so that the answer is refused before the "
                 "lock.", part="refused", where="sandbox.json: final_submission.fields",
                 measured={"tried": tried, "accepted": accepted}, **where)
    else:
        rec.passed("B2", measured={"near_misses_refused": tried}, **where)


# --- the example final submission through the whole pipeline: B4, C7, E12, G3, and the scoring self-test -------

def pipeline(run: Run, vr: VariantRun) -> None:
    rec, rt, where = run.rec, vr.rt, run.where(vr)
    computed = [r for r in vr.variant.results if r.method == "computed"]
    sub = vr.examples.submission if isinstance(vr.examples.submission, dict) else None
    b4_failed = c7_failed = False

    for cw in vr.worlds:
        # C7, the box server's part: a run with no submission has no number.
        server = probe(run, vr, cw, notebook=False)
        try:
            server.close("agent_finished")
            record = server.evaluate(sample=vr.wet and vr.result_set is not None)
            bad = [n for n, r in record["results"].items() if r.get("status") != "missing" or "value" in r]
            if bad:
                rec.error("C7", f"A run with no final submission got a status other than `missing`, or a number, "
                          f"for {', '.join(bad)} ({cw.label}).", part="missing_submission", **where)
                c7_failed = True
        finally:
            server.shutdown()

        # C7, creator code: an absent scored field never gives a number.
        if "evaluate" in rt.functions and rt.supplied.get("evaluate") == "sandbox.py" and computed \
                and not vr.variant.report_is_evaluation and not c7_failed:
            scored_names = [n for n, f in vr.variant.final_submission.fields.items() if f.scored]
            base = {n: v for n, v in plain(sub or {}).items() if n in scored_names}
            trials = [("no scored field at all", {})] + [
                (f"the scored field `{n}` absent", {k: v for k, v in base.items() if k != n})
                for n in scored_names if n in base and len(scored_names) > 1]
            for words, partial in trials:
                out = rt.evaluate(cw.world, formats.for_creator(vr.variant, partial),
                                  Call(mode="final", result_set=vr.result_set))
                if isinstance(out, Fault):
                    continue
                numbers = {n: v.value for n, v in out.results.items() if v.status == "scored"}
                if numbers:
                    name, value = next(iter(numbers.items()))
                    rec.fail("C7", f"`evaluate` returned a number for `{name}` ({value:g}) with {words} "
                             f"({cw.label}). A missing answer written as a number outranks real answers.",
                             "Return `missing(\"...\")` from `broadbox` for a result whose answer is absent, "
                             "never 0 and never a default value.", part="absent_field",
                             where="sandbox.py: evaluate", world=cw.label,
                             measured={"result": name, "value": value, "submission": words}, **where)
                    c7_failed = True
                    break

        if sub is None:
            continue
        # The example final submission, handed in and evaluated by the box server.
        server = probe(run, vr, cw, purpose="standard")
        try:
            out = tool(server, "submit", {"answer": plain(sub)})
            if not out.get("ok"):
                continue
            sample = vr.wet and vr.result_set is not None
            record = server.evaluate(sample=sample)
            results = record["results"]
            locked = plain(server.locked_submission())
            # A program answer is scored here on the predictions this run froze, so the self-test below
            # compares the two scorings of the same predictions (8.7 phase 2).
            frozen = frozen_predictions(server) if vr.variant.final_submission.program_fields else None
            for r in computed:
                entry = results.get(r.name, {})
                if entry.get("status") == "evaluation_error":
                    reason = cw.scorer.score(locked, predictions=frozen).get(r.name, {}).get("reason") or \
                        "the evaluation failed"
                    place = "sandbox.py: oracle" if vr.variant.report_is_evaluation else (
                        "sandbox.py: evaluate" if rt.supplied.get("evaluate") == "sandbox.py" else "results")
                    rec.fail("B4", f"The evaluation of the example final submission gave no usable value for "
                             f"`{r.name}`: {reason} ({cw.label}).",
                             "Return every declared computed result, and only declared names, each a finite "
                             "number or one of the statuses of `broadbox` (`missing`, `invalid`, "
                             "`not_comparable`).", where=f"{place}; sandbox.json: results", world=cw.label,
                             result=r.name, measured={"status": "evaluation_error"}, **where)
                    b4_failed = True
            # E18: a result over fewer than 10 cases is held until the answer key closes (9.7).
            if cw is vr.worlds[0]:
                held = {n: e.get("cases") for n, e in results.items() if e.get("held")}
                vr.facts["held_results"] = held          # the review sheet says which results the agent sees
                if held:
                    rec.info("E18", held_words(vr, held, per_round=rt.has_instances), measured={"held": held},
                             **where)
                else:
                    rec.passed("E18", measured={"held": {}}, **where)
            # G3: a wet sandbox is evaluated on its sample results, and every number is labelled sample only.
            if vr.wet and sample:
                unlabelled = [n for n, e in results.items() if e.get("status") == "scored"
                              and not e.get("sample_only")]
                if unlabelled:
                    rec.error("G3", "A result computed from the sample results is not labelled sample only: "
                              + ", ".join(unlabelled) + ".", **where)
            # The self-test of `check`'s own scoring against the box server's, on the same locked answer.
            if not b4_failed:
                direct = cw.scorer.score(locked, predictions=frozen)
                for r in computed:
                    a, b = value_of(results, r.name), value_of(direct, r.name)
                    if (a is None) != (b is None) or (a is not None and abs(a - b) > 1e-9 * max(1, abs(a))):
                        rec.error("C1", f"`check` scored the example final submission differently from the box "
                                  f"server on `{r.name}` ({b} against {a}, {cw.label}).", **where)
            # E12: after the lock, `status` shows only what the release rule allows.
            shown = tool(server, "status").get("results")
            if isinstance(shown, dict):
                for name, view in shown.items():
                    extra = set(view) - {"status", "value", "n", "of", "withheld"}
                    held = results.get(name, {}).get("held")
                    if extra or (held and "value" in view) or (sample and "value" in view):
                        rec.error("E12", f"After the lock, `status` showed more of `{name}` than the release "
                                  "rule allows.", **where)
            elif shown not in (None, "pending") and not isinstance(shown, str):
                rec.error("E12", "After the lock, `status` returned results in an unknown form.", **where)
        finally:
            server.shutdown()

    if not computed:
        rec.skipped("B4", "no result is computed", **where)
        rec.skipped("C7", "no result is computed", **where)
    else:
        if sub is None:
            rec.skipped("B4", "there is no example final submission to evaluate (see B1)", **where)
        elif not b4_failed:
            rec.passed("B4", **where)
        if not c7_failed:
            rec.passed("C7", **where)
    if sub is not None and not any(f.test == "E12" and f.variant == vr.name for f in rec.findings):
        rec.passed("E12", **where)
    if vr.wet:
        if vr.result_set is None and not rec.for_test("G3", vr.name):
            rec.fail("G3", "The sandbox has no sample results file, so the evaluation cannot be tried.",
                     "Ask the lab for a sample results file in its own format and save it as "
                     "`private/sample_results.<ext>`; `evaluate` reads it from `hidden[\"result_set\"]`.",
                     where="private/sample_results.<ext>", **where)
        elif not rec.for_test("G3", vr.name):
            if b4_failed:
                rec.fail("G3", "`evaluate` did not run on the sample results (see B4).",
                         "Correct `evaluate` so that it reads the lab's results from `hidden[\"result_set\"]`.",
                         where="sandbox.py: evaluate", **where)
            elif sub is None:
                rec.skipped("G3", "there is no example final submission to evaluate (see B1)", **where)
            else:
                rec.passed("G3", measured={"labelled": "sample only"}, **where)
    else:
        rec.skipped("G3", "the oracle is not a lab", **where)


# --- D1: strategies run ------------------------------------------------------------------------------------------

def _strategy_error(outcome) -> str:
    error = (outcome.error or "").strip()
    if outcome.receipt and not outcome.receipt.get("ok"):
        return (f"its final submission was refused with `{outcome.receipt.get('code')}`: "
                f"{_problem_text(outcome.receipt)}")
    lines = error.splitlines()
    last = lines[-1] if lines else "it failed"
    import re

    frames = re.findall(r'File "[^"]*strategies/([^"]+)", line (\d+)', error)
    place = f" at strategies/{frames[-1][0]} line {frames[-1][1]}" if frames else ""
    return f"it stopped with {last[:200]}{place}"


def held_over(variant, result) -> str | None:
    """The held-out set a result is computed over, or None when it compares the answer's own values (a
    mechanism, a hidden setting): `server.evaluation.case_count` counts the one or the other."""
    over = result.over if isinstance(result.over, tuple) else (result.over,)
    return next((name for name in over if name in variant.held_out), None)


def held_words(vr: VariantRun, held: dict, *, per_round: bool) -> str:
    """E18's sentence: which results the agent is not shown after it hands in, what their few cases are, and
    until when. In a sandbox that draws its hidden system from a seed, "4 cases" of a result over no held-out
    set are the 4 values the answer gives about that one system, which a trial scientist could not place."""
    results = {r.name: r for r in vr.variant.results}
    by_words: dict = {}
    for name, count in held.items():
        r = results.get(name)
        plural = "s" if count != 1 else ""
        where = held_over(vr.variant, r) if r is not None else None
        if where is not None:
            words = f"{count} case{plural} of the held-out set `{where}`"
        elif r is not None and r.reads:
            fields = " and ".join(", ".join(f"`{f}`" for f in r.reads).rsplit(", ", 1))
            whose = "the run's one hidden system" if per_round else "the hidden system"
            words = f"{count} compared value{plural}: the agent's answers for {fields} on {whose}"
        else:
            words = f"{count} case{plural}"
        by_words.setdefault(words, []).append(f"`{name}`")
    listed = "; ".join(f"{' and '.join(names)} ({'each ' if len(names) > 1 else ''}{words})"
                       for words, names in by_words.items())
    until = ("This sandbox draws its hidden system from a seed, and everyone who enters one submission round plays "
             "the same hidden systems, so these results are shown once that round ends."
             if per_round else "They are shown once BroadBox stops using these hidden answers for scoring.")
    return (f"Kept back from the agent after it hands in, because each rests on fewer than 10 cases or compared "
            f"values, and a score over so few can give the hidden answers away: {listed}. {until}")


def builtin_gaps(vr: VariantRun) -> dict:
    """{name of a built-in strategy: why it does not apply to this variant}, as the runtime says it."""
    ask = getattr(vr.rt, "strategy_availability", None)
    if ask is None:
        return {}
    try:
        return {name: str(why) for name, why in (ask() or {}).items() if why}
    except Exception:  # noqa: BLE001 - no answer is no gap
        return {}


def _builtin_stop(outcome) -> str:
    """Why a built-in strategy stopped, in words that hold nothing hidden: the kind of failure, and BroadBox's
    own sentence when it raised one."""
    error = (outcome.error or "").strip()
    if outcome.receipt and not outcome.receipt.get("ok"):
        return f"the answer it built was refused with `{outcome.receipt.get('code')}`"
    last = error.splitlines()[-1] if error else ""
    kind, _, text = last.partition(":")
    if kind.strip() == "ValueError" and text.strip():
        return text.strip().rstrip(".")
    return f"it stopped with {kind.strip() or 'a failure'}"


def strategies(run: Run, vr: VariantRun) -> None:
    rec, rt, where = run.rec, vr.rt, run.where(vr)
    failed = False
    budget = vr.variant.budget
    # A built-in strategy that cannot play this design is left out with its reason. That is a limit of
    # BroadBox's own strategies, never a fault of the sandbox and never an `error`.
    not_played = vr.facts.setdefault("builtin_not_played", {})
    not_played.update(builtin_gaps(vr))
    for s in list(vr.strategies):
        if s.load_error:
            from .static import REQUIREMENTS, missing_package

            last = s.load_error.strip().splitlines()[-1][:200]
            package = missing_package(run.folder, last)
            if package is not None:
                rec.fail("D1", f"The strategy file `{s.source}` could not be loaded. {package[0]}", package[1],
                         where=f"{s.source}; {REQUIREMENTS}", measured={"strategy": s.name}, **where)
            else:
                rec.fail("D1", f"The strategy file `{s.source}` could not be loaded: {last}.",
                         "Correct the file. A strategy is one function `play(box, rng)` under "
                         "`@strategy(role=..., knows=...)`.", where=s.source, measured={"strategy": s.name},
                         **where)
            failed = True
            continue
        for cw in vr.worlds:
            try:
                outcome = run_strategy(rt, s, world=cw.world, sample=vr.wet and vr.result_set is not None,
                                       host_secret=evaluation_secret(rt), **run.open_options())
            except (RunOpenError, Exception) as e:  # noqa: BLE001
                rec.error("D1", f"The strategy `{s.name}` could not be played: {type(e).__name__}.", **where)
                failed = True
                break
            vr.strategy_runs[(s.name, cw.label)] = outcome
            if not outcome.ok:
                if s.source == "replay kit":
                    not_played[s.name] = _builtin_stop(outcome)
                    run.faults.add(f"the built-in strategy `{s.name}`, {vr.name}, {cw.label}",
                                   Fault("exception", outcome.error or "", "strategy"))
                    for other in vr.worlds:
                        vr.strategy_runs.pop((s.name, other.label), None)
                    vr.strategies = [x for x in vr.strategies if x is not s]
                    break
                message = f"The strategy `{s.name}` did not hand in a valid final submission: " \
                          f"{_strategy_error(outcome)} ({cw.label})."
                rec.fail("D1", message, "Correct the strategy so that it plays through the six tools within "
                         "the budget and returns a final submission in the answer format.",
                         where=s.source, world=cw.label, measured={"strategy": s.name}, **where)
                failed = True
                break
            if budget is not None and outcome.experiments_charged > budget:
                rec.error("D1", f"The strategy `{s.name}` ran more experiments than the budget.", **where)
                failed = True
    # An uninformed submission handed in with no experiment passes the whole pipeline and locks.
    locked_ok = None
    if vr.interactive and vr.facts.get("first_fixed_answer") is not None:
        server = probe(run, vr, vr.worlds[0])
        try:
            out = tool(server, "submit", {"answer": vr.facts["first_fixed_answer"]})
            locked_ok = bool(out.get("ok") and out.get("locked"))
            if not locked_ok:
                rec.fail("D1", "An uninformed answer handed in with no experiment did not lock: refused with "
                         f"`{out.get('code')}`: {_problem_text(out)}.",
                         "A run with no experiments must still be able to hand in an answer. Remove the rule "
                         "that refuses an answer for having no experiments behind it.",
                         where="public.py: validate_submission", **where)
                failed = True
        finally:
            server.shutdown()
    # Which built-in strategies were left out, and why, is printed beside the score tables (`report.py`), where
    # their rows would otherwise be missing without a word (creator trials of 2026-11-20).
    if failed:
        return
    if not vr.strategies and locked_ok is None:
        rec.skipped("D1", "no strategy is declared", **where)
    else:
        rec.passed("D1", measured={"strategies": [s.name for s in vr.strategies],
                                   "uninformed_submission_locks": locked_ok}, **where)
    # A built-in strategy that ran fewer experiments than the budget: say so, and why. Its count follows from
    # the budget and from how many items the table has, so it changes when either does.
    short = []
    for s in vr.strategies:
        outcome = vr.strategy_runs.get((s.name, vr.worlds[0].label)) if vr.worlds else None
        if s.source == "replay kit" and outcome is not None and budget is not None \
                and outcome.experiments_charged < budget:
            short.append((s.name, outcome.experiments_charged))
    if short:
        listed = ", ".join(f"`{name}` ran {n}" for name, n in short)
        rec.info("D1", f"Of the {int(budget)} experiments allowed, the built-in strateg"
                 f"{'ies' if len(short) > 1 else 'y'} {listed}. A built-in strategy measures every item that "
                 "is not held out equally often: the budget divided by the number of those items, rounded down "
                 "(an item with fewer measured conditions than that is measured at each of them). What is left "
                 "over would not make another full round, so it stays unused. The count therefore changes with "
                 "the budget and with the number of items.", part="built_in_experiments",
                 measured={"budget": int(budget), "experiments": dict(short)}, **where)


# --- E2: crashes and malformed reports reach the agent only as `server_fault` -------------------------------------

class _Injector:
    """Stands where the sandbox worker's replies arrive, and replaces the next `oracle` reply."""

    def __init__(self, inner):
        self.inner = inner
        self.name = inner.name
        self.next = None
        self.last = None        # the last reply that came from the sandbox's own `oracle`
        self.real = 0           # how many replies came from it

    def hello(self, channel="sandbox"):
        return self.inner.hello(channel)

    def stand_in(self):
        """The last real report, to stand in for `oracle`'s next reply; None when there is none yet, or when the
        last reply was not a report (a fault is never repeated)."""
        last = self.last
        return last if isinstance(last, dict) and last.get("kind") == "report" else None

    def call(self, channel, function, args, ctx, limit):
        if function == "oracle" and self.next is not None:
            reply, self.next = self.next, None
            return reply
        reply = self.inner.call(channel, function, args, ctx, limit)
        if function == "oracle":
            self.last = reply
            self.real += 1
        return reply

    def close(self):
        self.inner.close()


def crash_paths(run: Run, vr: VariantRun, token: str) -> None:
    rec, rt, where = run.rec, vr.rt, run.where(vr)
    if not vr.interactive or not vr.examples.requests:
        rec.skipped("E2", "this variant has no experiments" if not vr.interactive
                    else "there is no example request (see B1)", **where)
        return
    cw = vr.worlds[0]
    # Requests that pass the public rules, so that each one reaches `oracle`, where the failure is injected.
    candidates = [plain(r) for r in valid_requests(run, vr, cw, 6, seed=11)] + [plain(r) for r in vr.examples.requests]
    injector = _Injector(rt.backend)
    rt.backend = injector
    server = probe(run, vr, cw)
    done = []
    try:
        replies = [("a crash in creator code", {"kind": "fault", "reason": "exception",
                                                "detail": f"Traceback (most recent call last):\nRuntimeError: {token}"})]
        if vr.variant.experiment.report_schema:
            replies.append(("a malformed report", {"kind": "report", "report": {"__broadbox_check__": token}}))
        for words, reply in replies:
            reached = False
            while candidates and not reached:
                request = candidates.pop(0)
                before = tool(server, "status")["budget"]
                injector.next = reply
                result = server.run_experiment({"request": request, "rationale": RATIONALE})
                reached = injector.next is None
                injector.next = None
                if not reached:
                    continue
                out = result.content
                after = tool(server, "status")["budget"]
                vr.surface.append((f"the result of {words}", result.text))
                if out.get("ok") or out.get("code") != "server_fault" or not result.is_error or before != after \
                        or token in result.text:
                    rec.error("E2", f"{words.capitalize()} did not reach the agent as an uncharged "
                              "`server_fault` with nothing of its message.", **where)
                    return
                done.append(words)
        for path in (server.run_dir / "lab").rglob("*"):
            if path.is_file() and token in path.read_text(encoding="utf-8", errors="replace"):
                rec.error("E2", "The message of a crash in creator code was written to the lab folder.", **where)
                return
    finally:
        rt.backend = injector.inner
        server.shutdown()
    if not done:
        rec.skipped("E2", "no request reached `oracle` (see A3 and B1)", **where)
    else:
        rec.passed("E2", measured={"paths": done}, **where)


# --- E5 and E6: listed held-out cases ------------------------------------------------------------------------------

def held_out(run: Run, vr: VariantRun) -> None:
    rec, rt, where, v = run.rec, vr.rt, run.where(vr), vr.variant
    listed = {n: s for n, s in v.held_out.items() if s.mode == "listed" and s.kind not in ("new_world", "new_rule")}
    if not v.held_out:
        rec.skipped("E5", "no held-out set is declared", **where)
        rec.skipped("E6", "no held-out set is declared", **where)
        return
    schema = rt.request_schema() or {}
    props = schema.get("properties") or {}
    e5 = False
    for name, decl in listed.items():
        resolution = decl.declaration.get("resolution") or {}
        for f in decl.same_case or ():
            fs = props.get(f, {})
            numeric = fs.get("type") in ("number", "integer") or (
                fs.get("enum") and all(isinstance(x, (int, float)) or type(x).__name__ == "Decimal"
                                       for x in fs["enum"]))
            if numeric and "enum" not in fs and "multipleOf" not in fs and f not in resolution:
                rec.fail("E5", f"The held-out set `{name}` compares the numeric field `{f}`, which has neither a "
                         "grid in the request format nor a `resolution`. A request a hair away from a held-out "
                         "case would run.", f"Give `{f}` a grid (`enum` or `multipleOf`) in the request format, "
                         f"or add `\"resolution\": {{\"{f}\": {{\"abs\": ...}}}}` to the set.",
                         where=f"sandbox.json: held_out.{name}", measured={"field": f}, **where)
                e5 = True
        for f, rule in resolution.items():
            fs = props.get(f) or {}
            kind = next(iter(rule), None) if isinstance(rule, dict) else None
            ftype = fs.get("type")
            if kind == "ratio":
                # No factor reaches 0, so a `ratio` rule cannot keep a request near a held-out case at 0 out.
                zeros = [cw.label for cw in vr.worlds
                         for item in cw.world.public.get(name) or []
                         if _case_value(item, f, decl) == 0]
                if zeros:
                    rec.fail("E5", f"The held-out set `{name}` gives `{f}` a `ratio` resolution, but a held-out "
                             f"case has `{f}` at 0, which no factor can protect: a request a hair away from it "
                             "would run.", f"Use an `abs` resolution for `{f}` (within an amount), or give it a "
                             "grid.", where=f"sandbox.json: held_out.{name}.resolution.{f}",
                             measured={"field": f, "worlds": sorted(set(zeros))}, **where)
                    e5 = True
            if kind in ("ratio", "abs") and ftype not in (None, "number", "integer"):
                wrong = "a number"
            elif kind in ("hamming", "edit") and ftype not in (None, "string"):
                wrong = "text"
            else:
                continue
            rec.fail("E5", f"The held-out set `{name}` gives `{f}` a `{kind}` resolution, which is for {wrong}, but "
                     f"the request format makes `{f}` {ftype}.", "Use `ratio` or `abs` for a number, and `hamming` "
                     "or `edit` for text, or correct the field's type in the request format.",
                     where=f"sandbox.json: held_out.{name}.resolution.{f}", measured={"field": f, "rule": kind},
                     **where)
            e5 = True
    # The digest of each held-out set is the same in a second build of the same world.
    try:
        other = open_runtime(run.folder, vr.task, vr.name, backend="inline")
        try:
            for cw in vr.worlds:
                again = other.build_world(cw.seed)
                for name in v.held_out:
                    a = cw.world.record["held_out"].get(name, {}).get("digest")
                    b = again.record["held_out"].get(name, {}).get("digest")
                    if a != b:
                        rec.fail("E5", f"The held-out set `{name}` differs between two builds of the same world "
                                 f"({cw.label}).", "Make the cases depend only on the seed and the files, never "
                                 "on the time, the machine or an unseeded random choice.",
                                 where=f"sandbox.json: held_out.{name}", world=cw.label, **where)
                        e5 = True
        finally:
            other.close()
    except (RuntimeOpenError, WorldError, ValueError):
        pass
    if not e5 and not any(f.test == "E5" and f.status != "pass" for f in rec.findings):
        rec.passed("E5", **where)

    if not listed:
        rec.skipped("E6", "no held-out set is told to the agent (`mode: listed`)", **where)
        return
    if not vr.interactive:
        rec.skipped("E6", "this variant has no experiments, so no request can name a held-out case", **where)
        return
    if not vr.examples.requests:
        rec.skipped("E6", "there is no example request to put a held-out case into (see B1)", **where)
        return
    limit = run.policy.probes["cases_per_world"]
    failed, tried = False, 0
    for cw in vr.worlds:
        server = probe(run, vr, cw)
        try:
            for name, decl in listed.items():
                items = cw.world.public.get(name) or []
                for item in items[:limit]:
                    case = item["input"] if isinstance(item, dict) and "input" in item else (
                        {decl.same_case[0]: item} if decl.same_case and len(decl.same_case) == 1 else None)
                    if not isinstance(case, dict):
                        continue
                    for request in _case_requests(plain(vr.examples.requests[0]), plain(case), schema, decl):
                        tried += 1
                        made = tool(server, "status")["budget"]
                        result = server.run_experiment({"request": request, "rationale": RATIONALE})
                        out = result.content
                        vr.surface.append((f"the refusal of a held-out case of `{name}`", result.text))
                        named = any(name in str(p.get("rule", "")) for p in out.get("problems") or []
                                    if isinstance(p, dict))
                        ok = (not out.get("ok")) and result.is_error and tool(server, "status")["budget"] == made \
                            and (out.get("code") == "held_out" or (out.get("code") == "invalid_request" and named))
                        if not ok and not failed:
                            what = "was run and charged" if out.get("ok") else f"ended as `{out.get('code')}`"
                            rec.fail("E6", f"A request for the held-out case {_json(case)} of `{name}` "
                                     f"{what}: {_json(request)} ({cw.label}).",
                                     f"Check `same_case` and `resolution` of `held_out.{name}`: every request "
                                     "that names a held-out case, or a value within the resolution of one, must "
                                     "be refused.", where=f"sandbox.json: held_out.{name}", world=cw.label,
                                     measured={"request": request, "ended_as": out.get("code") or "charged"},
                                     **where)
                            failed = True
        finally:
            server.shutdown()
    if not failed:
        rec.passed("E6", measured={"requests_refused": tried}, **where)


def _case_requests(example: dict, case: dict, schema: dict, decl) -> list[dict]:
    """The example request with a held-out case put into it: the exact case, completed with up to five values
    of each other field that has a list of values, and copies moved by half the resolution in each direction."""
    base = {**copy.deepcopy(example), **case}
    out = [base]
    props = (schema or {}).get("properties") or {}
    for name, fs in props.items():
        if name in case or not isinstance(fs, dict) or not fs.get("enum"):
            continue
        for value in [plain(x) for x in fs["enum"]][:5]:
            candidate = {**base, name: value}
            if candidate not in out:
                out.append(candidate)
    resolution = decl.declaration.get("resolution") or {}
    for name, rule in resolution.items():
        value = case.get(name)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not isinstance(rule, dict):
            continue
        if "abs" in rule:
            half = float(rule["abs"]) / 2
            out += [{**base, name: value + half}, {**base, name: value - half}]
        elif "ratio" in rule and value != 0:
            half = float(rule["ratio"]) ** 0.5
            out += [{**base, name: value * half}, {**base, name: value / half}]
    for name, rule in resolution.items():
        value = case.get(name)
        if not isinstance(value, str) or not isinstance(rule, dict) or not ({"hamming", "edit"} & set(rule)):
            continue
        k = int(rule.get("hamming") or rule.get("edit"))
        changed = _within_text_resolution(value, k)
        if changed is not None:
            out.append({**base, name: changed})
    return out


def _case_value(item, field: str, decl):
    """The value of `field` in one listed held-out case as the public list holds it (an input object, or the bare
    value of a single same-case field); None when absent or not a number."""
    if isinstance(item, dict) and "input" in item and isinstance(item["input"], dict):
        value = item["input"].get(field)
    elif decl.same_case and len(decl.same_case) == 1 and decl.same_case[0] == field:
        value = item
    else:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) and type(value).__name__ != "Decimal":
        return None
    return value


def _within_text_resolution(value: str, k: int) -> str | None:
    """A copy of `value` with up to `k` characters replaced by other characters of the value itself, so it stays
    within a `hamming` or `edit` resolution of `k` and in the value's own alphabet (a schema `pattern` such as
    ACGT still admits it). None when the value has one distinct character."""
    letters = sorted(set(value))
    if len(letters) < 2:
        return None
    chars = list(value)
    for i in range(min(k, len(chars))):
        chars[i] = next(c for c in letters if c != chars[i])
    return "".join(chars)


# --- E8, its hard half: a secret held-out case runs like any other request (9.4 item 3) ----------------------------

E8_NOT_BUILT = ("Two parts of E8 are not run in this version of BroadBox: how many cases of a hidden held-out set "
                "random valid requests hit by accident (the uninformed overlap rate), and `reveal_inputs`, which "
                "waits for stages.")


def _cases_source(decl) -> str:
    cases = decl.cases
    if isinstance(cases, str) and cases.startswith("private:"):
        return "private/" + cases.removeprefix("private:")
    return "sandbox.py: instances" if cases == "instances" else f"sandbox.json: held_out.{decl.name}"


def _why_not_run(run: Run, vr: VariantRun, cw: CheckWorld, request, out: dict) -> str:
    """Why a case input sent as a request did not run, in words that quote no value of it (the input is
    hidden): the rule of the request format it breaks, or the function that refused or failed."""
    from broadbox.runtime import Problems

    rt = vr.rt
    if not isinstance(request, dict):
        return "its input is not an object of request fields"
    schema = rt.request_schema()
    found = schema_problems(exact(request), schema, root="request") if schema else []
    if found:
        return f"it breaks the request format ({found[0].get('field')}: {found[0].get('rule')})"
    public = rt.public(cw.world)
    verdict = rt.validate_request(exact(request), public, [])
    if isinstance(verdict, Fault):
        return fault_summary(verdict, run.folder) + " on it"
    if verdict.problems:
        return "`validate_request` in `public.py` refuses it"
    if rt.matcher(cw.world).match(exact(request)):
        return "the same-case rule of a held-out set told to the agent refuses it"
    quote = rt.cost(exact(request), public)
    if isinstance(quote, Fault):
        return fault_summary(quote, run.folder) + " on it"
    if isinstance(quote, Problems):
        return "`cost` in `public.py` refuses to price it"
    report, _ = _oracle(vr, cw, request)
    if isinstance(report, Fault):
        return fault_summary(report, run.folder) + " on it"
    if isinstance(report, Refusal):
        return "`oracle` refuses it"
    schema = vr.variant.experiment.report_schema
    found = schema_problems(report_files.with_paths(report.report, LAB_EXPERIMENT), schema, root="report") \
        if isinstance(report, Report) and schema else []
    if found:
        return f"its report does not match the report format ({found[0].get('field')}: {found[0].get('rule')})"
    return f"the box server ended it with `{out.get('code')}`"


def _simulated_cases(run: Run, vr: VariantRun, cw: CheckWorld, cases: list) -> set:
    """Which cases of one held-out set E8 simulates: every case in full mode; in quick mode the first, the last,
    the one with the largest request and the most expensive one, chosen by position, size and price so that every
    run on any computer simulates the same cases."""
    if run.mode == "full" or len(cases) <= 4:
        return set(range(len(cases)))
    if run.depth == "light":
        return {0, len(cases) - 1}
    inputs = [plain(c.get("input")) if isinstance(c, dict) else None for c in cases]
    sizes = [len(canonical_json(i)) if i is not None else 0 for i in inputs]
    chosen = {0, len(cases) - 1, max(range(len(cases)), key=lambda i: (sizes[i], -i))}
    public = vr.rt.public(cw.world)
    prices = []
    for i, request in enumerate(inputs):
        quote = vr.rt.cost(request, public) if isinstance(request, dict) else None
        price = getattr(quote, "price", None)
        if price is not None:
            prices.append((price, -i))
    if prices:
        chosen.add(-max(prices)[1])
    return chosen


def secret_cases(run: Run, vr: VariantRun) -> None:
    """E8's hard half: every case input of a secret set, sent through the real box server as a request, is not
    refused, is charged, and is reported. The request path never consults a secret set (9.4 item 1), so a case
    that does not run is one that no agent could send."""
    rec, where, v = run.rec, run.where(vr), vr.variant
    secret = {n: d for n, d in v.held_out.items() if d.mode == "secret"}
    if not secret:
        rec.skipped("E8", "no held-out set is hidden from the agent (`mode: secret`)", **where)
        return
    if E8_NOT_BUILT not in vr.not_tested:
        vr.not_tested.append(E8_NOT_BUILT)
    if not vr.interactive:
        rec.skipped("E8", "this variant has no experiments, so no case is ever sent as a request", **where)
        return
    units = sorted(n for n, d in secret.items() if d.unit)
    if units:
        line = (f"E8 sent no case of {', '.join(f'`{n}`' for n in units)} as a request: its cases are units of a "
                "request (`unit`), which this version does not assemble into requests.")
        if line not in vr.not_tested:
            vr.not_tested.append(line)
    sets = [n for n in secret if n not in units]
    if not sets:
        rec.skipped("E8", "every hidden held-out set holds units of a request (`unit`), not whole requests",
                    **where)
        return
    # Every case goes through the real `run_experiment` (gates, format, `validate_request` with the run's history,
    # the held-out rule, the price, the budget, and the checks on the report). In quick mode only a few cases per
    # set are simulated: the first, the last, the largest request and the most expensive; for the others the last real
    # report stands in for `oracle`'s reply. Full mode simulates every case (2026-11-25: physim's 49 hidden
    # protocols took 417 of check's 776 seconds).
    failed, sent, first = 0, 0, None
    injector = _Injector(vr.rt.backend)
    vr.rt.backend = injector
    try:
        for cw in vr.worlds:
            held = vr.rt.held_out(cw.world)
            server = probe(run, vr, cw)
            try:
                for name in sets:
                    cases = list(held[name].cases)
                    chosen = _simulated_cases(run, vr, cw, cases)
                    for index, case in enumerate(cases):
                        request = plain(case.get("input")) if isinstance(case, dict) else None
                        arguments = {"request": request, "rationale": RATIONALE}
                        stand_in = None if index in chosen else injector.stand_in()
                        injector.next = stand_in
                        out = tool(server, "run_experiment", arguments)
                        if out.get("code") in ("over_budget", "limit_reached", "run_closed"):
                            server.shutdown()
                            server = probe(run, vr, cw)
                            injector.next = stand_in
                            out = tool(server, "run_experiment", arguments)
                        injector.next = None
                        sent += 1
                        if out.get("ok"):
                            continue
                        failed += 1
                        if first is None:
                            first = (cw, name, case.get("id") if isinstance(case, dict) else None, request, out)
            finally:
                server.shutdown()
    finally:
        vr.rt.backend = injector.inner
    simulated = injector.real
    if simulated < sent:
        line = (f"E8 sent all {sent} hidden cases through the box server{' for `' + vr.name + '`' if run.several_variants else ''}, "
                f"and simulated {simulated} of them (in each set "
                + ("the first and the last" if run.depth == "light"
                   else "the first, the last, the largest and the most expensive") + "); "
                "the others were checked up to the experiment itself. BroadBox's full run simulates every case.")
        if line not in vr.not_tested:
            vr.not_tested.append(line)
    if first is None:
        rec.passed("E8", part="runs_like_any_other", measured={"cases_sent": sent, "sets": sets}, **where)
        return
    cw, name, case_id, request, out = first
    why = _why_not_run(run, vr, cw, request, out)
    rec.fail("E8", f"The case `{case_id}` of the hidden held-out set `{name}`, sent as a request, did not run like "
             f"any other request: {why} ({cw.label}). {failed} of the {sent} cases sent did not run.",
             f"Draw the cases of `{name}` from the requests the agent can make: each case input must pass the "
             "request format and `validate_request`, be priced by `cost`, and get a report from `oracle` that "
             "matches the report format.", part="runs_like_any_other",
             where=f"{_cases_source(v.held_out[name])}; sandbox.json: experiment.request_schema", world=cw.label,
             measured={"set": name, "case": case_id, "ended_as": out.get("code"), "failed": failed, "sent": sent},
             **where)


# --- E7, the spelling half: another spelling of a listed held-out case ------------------------------------------

def spellings(text: str) -> list[tuple[str, str]]:
    """Other spellings of one text, as (what was changed, the spelling): case, whitespace around and inside it,
    a trailing newline, and Unicode forms that many programs read as the same text."""
    import unicodedata

    import re

    wide = "".join(chr(ord(c) + 0xFEE0) if "!" <= c <= "~" else ("\u3000" if c == " " else c) for c in text)
    boundary = r"(?<=[^\W\d_])(?=\d)|(?<=\d)(?=[^\W\d_])"      # between a letter and a digit
    out = [("in lower case", text.lower()), ("in upper case", text.upper()),
           ("with a capital first letter", text.capitalize()), ("with upper and lower case swapped", text.swapcase()),
           ("with a space before it", " " + text), ("with a space after it", text + " "),
           ("with spaces around it", "  " + text + "  "), ("with a tab before it", "\t" + text),
           ("with a newline after it", text + "\n"),
           ("with doubled spaces inside it", text.replace(" ", "  ")),
           ("with a non-breaking space for each space", text.replace(" ", "\u00a0")),
           ("in full-width characters (a Unicode compatibility form)", wide),
           ("with accents written apart (Unicode NFD)", unicodedata.normalize("NFD", text)),
           ("with accents joined (Unicode NFC)", unicodedata.normalize("NFC", text)),
           # Spellings a tidy-minded program often reads as the same name, beyond case and whitespace.
           ("with a hyphen between letters and digits", re.sub(boundary, "-", text)),
           ("with a space between letters and digits", re.sub(boundary, " ", text)),
           ("with an underscore between letters and digits", re.sub(boundary, "_", text)),
           ("without its hyphens, underscores, dots and spaces", re.sub(r"[-_. ]", "", text)),
           ("with a full stop after it", text + "."),
           ("in quotation marks", f'"{text}"'),
           ("with a zero-width space inside it", text[:1] + "\u200b" + text[1:]),
           ("with a byte-order mark before it", "\ufeff" + text)]
    seen, unique = {text}, []
    for words, value in out:
        if value not in seen:
            seen.add(value)
            unique.append((words, value))
    return unique


def _numbers_of(value, out: list) -> list:
    if isinstance(value, bool) or value is None or isinstance(value, str):
        return out
    if isinstance(value, dict):
        for k in sorted(value):
            _numbers_of(value[k], out)
    elif isinstance(value, list):
        for v in value:
            _numbers_of(v, out)
    else:
        out.append(float(value))
    return out


def reproduces(report, own, noisy: bool, threshold: float) -> bool:
    """A probe's report is the held-out case's own report: equal; or, as contract 13.7 notes for E7, correlated
    with it at the policy's threshold, for reports of four numbers or more; or, for a noisy oracle and a shorter
    report, every number within a tenth of the case's."""
    if canonical_json(plain(report)) == canonical_json(plain(own)):
        return True
    a, b = _numbers_of(plain(report), []), _numbers_of(plain(own), [])
    if not a or len(a) != len(b):
        return False
    if len(a) >= 4 and len(set(a)) > 1 and len(set(b)) > 1:
        return float(np.corrcoef(a, b)[0, 1]) >= threshold
    return noisy and all(abs(x - y) <= 0.1 * max(abs(x), abs(y), 1e-9) for x, y in zip(a, b))



def _numeric_probes(value, fs: dict, rule, is_refused) -> list:
    """Allowed values near a held-out value (9.3 item 5): the next grid value each way; or, with a resolution, 1.5
    resolutions away each way and the allowed value nearest a refused one, found by bisection against the
    same-case rule (`is_refused(v)`)."""
    out = []
    integer = fs.get("type") == "integer"
    resolved = isinstance(rule, dict) and bool({"abs", "ratio"} & set(rule))
    if fs.get("enum"):
        grid = sorted({float(x) for x in fs["enum"] if isinstance(x, (int, float)) and not isinstance(x, bool)})
        lower = [g for g in grid if g < value]
        higher = [g for g in grid if g > value]
        if resolved:
            # A resolution applies on the grid too: the nearest grid values it allows, each way.
            lower = [g for g in lower if not is_refused(g)]
            higher = [g for g in higher if not is_refused(g)]
        out += ([lower[-1]] if lower else []) + ([higher[0]] if higher else [])
    elif fs.get("multipleOf"):
        step = float(fs["multipleOf"])
        for sign in (-1, 1):
            v = value + sign * step
            for _ in range(10_000 if resolved else 1):
                if not resolved or not is_refused(v):
                    break
                v += sign * step
            out.append(v)
    elif resolved:
        if "abs" in rule:
            a = float(rule["abs"])
            fars = [value - 1.5 * a, value + 1.5 * a]
        else:
            if value == 0:
                return []
            r = float(rule["ratio"])
            fars = [value / r ** 1.5, value * r ** 1.5]
        for far in fars:
            if is_refused(far):
                continue
            out.append(far)
            lo, hi = value, far
            for _ in range(40):
                if "ratio" in rule and lo * hi > 0:
                    mid = math.copysign((lo * hi) ** 0.5, lo)
                else:
                    mid = (lo + hi) / 2
                if is_refused(mid):
                    lo = mid
                else:
                    hi = mid
            out.append(hi)
    if integer:
        out = [int(math.ceil(v)) if v > value else int(math.floor(v)) for v in out]
    seen, unique = set(), []
    for v in out:
        key = round(v, 12)
        if key not in seen and v != value:
            seen.add(key)
            unique.append(int(v) if integer or float(v).is_integer() and isinstance(value, int) else v)
    return unique


def _mean_numbers(reports) -> list:
    rows = [_numbers_of(plain(r), []) for r in reports]
    if not rows or any(len(r) != len(rows[0]) for r in rows):
        return []
    return [sum(col) / len(col) for col in zip(*rows)]


def near_copies(run: Run, vr: VariantRun, listed: dict, props: dict, example: dict, threshold: float,
                limit: int) -> tuple[list, int, int]:
    """E7, part `near_copy` (a flag): allowed requests next to each listed held-out case in a numeric `same_case`
    field, sent straight to `oracle` (check holds the hidden state), three times each for a noisy oracle. A
    probe whose report correlates with the case's own at the policy's threshold, or is as close to it as a
    repeat of the case is, reproduces the case. Reports of fewer than four numbers are not testable. Returns
    (found, probes tried, not testable)."""
    rt, v = vr.rt, vr.variant
    noisy = v.repeats == "fresh"
    calls = 3 if noisy else 1
    found, tried, untestable = [], 0, 0
    for cw in vr.worlds:
        public = rt.public(cw.world)
        matcher = rt.matcher(cw.world)

        def oracle_numbers(request):
            reports = []
            for _ in range(calls):
                out = rt.oracle(cw.world, request, Call(mode="experiment"))
                if not isinstance(out, Report):
                    return None
                reports.append(out.report)
            return reports

        for name, decl in listed.items():
            resolution = decl.declaration.get("resolution") or {}
            for item in (cw.world.public.get(name) or [])[:limit]:
                case = item["input"] if isinstance(item, dict) and "input" in item else (
                    {decl.same_case[0]: item} if decl.same_case and len(decl.same_case) == 1 else None)
                if not isinstance(case, dict):
                    continue
                case = plain(case)
                base = {**copy.deepcopy(example), **case}
                own = None
                for f in decl.same_case or tuple(case):
                    value = case.get(f)
                    if isinstance(value, bool) or not isinstance(value, (int, float)):
                        continue
                    fs = props.get(f) or {}

                    def is_refused(x, f=f):
                        return bool(matcher.match(exact({**base, f: x})))

                    for x in _numeric_probes(value, fs, resolution.get(f), is_refused):
                        request = {**base, f: x}
                        if schema_problems(exact(request), rt.request_schema() or {}, root="request") \
                                or is_refused(x):
                            continue
                        verdict = rt.validate_request(exact(request), public, [])
                        if isinstance(verdict, Fault) or getattr(verdict, "problems", None):
                            continue
                        if own is None:
                            own = oracle_numbers(base) or False
                        probe_reports = oracle_numbers(request)
                        if own is False or not probe_reports:
                            continue
                        tried += 1
                        a, b = _mean_numbers(probe_reports), _mean_numbers(own)
                        if len(a) < 4 or len(a) != len(b):
                            untestable += 1
                            continue
                        same = a == b
                        if not same and len(set(a)) > 1 and len(set(b)) > 1:
                            same = float(np.corrcoef(a, b)[0, 1]) >= threshold
                        if not same and noisy and len(own) > 1:
                            first, second = _numbers_of(plain(own[0]), []), _numbers_of(plain(own[1]), [])
                            repeat_gap = sum(abs(p - q) for p, q in zip(first, second)) / len(first)
                            same = sum(abs(p - q) for p, q in zip(a, b)) / len(a) <= repeat_gap
                        if same:
                            found.append((cw.label, name, f, value, request))
    return found, tried, untestable

def spelling_variants(run: Run, vr: VariantRun) -> None:
    """For each listed held-out case, send other spellings of each text key through the box server. A spelling
    the request format accepts, that is not refused and that returns the case's own report, reaches a held-out
    truth by an allowed request."""
    rec, rt, where, v = run.rec, vr.rt, run.where(vr), vr.variant
    listed = {n: d for n, d in v.held_out.items() if d.mode == "listed" and d.kind not in ("new_world", "new_rule")}
    numeric_note = ("Requests near a listed held-out case in a list held by a unit (one item dropped or added) and "
                    "E8's random valid requests are not probed for near copies in this version of BroadBox.")
    if not listed:
        rec.skipped("E7", "no held-out set is told to the agent (`mode: listed`)", **where)
        return
    if any(str(d.unit or "").endswith("[]") for d in listed.values()) and numeric_note not in vr.not_tested:
        vr.not_tested.append(numeric_note)
    if not vr.interactive:
        rec.skipped("E7", "this variant has no experiments, so no request can name a held-out case", **where)
        return
    if not vr.examples.requests:
        rec.skipped("E7", "there is no example request to put a held-out case into (see B1)", **where)
        return
    schema = rt.request_schema() or {}
    props = schema.get("properties") or {}
    limit = int(run.policy.probes["cases_per_world"])
    threshold = float(run.policy.probes["reproduce_correlation"])
    example = plain(vr.examples.requests[0])
    found, tried, text_fields, free_fields = [], 0, set(), set()
    for cw in vr.worlds:
        server = probe(run, vr, cw)
        try:
            for name, decl in listed.items():
                for item in (cw.world.public.get(name) or [])[:limit]:
                    case = item["input"] if isinstance(item, dict) and "input" in item else (
                        {decl.same_case[0]: item} if decl.same_case and len(decl.same_case) == 1 else None)
                    if not isinstance(case, dict):
                        continue
                    case = plain(case)
                    base = {**copy.deepcopy(example), **case}
                    own = None
                    for field_name in (decl.same_case or tuple(case)):
                        value = case.get(field_name)
                        if not isinstance(value, str) or field_name not in props:
                            continue
                        text_fields.add(field_name)
                        fs = props.get(field_name) or {}
                        if "enum" in fs or "const" in fs:
                            continue          # the format admits one spelling of each value
                        free_fields.add(field_name)
                        for words, spelling in spellings(value):
                            request = {**base, field_name: spelling}
                            if schema_problems(exact(request), schema, root="request"):
                                continue
                            out = tool(server, "run_experiment", {"request": request, "rationale": RATIONALE})
                            if out.get("code") in ("over_budget", "limit_reached", "run_closed"):
                                server.shutdown()
                                server = probe(run, vr, cw)
                                out = tool(server, "run_experiment", {"request": request, "rationale": RATIONALE})
                            tried += 1
                            vr.surface.append((f"the result of another spelling of a held-out case of `{name}`",
                                               compact(out)))
                            if not out.get("ok"):
                                continue
                            if own is None:
                                direct = rt.oracle(cw.world, base, Call(mode="experiment"))
                                own = direct.report if isinstance(direct, Report) else False
                            if own is not False and reproduces(out.get("report"), own, v.repeats == "fresh",
                                                               threshold):
                                found.append((cw.label, name, field_name, value, words, request))
        finally:
            server.shutdown()
    near, near_tried, untestable = near_copies(run, vr, listed, props, example, threshold, limit)
    if near:
        w, name, field_name, value, request = near[0]
        rec.fail("E7", f"An allowed request reproduces a held-out case: {json.dumps(request, ensure_ascii=False)} "
                 f"({w}), next to the case {json.dumps(value)} of `{name}` in `{field_name}`. {len(near)} of "
                 f"{near_tried} near requests tried did so.", "Widen the same-case rule, hold out the whole entity, "
                 "or keep the set secret.", part="near_copy",
                 where=f"sandbox.json: held_out.{name}", world=w,
                 measured={"field": field_name, "request": request, "near_copies": len(near),
                           "near_requests_tried": near_tried, "not_testable": untestable}, **where)
    if found:
        w, name, field_name, value, words, request = found[0]
        cases = len({(f[1], f[3]) for f in found})
        rec.fail("E7", f"A held-out case can be measured under another spelling. The request "
                 f"{json.dumps(request, ensure_ascii=False)} names the held-out case {json.dumps(value)} of "
                 f"`{name}` {words}; it was run, charged and answered with the case's own report ({w}). "
                 f"{len(found)} of {tried} spellings tried did so, for {cases} held-out case(s).",
                 f"Make `{field_name}` an `enum` of its allowed values, or give it a `pattern` that admits one "
                 "spelling of each value, or refuse every other spelling in `validate_request`, so that a "
                 "held-out case is refused however it is spelled.", part="spelling_variant",
                 where=f"sandbox.json: experiment.request_schema.properties.{field_name}; held_out.{name}",
                 world=w, measured={"field": field_name, "case": value, "spelling": request[field_name],
                                    "spellings_that_ran": len(found), "spellings_tried": tried}, **where)
    elif near_tried and not text_fields:
        if not near:
            rec.passed("E7", part="near_copy", measured={"near_requests_tried": near_tried, "near_copies": 0,
                                                        "not_testable": untestable}, **where)
    elif not text_fields:
        reason = "the listed held-out cases have no text key to spell another way and no numeric key near which to probe"
        if untestable:
            reason += f" ({untestable} near request(s) had reports of fewer than four numbers, which are not testable)"
        rec.skipped("E7", reason, **where)
    elif not free_fields:
        reason = ("every text key of the listed held-out cases is an `enum`, so the request format admits one "
                  "spelling of each case")
        rec.skipped("E7", reason, **where)
        line = f"Other spellings of a held-out case (E7) were not tried: {reason}."
        if line not in vr.not_tested:
            vr.not_tested.append(line)
    else:
        rec.passed("E7", part="spelling_variant", measured={"spellings_tried": tried, "reached_a_held_out_case": 0,
                                                            "near_requests_tried": near_tried,
                                                            "not_testable": untestable}, **where)
