"""What `check` drafts for the creator (contract 5.4, 12.4, 15.3 step 3, 15.4 rule 9).

- `experiment.report_schema`, from the example report: the types and required keys of that one report, written
  into `sandbox.json` when the entry is absent. The creator keeps the draft.
- The instruction file of each variant, from the specification's agent-facing answers, written where the
  variant's `instructions` entry points when no file is there. The creator reviews it with the scientist.
- The example final submission, `examples/submission.json` or a variant's own file, when it is absent: valid
  placeholder values in the answer format, so that a recorded table needs no hand-written answer keyed by a
  held-out pick nobody can know in advance (an addition to contract v3).

An entry or a file that a creator wrote is never changed. `.broadbox/drafts.json` holds the digest of each file
as `check` wrote it. A file that still is `check`'s own draft is written again when what it was drafted from
changes: the example final submission when the answer format or its public lists change, the instruction file
when the specification changes. Once anyone edits a draft it is theirs, and `check` leaves it alone.

`check` also writes, for each variant, what the agent will read: `.broadbox/agent-view/<variant>/` holds the
composed opening message and the text of `describe`, so that the scientist can approve them without a server.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from broadbox.config import canonical_json, parse_json, read_sandbox
from broadbox.runtime.examples import EXAMPLES, example_path
from broadbox.server.envelope import plain
from broadbox.text import default_instructions

from .context import Examples, Run
from .jsonedit import insert_member


def schema_of(value) -> dict:
    """The form of one example value as a JSON Schema: its types and, for an object, its required keys."""
    if isinstance(value, bool):
        return {"type": "boolean"}
    if isinstance(value, int):
        return {"type": "integer"}
    if isinstance(value, float):
        return {"type": "number"}
    if isinstance(value, str):
        return {"type": "string"}
    if isinstance(value, list):
        kinds = {canonical_json(schema_of(v)) for v in value}
        if kinds == {canonical_json({"type": "integer"}), canonical_json({"type": "number"})}:
            return {"type": "array", "items": {"type": "number"}}
        if len(kinds) == 1:
            return {"type": "array", "items": schema_of(value[0])}
        return {"type": "array"}
    if isinstance(value, dict):
        return {"type": "object", "properties": {k: schema_of(v) for k, v in value.items()},
                "required": list(value), "additionalProperties": False}
    return {}


def draft_report_schema(folder) -> list[str]:
    """Write `experiment.report_schema` into `sandbox.json` when no variant has one and the example report
    gives one form for all of them. Returns the sentences to print."""
    folder = Path(folder)
    read = read_sandbox(folder)
    sandbox = read.sandbox
    if sandbox is None or len(sandbox.tasks) != 1 or "tasks" in sandbox.raw:
        return []
    needing, having = [], []
    for v in sandbox.variants:
        sends = (v.budget is not None and v.budget > 0) or v.report_is_evaluation
        if v.oracle.replay is not None or v.oracle.kind in ("none", None) or not sends:
            continue
        (having if v.experiment.report_schema else needing).append(v)
    if not needing:
        return []
    drafts = {}
    for v in needing:
        report = Examples.read(folder, v.name).report
        if not isinstance(report, dict):
            return []
        drafts[v.name] = schema_of(plain(report))
    if having or len({canonical_json(d) for d in drafts.values()}) != 1:
        names = ", ".join(drafts)
        return [f"No report format was drafted: the variants ({names}) need different ones, or some already "
                "have one. Write `experiment.report_schema` for each variant that lacks it."]
    schema = next(iter(drafts.values()))
    path = folder / "sandbox.json"
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return []
    raw = parse_json(text)
    if isinstance(raw.get("experiment"), dict):
        new = insert_member(text, ["experiment"], "report_schema", schema)
    elif "experiment" not in raw:
        new = insert_member(text, [], "experiment", {"report_schema": schema})
    else:
        new = None
    if new is None:
        return ["A report format could not be written into `sandbox.json`. Add this entry yourself: "
                f"\"experiment\": {{\"report_schema\": {canonical_json(schema)}}}"]
    path.write_text(new, encoding="utf-8")
    return ["Drafted `experiment.report_schema` in `sandbox.json` from the example report: the types and "
            "required keys of that one report. Review it, then keep it."]


RECORD = "drafts.json"   # in `.broadbox/`: the digest of each instruction file as `check` wrote it


def _digest(text: str) -> str:
    return _digest_bytes(text.encode("utf-8"))


def _digest_bytes(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _write_record(run: Run, record: dict) -> None:
    try:
        (run.folder / ".broadbox").mkdir(exist_ok=True)
        (run.folder / ".broadbox" / RECORD).write_text(json.dumps(record, indent=1) + "\n", encoding="utf-8")
    except OSError:
        pass


def _record(run: Run) -> dict:
    try:
        data = json.loads((run.folder / ".broadbox" / RECORD).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def is_instructions_draft(run: Run, rel: str) -> bool:
    """The instruction file at `rel` is `check`'s own draft, and nobody has changed it."""
    try:
        text = (run.folder / rel).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return False
    return _record(run).get(rel) == _digest(text)


def draft_instructions(run: Run, write: bool = True) -> None:
    """Write BroadBox's default instruction file for each variant that has none (never over a file that a
    creator wrote or changed).

    `check` remembers the digest of each file it wrote. A file that still is that draft, while the specification
    now gives another text, is written again and the report says so. Once anyone edits the file it is theirs.
    With `write` off nothing is written, and the report says what a run that writes would do.
    """
    if run.sandbox is None or not run.spec:
        return
    record = _record(run)
    changed = False
    by_path: dict[str, list] = {}
    for vr in run.variants:
        by_path.setdefault(vr.variant.instructions or "instructions.md", []).append(vr)
    for rel, variants in by_path.items():
        path = (run.folder / rel)
        try:
            inside = run.folder.resolve() in path.resolve().parents
        except OSError:
            inside = False
        if not inside:
            continue
        texts = {}
        for vr in variants:
            spec = run.spec.get(vr.task)
            if spec is None:
                continue
            texts[vr.name] = default_instructions(spec, vr.variant).text.strip()
        texts = {k: v for k, v in texts.items() if v}
        one = next(iter(texts.values())) + "\n" if len(set(texts.values())) == 1 and len(texts) == len(variants) \
            else None
        if path.exists():
            try:
                current = path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            if record.get(rel) == _digest(current) and one is not None and one != current:
                if not write:
                    run.notices.append(f"`{rel}` is the draft that `check` wrote earlier, and the specification "
                                       "has changed since. A run without `--no-write` writes it again.")
                    continue
                try:
                    path.write_text(one, encoding="utf-8")
                except OSError:
                    continue
                record[rel] = _digest(one)
                changed = True
                run.drafts.append(f"Wrote `{rel}` again because the specification changed; show the new text to "
                                  "the scientist. It was check's own draft, and nobody had changed it.")
            continue
        if not texts or not write:
            continue
        if one is not None:
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                with path.open("x", encoding="utf-8") as f:
                    f.write(one)
            except OSError:
                continue
            record[rel] = _digest(one)
            changed = True
            run.drafts.append(f"Drafted `{rel}`, what the agent is told, from the specification (the Question, "
                              "the hints, what the agent knows from the start, One experiment). Review it with "
                              "the scientist; every number in it must stay a variable such as `{{budget}}`.")
        else:
            out = run.folder / ".broadbox" / "drafts"
            try:
                out.mkdir(parents=True, exist_ok=True)
                for name, text in texts.items():
                    (out / f"instructions-{name}.md").write_text(text + "\n", encoding="utf-8")
            except OSError:
                continue
            names = ", ".join(texts)
            run.notices.append(f"There is no `{rel}`. Each variant ({names}) is given BroadBox's default task "
                               "text, written from the specification, and the variants need different text, so "
                               "no one file was drafted. The drafts to review are "
                               "`.broadbox/drafts/instructions-<variant>.md`. To edit one, copy it next to "
                               "`sandbox.json` and name it in that variant's `instructions` entry.")
    if changed:
        try:
            (run.folder / ".broadbox").mkdir(exist_ok=True)
            (run.folder / ".broadbox" / RECORD).write_text(json.dumps(record, indent=1) + "\n", encoding="utf-8")
        except OSError:
            pass


# --- the example final submission ---------------------------------------------------------------------------

SUBMISSION = "submission.json"
SUBMISSION_FILES = "submission"       # the example's files, as the agent writes them under submission/ (8.5)
REPLACE = ("Its values are placeholders. If the scientist has a realistic example answer, replace them with it; "
           "a file you change is never rewritten.")


def _as_text(answer: dict) -> str:
    return json.dumps(answer, indent=2, ensure_ascii=False) + "\n"


def _fresh_submission(run: Run, vr) -> tuple[str | None, str | None]:
    """(the inline part of the draft as text, None), or (None, why none can be written). A variant whose fields
    are all handed in as files has no inline part: (None, None)."""
    fields = vr.variant.final_submission.fields if vr.variant is not None else {}
    if vr.variant is not None and vr.variant.final_submission.program_fields \
            and all(f.delivered_as_file for f in fields.values()):
        return None, None       # nothing typed, and a program is never drafted (B1 names a missing one)
    answer, reason = _fresh_answer(run, vr)
    if answer is None:
        return None, reason
    files = vr.variant.final_submission.file_fields
    inline = {k: v for k, v in answer.items() if k not in files}
    if files and not inline:
        return None, None
    return _as_text(inline), None


def _fresh_answer(run: Run, vr) -> tuple[dict | None, str | None]:
    """(the draft answer, None), or (None, why none can be written): placeholder values in the answer format,
    accepted by the box server's submission checks on every check world."""
    from .functional import _problem_text, probe, tool
    from .semantic import make_sampler

    if vr.rt is None or vr.blocked or not vr.worlds:
        return None, vr.blocked or "no check world was built"
    try:
        answer, reason = make_sampler(vr, vr.worlds[0]).draft()
    except Exception as e:  # noqa: BLE001 - a declaration no draft can be built from
        return None, f"the answer format could not be filled in ({type(e).__name__})"
    if answer is None:
        return None, reason
    for cw in vr.worlds:
        server = probe(run, vr, cw)
        try:
            out = tool(server, "check_submission", {"answer": answer})
        finally:
            server.shutdown()
        if not out.get("ok"):
            return None, (f"placeholder values do not pass the submission checks ({cw.label}): "
                          f"{_problem_text(out)}")
    return answer, None


def is_submission_draft(run: Run, vr) -> bool:
    """The variant's example final submission is `check`'s own draft, unchanged: its inline part and each of
    its files."""
    record = _record(run)
    files = vr.variant.final_submission.file_fields if vr.variant is not None else {}
    parts = [example_path(run.folder, vr.name, SUBMISSION)]
    parts += [example_path(run.folder, vr.name, f"{SUBMISSION_FILES}/{f.file_name}") for f in files.values()]
    present = [p for p in parts if p.is_file()]
    if not present:
        return False
    for path in present:
        try:
            data = path.read_bytes()
        except OSError:
            return False
        rel = path.relative_to(run.folder).as_posix()
        if record.get(rel) != _digest_bytes(data):
            return False
    return True


def draft_submission_files(run: Run) -> None:
    """Draft the files of an example final submission whose fields are handed in as files (8.5), where they are
    absent: `examples/submission/<file>`, written as an agent would write them. A file that exists is never
    touched; a variant with its own `examples/<variant>/submission/` keeps it."""
    from broadbox.server import formats

    if run.sandbox is None:
        return
    record = _record(run)
    changed = False
    for vr in run.variants:
        files = vr.variant.final_submission.file_fields if vr.variant is not None else {}
        if not files or vr.rt is None or vr.blocked or not vr.worlds:
            continue
        targets = {name: example_path(run.folder, vr.name, f"{SUBMISSION_FILES}/{f.file_name}")
                   for name, f in files.items()}
        if all(p.exists() for p in targets.values()):
            continue
        answer, reason = _fresh_answer(run, vr)
        if answer is None:
            if reason:
                run.notices.append(f"There is no example file for {', '.join(f'`{f.file_name}`' for f in files.values())}"
                                   f", and `check` could not draft it: {reason}. Write it yourself under "
                                   f"`{EXAMPLES}/{SUBMISSION_FILES}/`.")
            continue
        for name, path in targets.items():
            if path.exists() or answer.get(name) is None:
                continue
            try:
                data = formats.write(files[name], answer[name], vr.worlds[0].world.public)
                path.parent.mkdir(parents=True, exist_ok=True)
                with path.open("xb") as f:
                    f.write(data)
            except (OSError, formats.Unwritable):
                continue
            rel = path.relative_to(run.folder).as_posix()
            record[rel] = _digest_bytes(data)
            changed = True
            run.drafts.append(f"Drafted `{rel}`, the example final submission's file for `{name}`, from the "
                              f"answer format. {REPLACE}")
    if changed:
        _write_record(run, record)


def draft_submissions(run: Run) -> None:
    """Draft the example final submission where it is absent, and write `check`'s own unedited draft again when
    the answer format or the public lists changed. A file a creator wrote or changed is never touched."""
    if run.sandbox is None:
        return
    record = _record(run)
    changed = False
    by_path: dict[str, list] = {}
    for vr in run.variants:
        path = example_path(run.folder, vr.name, SUBMISSION)
        by_path.setdefault(path.relative_to(run.folder).as_posix(), []).append(vr)
    several = len(run.variants) > 1
    for rel, variants in by_path.items():
        path = run.folder / rel
        fresh = {vr.name: _fresh_submission(run, vr) for vr in variants}
        texts = {name: text for name, (text, _) in fresh.items() if text is not None}
        reasons = [reason for _, reason in fresh.values() if reason]
        if path.is_file():
            try:
                current = path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            one = next(iter(texts.values())) if len(texts) == len(variants) and len(set(texts.values())) == 1 \
                else None
            if one is not None and current == one and record.get(rel) != _digest(current):
                record[rel] = _digest(current)       # the same text as the draft: a clone of a drafted example
                changed = True
            elif record.get(rel) == _digest(current) and one is not None and one != current:
                path.write_text(one, encoding="utf-8")
                record[rel] = _digest(one)
                changed = True
                run.drafts.append(f"Wrote `{rel}` again. It was check's own draft, unchanged, and the answer "
                                  f"format or a public list it is keyed by has changed. {REPLACE}")
            continue
        if not texts:
            if reasons:
                for vr in variants:
                    vr.facts["no_example_draft"] = reasons[0]
                run.notices.append(f"There is no `{rel}`, and `check` could not draft it: {reasons[0]}. Write "
                                   "the example final submission yourself.")
            continue
        if len(texts) < len(variants):
            continue        # a variant that cannot be checked yet; nothing is written for the others either
        targets = {}
        if len(set(texts.values())) == 1:
            targets[rel] = next(iter(texts.values()))
        else:           # variants whose answers have other keys: one file each (broadbox.runtime.examples)
            for name, text in texts.items():
                targets[f"{EXAMPLES}/{name}/{SUBMISSION}"] = text
        for target, text in targets.items():
            out = run.folder / target
            if out.exists():
                continue
            try:
                out.parent.mkdir(parents=True, exist_ok=True)
                with out.open("x", encoding="utf-8") as f:
                    f.write(text)
            except OSError:
                continue
            record[target] = _digest(text)
            changed = True
            what = " for that variant" if several and target != rel else ""
            run.drafts.append(f"Drafted `{target}`, the example final submission{what}, from the answer format. "
                              f"{REPLACE}")
    if changed:
        try:
            (run.folder / ".broadbox").mkdir(exist_ok=True)
            (run.folder / ".broadbox" / RECORD).write_text(json.dumps(record, indent=1) + "\n", encoding="utf-8")
        except OSError:
            pass


# --- what the agent will read ----------------------------------------------------------------------------------

AGENT_VIEW = "agent-view"       # in `.broadbox/`
RUNNER_SETS = "[set by the runner: {name}]"


def _mark_runner_values(text: str, declared_minutes=None) -> str:
    """The runner fills six values in when a run starts (the minutes, the processors, the memory and so on).
    Here each is a clearly marked placeholder; the minutes also say what the sandbox asks for, when it declares
    `limits.run_minutes` (a request the runner may lower, 5.4)."""
    import re

    from broadbox.spec import format_number

    def mark(m):
        name = m.group(1)
        if name == "run_minutes" and declared_minutes is not None:
            name = f"run_minutes; the sandbox asks for {format_number(declared_minutes)}"
        return RUNNER_SETS.format(name=name)

    return re.sub(r"\{\{\s*([\w.]+)\s*\}\}", mark, text)


def _declared_minutes(vr):
    variant = getattr(vr.rt, "variant", None) if vr.rt is not None else None
    return ((variant.effective.get("limits") or {}).get("run_minutes")) if variant is not None else None


def write_agent_view(run: Run) -> None:
    """For each variant, write the composed opening message and the text of `describe` to
    `.broadbox/agent-view/<variant>/`, so that the scientist can read and approve what the agent receives
    without starting a server."""
    from .functional import probe, tool

    out = run.folder / ".broadbox" / AGENT_VIEW
    written = []
    for vr in run.variants:
        folder = out / vr.name
        note = (f"Variant `{vr.name}` of the sandbox `{run.sandbox.name}`. Written by `broadbox check`, and "
                "written again on every run. To change this text, change the instruction file, the "
                f"specification or `sandbox.json`; never this file. {RUNNER_SETS.format(name='...')} marks a "
                "value that the runner fills in when a run starts.")

        def head(first: str) -> str:
            import textwrap

            rule = "-" * 100
            return (rule + "\n" + textwrap.fill(first + " " + note, width=100, break_on_hyphens=False,
                                                break_long_words=False) + "\n" + rule + "\n\n")

        files = {}
        if vr.opening is not None:
            files["opening-message.txt"] = (head("The opening message: what the agent reads when a run starts.")
                                            + _mark_runner_values(vr.opening.template, _declared_minutes(vr)).rstrip()
                                            + "\n")
        if vr.rt is not None and not vr.blocked and vr.worlds:
            server = None
            try:
                server = probe(run, vr, vr.worlds[0], notebook=False)
                described = tool(server, "describe", {})
                if isinstance(described, dict) and described.get("ok"):
                    # One call of `describe` shortens long sections to fit a tool result and points the agent
                    # at `lab/description.json` for the rest. The scientist approves the whole text, so every
                    # section is written in full, as that file and `describe(section=...)` give it.
                    described = {**described, **server.description()}
                    described.pop("message", None)
            except Exception:  # noqa: BLE001 - the tests report a run that cannot open
                described = None
            finally:
                if server is not None:
                    server.shutdown()
            if isinstance(described, dict) and described.get("ok"):
                parts = [head("What the tool `describe` returns to the agent at the start of a run, section by "
                              "section and in full. One call may shorten a long section; the agent then reads "
                              "the rest from the file `lab/description.json` or asks for one section.")
                         .rstrip("\n") + "\n"]
                for key, value in described.items():
                    if key == "ok":
                        continue
                    body = value if isinstance(value, str) else json.dumps(plain(value), indent=2,
                                                                           ensure_ascii=False)
                    parts.append(f"=== {key} ===\n{_mark_runner_values(body, _declared_minutes(vr)).rstrip()}\n")
                files["describe.txt"] = "\n".join(parts)
        if not files:
            continue
        try:
            folder.mkdir(parents=True, exist_ok=True)
            for name, text in files.items():
                (folder / name).write_text(text, encoding="utf-8")
        except OSError:
            continue
        written += [f"`.broadbox/{AGENT_VIEW}/{vr.name}/{name}`" for name in files]
    if written:
        many = len(run.variants) > 1
        run.views.append("What the agent will read" + (", for each variant" if many else "") + ": "
                          + ", ".join(written) + ". The first is the opening message, the second what the tool "
                          "`describe` returns. Show them to the scientist, who approves the text the agent "
                          "receives; no server is needed for that.")
