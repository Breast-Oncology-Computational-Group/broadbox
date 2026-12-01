"""Read `sandbox.json` into a sandbox with tasks and variants, and every defect into a problem.

Nothing in this module raises on a bad file.
"""

from __future__ import annotations

import copy
import re
from decimal import Decimal
from pathlib import Path

from .canonical import parse_json
from .entries import CATALOGUE, SECRET_ONLY, Ctx, Obj, join
from .model import EXECUTOR_DEFAULTS, ReadResult, Sandbox, Task, build_variant
from .pointers import public_names, substitute_public
from .problems import (
    CONTRADICTION,
    INVALID_VALUE,
    MALFORMED_JSON,
    MISSING_ENTRY,
    NOT_AVAILABLE,
    NOT_AVAILABLE_KIND,
    UNREADABLE,
    WRONG_TYPE,
    dedupe,
    suggest,
)
from .schemas import schema_validity_problem

FILE_NAME = "sandbox.json"
RESULT_NAME = re.compile(r"^[A-Za-z0-9_]+$")

ORIGIN_BY_KIND = {"dry": "invented"}
CONTEXT_BY_KIND = {"replay": "real_names", "damp": "real_names", "wet": "real_names", "dry": "abstract"}
TRUTH_BY_KIND = {"dry": "invented", "replay": "measured", "wet": "measured", "none": "none"}
FIELD_DEFAULTS = {"role": "scored", "used_for": "compared with the hidden truth", "abstain": False,
                  "placeholders": True, "required": True}


def read_sandbox(folder) -> ReadResult:
    """Read `<folder>/sandbox.json`."""
    folder = Path(folder)
    path = folder / FILE_NAME
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return _fail(UNREADABLE, f"There is no {FILE_NAME} in `{folder}`. Write one at the root of the sandbox "
                     "folder.")
    except OSError as exc:
        return _fail(UNREADABLE, f"{FILE_NAME} in `{folder}` cannot be read: {exc.strerror or exc}.")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        return _fail(UNREADABLE, f"{FILE_NAME} is not UTF-8 text (byte {exc.start} cannot be decoded). Save it "
                     "as UTF-8.")
    return read_sandbox_text(text, folder=folder)


def read_sandbox_text(text: str, folder=None) -> ReadResult:
    """Read the text of a `sandbox.json`."""
    if text.startswith("﻿"):
        return _fail(MALFORMED_JSON, f"{FILE_NAME} starts with a byte-order mark. Save it as UTF-8 without one.")
    try:
        data = parse_json(text)
    except ValueError as exc:
        where = f" (line {exc.lineno}, column {exc.colno})" if hasattr(exc, "lineno") else ""
        msg = exc.msg if hasattr(exc, "msg") else str(exc)
        return _fail(MALFORMED_JSON, f"{FILE_NAME} is not valid JSON{where}: {msg}. Fix the syntax; the file must "
                     "be one JSON object.")
    except RecursionError:
        return _fail(MALFORMED_JSON, f"{FILE_NAME} is nested too deeply to read.")
    return read_sandbox_data(data, folder=folder)


def read_sandbox_data(data, folder=None) -> ReadResult:
    """Read an already parsed `sandbox.json` (parsed with `canonical.parse_json`, so numbers are exact)."""
    try:
        return _read(data, folder)
    except RecursionError:
        return _fail(MALFORMED_JSON, f"{FILE_NAME} is nested too deeply to read.")


def _fail(kind, message) -> ReadResult:
    return ReadResult(sandbox=None, problems=(_problem(kind, "$", message),))


def _problem(kind, path, message):
    ctx = Ctx()
    ctx.add(kind, path, message)
    return ctx.problems[0]


def _read(data, folder) -> ReadResult:
    if not isinstance(data, dict):
        kind = "a list" if isinstance(data, list) else "not an object"
        return _fail(WRONG_TYPE, f"{FILE_NAME} must hold one JSON object (`{{ ... }}`); it holds {kind}.")
    ctx = Ctx()
    top = CATALOGUE.check(data, "", ctx)
    for key in ("name", "authors"):
        if key not in data:
            ctx.add(MISSING_ENTRY, key, f"`{key}` is required. Add it at the top level of {FILE_NAME}.")

    tasks = []
    findings: list[tuple[str, str, str, str]] = []
    n_variants = 0
    for task_name, merged, origin, variants, variants_path in _tasks(top):
        built = []
        for i, variant in enumerate(variants):
            v_path = join(variants_path, i) if variants_path else None
            eff, written = _apply_variant(merged, origin, variant, v_path)
            vname = variant.get("name", "default")
            scope = _scope(top, task_name, vname)
            eff = _fill_defaults(eff, ctx, written)
            _check_variant(eff, written, lambda kind, path, msg, s=scope: findings.append((kind, path, msg, s)))
            built.append(build_variant(task_name, vname, eff, written))
            n_variants += 1
        tasks.append(Task(name=task_name, variants=tuple(built)))
    _emit_findings(ctx, findings, n_variants)

    sandbox = Sandbox(
        name=top.get("name"), authors=tuple(top.get("authors", ())),
        folder=Path(folder) if folder is not None else None, tasks=tuple(tasks),
        check_notes=tuple(top.get("check_notes", ())), raw=copy.deepcopy(top),
    )
    return ReadResult(sandbox=sandbox, problems=tuple(dedupe(ctx.problems)))


def _emit_findings(ctx: Ctx, findings, n_variants: int):
    """One problem per finding; it names its variants only when it does not hold for every variant. A missing
    entry is not reported where the file already has a problem at that place (a value that was dropped)."""
    grouped: dict[tuple[str, str, str], list[str]] = {}
    for kind, path, message, scope in findings:
        grouped.setdefault((kind, path, message), []).append(scope)
    earlier = [p.path for p in ctx.problems]
    for (kind, path, message), scopes in grouped.items():
        if kind == MISSING_ENTRY and any(e == path or e.startswith((path + ".", path + "[")) for e in earlier):
            continue
        if len(scopes) >= n_variants:
            ctx.add(kind, path, f"{message}.")
        else:
            for scope in scopes:
                ctx.add(kind, path, f"{message}{scope}.")


# --- Merging: task entries over the file, variant overrides over the task (sections 5.9, 5.11) ---------------

def _leaves(obj: dict, spec: Obj, entry_prefix: str, json_prefix: str, out: dict):
    for key, value in obj.items():
        sub = spec.entries.get(key)
        entry = f"{entry_prefix}{key}"
        at = join(json_prefix, key)
        if isinstance(sub, Obj) and sub.namespace and isinstance(value, dict):
            _leaves(value, sub, entry + ".", at, out)
        else:
            out[entry] = at


def _overlay(base: dict, over: dict, spec: Obj) -> dict:
    out = dict(base)
    for key, value in over.items():
        sub = spec.entries.get(key)
        if isinstance(sub, Obj) and sub.namespace and isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _overlay(out[key], value, sub)
        else:
            out[key] = value
    return out


def _tasks(top: dict):
    base = {k: v for k, v in top.items() if k not in ("tasks", "variants", "check_notes")}
    base_origin: dict = {}
    _leaves(base, CATALOGUE, "", "", base_origin)
    top_variants = top.get("variants")
    if top.get("tasks"):
        for i, task in enumerate(top["tasks"]):
            t_path = join("tasks", i)
            entries = {k: v for k, v in task.items() if k not in ("name", "variants")}
            merged = _overlay(base, entries, CATALOGUE)
            origin = dict(base_origin)
            _leaves(entries, CATALOGUE, "", t_path, origin)
            if task.get("variants"):
                yield task["name"], merged, origin, task["variants"], join(t_path, "variants")
            elif top_variants:
                yield task["name"], merged, origin, top_variants, "variants"
            else:
                yield task["name"], merged, origin, [{"name": "default"}], None
    elif top_variants:
        yield "default", base, base_origin, top_variants, "variants"
    else:
        yield "default", base, base_origin, [{"name": "default"}], None


def _apply_variant(merged: dict, origin: dict, variant: dict, v_path):
    overrides = {k: v for k, v in variant.items() if k not in ("name", "settings")}
    eff = _overlay(merged, overrides, CATALOGUE)
    if "giveaway_words" in overrides:
        eff["giveaway_words"] = list(merged.get("giveaway_words", [])) + list(overrides["giveaway_words"])
    eff["settings"] = copy.deepcopy(variant.get("settings", {}))
    written = dict(origin)
    if v_path:
        _leaves(overrides, CATALOGUE, "", v_path, written)
    return copy.deepcopy(eff), written


def _scope(top, task, variant) -> str:
    if top.get("tasks"):
        return f" (task `{task}`, variant `{variant}`)"
    if top.get("variants"):
        return f" (variant `{variant}`)"
    return ""


# --- Defaults and generated entries --------------------------------------------------------------------------

def report_is_evaluation(eff: dict) -> bool:
    fields = eff.get("final_submission", {}).get("fields", {})
    return any(f.get("type") == "request" and f.get("role", "scored") == "scored" for f in fields.values())


def _fill_defaults(eff: dict, ctx: Ctx, written: dict) -> dict:
    eff.pop("check_notes", None)
    oracle = eff.setdefault("oracle", {})
    kind = oracle.get("kind")
    if "replay" in oracle:
        oracle.setdefault("gap_rule", "refuse")
    if isinstance(oracle.get("model"), dict):
        model = oracle["model"]
        model.setdefault("out_of_range", "refuse" if "valid_range" in model else "answer")
    framing = eff.setdefault("framing", {})
    if kind:
        framing.setdefault("origin", ORIGIN_BY_KIND.get(kind, "real_physical"))
        if kind in CONTEXT_BY_KIND:
            framing.setdefault("context", CONTEXT_BY_KIND[kind])
    eff.setdefault("budget_advisory", False)
    exp = eff.setdefault("experiment", {})
    exp.setdefault("price", 1)
    exp.setdefault("minimum", 0)
    exp.setdefault("max_seconds", 60)
    exp.setdefault("one_at_a_time", False)
    exp.setdefault("request_file", False)
    if "request_schema" in exp:
        exp["request_schema"] = substitute_public(exp["request_schema"], eff.get("settings", {}))
    eff.setdefault("repeats", "same")
    rep = eff.setdefault("repeatability", {})
    rep.setdefault("experiments", "exact")
    rep.setdefault("evaluation", "exact")
    report = eff.setdefault("report", {})
    report.setdefault("granularity", "each")
    report.setdefault("scores_hidden_sets", False)
    # The notebook gates are platform rules (package AGENTS.md, 2026-11-18); a written value never applies.
    has_experiments = isinstance(eff.get("budget"), (int, Decimal)) and eff["budget"] > 0
    eff["notebook"] = {"entry_before_first_experiment": has_experiments,
                       "entry_before_submit": "after_last_experiment" if has_experiments else "any"}
    eff.setdefault("instructions", "instructions.md")
    eff.setdefault("limits", {}).setdefault("report_bytes", 5_000_000)
    eff.setdefault("web_access", False)
    eff.setdefault("sandbox_network", False)
    elsewhere = eff.setdefault("elsewhere", {})
    elsewhere.setdefault("reports", "no")
    elsewhere.setdefault("held_out", "no")
    elsewhere.setdefault("rule", "secret")
    eff.setdefault("giveaway_words", [])

    fields = dict(eff.get("final_submission", {}).get("fields", {}))
    # With stages each stage holds its own fields; elsewhere they are named `<stage>.<field>`, as `reads` does.
    for stage in eff.get("stages") or []:
        if isinstance(stage, dict) and isinstance(stage.get("final_submission"), dict):
            for fname, decl in (stage["final_submission"].get("fields") or {}).items():
                fields[f"{stage.get('name')}.{fname}"] = decl
    for decl in fields.values():
        for key, value in FIELD_DEFAULTS.items():
            decl.setdefault(key, value)
        if decl.get("type") == "values":
            decl.setdefault("incomplete", "refuse")
        if decl.get("type") == "number":
            decl.setdefault("integer", False)
    scored = [n for n, d in fields.items() if d.get("role") == "scored"]
    accept_fields = {n for n, d in fields.items() if d.get("incomplete") == "accept"}

    held = eff.setdefault("held_out", {})
    for decl in held.values():
        decl.setdefault("cases", "instances")
        decl.setdefault("order", "sorted")
        if decl.get("mode") == "secret":
            decl.setdefault("strict", "zero_overlap")
            decl.setdefault("reveal_inputs", "never")
            decl.setdefault("audit", ["experiments"])

    replay = oracle.get("replay") if isinstance(oracle.get("replay"), dict) else None
    from_report = report_is_evaluation(eff)
    for i, res in enumerate(eff.get("results", [])):
        res.setdefault("role", "primary" if i == 0 else "supporting")
        res.setdefault("method", "computed")
        if "truth" not in res:
            if res["method"] == "judged":
                res["truth"] = "none"
            elif kind in TRUTH_BY_KIND:
                res["truth"] = TRUTH_BY_KIND[kind]
        res.setdefault("reads", list(scored))
        if res["role"] != "completion" and res.get("truth") != "none" and "over" not in res:
            if len(held) == 1:
                res["over"] = next(iter(held))
            elif not held:
                res["over"] = "mechanism"
        if from_report and res["method"] == "computed":
            res.setdefault("from_report", res.get("name"))
        if replay and "measure" in res and len(replay.get("value_columns", [])) == 1:
            res.setdefault("column", replay["value_columns"][0])
        if res["method"] == "computed" and set(res["reads"]) & accept_fields:
            res.setdefault("missing_cases", "impute")
        res.setdefault("needs_experiments", False)

    if "headline" not in eff and "results" in eff:
        primaries = [r.get("name") for r in eff["results"] if r.get("role") == "primary"]
        eff["headline"] = primaries[0] if len(primaries) == 1 else "none"
    fe = eff.setdefault("final_evaluation", {})
    fe.setdefault("seeds", 1)
    fe.setdefault("hardware", "cpu")
    fe.setdefault("max_minutes", 10)
    if "settings" in fe:
        fe.setdefault("check_settings", copy.deepcopy(fe["settings"]))
    ref = fe.setdefault("reference", {})
    default_ref = "sample" if kind == "wet" else "true_answer"
    ref.setdefault("kind", default_ref)
    ref.setdefault("replicates", "mean")
    if any(f.get("type") == "program" for f in fields.values()):
        fe.setdefault("failed_request", "invalid")
        executor = eff.setdefault("executor", {})
        for key, value in EXECUTOR_DEFAULTS.items():
            executor.setdefault(key, value)
        for name, decl in fields.items():
            if decl.get("type") == "program":
                decl.setdefault("folder", name)
                decl.setdefault("arguments", {})
    eff.setdefault("results_to_agent", "after_lock")
    return eff


# --- Checks that need the merged configuration (section 5.1 and the tables of 5.4 to 5.10) -------------------

def _num(v):
    if v is None:
        return None
    return v if isinstance(v, Decimal) else Decimal(v)


def _check_variant(eff: dict, written: dict, emit):
    """Checks on one variant's merged configuration. `emit(kind, path, message)` takes a message with no final
    full stop; the caller adds which variant it concerns when the finding is not the same for every variant."""
    def at(entry):
        return written.get(entry, entry)

    def contradiction(path, message):
        emit(CONTRADICTION, path, message)

    def missing(path, message):
        emit(MISSING_ENTRY, path, message)

    oracle = eff.get("oracle", {})
    kind = oracle.get("kind")
    replay = oracle.get("replay") if isinstance(oracle.get("replay"), dict) else None
    budget = _num(eff.get("budget"))
    exp = eff.get("experiment", {})
    fields = dict(eff.get("final_submission", {}).get("fields", {}))
    results = eff.get("results", [])
    held = eff.get("held_out", {})
    stages = eff.get("stages")
    for stage in stages or []:
        if isinstance(stage, dict) and isinstance(stage.get("final_submission"), dict):
            for fname, decl in (stage["final_submission"].get("fields") or {}).items():
                fields[f"{stage.get('name')}.{fname}"] = decl

    # Required entries.
    if not kind:
        missing("oracle.kind", "`oracle.kind` is required: write `replay`, `damp`, `dry` or `wet`")
    if "budget" not in eff:
        missing("budget", "`budget` is required: the number of credits a run may spend, 0 for one round")
    if "results" not in eff:
        missing("results", "`results` is required: one item per number the final evaluation returns")
    if not fields and not stages:
        missing("final_submission.fields", "`final_submission.fields` is required: the named parts of the "
                "agent's answer")
    if stages and "final_submission" in eff and eff["final_submission"].get("fields"):
        contradiction(at("final_submission.fields"), "With `stages`, each stage holds its own `final_submission` "
                      "and the top-level `final_submission` is left out")
    if kind == "damp" and not isinstance(oracle.get("model"), dict):
        missing(at("oracle.kind"), "`oracle.model` is required with `oracle.kind: damp`: say what the model was "
                "trained on, how well it predicts held-out measurements, and whether those were used in training")
    if "oracle.gap_rule" in written and kind and kind != "replay":
        contradiction(at("oracle.gap_rule"), "`oracle.gap_rule` applies only with `oracle.kind: replay`. Remove it")
    needs_schema = (budget is not None and budget > 0) or any(f.get("type") == "request" for f in fields.values())
    if needs_schema and not replay and "request_schema" not in exp:
        missing("experiment.request_schema", "`experiment.request_schema` is required when the budget is above 0 "
                "or a final-submission field has the type `request`: write the JSON Schema of one request")

    # Request schema: public settings, and validity once substituted.
    if "request_schema" in exp:
        raw_schema = exp["request_schema"]
        for name in public_names(raw_schema):
            contradiction(at("experiment.request_schema"),
                          f"The request schema uses `public:{name}`, but `{name}` is not a public setting of the "
                          f"variant. Add `\"{name}\"` to the `settings` of every variant, or write the value itself")
        reason = schema_validity_problem(raw_schema)
        if reason and not public_names(raw_schema):
            emit(INVALID_VALUE, at("experiment.request_schema"),
                 f"`experiment.request_schema`, with the variant's settings filled in: {reason}")

    # Experiment counts.
    minimum, limit, price = exp.get("minimum", 0), exp.get("limit"), _num(exp.get("price"))
    if minimum and limit is not None and minimum > limit:
        contradiction(at("experiment.minimum"), f"`experiment.minimum` ({minimum}) is above `experiment.limit` "
                      f"({limit}), so `submit` could never be allowed. Lower the minimum or raise the limit")
    if minimum and budget is not None and price and price > 0:
        try:
            affordable = int(budget // price)
        except ArithmeticError:
            affordable = None
        if affordable is not None and minimum > affordable:
            contradiction(at("experiment.minimum"), f"`experiment.minimum` ({minimum}) is above the {affordable} "
                          f"experiments a budget of {budget} buys at a price of {price}, so `submit` could never "
                          "be allowed. Lower the minimum or raise the budget")

    # One experiment longer than the whole run could never finish (contract 5, `experiment.max_seconds`).
    max_seconds = _num(exp.get("max_seconds"))
    run_minutes = _num((eff.get("limits") or {}).get("run_minutes"))
    if max_seconds is not None and run_minutes is not None and max_seconds > run_minutes * 60:
        contradiction(at("experiment.max_seconds"), f"`experiment.max_seconds` ({max_seconds}) is longer than the "
                      f"run's time limit, `limits.run_minutes` ({run_minutes} minutes), so such an experiment could "
                      "never finish. Lower `experiment.max_seconds` or raise `limits.run_minutes`")

    # Bulk fields (7.15): each names one top-level field of the report, once.
    bulk = exp.get("bulk_fields") if isinstance(exp.get("bulk_fields"), list) else []
    report_props = (exp.get("report_schema") or {}).get("properties") if isinstance(exp.get("report_schema"),
                                                                                   dict) else None
    seen_bulk = set()
    for i, entry in enumerate(bulk):
        name = entry.get("field") if isinstance(entry, dict) else None
        if not isinstance(name, str):
            continue
        if name in seen_bulk:
            contradiction(at(f"experiment.bulk_fields[{i}].field"), f"`{name}` is named twice in "
                          "`experiment.bulk_fields`. Name each field once")
        seen_bulk.add(name)
        fmt = entry.get("format")
        file_name = f"{name}.{fmt}"
        if not re.match(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,80}$", file_name) or \
                file_name.casefold() in ("request.json", "report.json"):
            emit(INVALID_VALUE, at(f"experiment.bulk_fields[{i}].field"), f"`{name}` would be delivered as the file "
                 f"`{file_name}`, which is not a plain file name or is taken by the experiment's folder. A bulk "
                 "field's name starts with a letter or digit and holds letters, digits, `.`, `_` and `-`, and is "
                 "not `request` or `report` with the format `json`")
        if isinstance(report_props, dict) and name not in report_props:
            emit(INVALID_VALUE, at(f"experiment.bulk_fields[{i}].field"), f"`{name}` is not a field of "
                 "`experiment.report_schema`. Use one of: " + ", ".join(f"`{f}`" for f in report_props))

    # No oracle (sections 3.3, 10.14).
    if kind == "none":
        if budget is not None and budget > 0:
            contradiction(at("budget"), "`oracle.kind: none` means nothing is measured, so the budget must be 0")
        for part in ("replay", "model"):
            if part in oracle:
                contradiction(at(f"oracle.{part}"), f"`oracle.kind: none` means the task has no oracle, so "
                              f"`oracle.{part}` does not apply. Remove it, or choose another kind")
        for i, r in enumerate(results):
            if r.get("method", "computed") == "computed":
                contradiction(join(at("results"), i), f"`oracle.kind: none` allows only judged results, but "
                              f"`{r.get('name')}` is computed. Declare it `method: judged` with a rubric, or choose "
                              "another kind")

    # Results.
    names = []
    for i, r in enumerate(results):
        r_at = join(at("results"), i)
        name = r.get("name")
        if name is not None:
            if not RESULT_NAME.match(name):
                fixed = re.sub(r"[^A-Za-z0-9_]+", "_", name).strip("_") or "result"
                contradiction(join(r_at, "name"), f"The result name `{name}` may hold only letters, digits and "
                              f"underscores. Write it as `{fixed}`")
            if name in names:
                emit(INVALID_VALUE, join(r_at, "name"),
                     f"Two results are named `{name}`. Give each result its own name")
            names.append(name)
        if kind == "damp" and r.get("method") == "computed" and "truth" not in r:
            missing(join(r_at, "truth"), f"`{join(r_at, 'truth')}` is required with `oracle.kind: damp`: write "
                    "`measured` when the result compares with lab measurements, `model_generated` when it compares "
                    "with the model's own output")
        for key in ("measure", "per", "within", "column", "k"):
            if key in r and not replay:
                contradiction(join(r_at, key), f"`{key}` is a setting of the replay kit and applies only with "
                              "`oracle.replay`. Remove it; your own `evaluate` computes this result")
        if replay:
            keys, values = replay.get("key_columns", []), replay.get("value_columns", [])
            per = r.get("per")
            for col in ([per] if isinstance(per, str) else per or []):
                if col not in keys:
                    contradiction(join(r_at, "per"), f"`per` names `{col}`, which is not a key column. Use one of: "
                                  + ", ".join(f"`{c}`" for c in keys))
            within = r.get("within")
            for col in ([within] if isinstance(within, str) else within or []):
                if col not in keys:
                    hint = suggest(col, keys)
                    contradiction(join(r_at, "within"), f"`within` names `{col}`, which is not a key column. "
                                  + (f"Did you mean `{hint}`? " if hint else "") + "Use one of: "
                                  + ", ".join(f"`{c}`" for c in keys))
            if within and per:
                contradiction(join(r_at, "within"), "`within` and `per` cannot be used together in one result. "
                              "`within` compares inside each group of the named key columns and averages the "
                              "groups (for example: rank the compounds at each dose); `per` averages over the "
                              "other key columns first and compares one list (for example: rank the compounds by "
                              "their mean over the doses). Keep the one you mean, or declare two results")
            col = r.get("column")
            if col is not None and col not in values:
                emit(INVALID_VALUE, join(r_at, "column"), f"`column` names `{col}`, which is not a value column. "
                     "Use one of: " + ", ".join(f"`{c}`" for c in values))
            if "measure" in r and "column" not in r and len(values) > 1:
                missing(join(r_at, "column"), f"`{join(r_at, 'column')}` is required: the table has several value "
                        "columns, so say which one the result compares")
        if r.get("measure") == "top_k_overlap" and "k" not in r:
            missing(join(r_at, "k"), f"`{join(r_at, 'k')}` is required with `measure: top_k_overlap`")
        if "k" in r and r.get("measure") != "top_k_overlap":
            contradiction(join(r_at, "k"), "`k` applies only with `measure: top_k_overlap`. Remove it")
        if "from_report" in r and not report_is_evaluation(eff):
            contradiction(join(r_at, "from_report"), "`from_report` applies only when the oracle's report is the "
                          "evaluation, that is when the final submission's scored field has the type `request`. "
                          "Remove it")
        for read in r.get("reads", []):
            if read not in fields:
                emit(INVALID_VALUE, join(r_at, "reads"), f"`reads` names `{read}`, which is not a "
                     "final-submission field" + (" (with stages a field is named `<stage>.<field>`)" if stages
                                                 else "") + ". Use one of: " + ", ".join(f"`{f}`" for f in fields))
        if r.get("role") != "completion" and r.get("truth") != "none" and "over" not in r and len(held) > 1:
            missing(join(r_at, "over"), f"`{join(r_at, 'over')}` is required: the task declares several held-out "
                    "sets, so say which one the result is computed over")
        if "when_missing" in r and "range" not in r:
            contradiction(join(r_at, "when_missing"), "`when_missing` applies only with `range`. Add the range or "
                          "remove it")
        elif r.get("when_missing") == "worst" and isinstance(r.get("range"), list) and len(r["range"]) == 2:
            end = {"higher": 0, "lower": 1}.get(r.get("direction"))
            if end is None:
                contradiction(join(r_at, "when_missing"), "`when_missing: worst` needs `direction` `higher` or "
                              "`lower`: the worst end of `range` depends on it")
            elif r["range"][end] is None:
                contradiction(join(r_at, "when_missing"), "`when_missing: worst` needs a bound at the worst end of "
                              f"`range` (the {'low' if end == 0 else 'high'} end, since "
                              f"{r.get('direction')} is better). Give that end a number or remove `when_missing`")
        if r.get("method") == "judged":
            if "rubric" not in r:
                missing(join(r_at, "rubric"), f"`{join(r_at, 'rubric')}` is required with `method: judged`: the "
                        "path of its rubric file")
            if r.get("truth") != "none":
                contradiction(join(r_at, "truth"), f"A judged result has `truth: none`; `{name}` says "
                              f"`{r.get('truth')}`. Write `none`, or make the result computed")
            for key in ("measure", "from_report"):
                if key in r:
                    contradiction(join(r_at, key), f"`{key}` applies only to a computed result. Remove it from "
                                  f"the judged result `{name}`")
        else:
            if "rubric" in r:
                contradiction(join(r_at, "rubric"), f"`rubric` applies only with `method: judged`. Remove it, or "
                              f"declare `{name}` judged")
            if r.get("role") == "reasoning":
                contradiction(join(r_at, "role"), f"`role: reasoning` is for a judged review of the agent's "
                              f"reasoning (section 10.10). Declare `{name}` `method: judged` with a rubric, or give "
                              "it another role")
        if r.get("missing_cases", "impute") == "impute":
            for read in r.get("reads", []):
                f = fields.get(read, {})
                if f.get("incomplete") == "accept" and f.get("type") in ("values", "number") and (
                        f.get("min") is None or f.get("max") is None):
                    contradiction(join(r_at, "missing_cases"), f"`{name}` fills missing cases of `{read}` with the "
                                  "middle of its declared range, but the field declares no finite range. Give "
                                  f"`{read}` both `min` and `max`, or write `missing_cases: invalid`")

    headline = eff.get("headline")
    if headline not in (None, "none") and "headline" in written:
        primaries = [r.get("name") for r in results if r.get("role") == "primary"]
        if headline not in primaries:
            emit(INVALID_VALUE, at("headline"), "`headline` must name a result whose role is `primary`, or be "
                 f"`none`; `{headline}` is not one. Primary results: "
                 + (", ".join(f"`{p}`" for p in primaries) or "none"))

    # The oracle's report as the evaluation (section 10.1).
    if report_is_evaluation(eff):
        scored = [n for n, f in fields.items() if f.get("role") == "scored"]
        if len(scored) > 1:
            contradiction(at("final_submission.fields"), "When the final submission is one design (a scored "
                          "`request` field), it is the only scored field. Give the other fields the role "
                          "`reviewed` or `recorded`: " + ", ".join(f"`{n}`" for n in scored))
        scores_hidden = eff.get("report", {}).get("scores_hidden_sets", False)
        if budget is not None and budget > 0 and not scores_hidden and not held:
            contradiction(at("budget"), "This variant runs experiments and its results come from the oracle's "
                          "report, so say what in-run reports score: write `report.scores_hidden_sets: true` when "
                          "each report scores the sets the final number rests on, or declare those sets in "
                          "`held_out` so only the final-mode call reads them (section 10.1)")

    # The reference answer (5.4, 10.7, 13.6): a best-known reference says how it was picked.
    ref = eff.get("final_evaluation", {}).get("reference", {})
    ref_at = at("final_evaluation.reference")
    if ref.get("kind") == "best_known" and "chosen" not in ref:
        missing(join(ref_at, "chosen"), f"`{join(ref_at, 'chosen')}` is required with `kind: best_known`: one "
                "sentence on how the best-known reference was picked, such as \"The best of 14 strategies, chosen "
                "after scoring.\"")
    if "chosen" in ref and ref.get("kind") != "best_known":
        contradiction(join(ref_at, "chosen"), "`chosen` says how a best-known reference was picked, so it applies "
                      f"only with `kind: best_known`; the kind here is `{ref.get('kind')}`. Remove it or change "
                      "the kind")

    # Held-out sets.
    for sname, decl in held.items():
        h_at = join(at("held_out"), sname)
        if decl.get("kind") == "new_entity" and "same_case" not in decl:
            missing(join(h_at, "same_case"), f"`{join(h_at, 'same_case')}` is required with `kind: new_entity`: "
                    "list the fields that name the entity, such as `[\"compound\"]`")
        if isinstance(decl.get("cases"), dict) and not replay:
            contradiction(join(h_at, "cases"), "`{\"pick\": n}` is available only with the replay kit "
                          "(`oracle.replay`). Name a `private:<file>` or build the cases in `instances`")
        same = decl.get("same_case")
        for field in (decl.get("resolution") or {}) if isinstance(decl.get("resolution"), dict) else ():
            if isinstance(same, list) and field not in same:
                contradiction(join(join(h_at, "resolution"), field), f"`{field}` has a resolution but is not in "
                              f"`same_case` ({', '.join(f'`{f}`' for f in same)}), so no case is compared on it. "
                              "Add it to `same_case` or remove its resolution")
        if decl.get("mode") == "listed":
            for key in SECRET_ONLY:
                if key in decl:
                    contradiction(join(h_at, key), f"`{key}` applies only to a set with `mode: secret`. Remove it")
        if decl.get("mode") == "secret" and decl.get("strict") != "report_only":
            emit(NOT_AVAILABLE_KIND, join(h_at, "strict"), "`strict: zero_overlap`, a secret set's default, needs "
                 f"the overlap audit, and {NOT_AVAILABLE}. Write `\"strict\": \"report_only\"`: every run is then "
                 "compared on the whole set, and how many cases its experiments touched is not counted")

    # Stages.
    seen_stage_names: set = set()
    for i, stage in enumerate(stages or []):
        s_at = join(at("stages"), i)
        sname = stage.get("name")
        if isinstance(sname, str) and not RESULT_NAME.match(sname):
            emit(INVALID_VALUE, join(s_at, "name"), f"A stage name holds only letters, digits and `_`, because a "
                 f"field is named `<stage>.<field>`; `{sname}` does not")
        if sname in seen_stage_names:
            contradiction(join(s_at, "name"), f"Two stages are named `{sname}`. Give each its own name")
        seen_stage_names.add(sname)
        if i == 0 and "instructions" in stage:
            contradiction(join(s_at, "instructions"), "The first stage opens with the run and uses the variant's "
                          "instruction file. Remove `instructions` from it")
        if "budget" in stage and stage["budget"] != 0:
            contradiction(join(s_at, "budget"), "A stage `budget` is absent or 0: experiments close and never "
                          "reopen. Remove it or write 0")
        if stage.get("results_to_agent") == "after_lock" and eff.get("results_to_agent") in ("at_release", "never"):
            contradiction(join(s_at, "results_to_agent"), "A stage may show its results after its lock only in a "
                          f"task whose `results_to_agent` is `after_lock`; this one is "
                          f"`{eff.get('results_to_agent')}`")

    if "executor" in eff and not any(f.get("type") == "program" for f in fields.values()):
        contradiction(at("executor"), "`executor` applies only with a `program` field. Remove it")
    programs = [n for n, f in fields.items() if f.get("type") == "program"]
    if len(programs) > 1:
        contradiction(at("final_submission.fields"), "This version runs one program per answer; this one has "
                      + str(len(programs)) + ": " + ", ".join(f"`{n}`" for n in programs) + ". Keep one")
    for name in programs:
        decl = fields[name]
        f_at = join(at("final_submission.fields"), name)
        target = decl.get("predicts")
        if target is None:
            continue
        if target not in held:
            contradiction(join(f_at, "predicts"), f"`predicts` names the held-out set whose cases the program is "
                          f"run on, and `{target}` is not declared in `held_out`. Declare it with `mode: secret`, "
                          "or name one of: " + (", ".join(f"`{h}`" for h in held) or "(none declared)"))
        elif held[target].get("mode") != "secret":
            contradiction(join(f_at, "predicts"), f"The held-out set `{target}` that the program predicts must have "
                          "`mode: secret`: a program is run on cases the agent never sees (section 8.7)")
        props = ((exp.get("request_schema") or {}).get("properties") or {}) if isinstance(exp, dict) else {}
        reused = [k for k in list(decl.get("arguments") or {}) + [decl.get("seed_argument")] if k and k in props]
        if reused:
            contradiction(join(f_at, "arguments" if reused[0] != decl.get("seed_argument") else "seed_argument"),
                          "The program is called with the request's fields as keyword arguments, so a fixed "
                          "argument or the seed cannot have a request field's name: "
                          + ", ".join(f"`{k}`" for k in reused) + ". Rename it")
    if programs and _num(eff.get("final_evaluation", {}).get("seeds")) not in (None, 1):
        contradiction(join(at("final_evaluation"), "seeds"), "A program answer is run once per hidden case, so "
                      "`final_evaluation.seeds` must be 1 with a `program` field")
    ex = eff.get("executor") or {}
    if programs and ex.get("file_mib") is not None and ex.get("artifact_mib") is not None \
            and ex["file_mib"] > ex["artifact_mib"]:
        contradiction(join(at("executor"), "file_mib"), "`executor.file_mib` caps one file of the program folder "
                      "and `executor.artifact_mib` the whole folder, so `file_mib` cannot be above `artifact_mib`")
