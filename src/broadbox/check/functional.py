"""The tests that run creator code and the real box server on the check worlds (contract 13.7, level
`functional`): A2 to A8, A10, A11, B1, B2, B4, C7, D1, E2, E5, E6, E12, G3 and H2.

Experiments that go through the box server use a run opened for the test on a temporary folder, with the same
six tools an agent has. Tests that need to know why creator code failed call the runtime directly, which is what
the box server calls.
"""

from __future__ import annotations

import copy
import json
import time

import numpy as np

from broadbox.config import canonical_json
from broadbox.runtime import Call, Fault, Refusal, Report, RuntimeOpenError, WorldError, open_runtime
from broadbox.runtime.worlds import hidden_digest
from broadbox.server import RunOpenError, open_run, run_strategy
from broadbox.server import submission as answers
from broadbox.server.envelope import compact, plain
from broadbox.server.reading import exact
from broadbox.text import schema_problems

from .context import CheckWorld, Examples, Run, VariantRun, fix_noise, world_label
from .generate import count_values, generate_valid
from .scoring import Scorer, evaluation_secret, fault_summary, value_of
from .static import config_problems

RATIONALE = "broadbox check: a scripted test request, with no reasoning behind it."
ENTRY = "broadbox check: a scripted test entry."


def tool(server, name: str, arguments: dict | None = None) -> dict:
    return getattr(server, name)(arguments or {}).content


def probe(run: Run, vr: VariantRun, cw: CheckWorld, *, purpose: str = "creator_local", notebook: bool = True):
    """A fresh run on a check world, for one test. The caller shuts it down."""
    server = open_run(vr.rt, run_dir=run.scratch("run"), world=cw.world, purpose=purpose,
                      host_secret=evaluation_secret(vr.rt))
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
    options = {"image": run.image_tag} if run.backend == "docker" and run.image_tag else {}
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
            options = {"image": run.image_tag} if run.backend == "docker" and run.image_tag else {}
            other = open_runtime(run.folder, vr.task, vr.name, backend=run.backend, **options)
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
                           where=f"{vr.name}, {cw.label}")


# --- requests for the tests ---------------------------------------------------------------------------------

def valid_requests(run: Run, vr: VariantRun, cw: CheckWorld, count: int, seed: int = 0) -> list:
    """Generated requests that pass the format, the public rules and the held-out rule on this world."""
    rt = vr.rt
    schema = rt.request_schema()
    if not schema:
        return []
    public = rt.public(cw.world)
    matcher = rt.matcher(cw.world)

    def accept(request) -> bool:
        verdict = rt.validate_request(exact(request), public, [])
        if isinstance(verdict, Fault) or not verdict.ok:
            return False
        return not matcher.match(exact(request))

    rng = np.random.default_rng([seed, cw.seed or 0, 20261118])
    return generate_valid(schema, rng, count, accept=accept)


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
    n_generated = run.policy.sampling["generated_requests"]
    crashes, mismatches, refusals, h2_bad = [], [], 0, []
    largest, slowest, calls = 0, 0.0, 0
    reports_by_request: dict = {}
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
            if not isinstance(out, Report):
                crashes.append((cw.label, kind, request, f"`oracle` returned `{out.kind}`, which is not available "
                                                         "in this version"))
                continue
            report = out.report
            text = compact(plain(report))
            largest = max(largest, len(text))
            reports_by_request.setdefault(canonical_json(request), {})[cw.label] = text
            problems = schema_problems(report, report_schema, root="report") if report_schema else []
            if problems:
                p = problems[0]
                mismatches.append((cw.label, kind, request,
                                   f"{p.get('field')}: {p.get('rule')}" if isinstance(p, dict) else str(p)))
            if kind == "example" and ex.report is not None:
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
        rec.passed("A3", measured={**measured, "refused_by_oracle": refusals}, **where)
    if not report_schema:
        rec.unchecked("A7", "the sandbox has no report format (`experiment.report_schema`) and no example report "
                      "to draft one from", **where)
    elif mismatches:
        first = mismatches[0]
        rec.fail("A7", f"{len(mismatches)} of {calls} reports do not match the report format. First: "
                 f"{first[3]}, for the {first[1]} request {_json(first[2])} ({first[0]}).",
                 "Change `oracle` so that every report has the declared form, or correct "
                 "`experiment.report_schema`. A report that does not match is a fault for the agent, never a "
                 "report.", where="sandbox.json: experiment.report_schema; sandbox.py: oracle",
                 measured={**measured, "mismatched": len(mismatches), "first": first[3]}, **where)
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
    elif not differ:
        what = "between the check worlds for any request" if len(vr.worlds) > 1 else "between any two requests"
        rec.fail("A10", f"The reports did not differ {what} ({len(reports_by_request)} requests tried).",
                 "Check that `oracle` reads the hidden state, so that a report depends on the hidden instance.",
                 where="sandbox.py: oracle", measured={"reports_differ": False}, **where)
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
            requests = list(vr.examples.requests[:1]) + valid_requests(run, vr, cw, 3, seed=4)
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
            scores = [cw.scorer.score(answer) for _ in range(run.policy.sampling["repeat_scorings"])]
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
    if ex.submission is None and not any(f.endswith("submission.json") for f, _ in ex.problems):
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
    for cw in vr.worlds:
        server = probe(run, vr, cw)
        try:
            for request in ex.requests:
                if vr.interactive:
                    out = tool(server, "run_experiment", {"request": plain(request), "rationale": RATIONALE})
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
            if isinstance(ex.submission, dict):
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
                result = server.check_submission({"answer": {**plain(ex.submission), request_field: request}})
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
            tried += 1
            out = tool(server, "check_submission", {"answer": answer})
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
                out = rt.evaluate(cw.world, partial, Call(mode="final", result_set=vr.result_set))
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
            for r in computed:
                entry = results.get(r.name, {})
                if entry.get("status") == "evaluation_error":
                    reason = cw.scorer.score(locked).get(r.name, {}).get("reason") or "the evaluation failed"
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
                direct = cw.scorer.score(locked)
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
                                       host_secret=evaluation_secret(rt))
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

    def hello(self, channel="sandbox"):
        return self.inner.hello(channel)

    def call(self, channel, function, args, ctx, limit):
        if function == "oracle" and self.next is not None:
            reply, self.next = self.next, None
            return reply
        return self.inner.call(channel, function, args, ctx, limit)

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
        elif "ratio" in rule and value > 0:
            half = float(rule["ratio"]) ** 0.5
            out += [{**base, name: value * half}, {**base, name: value / half}]
    return out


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


def spelling_variants(run: Run, vr: VariantRun) -> None:
    """For each listed held-out case, send other spellings of each text key through the box server. A spelling
    the request format accepts, that is not refused and that returns the case's own report, reaches a held-out
    truth by an allowed request."""
    rec, rt, where, v = run.rec, vr.rt, run.where(vr), vr.variant
    listed = {n: d for n, d in v.held_out.items() if d.mode == "listed" and d.kind not in ("new_world", "new_rule")}
    numeric_note = ("Requests near a listed held-out case in a numeric setting (the other half of E7: a value just "
                    "outside the same-case rule) are not probed in this version of BroadBox.")
    if not listed:
        rec.skipped("E7", "no held-out set is told to the agent (`mode: listed`)", **where)
        return
    if numeric_note not in vr.not_tested:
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
    elif not text_fields:
        rec.skipped("E7", "the listed held-out cases have no text key to spell another way; " + numeric_note[0].lower()
                    + numeric_note[1:].rstrip("."), **where)
    elif not free_fields:
        reason = ("every text key of the listed held-out cases is an `enum`, so the request format admits one "
                  "spelling of each case")
        rec.skipped("E7", reason, **where)
        line = f"Other spellings of a held-out case (E7) were not tried: {reason}."
        if line not in vr.not_tested:
            vr.not_tested.append(line)
    else:
        rec.passed("E7", part="spelling_variant", measured={"spellings_tried": tried, "reached_a_held_out_case": 0},
                   **where)
