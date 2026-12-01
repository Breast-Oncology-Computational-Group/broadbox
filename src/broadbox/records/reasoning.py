"""The reasoning record (change 4 of 2026-11-18) and the judges' packet (contract 10.14, 11.10).

The reasoning record is what graders read: notebook entries and experiments (each with its rationale, request,
report and cost) and refusals, in one timeline, in the order they happened. Graders cite entries and experiments
by number, so both keep the numbers the agent saw.
"""

from __future__ import annotations

import json
import secrets

RECORD_VERSION = 1


def _json(value) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(", ", ": "))


def reasoning_record(*, run_id: str, written_at: str, timeline: list, submission: dict | None,
                     budget: dict, end: dict | None) -> dict:
    """`timeline` items are in order and carry `kind`: `notebook_entry`, `experiment`, `repeat`, `refusal`,
    `fault`, `abandoned`, `finished` (a slow experiment's report arrived after its call returned), `check`,
    `lock`. Each has `order` (its place in the run) and `stamp` (`at`, `experiments_run`, `spent`, `stage`;
    `finished` has `at` only)."""
    counts: dict = {}
    for item in timeline:
        counts[item["kind"]] = counts.get(item["kind"], 0) + 1
    return {
        "record_version": RECORD_VERSION, "run": run_id, "written_at": written_at,
        "counts": {"notebook_entries": counts.get("notebook_entry", 0), "experiments": counts.get("experiment", 0),
                   "repeats": counts.get("repeat", 0), "refusals": counts.get("refusal", 0),
                   "faults": counts.get("fault", 0)},
        "budget": budget, "end": end, "timeline": timeline, "final_submission": submission,
    }


def _when(stamp: dict) -> str:
    n = stamp.get("experiments_run", 0)
    after = "before any experiment" if not n else f"after experiment {n}"
    at = f", {stamp['at']}" if stamp.get("at") else ""
    return f"{after}{at}"


def _quote(text: str) -> list[str]:
    return [("> " + line) if line else ">" for line in str(text).rstrip().splitlines()] or [">"]


def _problems(problems) -> list[str]:
    out = []
    for p in problems or ():
        got = f" Sent: `{p.get('got')}`." if p.get("got") not in (None, "") else ""
        out.append(f"- `{p.get('field', '')}`: {p.get('rule', '')}.{got}")
    return out


def reasoning_markdown(record: dict) -> str:
    """The same timeline as a file a person reads top to bottom."""
    c = record["counts"]

    def count(n, one, many):
        return f"{n} {one if n == 1 else many}"

    lines = ["# Reasoning record", "",
             f"Run {record['run']}. " + ", ".join([
                 count(c["notebook_entries"], "notebook entry", "notebook entries"),
                 count(c["experiments"], "charged experiment", "charged experiments"),
                 count(c["repeats"], "free repeat", "free repeats"),
                 count(c["refusals"], "refused call", "refused calls"),
                 count(c["faults"], "sandbox fault", "sandbox faults")]) + ".", "",
             "Notebook entries and experiments are shown in the order they happened. An experiment's rationale was "
             "recorded before its report returned. Refused calls and faults were free and gave the agent no "
             "report.", ""]
    for item in record["timeline"]:
        kind, stamp = item["kind"], item.get("stamp") or {}
        if kind == "notebook_entry":
            lines += [f"## Notebook entry {item['entry']}", "", f"Written {_when(stamp)}.", ""]
            lines += _quote(item["text"]) + [""]
        elif kind == "experiment":
            lines += [f"## Experiment {item['experiment']}", "", f"Requested {_when(stamp)}. Cost: "
                      f"{_json(item.get('cost'))}.", "", "Rationale:", ""]
            lines += _quote(item.get("rationale") or "") + [""]
            lines += [f"Request: `{_json(item.get('request'))}`", ""]
            if "report" in item:
                lines += [f"Report: `{_json(item['report'])}`", ""]
            else:
                lines += [f"Report: in the file `{item.get('report_file')}` (too large to show here). Summary: "
                          f"`{_json(item.get('report_summary'))}`", ""]
        elif kind == "repeat":
            how = "a retried call" if item.get("replayed") else "an identical request"
            lines += [f"### Repeat of experiment {item['experiment']} (free)", "",
                      f"Sent {_when(stamp)}: {how}, answered with the stored report at no charge.", ""]
            if item.get("rationale"):
                lines += ["Rationale:", ""] + _quote(item["rationale"]) + [""]
        elif kind in ("refusal", "fault", "abandoned"):
            title = {"refusal": "Refused call", "fault": "Sandbox fault", "abandoned": "Interrupted call"}[kind]
            code = f", `{item['code']}`" if item.get("code") else ""
            lines += [f"### {title}: `{item.get('tool')}`{code} (free)", "", f"Sent {_when(stamp)}.", ""]
            if item.get("rationale"):
                lines += ["Rationale:", ""] + _quote(item["rationale"]) + [""]
            if item.get("request") is not None:
                lines += [f"Request as sent: `{_json(item['request'])}`", ""]
            lines += _problems(item.get("problems"))
            if item.get("problems"):
                lines.append("")
            if kind == "fault":
                lines += [f"The sandbox's own code failed (fault id `{item.get('fault_id')}`). This was not the "
                          "agent's mistake.", ""]
        elif kind == "finished":
            what = {"charged": "Its report arrived and it was charged",
                    "refused": "The sandbox refused it; nothing was charged",
                    "faulted": "It ended in a sandbox fault, not the agent's mistake; nothing was charged"}.get(
                item.get("outcome"), "It ended")
            at = f", {stamp['at']}" if stamp.get("at") else ""
            lines += [f"### Experiment {item.get('experiment')} finished", "",
                      f"{what}{at}. Its call had returned earlier with state running.", ""]
        elif kind == "check":
            lines += ["### check_submission: valid", "", f"Sent {_when(stamp)}. Nothing was locked.", ""]
        elif kind == "lock":
            lines += ["## Final submission locked", "", f"Locked {_when(stamp)}. Digest `{item.get('digest')}`.", ""]
    sub = record.get("final_submission")
    lines += ["## Final submission", ""]
    if not sub or sub.get("source") == "none":
        lines += ["No final submission exists for this run.", ""]
    else:
        lines += [f"Source: `{sub.get('source')}`. Validity: `{sub.get('validity')}`. Placeholder: "
                  f"`{sub.get('placeholder')}`.", ""]
        for name, value in (sub.get("fields") or {}).items():
            if isinstance(value, str):
                lines += [f"### `{name}`", ""] + _quote(value) + [""]
            else:
                lines += [f"### `{name}`", "", f"`{_json(value)}`", ""]
    return "\n".join(lines).rstrip() + "\n"


def judges_packet(*, results: list, rubric: dict, rubric_digest: str, rubric_pointer: str, question: str | None,
                  submission: dict, timeline: list) -> dict:
    """A packet for the judges of one rubric, built from the allowlist of 11.10: the specification's question,
    the rubric, the fields the rubric `reads`, the notebook and the experiment log in order.

    Left out: the run id (a random packet id stands in), clock times (order numbers stand in), the computed
    results, and everything about the model or the agent program. Identity strings inside agent-written text
    are **not** removed yet: `redaction` says so, and a later step does it before a packet is shown to a judge.
    """
    blind = []
    for item in timeline:
        entry = {k: v for k, v in item.items() if k not in ("stamp", "fault_id")}
        stamp = item.get("stamp") or {}
        entry["after_experiment"] = stamp.get("experiments_run", 0)
        entry["stage"] = stamp.get("stage", 1)
        blind.append(entry)
    return {
        "packet_id": "p_" + secrets.token_hex(6), "packet_version": RECORD_VERSION,
        "results": list(results), "rubric": {"pointer": rubric_pointer, "digest": rubric_digest, **rubric},
        "question": question, "final_submission": submission, "reasoning_record": blind,
        "redaction": {"status": "not_done",
                      "note": "Identity strings (team, model, agent program, run and key ids, host names) are still "
                              "in the agent-written text. Remove them before a judge reads this packet."},
        "answers": [],
    }
