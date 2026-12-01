"""What a run writes into its run folder (contract 11.4, 11.6, and change 4 of 2026-11-18): the run record, the
locked submission and the reasoning record. Every file is rebuilt from the database, so writing them again
after a restart changes nothing.
"""

from __future__ import annotations

import json

from broadbox import records
from broadbox.config import canonical_json, digest, parse_json

from . import lab as labfiles
from .clock import stamp
from .envelope import plain
from .platform import BOX_SERVER_VERSION, CONTRACT_VERSION, INLINE_LIMIT, platform_numbers_digest
from .store import dec, dtext


def _request(text):
    """A logged request: the canonical form of one that reached the reserve write; a refused one as sent, which
    may have been cut at 4 KB and is then kept as text."""
    if text is None:
        return None
    try:
        return json.loads(text)
    except ValueError:
        return text


def timeline(server) -> list:
    """Notebook entries, experiments, repeats, refusals, faults, checks and the lock, in the order they
    happened."""
    store = server._store
    items = []
    for r in store.all("SELECT * FROM experiments ORDER BY ord"):
        base = {"order": r["ord"], "stamp": json.loads(r["stamp"]) if r["stamp"] else {}}
        status = r["status"]
        if status == "charged":
            item = {**base, "kind": "experiment", "experiment": r["number"], "rationale": r["rationale"],
                    "request": _request(r["request"]), "quote": plain(dec(r["quote"] or r["cost"])),
                    "cost": plain(dec(r["cost"]))}
            if r["slow"]:
                item["slow"] = True
            if len(r["report"]) <= INLINE_LIMIT:
                item["report"] = json.loads(r["report"])
            else:
                item["report_file"] = labfiles.report_path(r["number"])
                item["report_summary"] = labfiles.summarise(json.loads(r["report"]))
            if r["files"]:
                item["files"] = [{k: f[k] for k in ("path", "sha256", "bytes", "media_type")}
                                 for f in json.loads(r["files"])]
        elif status == "repeat":
            item = {**base, "kind": "repeat", "experiment": r["repeat_of"], "replayed": bool(r["replayed"]),
                    "rationale": r["rationale"], "request": _request(r["request"])}
        elif status == "refused":
            item = {**base, "kind": "refusal", "tool": "run_experiment", "code": r["code"],
                    "problems": json.loads(r["problems"] or "[]"), "rationale": r["rationale"],
                    "request": _request(r["request"])}
        elif status == "faulted":
            item = {**base, "kind": "fault", "tool": "run_experiment", "code": "server_fault",
                    "fault_id": r["fault_id"], "rationale": r["rationale"], "request": _request(r["request"])}
            if r["number"] is not None:
                item["experiment"] = r["number"]
        else:  # abandoned, or still running when the record is written
            item = {**base, "kind": "abandoned", "tool": "run_experiment", "rationale": r["rationale"],
                    "request": _request(r["request"])}
            if r["number"] is not None:
                item["experiment"] = r["number"]
            if r["status"] == "running":
                item["still_running"] = True
            if r["late_report"]:
                item["late_report"] = json.loads(r["late_report"])
        items.append(item)
    # A slow experiment's report arrived after its call returned: the moment it arrived is its own event, so a
    # reader sees which notebook entries were written before the agent could know the result (7.5).
    for r in store.all("SELECT * FROM experiments WHERE slow = 1 AND finish_ord IS NOT NULL ORDER BY finish_ord"):
        items.append({"order": r["finish_ord"], "kind": "finished", "experiment": r["number"],
                      "outcome": r["status"], "stamp": {"at": r["finished_at"]}})
    for r in store.all("SELECT * FROM notebook ORDER BY entry"):
        items.append({"order": r["ord"], "kind": "notebook_entry", "entry": r["entry"],
                      "stamp": json.loads(r["stamp"]), "text": r["text"]})
    for r in store.all("SELECT * FROM attempts ORDER BY ord"):
        base = {"order": r["ord"], "stamp": json.loads(r["stamp"]) if r["stamp"] else {}, "tool": r["tool"]}
        if r["verdict"] == "valid":
            items.append({**base, "kind": "check"})
        elif r["verdict"] == "locked":
            items.append({**base, "kind": "lock", "digest": r["digest"]})
        elif r["verdict"] == "refused":
            items.append({**base, "kind": "refusal", "code": r["code"], "problems": json.loads(r["problems"] or "[]")})
        elif r["verdict"] == "fault":
            items.append({**base, "kind": "fault", "code": "server_fault", "fault_id": None})
    for r in store.all("SELECT * FROM calls WHERE tool = 'write_notebook' AND ok = 0 ORDER BY ord"):
        items.append({"order": r["ord"], "kind": "refusal", "tool": "write_notebook", "code": r["code"],
                      "problems": [], "stamp": {"at": r["at"]}})
    items.sort(key=lambda i: i["order"])
    return items


def submission_entry(server) -> dict | None:
    row = server._store.one("SELECT entry FROM submission WHERE stage = 'final'")
    return json.loads(row["entry"]) if row is not None else None


def experiments_part(server) -> dict:
    """The run record's `experiments` group: counts taken from the log, credits as exact decimals (11.4)."""
    store = server._store
    run = store.run()

    def by_code(status):
        return {r["code"]: r["n"] for r in store.all(
            "SELECT code, COUNT(*) AS n FROM experiments WHERE status = ? GROUP BY code ORDER BY code", (status,))}

    spent = dec(run["spent"])
    return {
        "charged": store.value("SELECT COUNT(*) FROM experiments WHERE status = 'charged'"),
        "repeats": store.value("SELECT COUNT(*) FROM experiments WHERE status = 'repeat'"),
        "refused": by_code("refused"), "faults": by_code("faulted"),
        "undelivered": store.value("SELECT COUNT(*) FROM experiments WHERE status = 'charged' AND delivered = 0"),
        # Slow and pending experiments (7.5, 14.2): answered `running` first; stopped at the lock or the end.
        "slow": store.value("SELECT COUNT(*) FROM experiments WHERE slow = 1"),
        "stopped_running": store.value("SELECT COUNT(*) FROM experiments WHERE status = 'abandoned' AND slow = 1"),
        "late_reports": store.value("SELECT COUNT(*) FROM experiments WHERE late_report IS NOT NULL"),
        "credits_spent": dtext(spent), "credits_left": dtext(server._budget - spent - dec(run["reserved"])),
        "notebook_entries": store.value("SELECT COUNT(*) FROM notebook"),
    }


def latest_evaluation(server, official: bool = True) -> dict | None:
    row = server._store.one("SELECT record FROM evaluations WHERE official = ? ORDER BY rowid DESC LIMIT 1",
                            (1 if official else 0,))
    return json.loads(row["record"]) if row is not None else None


def run_record(server) -> dict:
    variant, world = server.variant, server.world
    settings = server._settings
    run = server._store.run()
    limits = settings["limits"]
    opening = settings.get("opening") or {}
    record = records.identity(
        run_id=server.run_id, purpose=server.purpose,
        sandbox={"id": server.rt.sandbox.name, "version": None, "scoring_version": settings["scoring_version"],
                 "contract_version": CONTRACT_VERSION, "task": variant.task, "variant": variant.name,
                 "config_digest": variant.config_digest},
        agent_facing={"instructions_digest": opening.get("instructions_digest"),
                      "opening_message_digest": opening.get("opening_message_digest"),
                      "run_rules_version": opening.get("run_rules_version"),
                      "tools_digest": digest(plain(server.tool_definitions())),
                      "public_description_digest": digest(server.description()),
                      # 12.4: each later stage's text, hashed as delivered (the lock receipt's `next`, and the
                      # runner's new turn).
                      "stages": {s.name: {"stage": s.number, "text_digest": digest(server.stage_message(s.number))}
                                 for s in server.variant.stages[1:]}},
        world=records.world_part(world.shareable(), purpose=server.purpose),
        environment={"box_server_version": BOX_SERVER_VERSION,
                     "platform_numbers_digest": platform_numbers_digest(),
                     "limits": {"wall_clock_s": None if limits.get("run_minutes") is None
                                else int(float(limits["run_minutes"]) * 60),
                                **{k: limits.get(k) for k in ("cpus", "memory", "disk", "gpu", "spend_cap_usd")}},
                     "web_access": variant.web_access,
                     # Whether the sandbox's own code could reach the network (`sandbox_network`, package
                     # AGENTS.md): `false`, or the creator's reason. Results from an outside service may drift.
                     "sandbox_network": getattr(variant, "sandbox_network", False),
                     "evaluation_secret": settings.get("evaluation_secret", "host"),
                     # Which GPUs the sandbox's code could use (`--gpus`), or None: results from different hardware
                     # are never compared as one (10.7).
                     "sandbox_gpus": settings.get("gpus")},
        extra=settings.get("identity"))
    record["started_at"] = run["started_at"]
    record["experiments"] = experiments_part(server)
    entry = submission_entry(server)
    if run["state"] != "open" and entry is not None:
        latest = latest_evaluation(server)
        evaluation = records.evaluation_status(latest["results"] if latest else None, entry)
        evaluation["records"] = [r["id"] for r in server._store.all(
            "SELECT id FROM evaluations WHERE official = 1 ORDER BY rowid")]
        record["outcome"] = records.outcome(
            end_entry=records.end_entry(run["end_reason"], run["ended_at"],
                                        {"experiments_charged": run["experiments_run"],
                                         "credits_left": record["experiments"]["credits_left"]}),
            submission=entry, evaluation=evaluation)
    return record


def reasoning(server) -> dict:
    run = server._store.run()
    entry = submission_entry(server)
    submission = None
    if entry is not None:
        locked = server.locked_submission()
        submission = {k: entry.get(k) for k in ("source", "validity", "placeholder", "digest")}
        submission["fields"] = plain(locked) if locked is not None else None
    end = None
    if run["state"] != "open":
        end = {"reason": run["end_reason"], "at": run["ended_at"]}
    return records.reasoning_record(run_id=server.run_id, written_at=stamp(server._now()), timeline=timeline(server),
                                    submission=submission, budget=plain(server._budget_object(run)), end=end)


def write_records(server) -> None:
    """`run.json` always; once the run has ended also `submission.json`, `reasoning.json` and `reasoning.md`."""
    folder = server.run_dir
    records.write_json(folder / "run.json", run_record(server))
    if server._store.run()["state"] == "open":
        return
    locked = server._store.one("SELECT canonical, entry FROM submission WHERE stage = 'final'")
    if locked is not None and locked["canonical"] is not None:
        entry = json.loads(locked["entry"])
        records.write_json(folder / "submission.json",
                           {"stage": "final", "digest": entry["digest"], "locked_at": entry["locked_at"],
                            "source": entry["source"], "canonical": locked["canonical"],
                            "submission": plain(parse_json(locked["canonical"]))})
    record = reasoning(server)
    records.write_json(folder / "reasoning.json", record)
    (folder / "reasoning.md").write_text(records.reasoning_markdown(record), encoding="utf-8")


def write_configuration(server) -> None:
    """The effective configuration, stored in full beside the record (11.4, `config_digest`)."""
    (server.run_dir / "config.json").write_text(canonical_json(server.variant.effective) + "\n", encoding="utf-8")
