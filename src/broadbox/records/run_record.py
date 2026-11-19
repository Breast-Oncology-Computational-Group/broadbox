"""The run record (contract 11.4, 11.6): identity written at run start, the outcome written at run end.

Pure functions over plain data; the box server supplies what it holds and writes the file. A run record holds
no host-only field: the world appears by its shareable part (fingerprints, never the seed or a plain digest of
hidden content).
"""

from __future__ import annotations

import json
import os
from pathlib import Path

RECORD_VERSION = 1

# end.reason -> who is responsible (11.6)
END_REASONS = {
    "agent_finished": "none", "time_limit": "agent", "spend_limit": "agent", "agent_limit": "agent",
    "model_refusal": "agent", "agent_program_error": "agent", "sandbox_error": "sandbox",
    "provider_error": "provider", "platform_error": "platform", "cancelled": "operator",
}
FINAL_STATUSES = ("scored", "missing", "invalid", "abstained", "not_comparable")


def identity(*, run_id: str, purpose: str, sandbox: dict, agent_facing: dict, world: dict, environment: dict,
             extra: dict | None = None) -> dict:
    """The parts written at run start and never edited (11.4). `extra` holds the runner's own parts (`agent`,
    `launched_by`, `publication_consent`, ...); a group the box server writes is never replaced by it."""
    record = {"record_version": RECORD_VERSION, "run_id": run_id, "purpose": purpose, "sandbox": sandbox,
              "agent_facing": agent_facing, "world": world, "environment": environment}
    for key, value in (extra or {}).items():
        if key not in record and key not in ("experiments", "outcome"):
            record[key] = value
    return record


def world_part(shareable: dict, *, purpose: str) -> dict:
    """The `world` group from `World.shareable()`: the fingerprint, never the seed."""
    return {
        "world_id": shareable["world_id"], "world_set": shareable["world_set"], "source": shareable["source"],
        "fingerprint": shareable["fingerprint"], "public_digest": shareable["public_digest"],
        "held_out": {name: {k: s[k] for k in ("mode", "version", "count", "fingerprint")}
                     for name, s in shareable["held_out"].items()},
        "key": {"status": shareable["status"], "disclosure": shareable["disclosure"]},
        "entrant_view": "creator" if purpose == "creator_local" else "unknown_to_entrant",
    }


def end(reason: str, at: str, detail: dict) -> dict:
    if reason not in END_REASONS:
        raise ValueError(f"`{reason}` is not an end reason; use one of: " + ", ".join(END_REASONS))
    return {"reason": reason, "responsible": END_REASONS[reason], "at": at, "detail": detail}


def evaluation_status(results: dict | None, submission: dict) -> dict:
    """The rolled-up `outcome.evaluation` status (the rule of 11.6), from the per-result statuses of the
    latest official evaluation and the stage's submission entry."""
    if submission.get("source") == "none":
        return {"status": "not_scored", "reason": "no_submission"}
    if submission.get("validity") == "invalid":
        return {"status": "not_scored", "reason": "invalid_submission"}
    if results is None:
        return {"status": "pending"}
    statuses = [r.get("status") for r in results.values()]
    if "evaluation_error" in statuses:
        return {"status": "error"}
    if "pending" in statuses:
        return {"status": "pending"}
    return {"status": "scored"}


def result_class(outcome: dict) -> str:
    """The one derived word of 11.6. The first matching row applies; dispositions are not built, so `standing`
    is `active` unless a later writer changed it."""
    if outcome.get("standing") == "no_credit":
        return "no_credit"
    stages = list(outcome.get("submission", {}).values())
    valid = [s for s in stages if s.get("source") != "none" and s.get("validity") == "valid"]
    by_agent = bool(stages) and all(s.get("source") == "agent_submitted" and s.get("validity") == "valid"
                                    for s in stages)
    if not by_agent:
        if outcome.get("end", {}).get("responsible") in ("sandbox", "provider", "platform", "operator"):
            return "void"
        if not valid:
            return "no_answer"
    if all(s.get("placeholder") == "full" for s in valid):
        return "placeholder"
    if any(s.get("source") == "agent_submitted" for s in valid):
        return "answered"
    return "collected"


def outcome(*, end_entry: dict, submission: dict, evaluation: dict) -> dict:
    out = {"end": end_entry, "submission": {"final": submission}, "evaluation": evaluation,
           "review": {"status": "clean", "flags": []}, "standing": "active"}
    out["result_class"] = result_class(out)
    return out


def write_json(path, value) -> None:
    """Write one record file whole, so a reader never sees half of it."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))
