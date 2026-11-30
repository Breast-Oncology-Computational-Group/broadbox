"""The evaluation record (contract 10.5) and how per-seed values become one result (10.4, 10.7).

Records are appended and never overwritten. No status is ever written as a number: a result without a value has
no `value` key at all.
"""

from __future__ import annotations

import secrets
import statistics

from broadbox.config import digest

STATUSES = ("scored", "missing", "invalid", "abstained", "not_comparable", "evaluation_error", "pending")


def new_id() -> str:
    return "e_" + secrets.token_hex(4)


def evaluation_key(*, submission_digest, log_digest, world_fingerprint, scoring_version, hardware,
                   result_set_digest=None, sample=False) -> str:
    """The key under which an evaluation is looked up before creator code is called again (10.5 step 2)."""
    return digest({"submission": submission_digest, "log": log_digest, "world": world_fingerprint,
                   "scoring_version": scoring_version, "hardware": hardware, "result_set": result_set_digest,
                   "sample": bool(sample)})


def error(reason: str) -> dict:
    return {"status": "evaluation_error", "reason": reason}


def combine(per_seed: list) -> dict:
    """One result from its value under each evaluation seed: the mean, the sample standard deviation and every
    per-seed value kept (10.5 step 7). Different statuses under different seeds are an `evaluation_error`."""
    if not per_seed:
        return error("no evaluation seed was run")
    statuses = {v.get("status") for v in per_seed}
    if len(statuses) > 1:
        return error("the result has different statuses under different seeds: " + ", ".join(sorted(statuses)))
    first = per_seed[0]
    status = first.get("status")
    if status != "scored":
        out = {"status": status}
        if first.get("reason"):
            out["reason"] = first["reason"]
        return out
    values = [float(v["value"]) for v in per_seed]
    out = {"status": "scored", "value": statistics.fmean(values), "per_seed": values,
           "sd": statistics.stdev(values) if len(values) > 1 else 0.0}
    for k in ("n", "of"):
        if first.get(k) is not None:
            out[k] = first[k]
    return out


def describe_result(result, declared) -> dict:
    """A result as the record holds it: its status and value, then what the declaration says about it."""
    out = dict(result)
    out.update({"direction": declared.direction, "role": declared.role, "method": declared.method,
                "truth": declared.truth})
    # `when_missing: worst` (10.6 item 4): the status stays `missing` or `invalid` and there is still no `value`;
    # `imputed` is the number an average that needs one for every run counts, labelled as such.
    worst = getattr(declared, "worst", None)
    if getattr(declared, "when_missing", None) == "worst" and worst is not None \
            and out.get("status") in ("missing", "invalid"):
        out["imputed"] = worst
        out["imputed_as"] = "worst"
    return out


def record(*, run_id: str, submission_digest, benchmark_condition: dict, scoring_version, hardware: str,
           seeds: int, submission_source: str, placeholder: str, results: dict, headline, collection="prospective",
           result_set=None, supersedes=None, evaluation_id=None) -> dict:
    out = {
        "id": evaluation_id or new_id(), "run": run_id,
        "stage_submissions": {"final": submission_digest} if submission_digest else {},
        "benchmark_condition": benchmark_condition,
        "scoring_version": scoring_version, "scorer_image_digest": None, "hardware": hardware,
        "mode": "final", "seeds": seeds, "collection": collection,
        "submission_source": submission_source, "placeholder": placeholder,
        "results": results, "headline": headline, "supersedes": supersedes,
    }
    if result_set is not None:
        out["result_set"] = result_set
    return out
