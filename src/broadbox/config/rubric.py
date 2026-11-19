"""Rubric files of judged results (contract sections 5.7 and 10.14) and test G4.

A rubric is JSON (or TOML where the standard library has `tomllib`). Nothing here raises on a bad file.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from decimal import Decimal
from pathlib import Path

from .canonical import digest, parse_json
from .entries import MISSING, Bool, Ctx, Enum, ListOf, MapOf, Number, Obj, Text
from .model import Sandbox
from .pointers import PRIVATE_PREFIX, PointerError, private_path_problem, resolve_private
from .problems import CONTRADICTION, INVALID_VALUE, MALFORMED_JSON, MISSING_ENTRY, UNREADABLE, Problem, dedupe

try:
    import tomllib
except ImportError:  # Python 3.10
    tomllib = None

TEST = "G4"

RUBRIC = Obj({
    "judges": Obj({"who": Enum(["people", "model"]), "per_submission": Number(whole=True, minimum=1)}),
    "shown_to_agent": Bool(),
    "reads": ListOf(Text(), unique=True),
    "answers": MapOf(Number(minimum=0), min_items=1),
    "questions": ListOf(Obj({"id": Text(), "result": Text(), "text": Text()}, required=("id", "result", "text"))),
    "truth_shown_to_judges": Bool(default=False),
}, required=("answers",))


@dataclass(frozen=True)
class RubricQuestion:
    id: str
    result: str
    text: str


@dataclass(frozen=True)
class Rubric:
    pointer: str
    path: Path
    private: bool
    judges_who: str | None
    judges_per_submission: int | None
    shown_to_agent: bool | None
    reads: tuple[str, ...]
    answers: dict
    questions: tuple[RubricQuestion, ...]
    truth_shown_to_judges: bool
    raw: dict = field(repr=False, compare=False)

    @property
    def digest(self) -> str:
        """Stored with every judgment (10.14)."""
        return digest(self.raw)


def _problems(ctx: Ctx, where: str) -> list[Problem]:
    out = []
    for p in ctx.problems:
        path = where if p.path == "$" else f"{where}#{p.path}"
        out.append(replace(p, path=path, test=TEST))
    return out


def _one(kind, where, message) -> list[Problem]:
    return [Problem(kind=kind, path=where, message=message, test=TEST)]


def _locate(spec: str, sandbox_dir: Path, variant: str) -> Path:
    if spec.startswith(PRIVATE_PREFIX):
        return resolve_private(spec, sandbox_dir, variant)
    reason = private_path_problem(spec)
    if reason:
        raise PointerError(f"`{spec}`: {reason.replace('`private/` folder', 'sandbox folder')}")
    root = sandbox_dir.resolve()
    target = (root / spec).resolve()
    if root not in target.parents:
        raise PointerError(f"`{spec}` leads out of the sandbox folder")
    if (root / "private") in target.parents:
        raise PointerError(f"`{spec}` is in the private upload; write it as `private:<file>`")
    return target


def read_rubric(path_or_pointer, sandbox_dir, variant: str = "default") -> tuple[Rubric | None, list[Problem]]:
    """Read a rubric file named as a result's `rubric` writes it: a path relative to the sandbox folder (a
    rubric shown to the agent, in the repository) or `private:<file>` (one not shown, or with knowledge
    questions). `{variant}` in a private path is replaced. Problems carry test G4 and the path
    `<rubric>#<entry>`."""
    where = str(path_or_pointer)
    if not isinstance(path_or_pointer, str) or not path_or_pointer.strip():
        return None, _one(INVALID_VALUE, where, "A rubric is named by a path relative to the sandbox folder, or "
                          "by `private:<file>`.")
    if sandbox_dir is None:
        return None, _one(UNREADABLE, where, f"The rubric `{where}` cannot be read without the sandbox folder.")
    try:
        path = _locate(path_or_pointer, Path(sandbox_dir), variant)
    except PointerError as exc:
        return None, _one(INVALID_VALUE, where, f"{exc}.")
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return None, _one(UNREADABLE, where, f"The rubric file `{where}` does not exist. Write it, or correct "
                          "the result's `rubric`.")
    except OSError as exc:
        return None, _one(UNREADABLE, where, f"The rubric file `{where}` cannot be read: {exc.strerror or exc}.")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return None, _one(UNREADABLE, where, f"The rubric file `{where}` is not UTF-8 text. Save it as UTF-8.")
    try:
        if path.suffix == ".toml":
            if tomllib is None:
                return None, _one(UNREADABLE, where, "A TOML rubric needs Python 3.11 or later; write it as JSON.")
            data = tomllib.loads(text, parse_float=Decimal)
        else:
            data = parse_json(text)
    except (ValueError, RecursionError) as exc:
        return None, _one(MALFORMED_JSON, where, f"The rubric file `{where}` cannot be parsed: {exc}. Fix the "
                          "syntax; it must hold one object.")
    if not isinstance(data, dict):
        return None, _one(INVALID_VALUE, where, f"The rubric file `{where}` must hold one object.")

    ctx = Ctx()
    try:
        clean = RUBRIC.check(data, "", ctx)
    except RecursionError:
        return None, _one(MALFORMED_JSON, where, f"The rubric file `{where}` is nested too deeply to read.")
    if clean is MISSING:
        clean = {}
    if clean.get("truth_shown_to_judges") is True:
        ctx.not_available("truth_shown_to_judges", "truth_shown_to_judges: true",
                          "Knowledge questions are not built yet; write `false` or leave the entry out.")
    seen = set()
    for i, q in enumerate(clean.get("questions", [])):
        qid = q.get("id")
        if qid in seen:
            ctx.invalid(f"questions[{i}].id", f"Two questions have the id `{qid}`. Give each its own id.")
        seen.add(qid)
    private = path_or_pointer.startswith(PRIVATE_PREFIX)
    shown = clean.get("shown_to_agent")
    knowledge = clean.get("truth_shown_to_judges") is True
    if shown is True and private and not knowledge:
        ctx.add(CONTRADICTION, "shown_to_agent", "A rubric shown to the agent lives in the repository, not in the "
                "private upload. Move it out of `private/` and name it by its path, or set `shown_to_agent: "
                "false`.")
    if (shown is False or knowledge) and not private:
        ctx.add(CONTRADICTION, "shown_to_agent" if shown is False else "truth_shown_to_judges",
                "A rubric that is not shown to the agent, or that holds knowledge questions, lives in the private "
                "upload. Move it into `private/` and name it `private:<file>`.")

    judges = clean.get("judges", {})
    rubric = Rubric(
        pointer=path_or_pointer, path=path, private=private, judges_who=judges.get("who"),
        judges_per_submission=judges.get("per_submission"), shown_to_agent=shown,
        reads=tuple(clean.get("reads", ())), answers=dict(clean.get("answers", {})),
        questions=tuple(RubricQuestion(q.get("id"), q.get("result"), q.get("text"))
                        for q in clean.get("questions", [])),
        truth_shown_to_judges=clean.get("truth_shown_to_judges", False), raw=clean,
    )
    return rubric, dedupe(_problems(ctx, where))


def rubric_problems(sandbox: Sandbox, sandbox_dir=None) -> list[Problem]:
    """Test G4 for every judged result of every variant: the rubric exists and reads clean, states
    `shown_to_agent`, a judge count and who judges, has at least one question, every question names a declared
    judged result that uses this rubric, `reads` names declared final-submission fields, and every judged result
    has at least one question. Also: a result judged by a model is never primary (10.10, rule 5)."""
    folder = Path(sandbox_dir) if sandbox_dir is not None else sandbox.folder
    problems: list[Problem] = []
    for v in sandbox.variants:
        judged = [r for r in v.results if r.method == "judged"]
        by_rubric: dict[str, list] = {}
        for r in judged:
            rubric_spec = r.declaration.get("rubric")
            if rubric_spec:
                by_rubric.setdefault(rubric_spec, []).append(r)
        for spec, results in by_rubric.items():
            rubric, found = read_rubric(spec, folder, v.name)
            problems.extend(found)
            if rubric is None:
                continue

            def g4(kind, entry, message):
                problems.append(Problem(kind=kind, path=f"{spec}#{entry}" if entry else spec, message=message,
                                        test=TEST))

            if rubric.shown_to_agent is None:
                g4(MISSING_ENTRY, "shown_to_agent", "`shown_to_agent` is required: say whether the agent's "
                   "instructions print the questions (`true` or `false`).")
            if rubric.judges_per_submission is None:
                g4(MISSING_ENTRY, "judges.per_submission", "`judges.per_submission` is required: how many judges "
                   "answer for each submission.")
            if rubric.judges_who is None:
                g4(MISSING_ENTRY, "judges.who", "`judges.who` is required: `people` or `model`.")
            if not rubric.questions:
                g4(MISSING_ENTRY, "questions", "The rubric needs at least one question, each with an `id`, the "
                   "`result` it counts toward and its `text`.")
            names = {r.name for r in results}
            judged_names = {r.name for r in judged}
            for i, q in enumerate(rubric.questions):
                if q.result is None or q.result in names:
                    continue
                if q.result in judged_names:
                    g4(INVALID_VALUE, f"questions[{i}].result", f"Question `{q.id}` counts toward `{q.result}`, "
                       f"which takes its questions from another rubric. Move the question there, or point "
                       f"`{q.result}` at this rubric.")
                else:
                    g4(INVALID_VALUE, f"questions[{i}].result", f"Question `{q.id}` counts toward `{q.result}`, "
                       "which is not a judged result of sandbox.json. Use one of: "
                       + ", ".join(f"`{n}`" for n in sorted(names)) + ".")
            fields = v.final_submission.fields
            for read in rubric.reads:
                if read not in fields:
                    g4(INVALID_VALUE, "reads", f"`reads` names `{read}`, which is not a final-submission field. "
                       "Use one of: " + ", ".join(f"`{f}`" for f in fields) + ".")
            asked = {q.result for q in rubric.questions}
            for r in results:
                if rubric.questions and r.name not in asked:
                    g4(MISSING_ENTRY, "questions", f"The judged result `{r.name}` has no question in this rubric. "
                       f"Add at least one question with `\"result\": \"{r.name}\"`.")
                if rubric.judges_who == "model" and r.role == "primary":
                    problems.append(Problem(
                        kind=CONTRADICTION, path=v.written.get("results", "results"), test=None,
                        message=f"`{r.name}` is judged by a model, and a result judged by a model is never primary "
                                "(section 10.10). Give it the role `supporting` or `reasoning`."))
    return dedupe(problems)
