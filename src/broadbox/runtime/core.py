"""The part of the sandbox worker that loads creator code and runs one call (contract 6.1, 6.10).

`WorkerCore` runs in the worker process (one child process per call) and, for the inline backend, in the
caller's own process. `run` never raises: every ending is an outcome dict made of JSON values.
"""

from __future__ import annotations

import traceback
from pathlib import Path

from broadbox.config import read_sandbox
from broadbox.config.pointers import resolve_private

from . import wire
from .api import (
    InvalidInput,
    Pending,
    PrivateAccess,
    Refused,
    Result,
    ResultValue,
    reset_access,
    set_access,
)
from .context import Context
from .heldout import protected_files
from .loader import defined_functions, load_file

SANDBOX_FUNCTIONS = ("oracle", "evaluate", "instances")
PUBLIC_FUNCTIONS = ("cost", "validate_request", "validate_submission", "validate_prediction")
RESERVED = ("held_out", "reference", "judge_questions")


def fault(reason: str, detail: str = "") -> dict:
    return {"kind": "fault", "reason": reason, "detail": detail}


class WorkerCore:
    """Creator code (and the replay kit) for one sandbox, task and variant.

    `role`: `sandbox` loads `sandbox.py` and the kit, `public` loads `public.py`, `all` loads both (inline).
    `access`: what of the private upload this process holds: `full`, `experiment` (held-out, truth and
    reference files closed) or `none`.
    """

    def __init__(self, sandbox_dir, task="default", variant="default", *, role="all", access="full"):
        self.sandbox_dir = Path(sandbox_dir).resolve()
        self.task = task
        self.variant_name = variant
        self.role = role
        self.access = access
        self.load_faults: dict[str, str] = {}
        self.functions: dict = {}
        self.supplied: dict[str, str] = {}
        self.kit = None
        result = read_sandbox(self.sandbox_dir)
        if result.sandbox is None:
            self.load_faults["sandbox.json"] = "; ".join(p.message for p in result.problems)
            self.variant = None
            return
        try:
            self.variant = result.sandbox.task(task).variant(variant)
        except KeyError:
            self.load_faults["sandbox.json"] = f"no variant `{variant}` in task `{task}`"
            self.variant = None
            return
        self.private_dir = self.sandbox_dir / "private"
        self.protected = protected_files(self.variant, self.sandbox_dir)
        if role in ("sandbox", "all"):
            self._load("sandbox.py", SANDBOX_FUNCTIONS, self._access("experiment"))
            if self.variant.oracle.replay is not None:
                self._load_kit(result.sandbox.name, task)
        if role in ("public", "all"):
            self._load("public.py", PUBLIC_FUNCTIONS, PrivateAccess(None, why_closed=_PUBLIC_CLOSED))

    def _access(self, level: str) -> PrivateAccess:
        if self.access == "none" or level == "none":
            return PrivateAccess(None, why_closed=_PUBLIC_CLOSED)
        protected = frozenset() if (level == "full" and self.access == "full") else self.protected
        return PrivateAccess(self.private_dir, variant=self.variant.name, protected=protected)

    def _load(self, filename, names, access) -> None:
        path = self.sandbox_dir / filename
        if not path.is_file():
            return
        token = set_access(access)
        try:
            module = load_file(path)
        except BaseException:  # noqa: BLE001 - creator code may raise anything at import
            self.load_faults[filename] = traceback.format_exc()
            return
        finally:
            reset_access(token)
        for name, fn in defined_functions(module, names).items():
            self.functions[name] = fn
            self.supplied[name] = filename

    def _load_kit(self, sandbox_name, task) -> None:
        from broadbox.replay.kit import ReplayKit
        from broadbox.replay.table import read_table

        self.supplied["oracle"] = "replay kit"
        if self.access == "none":
            return
        try:
            path = resolve_private(self.variant.oracle.replay.table, self.sandbox_dir, self.variant.name)
            self.kit = ReplayKit(self.variant, read_table(path), sandbox_name=sandbox_name, task=task)
        except Exception:  # noqa: BLE001
            self.load_faults["replay kit"] = traceback.format_exc()
            return
        self.functions["oracle"] = self.kit.oracle
        if "evaluate" not in self.functions:
            self.functions["evaluate"] = self.kit.evaluate
            self.supplied["evaluate"] = "replay kit"

    def hello(self) -> dict:
        return {"functions": sorted(self.functions), "supplied": dict(self.supplied),
                "load_faults": dict(self.load_faults)}

    # --- one call ----------------------------------------------------------------------------------------

    def run(self, function: str, args: dict, ctx: dict | None = None) -> dict:
        uploads = wire.UploadFolder()
        try:
            return self._run(function, args, ctx or {}, uploads)
        except BaseException:  # noqa: BLE001 - nothing escapes a call
            return fault("exception", traceback.format_exc())
        finally:
            try:
                uploads.remove()
            except OSError:
                pass

    def _run(self, function, args, ctx, uploads) -> dict:
        fn = self.functions.get(function)
        if fn is None:
            where = "; ".join(f"{k}: {v.strip().splitlines()[-1] if v.strip() else v}"
                              for k, v in self.load_faults.items())
            return fault("not_defined", f"`{function}` is not defined" + (f" ({where})" if where else ""))
        try:
            args = wire.restore(args, uploads, ctx.get("files_dir"))
        except wire.WireError as e:
            return fault("bad_return", f"the call's arguments cannot be read: {e}")
        if function in PUBLIC_FUNCTIONS:
            return self._public(function, fn, args)
        mode = ctx.get("mode", "experiment")
        level = "full" if (function == "evaluate" or mode == "final") else "experiment"
        context = Context(
            variant=ctx.get("variant"), task=ctx.get("task", "default"), mode=mode, settings=ctx.get("settings"),
            log=ctx.get("log") or (), stage=ctx.get("stage"), overlap=ctx.get("overlap"),
            repeats=ctx.get("repeats", "same"), noise_key=bytes.fromhex(ctx.get("noise_key") or ""),
            request_key=ctx.get("request_key"), counts=ctx.get("counts"),
            evaluation_seed=ctx.get("evaluation_seed"),
        )
        token = set_access(self._access(level))
        try:
            if function == "instances":
                value = fn(args["seed"], args.get("variant") or {})
            elif function == "oracle":
                value = fn(args["request"], args.get("hidden") or {}, context)
            else:
                value = fn(args.get("hidden") or {}, args.get("submission"), context)
        except InvalidInput as e:
            return fault("invalid_input", f"InvalidInput: {e.message}\n{traceback.format_exc()}")
        except BaseException:  # noqa: BLE001
            return fault("exception", traceback.format_exc())
        finally:
            reset_access(token)
        if function == "instances":
            return _instances_outcome(value)
        if function == "oracle":
            out = _oracle_outcome(value)
            if out["kind"] == "report":
                out["draws"] = context._draws()
            return out
        return _evaluate_outcome(value)

    def _public(self, function, fn, args) -> dict:
        token = set_access(self._access("none"))
        try:
            if function == "cost":
                value = fn(args["request"], args.get("public") or {})
            elif function == "validate_request":
                call = [args["request"], args.get("public") or {}, args.get("history") or []]
                if args.get("notes") is not None:
                    call.append(args["notes"])
                value = fn(*call)
            elif function == "validate_prediction":
                value = fn(args["request"], args["prediction"], args.get("public") or {})
            else:
                value = fn(args["submission"], args.get("public") or {}, args.get("history") or [])
        except InvalidInput as e:
            return {"kind": "invalid_input", "message": e.message}
        except BaseException:  # noqa: BLE001
            return fault("exception", traceback.format_exc())
        finally:
            reset_access(token)
        if function == "cost":
            if isinstance(value, bool) or not isinstance(value, (int, float)) and not _is_decimal(value):
                generic = wire._numpy_scalar(value)
                if generic is None or isinstance(generic, (bool, str)):
                    return fault("bad_return", f"`cost` returned {type(value).__name__}; it returns a number of "
                                               "credits")
                value = generic
            try:
                return {"kind": "return", "value": wire.to_plain(value, escape=False)}
            except wire.WireError as e:
                return fault("bad_return", f"`cost` returned {e}")
        if not isinstance(value, (list, tuple)):
            return fault("bad_return", f"`{function}` returned {type(value).__name__}; it returns a list of "
                                       "problems")
        problems = []
        for p in value:
            if isinstance(p, str):
                problems.append(p)
            elif isinstance(p, dict) and isinstance(p.get("message"), str):
                item = {"message": p["message"]}
                if p.get("field") is not None:
                    item["field"] = str(p["field"])
                problems.append(item)
            else:
                return fault("bad_return", f"`{function}` returned a problem that is neither a sentence nor "
                                           "{\"field\": ..., \"message\": ...}")
        return {"kind": "return", "value": problems}


_PUBLIC_CLOSED = ("private_file() is not available here: public-only functions run without the private upload "
                  "and never see hidden data (contract 6.7)")


def _is_decimal(value) -> bool:
    from decimal import Decimal

    return isinstance(value, Decimal)


def _instances_outcome(value) -> dict:
    if not isinstance(value, dict) or set(value) - {"public", "hidden"} or "public" not in value \
            or "hidden" not in value:
        return fault("bad_return", "`instances` returns {\"public\": ..., \"hidden\": ...}")
    if not isinstance(value["public"], dict):
        return fault("bad_return", "the `public` part of an instance must be a JSON object")
    try:
        public = wire.to_plain(value["public"], path="$.public", escape=False)
        hidden = wire.hidden_to_plain(value["hidden"], path="$.hidden", escape=False)
    except wire.WireError as e:
        return fault("bad_return", f"`instances` returned {e}")
    return {"kind": "return", "value": {"public": public, "hidden": hidden}}


def _oracle_outcome(value) -> dict:
    try:
        if isinstance(value, Refused):
            problems = wire.to_plain(list(value.problems), path="$.problems", escape=False)
            return {"kind": "refused", "problems": problems}
        if isinstance(value, Pending):
            return {"kind": "pending", "reference": wire.to_plain(value.reference, path="$.reference", escape=False)}
        cost = hidden = None
        if isinstance(value, Result):
            report, cost, hidden = value.report, value.cost, value.hidden
        else:
            report = value
        if not isinstance(report, dict):
            return fault("bad_return", f"`oracle` returned {type(report).__name__}; a report is a JSON object")
        out = {"kind": "report", "report": wire.to_plain(report, files=True, path="$.report", escape=False)}
        if cost is not None:
            if isinstance(cost, bool):
                return fault("bad_return", "the actual cost is a number")
            out["cost"] = wire.to_plain(cost, path="$.cost", escape=False)
            if not isinstance(out["cost"], (int, float)) or out["cost"] < 0:
                return fault("bad_return", "the actual cost is a number from 0 up to the quote")
        if hidden is not None:
            if not isinstance(hidden, dict):
                return fault("bad_return", "a new hidden state is a JSON object")
            out["hidden"] = wire.hidden_to_plain({k: v for k, v in hidden.items() if k not in RESERVED}, escape=False)
        return out
    except wire.WireError as e:
        return fault("bad_return", f"`oracle` returned {e}")


def _evaluate_outcome(value) -> dict:
    if not isinstance(value, dict):
        return fault("bad_return", f"`evaluate` returned {type(value).__name__}; it returns a mapping from each "
                                   "declared result to a value")
    results, per_case = {}, None
    for name, v in value.items():
        if not isinstance(name, str):
            return fault("bad_return", "`evaluate` returned a result name that is not text")
        if name == "per_case":
            try:
                per_case = wire.to_plain(v, path="$.per_case", escape=False)
            except wire.WireError as e:
                per_case = None
                results.setdefault("__problems__", []).append(f"per_case: {e}")
            continue
        results[name] = _result_value(v)
    problems = results.pop("__problems__", [])
    return {"kind": "return", "value": {"results": results, "per_case": per_case, "problems": problems}}


def _result_value(v) -> dict:
    if isinstance(v, ResultValue):
        out = v.to_dict()
        if v.status == "scored":
            num = _finite(v.value)
            if num is None:
                return {"status": "evaluation_error", "reason": "the value is not a finite number"}
            out["value"] = num
        for k in ("n", "of"):
            if k in out:
                try:
                    out[k] = int(out[k])
                except (TypeError, ValueError):
                    return {"status": "evaluation_error", "reason": f"`{k}` is not a whole number"}
        return out
    num = _finite(v)
    if num is None:
        return {"status": "evaluation_error",
                "reason": f"the value is not a finite number ({type(v).__name__})"}
    return {"status": "scored", "value": num}


def _finite(v):
    if isinstance(v, bool):
        return None
    generic = wire._numpy_scalar(v)
    if generic is not None:
        v = generic
    if isinstance(v, int):
        return float(v)
    if isinstance(v, float) or _is_decimal(v):
        f = float(v)
        return f if f == f and abs(f) != float("inf") else None
    return None
