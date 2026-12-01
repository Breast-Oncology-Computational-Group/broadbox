"""The tests that read files and declarations and run no experiment (contract 13.7, level `static`, and the
static parts of the leak suite): H1, H3 to H5, B5, B6, B8, B10, F1 to F3, G4, A13, E5 (declarations), E10 (hints
and the empty list), E16, E17 and A15.
"""

from __future__ import annotations

import ast
import json
import re
from dataclasses import dataclass
from pathlib import Path

from broadbox.config import (
    canonical_json,
    parse_json,
    private_variants_problems,
    reference_file_problems,
    rubric_problems,
)
from broadbox.spec import (
    agreement_problems,
    completeness_problems,
    not_sure_problems,
    read_hidden_notes,
    read_specification,
    summary_label,
)
from broadbox.text import (
    configured_number_flags,
    limits_not_shown,
    missing_tools_named,
    read_instructions_file,
    tool_definitions,
)
from broadbox.text.platform import TOOLS

from .context import Run, VariantRun

SPEC_FILE = "SPECIFICATION.md"


def split_fix(message: str) -> tuple[str, str]:
    """A lower layer's message is "what was found. What to change." Split it at the first sentence end."""
    m = re.search(r"(?<=[.?!`])\s+(?=[A-Z`])", message)
    if m is None:
        return message, "Correct this entry, then run `broadbox check` again."
    return message[:m.start()].strip(), message[m.end():].strip()


def spec_path(run: Run, task: str) -> Path:
    own = run.folder / f"SPECIFICATION-{task}.md"
    return own if (run.several_tasks and own.is_file()) else run.folder / SPEC_FILE


# --- a Python package that is not installed -----------------------------------------------------------------

REQUIREMENTS = "requirements.txt"
WITH_REQUIREMENTS = f"uv run --with-requirements {REQUIREMENTS} broadbox check"
# The name a module is imported by, where it differs from the name its package is installed by.
PACKAGE_OF = {"sklearn": "scikit-learn", "skimage": "scikit-image", "cv2": "opencv-python", "PIL": "pillow",
              "yaml": "pyyaml", "Bio": "biopython", "bs4": "beautifulsoup4", "umap": "umap-learn",
              "dateutil": "python-dateutil", "attr": "attrs", "Levenshtein": "python-Levenshtein"}
_NO_MODULE = re.compile(r"(?:ModuleNotFoundError|ImportError): No module named '([^']+)'")


def _norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def required_packages(folder) -> set | None:
    """The package names that `requirements.txt` in the sandbox's folder lists, or None when there is no file."""
    path = Path(folder) / REQUIREMENTS
    if not path.is_file():
        return None
    out = set()
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return out
    for line in lines:
        line = line.split("#", 1)[0].strip()
        m = re.match(r"([A-Za-z0-9][A-Za-z0-9._-]*)", line)
        if m and not line.startswith("-"):
            out.add(_norm(m.group(1)))
    return out


def missing_package(folder, message: str) -> tuple[str, str] | None:
    """When creator code failed to import a module that is no file of the sandbox: (what was found, what to
    do). The package belongs in `requirements.txt`, and `check` is run with that file."""
    m = _NO_MODULE.search(message or "")
    if m is None:
        return None
    module = m.group(1).split(".")[0]
    folder = Path(folder)
    if any((base / f"{module}.py").is_file() or (base / module).is_dir() for base in (folder, folder / "strategies")):
        return None         # a file of the sandbox itself: a path to correct, no package to install
    package = PACKAGE_OF.get(module, module)
    listed = required_packages(folder)
    named = f"`{package}`" + (f" (imported as `{module}`)" if package != module else "")
    run_it = (f"from the sandbox's folder, run `{WITH_REQUIREMENTS}`. `broadbox check` on its own does not "
              f"install what `{REQUIREMENTS}` lists")
    if listed is not None and (_norm(package) in listed or _norm(module) in listed):
        return (f"The Python package {named} is not installed where `check` ran. `{REQUIREMENTS}` in the "
                "sandbox's folder lists it, so the command was run without that file.",
                f"Nothing in the sandbox needs to change: {run_it}.")
    where = (f"Add the line `{package}` to `{REQUIREMENTS}` in the sandbox's folder"
             if listed is not None else
             f"Write `{REQUIREMENTS}` in the sandbox's folder with the line `{package}`")
    return (f"The Python package {named} is not installed where `check` ran, and `{REQUIREMENTS}` in the "
            f"sandbox's folder {'does not list it' if listed is not None else 'does not exist'}.",
            f"{where}. Then, {run_it}. Keep the package: the code need not be rewritten without it.")


# --- H5, H4, B6, G4: the configuration ---------------------------------------------------------------------

def config_problems(run: Run, problems) -> None:
    """Problems of the reader and of the runtime, each under the test id it carries."""
    seen = set()
    for p in problems:
        key = (p.test, p.path, p.message)
        if key in seen:
            continue
        seen.add(key)
        test = p.test if p.test in run.policy.tests else "H5"
        message, fix = split_fix(p.message)
        if p.suggestion and fix.startswith("Did you mean"):
            rest = fix.split("?", 1)[1].strip()
            if p.kind == "unknown_entry":
                fix = f"Rename it to `{p.suggestion}` if that is the entry you meant; otherwise remove it."
            else:
                fix = f"Write `{p.suggestion}` if that is what you meant."
            fix = f"{fix} {rest}".strip()
        file = "sandbox.json"
        path = str(p.path)
        if path.startswith(("private/", "rubrics/")) or path.endswith((".py", ".md", ".toml")):
            file, path = path, ""
        elif "#" in path and not path.startswith(("variants", "tasks", "results", "held_out")):
            file, path = path.split("#", 1)
        where = f"{file}: {path}" if path and path != "$" else file
        part = None
        if test == "A6":
            part = "invalid_examples"
        if test == "A3" and file.endswith(".py"):
            line = ""
            try:
                ast.parse((run.folder / file).read_text(encoding="utf-8"))
            except SyntaxError as e:
                line = f" (line {e.lineno})"
            except (OSError, ValueError):
                pass
            message = message.rstrip(".") + line + "."
            fix = f"Correct the Python error in `{file}`, so that the file can be imported."
            package = missing_package(run.folder, p.message)
            if package is not None:
                message, fix = f"`{file}` could not be loaded. {package[0]}", package[1]
                where = f"{file}; {REQUIREMENTS}"
        run.rec.fail(test, message, fix, where=where, part=part,
                     measured={"entry": str(p.path), "kind": p.kind, "suggestion": p.suggestion})


def private_folder_name(run: Run) -> None:
    """The private upload is the folder `private/`, in lower case. A laptop's disk may read `Private/` as the
    same folder; BroadBox's servers do not, and tools that keep `private/` out of public places would miss it."""
    try:
        wrong = sorted(p.name for p in run.folder.iterdir() if p.is_dir() and p.name.lower() == "private"
                       and p.name != "private")
    except OSError:
        return
    for name in wrong:
        run.rec.fail("H5", f"The private folder is named `{name}/`.",
                     "Rename it to `private/`, all in lower case. BroadBox's servers tell upper and lower case "
                     "apart, so they would find no private upload.", where=f"{name}/",
                     measured={"folder": name})


# Code that runs when BroadBox runs the sandbox, or when it runs `check` again on the submitted version.
RUN_TIME_CODE = ("sandbox.py", "public.py")
_LOCAL_PATH = re.compile(r"(?:^|[\\/])local[\\/]", re.IGNORECASE)


def local_folder_uses(run: Run) -> None:
    """`local/` holds files that stay on the scientist's computer (the key from coded names to real names, a raw
    lab export). `pack` leaves it out of both archives and the sandbox's image has no such folder, so code that
    runs at run time, or in BroadBox's own `check` of the submitted version, must not read it. `prepare_table.py`
    and other scripts run while the table is prepared may; they are not read here.

    Found from the code's text: a string naming a path inside `local/`, or the name `"local"` joined into a path
    (`folder / "local"`, `os.path.join(folder, "local")`). Comments and docstrings are not code."""
    files = [f for f in RUN_TIME_CODE if (run.folder / f).is_file()]
    files += sorted(p.relative_to(run.folder).as_posix() for p in (run.folder / "strategies").glob("*.py")) \
        if (run.folder / "strategies").is_dir() else []
    found = []
    for rel in files:
        try:
            tree = ast.parse((run.folder / rel).read_text(encoding="utf-8"))
        except (OSError, SyntaxError, UnicodeDecodeError):
            continue        # a file that does not load is reported where it is loaded
        docstrings = {id(node.body[0].value) for node in ast.walk(tree)
                      if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                      and node.body and isinstance(node.body[0], ast.Expr)
                      and isinstance(node.body[0].value, ast.Constant)}
        parents = {id(child): node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
        for node in ast.walk(tree):
            if not isinstance(node, ast.Constant) or not isinstance(node.value, str) or id(node) in docstrings:
                continue
            value = node.value.strip()
            parent = parents.get(id(node))
            joined = value.lower() in ("local", "./local") and (
                (isinstance(parent, ast.BinOp) and isinstance(parent.op, ast.Div))
                or (isinstance(parent, ast.Call) and _call_name(parent) in ("join", "joinpath", "Path", "PurePath")))
            path_like = " " not in value and bool(_LOCAL_PATH.search("/" + value))
            if path_like or joined:
                found.append(f"{rel}, line {node.lineno}")
    if found:
        run.rec.fail("H5", "Code that runs when BroadBox runs the sandbox reads the folder `local/`: "
                     + ", ".join(found[:6]) + (f" and {len(found) - 6} more" if len(found) > 6 else "") + ".",
                     "`local/` stays on this computer: `pack` leaves it out of both archives, so BroadBox's copy has "
                     "no such folder. Move the code that reads it into `prepare_table.py` or another script you run "
                     "while preparing the data, and have that script write what the sandbox needs into `private/`.",
                     part="local_folder", where=found[0].split(",")[0], measured={"places": found})


def _call_name(call: ast.Call) -> str:
    f = call.func
    return f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else ""


def private_variants(run: Run) -> dict:
    path = run.folder / "private" / "variants.json"
    if not path.is_file():
        return {}
    try:
        data = parse_json(path.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return {}
    return data if isinstance(data, dict) else {}


def external_problems(run: Run) -> None:
    sandbox = run.sandbox
    problems = list(private_variants_problems(sandbox, private_variants(run)))
    has_instances = any(vr.rt is not None and vr.rt.has_instances for vr in run.variants)
    problems += reference_file_problems(sandbox, has_instances, run.folder)
    config_problems(run, problems)
    g4 = rubric_problems(sandbox, run.folder)
    config_problems(run, g4)
    judged = any(r.method == "judged" for v in sandbox.variants for r in v.results)
    if not judged:
        run.rec.skipped("G4", "no result is judged")
    elif not any(p.test == "G4" for p in g4):
        run.rec.passed("G4")


# --- `Budget: not sure` with no `budget` in sandbox.json --------------------------------------------------------

@dataclass
class PendingBudget:
    """`sandbox.json` has no `budget` yet, and the specification's Budget line says `not sure` or is not answered
    yet (a first scored draft comes before the scientist answers it). `counts` holds, for each variant, how many
    requests an agent could ask for (None where that cannot be counted)."""

    line_number: int | None
    counts: dict
    why_not: str | None = None      # why nothing could be counted, in plain words
    later: bool = False             # the count can be made once something else is corrected
    unanswered: bool = False        # the Budget line is not answered yet: the budget to write is provisional

    @property
    def possible(self) -> int | None:
        found = set(self.counts.values())
        return found.pop() if len(found) == 1 and None not in found else None


def _free_numbers(schema) -> list[str]:
    """The request fields that take a number from a range: they make the number of possible requests endless."""
    from .generate import count_values

    out = []
    for name, prop in ((schema or {}).get("properties") or {}).items():
        try:
            endless = count_values(prop) is None
        except Exception:  # noqa: BLE001 - a field that cannot be counted counts as endless
            endless = True
        if endless:
            out.append(name)
    return out


def pending_budget(run: Run, read) -> PendingBudget | None:
    """Count the possible requests for a budget that `sandbox.json` does not hold yet, where the Budget line says
    `not sure` or is not answered yet.

    The configuration needs a budget before anything can run. So the count is made on a scratch copy of the
    sandbox whose `sandbox.json` holds a provisional budget; the copy is deleted afterwards and the sandbox's
    own files are never written. Returns None when this is not the case at hand.
    """
    import shutil

    from broadbox.config import read_sandbox_text

    from . import functional
    from .jsonedit import insert_member
    from .outcome import Recorder

    missing = [p for p in read.problems if p.kind == "missing_entry" and str(p.path) == "budget"]
    path = run.folder / SPEC_FILE
    if read.sandbox is None or not missing or not path.is_file():
        return None
    every = read_specification(path).all("B3")
    lines = [ln for ln in every if ln.not_sure]
    unanswered = not lines and bool(every) and not any(ln.answered for ln in every)
    if not lines and not unanswered:
        return None
    pending = PendingBudget((lines or every)[0].line_number, {}, unanswered=unanswered)
    try:
        text = (run.folder / "sandbox.json").read_text(encoding="utf-8")
    except OSError:
        return None
    provisional = insert_member(text, [], "budget", 1)
    if provisional is None:
        return None
    again = read_sandbox_text(provisional, folder=run.folder)
    if again.sandbox is None or again.problems:
        pending.why_not, pending.later = "`sandbox.json` has other problems, which are listed here", True
        return pending
    copy = run.scratch("provisional-budget")
    try:
        shutil.copytree(run.folder, copy, symlinks=True, ignore=shutil.ignore_patterns(
            ".git", ".venv", "__pycache__", ".broadbox", "runs", "*.tar.gz"))
        (copy / "sandbox.json").write_text(provisional, encoding="utf-8")
    except OSError:
        pending.why_not = "the sandbox's files could not be read"
        return pending
    scratch = Run(folder=copy, policy=run.policy, mode="quick", backend="inline", rec=Recorder(run.policy))
    scratch.sandbox = again.sandbox
    try:
        for task in again.sandbox.tasks:
            for variant in task.variants:
                vr = functional.open_variant(scratch, task.name, variant, ())
                scratch.variants.append(vr)
                count = None
                if vr.rt is not None and not vr.blocked:
                    functional.build_worlds(scratch, vr)
                if vr.rt is not None and not vr.blocked and vr.worlds:
                    count = vr.facts.get("possible_requests")
                    if vr.rt.kit is not None:
                        matcher = vr.rt.matcher(vr.worlds[0].world)
                        kit = vr.rt.kit
                        count = len(kit.cells) - sum(
                            1 for key in kit.cells
                            if matcher.match({c: kit.typed(c, t) for c, t in zip(kit.key_columns, key)}))
                    if count is not None and count > 10 ** 12:
                        count = None
                    if count is None:
                        free = _free_numbers(vr.rt.request_schema())
                        names = " and ".join(f"`{n}`" for n in free)
                        pending.why_not = pending.why_not or (
                            f"a request holds the number{'s' if len(free) > 1 else ''} {names}, which may take "
                            "any value in a range, so there is no end to the requests an agent could send"
                            if free else "the request format allows more requests than can be counted")
                elif pending.why_not is None:
                    first = next((f for f in scratch.rec.findings if f.status in ("hard_failure", "error")), None)
                    pending.why_not = "the sandbox does not run yet" + (
                        f" ({first.test}: {first.message.rstrip('.')})" if first is not None and first.message
                        else "")
                    pending.later = True
                pending.counts[variant.name] = count
    except Exception:  # noqa: BLE001 - a count that cannot be made is reported as such, never as a crash
        if pending.why_not is None:
            pending.why_not, pending.later = "the sandbox does not run yet", True
    finally:
        scratch.close()
        shutil.rmtree(copy, ignore_errors=True)
    return pending


def pending_budget_finding(run: Run, pending: PendingBudget) -> None:
    """One finding for a budget that is not written yet: the number, and where to write it. For a Budget line
    that is not answered yet the number is provisional, so the line itself is left for the scientist."""
    from broadbox.spec import not_sure_budget

    line = f"; {SPEC_FILE}, line {pending.line_number} (`Budget`)" if pending.line_number else ""
    if pending.unanswered:
        lead = ("The Budget line of the specification is not answered yet, and `sandbox.json` has no `budget`. "
                "Until the scientist answers, a provisional budget lets `check` describe and score the sandbox. "
                "It is a quarter of everything the agent could ask for")
        part = "budget_provisional"
        then_one = ("Leave the Budget line as it is until the scientist answers it; then write the scientist's "
                    "number on the Budget line and in sandbox.json.")
        then_many = ("Leave the Budget lines as they are until the scientist answers them; then write the "
                     "scientist's numbers on the Budget lines and in sandbox.json.")
    else:
        lead = ("The specification says `Budget: not sure`, and `sandbox.json` has no `budget` yet. `not sure` "
                "gives a quarter of everything the agent could ask for")
        part = "budget_not_sure"
        then_one = None
        then_many = ("Once the scientist accepts the numbers, write them on the Budget lines of the specification "
                     "too.")
    counted = {name: n for name, n in pending.counts.items() if n is not None}
    if counted and len(counted) == len(pending.counts):
        budgets = {name: int(not_sure_budget(n)) for name, n in counted.items()}
        if len(set(counted.values())) == 1:
            n, k = next(iter(counted.values())), next(iter(budgets.values()))
            run.rec.fail("H5", f"{lead}: {k} of the {n} possible requests.",
                         f"Write `\"budget\": {k}` in sandbox.json and run `check` again. " + (
                             then_one or f"Once the scientist accepts the number, write `Budget: {k}` on the "
                                         "Budget line of the specification too."),
                         part=part, where="sandbox.json: budget" + line,
                         measured={"possible_requests": n, "budget": k})
            return
        listed = "; ".join(f"{budgets[name]} of the {n} possible requests of the variant `{name}`"
                           for name, n in counted.items())
        writes = ", ".join(f"`\"budget\": {k}` for `{name}`" for name, k in budgets.items())
        run.rec.fail("H5", f"{lead}: {listed}.",
                     f"Write the budget of each variant in `variants` of sandbox.json ({writes}) and run `check` "
                     f"again. {then_many}", part=part, where="sandbox.json: variants" + line,
                     measured={"possible_requests": counted, "budget": budgets})
        return
    why = (pending.why_not or "the requests could not be counted").rstrip(".")
    if pending.later:
        run.rec.fail("H5", f"{lead}. BroadBox could not count that yet: {why}.",
                     "Correct that first and run `check` again. It then counts the requests and names the number "
                     "to write as `\"budget\"` in sandbox.json.", part=part,
                     where="sandbox.json: budget" + line, measured={"possible_requests": None})
        return
    run.rec.fail("H5", f"{lead}, and that cannot be counted for this sandbox: {why}.",
                 "Ask the scientist how many experiments the agent may run. Write that number as `\"budget\"` in "
                 "sandbox.json and on the Budget line of the specification.", part=part,
                 where="sandbox.json: budget" + line, measured={"possible_requests": None})


# --- H1 and H3: the specification --------------------------------------------------------------------------

def default_budget(possible_requests) -> int | None:
    """The budget that `Budget: not sure` gives: a quarter of everything the agent could ask for. The rounding
    rule is `broadbox.spec.not_sure_budget`, the one function H1, the review sheet and this flag all use, so
    that one number is printed everywhere."""
    from broadbox.spec import not_sure_budget

    return int(not_sure_budget(possible_requests)) if possible_requests else None


def not_sure_words(spec, problem, possible_requests, variant=None) -> tuple[str, str, dict]:
    """One choice that the scientist answered `not sure`: what was found, what to do, and the words of the
    question. It states what BroadBox used and asks whether that is wanted; it blames nobody."""
    from broadbox.spec import BY_ID
    from broadbox.spec import template as T

    line_spec = BY_ID.get(problem.line)
    if line_spec is not None and line_spec.kind == T.BUDGET:
        n = default_budget(possible_requests)
        took = "a quarter of everything the agent could ask for"
        if n is not None:
            took += f" ({n} of {possible_requests} experiments)"
        fix = ("Ask the scientist the question below. " + (
            f"Once the scientist accepts {n}, write `Budget: {n}` on this line of the specification and keep "
            f"`budget` at {n} in `sandbox.json`; the flag then goes away. " if n is not None else "")
            + "If the scientist names another number, write that number in both places. If the scientist "
            "leaves it open, record the answer as this flag's note.")
        return (f"The scientist answered `not sure` for the budget, so BroadBox uses {took}.", fix,
                {"label": "the budget (how many experiments the agent may run)", "took": took})
    ln = spec.line(problem.line, problem.variant) if problem.line else None
    default = (ln.option if ln is not None and ln.option else None) or (
        line_spec.default if line_spec is not None and line_spec.default != "by kind" else None)
    if default is None and variant is not None and problem.line in ("B6", "B7"):
        # These two defaults depend on where the feedback comes from; the configuration holds what was used.
        options, used = ((T.B6_OPTIONS, variant.framing.origin) if problem.line == "B6"
                         else (T.B7_OPTIONS, variant.framing.context))
        default = next((o.text for o in options if o.value == used), None)
    took = f"the default, \"{default}\"" if default else "the default for this kind of sandbox"
    return (f"The scientist answered `not sure` for `{problem.label}`, so BroadBox uses {took}.",
            "Ask the scientist the question below. Write the scientist's choice on this line, or, if the "
            "default is what the scientist wants, record that as this flag's note.",
            {"label": f"\"{problem.label}\"", "took": took})


def specification(run: Run) -> None:
    rec = run.rec
    hidden_path = run.folder / "private" / "HIDDEN.md"
    run.hidden_notes = read_hidden_notes(hidden_path) if hidden_path.is_file() else None
    framing = {name: v["framing"] for name, v in private_variants(run).items()
               if isinstance(v, dict) and isinstance(v.get("framing"), dict)}
    run.spec = {}
    found_h1 = found_h3 = False
    for task in run.sandbox.tasks:
        path = spec_path(run, task.name)
        if not path.is_file():
            rec.fail("H1", f"`{path.name}` is missing.",
                     "Write the specification with the scientist, from `SPECIFICATION-TEMPLATE.md`.",
                     where=path.name, task=task.name if run.several_tasks else None)
            found_h1 = True
            continue
        spec = read_specification(path)
        run.spec[task.name] = spec
        first = next((vr for vr in run.variants if vr.task == task.name), None)
        counts = {vr.facts.get("possible_requests") for vr in run.variants if vr.task == task.name}
        possible = counts.pop() if len(counts) == 1 else None
        if possible is not None and possible > 10 ** 12:
            possible = None
        specimens = first.facts.get("specimens") if first is not None else None
        problems = completeness_problems(spec, run.sandbox, hidden_notes=run.hidden_notes, task=task.name,
                                         possible_requests=possible)
        problems += agreement_problems(spec, run.sandbox, task=task.name, hidden_notes=run.hidden_notes,
                                       private_framing=framing or None, possible_requests=possible,
                                       specimens=specimens)
        pending = getattr(run, "pending_budget", None)
        if pending is not None:
            # One finding says what to do about the budget (`pending_budget_finding`); the specification's own
            # sentences about it would only repeat it.
            problems = [p for p in problems if p.line != "B3"]
        seen = set()
        for p in problems:
            if (p.line, p.entry, p.message) in seen:
                continue
            seen.add((p.line, p.entry, p.message))
            message, fix = split_fix(p.message)
            where = p.file + (f", line {p.line_number}" if p.line_number else "") + (f" (`{p.label}`)" if p.label else "")
            if p.entry:
                where += f"; sandbox.json: {p.entry}"
            measured = {k: v for k, v in (("specification", p.spec_value), ("sandbox_json", p.config_value),
                                          ("expected", p.expected)) if v is not None}
            rec.fail("H1", message, fix, where=where, variant=p.variant, measured=measured or None,
                     task=task.name if run.several_tasks else None)
            found_h1 = True
        for p in not_sure_problems(spec):
            if pending is not None and p.line == "B3":
                continue
            mine = next((vr.variant for vr in run.variants if vr.task == task.name
                         and p.variant in (None, vr.name)), None)
            message, fix, words = not_sure_words(spec, p, possible, mine)
            rec.fail("H3", message, fix, part="not_sure", question_words=words,
                     where=f"{p.file}, line {p.line_number} (`{p.label}`)", variant=p.variant,
                     measured={"line": p.label, "answer": "not sure"},
                     task=task.name if run.several_tasks else None)
            found_h3 = True
        for vr in (v for v in run.variants if v.task == task.name):
            a10 = spec.line("A10", vr.name)
            names = a10 is not None and a10.answered and not re.match(r"\s*none\b", a10.value, re.I)
            if not names or vr.rt is None:
                continue
            if not any(s.role == "shortcut" for s in vr.strategies):
                rec.fail("H3", "The specification's Shortcuts answer names a way to score well without learning "
                         "the system. No scripted strategy tries it yet, so what it scores is not measured.",
                         "Write the shortcut as a strategy in `strategies/` with "
                         "`@strategy(role=\"shortcut\", ...)`; `check` then measures what it scores. Or record "
                         "as this flag's note why no strategy is needed, asking the scientist the question below "
                         "where you cannot tell.",
                         part="shortcut", where=f"{path.name}, line {a10.line_number} (`Shortcuts`); strategies/",
                         measured={"shortcut_strategies": 0}, **run.where(vr))
                found_h3 = True
    if not found_h1:
        rec.passed("H1")
    if not found_h3:
        rec.passed("H3")


# --- text the agent reads -----------------------------------------------------------------------------------

def _descriptions(node, path, out):
    """Every `description` inside a schema, with the path of its entry."""
    if isinstance(node, dict):
        for k, v in node.items():
            if k == "description" and isinstance(v, str):
                out.append((f"{path}.description", v))
            else:
                _descriptions(v, f"{path}.{k}", out)
    elif isinstance(node, list):
        for i, v in enumerate(node):
            _descriptions(v, f"{path}[{i}]", out)


def creator_texts(run: Run, vr: VariantRun) -> list[tuple[str, str]]:
    """Text a creator wrote that the agent can read, as (where, text): the instruction file's parts, and every
    description, `used_for` sentence and result meaning in `sandbox.json`."""
    v = vr.variant
    out = []
    file = v.instructions or "instructions.md"
    ins = read_instructions_file(run.folder, v)
    if ins is not None:
        out.append((file, ins.task))
        if ins.answer_format:
            out.append((f"{file}#Answer format", ins.answer_format))
        if ins.evaluation:
            out.append((f"{file}#How your final submission is evaluated", ins.evaluation))
    eff = run.sandbox.raw if vr.rt is not None and vr.rt.kit is not None else v.effective
    exp = (eff.get("experiment") or {}) if isinstance(eff, dict) else {}
    for key in ("request_schema", "report_schema"):
        _descriptions(exp.get(key), f"sandbox.json: experiment.{key}", out)
    replay = v.oracle.replay
    if replay is not None:
        for col, text in replay.descriptions.items():
            out.append((f"sandbox.json: oracle.replay.descriptions.{col}", text))
    # Read the text as configured (`effective`), not the variant's views, which hold it with variables filled.
    configured = v.effective
    for name, decl in ((configured.get("final_submission") or {}).get("fields") or {}).items():
        for key in ("description", "used_for"):
            if isinstance(decl.get(key), str):
                out.append((f"sandbox.json: final_submission.fields.{name}.{key}", decl[key]))
    for i, r in enumerate(configured.get("results") or []):
        if isinstance(r.get("meaning"), str):
            out.append((f"sandbox.json: results[{i}].meaning", r["meaning"]))
    from .leak import rubrics_of  # rubric questions the agent is shown are creator text too (F2)
    for name, rubric in rubrics_of(run, v).items():
        if rubric.get("shown_to_agent"):
            out += [(f"the rubric of {name}#questions.{q.get('id', '')}.text", q["text"])
                    for q in rubric.get("questions") or [] if isinstance(q.get("text"), str)]
    return out


_NAME = re.compile(r"`([^`\n]+)`")
_PATHLIKE = re.compile(r"(?<![\w/.{])((?:[\w.-]+/)+[\w.{}-]*|[\w-]+\.(?:json|jsonl|csv|tsv|md|txt|py|npz|npy|yaml|toml))(?![\w/])")
_FILE_END = re.compile(r"\.(?:json|jsonl|csv|tsv|md|txt|py|npz|npy|yaml|yml|toml|parquet|h5|pkl|zip|gz)$")


def names_a_path(name: str) -> bool:
    """A word with a slash names a file or a folder when it ends like a file, ends with a slash, or starts in
    one of the run's folders. A unit (`uM/s`, `mg/mL`) and an ordinary slash (`and/or`) name neither."""
    bare = name.strip().strip(".,;:()")
    return bool(_FILE_END.search(bare)) or bare.endswith("/") or bare.split("/")[0] in ("lab", "submission")


_PROMISES = ("unlimited", "no limit", "without limit", "no time limit", "as many experiments as you",
             "as many as you like", "as long as you need", "as long as you like", "take all the time",
             "any number of experiments", "as often as you like", "no budget")


def _zero_or_one(text) -> bool:
    try:
        return float(str(text).replace(",", "")) in (0.0, 1.0)
    except ValueError:
        return False


def _schema_names(schema, out: set) -> None:
    if isinstance(schema, dict):
        for name, sub in (schema.get("properties") or {}).items():
            out.add(name)
            _schema_names(sub, out)
        for key in ("items", "additionalProperties"):
            _schema_names(schema.get(key), out)
        for key in ("oneOf", "anyOf"):
            for sub in schema.get(key) or ():
                _schema_names(sub, out)
        for value in list(schema.get("enum") or ()) + [schema.get("const")]:
            if isinstance(value, str):
                out.add(value)


def _is_json(text: str) -> bool:
    try:
        json.loads(text)
    except ValueError:
        return False
    return True


def known_names(vr: VariantRun, public: dict) -> set:
    """What a name in creator text may refer to (contract 13.7, note on F1): the six tools with the prefixes
    agent programs add, the files of the lab folder and the submission folder, the fields of the request, report
    and answer formats, and the names of the public description."""
    v = vr.variant
    names = set()
    for tool in TOOLS:
        if tool == "run_experiment" and not vr.interactive:
            continue
        names |= {tool, f"mcp__lab__{tool}", f"lab_{tool}", f"lab.{tool}", f"lab__{tool}"}
    names |= {"lab", "lab/", "lab/description.json", "lab/public/", "lab/public", "lab/experiments/",
              "lab/experiments", "lab/experiments.jsonl", "lab/notebook.md", "lab/experiments/NNNN/",
              "lab/experiments/NNNN/request.json", "lab/experiments/NNNN/report.json", "submission/",
              "submission", "description.json", "experiments.jsonl", "notebook.md", "request.json",
              "report.json", "request", "rationale", "request_id", "answer", "entry", "section", "report"}
    request = vr.rt.request_schema() if vr.rt is not None else v.experiment.request_schema
    _schema_names(request, names)
    _schema_names(v.experiment.report_schema, names)
    for name, f in v.final_submission.fields.items():
        names.add(name)
        if f.file_name:
            names |= {f"submission/{f.file_name}", f.file_name}
        if f.type == "program":
            entry_file, _, function = (f.declaration.get("entry") or "").partition(":")
            folder = f.folder_name
            names |= {f"submission/{folder}/", f"submission/{folder}/{entry_file}", folder, entry_file, function}
            names |= set(f.declaration.get("arguments") or {}) | {f.declaration.get("seed_argument") or ""}
    names |= {r.name for r in v.results}
    for key, value in (public or {}).items():
        names |= {key, f"lab/public/{key}.json", f"{key}.json"}
        if isinstance(value, list):
            for item in value:
                if isinstance(item, str):
                    names.add(item)
                elif isinstance(item, dict) and isinstance(item.get("id"), str):
                    names.add(item["id"])
        elif isinstance(value, dict):
            names |= {k for k in value if isinstance(k, str)}
    names |= set(v.settings) if isinstance(v.settings, dict) else set()
    return names


def text_tests(run: Run, vr: VariantRun, public: dict, opening, describe: dict | None) -> None:
    """B6 (variables), F1, F2, F3 and the static parts of E10 for one variant."""
    rec, v, where = run.rec, vr.variant, run.where(vr)
    texts = creator_texts(run, vr)
    task = run.sandbox.task(vr.task)

    # B6: an unknown variable in creator text. The reader has already reported format keywords.
    found = False
    for p in (opening.problems if opening is not None else ()):
        if p.test != "B6":
            continue
        message, fix = split_fix(p.message)
        rec.fail("B6", message, fix, where=p.where, measured={"variable": p.value, "suggestion": p.suggestion},
                 **where)
        found = True
    if not found and not any(f.test == "B6" and f.variant is None for f in rec.findings):
        rec.passed("B6", **where)

    # F1: a standard tool the variant lacks; other names that do not exist in the run.
    found_tool = False
    default_task = opening.parts.get("Task", "") if (opening is not None and opening.task_is_default) else None
    prose = list(texts) + ([("the default instructions (written from the specification)", default_task)]
                           if default_task else [])
    for place, text in prose:
        for p in missing_tools_named(text, v, where=place):
            message, fix = split_fix(p.message)
            rec.fail("F1", message, fix, part="missing_tool", where=place, measured={"tool": p.value}, **where)
            found_tool = True
    known = known_names(vr, public)
    lowered = {k.lower() for k in known}
    unknown = []
    for place, text in prose:
        if not place.split("#")[0].endswith(".md") and "default instructions" not in place:
            continue
        candidates = [m.group(1).strip() for m in _NAME.finditer(text)]
        candidates += [m.group(1) for m in _PATHLIKE.finditer(_NAME.sub(" ", text))]
        for name in candidates:
            bare = name.strip().strip(".,;:()")
            if not bare or bare.lower() in lowered or bare.rstrip("/").lower() in lowered:
                continue
            if bare[0] in "{[" and _is_json(bare):
                continue                    # an example value written out, such as a request, not a name
            if "<" in bare and re.sub(r"<[^<>/]+>", "NNNN", bare).lower() in lowered:
                continue                    # `lab/experiments/<number>/report.json`: a placeholder for a part
            if "(" in bare and bare.split("(")[0].lower() in lowered:
                continue                    # a known function written as a call, such as `predict(actions, ...)`
            if "/" in bare and not names_a_path(bare):
                continue
            if re.fullmatch(r"\{\{.*\}\}", bare) or re.fullmatch(r"-?[\d.,]+", bare):
                continue
            if any(t in bare for t in TOOLS if t == bare.split("(")[0]) and bare.split("(")[0] in known:
                continue
            if (place, bare) not in unknown:
                unknown.append((place, bare))
    vr.facts["names_not_found"] = [n for _, n in unknown]
    if unknown:
        listed = ", ".join(f"`{n}` in {place}" for place, n in unknown[:8])
        rec.fail("F1", f"The agent's instructions name {len(unknown)} thing(s) that do not exist in the run: "
                 f"{listed}.", "Remove each name, or change it to a tool, a file under lab/, a field or a public "
                 "list that the run has.", part="unknown_name", where=unknown[0][0],
                 measured={"names_not_found": [n for _, n in unknown]}, **where)
    if not found_tool and not unknown:
        rec.passed("F1", **where)

    # F2: every limit is shown; a literal number in creator text equals a configured value.
    shown = []
    if opening is not None:
        shown.append(opening.template)
    shown += [str(t) for t in (describe or {}).values() if isinstance(t, str)]
    request = vr.rt.request_schema() if vr.rt is not None else None
    shown += [t["description"] for t in tool_definitions(v, request)]
    # With stages, each later stage's answer format and evaluation text reach the agent when that stage opens
    # (8.6 rule 3), so they count as shown.
    if v.stages:
        from broadbox.config import stage_view
        from broadbox.text import answer_format_text, evaluation_text

        for stage in v.stages[1:]:
            view = stage_view(v, stage.number)
            shown += [answer_format_text(view, vr.rt.public_lists() if hasattr(vr.rt, "public_lists") else None),
                      evaluation_text(view)]
    f2 = False
    if opening is not None:
        for p in limits_not_shown(v, shown):
            message, fix = split_fix(p.message)
            rec.fail("F2", message, fix, part="limit_not_shown",
                     where=f"sandbox.json: {p.paths[0]}" if p.paths else "agent-visible text",
                     measured={"limit": list(p.paths), "value": p.value}, **where)
            f2 = True
    numbers = []
    from . import drafts

    file = v.instructions or "instructions.md"
    own_draft = drafts.is_instructions_draft(run, file)
    spec = (run.spec or {}).get(vr.task) if isinstance(run.spec, dict) else None
    question = spec.line("A2", vr.name) if spec is not None else None
    quoted = None
    if question is not None and question.value and len(question.value.split()) >= 4:
        quoted = re.compile(r"\s+".join(re.escape(word) for word in question.value.split()))
    for place, text in texts:
        if own_draft and place.split("#")[0] == file:
            continue        # text that `check` drafted and nobody edited: its numbers come from the specification
        spans = [m.span() for m in quoted.finditer(text)] if quoted is not None else []
        for p in configured_number_flags(text, list(task.variants), where=place):
            if _zero_or_one(p.value):
                continue    # 0 and 1 are words more often than settings: "day 0", "one of 1"
            if any(a <= p.start < b for a, b in spans):
                continue    # inside the scientist's Question, quoted word for word
            numbers.append((place, p))
    if numbers:
        def variable(path: str) -> str:
            path = path.split(" (")[0]
            return "{{" + {"budget": "budget", "experiment.limit": "experiment_limit"}.get(path, path) + "}}"

        listed = "; ".join(f"{p.value} in {place} (equals {', '.join(p.paths[:3])}; as a variable: "
                           f"`{variable(p.paths[0])}`)" for place, p in numbers[:8])
        rec.fail("F2", f"{len(numbers)} number(s) written out in creator text equal a configured value: {listed}.",
                 "Write each number that is that setting as its variable, so that the text follows the "
                 "configuration; if a number only happens to be equal and is meant as written, say so in this "
                 "flag's note.",
                 part="literal_number", where=numbers[0][0],
                 measured={"numbers": [{"where": place, "number": p.value, "equals": list(p.paths)}
                                       for place, p in numbers]}, **where)
        f2 = True
    if not f2:
        rec.passed("F2", **where)

    # F3: a phrase that promises what the limits contradict.
    promises = []
    for place, text in prose:
        low = " ".join(text.lower().split())
        for phrase in _PROMISES:
            if phrase in low:
                promises.append((place, phrase))
    if promises:
        listed = "; ".join(f"\"{phrase}\" in {place}" for place, phrase in promises)
        rec.fail("F3", f"The agent's instructions hold a phrase the run's limits contradict: {listed}.",
                 "Remove the phrase, or state the real limit with a variable such as `{{budget}}`.",
                 where=promises[0][0], measured={"phrases": [p for _, p in promises]}, **where)
    else:
        rec.passed("F3", **where)

    # E10, static parts: each declared hint is in the instructions; an empty list where it matters.
    task_text = " ".join((opening.parts.get("Task", "") if opening is not None else "").split())
    for hint in v.told_hints:
        if " ".join(hint.split()) not in task_text:
            rec.fail("E10", f"The declared hint \"{hint}\" is not in this variant's instructions.",
                     f"Write the sentence word for word in `{v.instructions or 'instructions.md'}`, or remove it "
                     "from `told.hints`.", part="hint_missing",
                     where=f"sandbox.json: told.hints; {v.instructions or 'instructions.md'}",
                     measured={"hint": hint}, **where)
    framing = private_variants(run).get(vr.name, {}).get("framing") if isinstance(
        private_variants(run).get(vr.name), dict) else None
    origin = (framing or {}).get("origin") or v.framing.origin
    context = (framing or {}).get("context") or v.framing.context
    label = summary_label(origin, context) or ""
    # Something is concealed only where the agent is told something other than the real thing. An agent that
    # is told plainly what the system is, with real or coded names, has no word to be kept from.
    told = {"other_system": "that the system is another real system", "abstract": "an abstract description",
            "nothing": "nothing beyond the question"}.get(context)
    if not v.giveaway_words and told:
        rec.fail("E10", f"The agent is told {told}, which is something other than what the system really is, and "
                 "`giveaway_words` is empty.",
                 "List the words that would give the answer away in `giveaway_words` (the mechanism's name, the "
                 "real system's name, names used inside the code), or record in this flag's note why no word "
                 "could.", part="empty_list", where="sandbox.json: giveaway_words",
                 measured={"framing": label, "giveaway_words": 0}, **where)
    placeholders(run, vr, public, texts)


# --- text that still is a placeholder ---------------------------------------------------------------------------

# Marks that are a placeholder wherever they stand, and words that are one only as a short value of their own:
# "to be supplied by Dr. Nwosu" is a placeholder, "four supplements, to be added together" is a sentence. The
# ready status rests on this, so the common ways of writing "not filled in yet" are all here, in any case
# (trial of 2026-11-20: "NOT YET SUPPLIED: the lab adds this before submission" passed as an answer). Words that
# are a real answer stay out: "not known" and "not yet known" for a hidden mechanism, "not yet measured", "to be
# decided by the agent".
_STILL_TO_DO = r"(?:supplied|provided|added|filled(?: in)?|entered|written|completed|specified|decided)"
_PLACEHOLDER = re.compile(
    r"\bT\.?B\.?[DCA]\b\.?|\bTODO\b|\bFIXME\b|\bx{3,}\b|\blorem ipsum\b"
    r"|\bnot yet (?:supplied|provided|filled(?: in)?|entered|written|specified)\b"
    rf"|\bto be {_STILL_TO_DO}(?:\s+by(?:\s+[\w.]+){{1,4}}?)?\s+(?:later|before (?:the )?submission)\b"
    r"|\bplace-?holder\s*:", re.IGNORECASE)
_SHOUTED = re.compile(r"\b(?:NOT YET|TO BE|FILL IN)(?: [A-Z]{2,})*\b")    # an editor's capitals, never a sentence
_PLACEHOLDER_SHORT = re.compile(
    r"\bto be (?:supplied|provided|determined|decided|confirmed|announced|completed|specified|written|entered"
    r"|filled(?: in)?)\b(?!\s+by\s+the\s+agent\b)"
    r"|\bto be added(?=\s*$|\s*[.,;:)\]]|\s+(?:later|soon|by|before (?:the )?submission)\b)"
    r"|\bnot yet (?:added|decided|chosen)\b"
    r"|\bplace-?holder\b|^\s*\?+\s*$|^\s*(?:\.{3}|…)\s*$"
    r"|^\s*[\[(<]?\s*(?:please\s+)?fill(?:\s+(?:this|it))?\s+in\b(?=\s*(?:$|[.:\])>]|later\b|here\b))"
    r"|^\s*(?:none yet|unknown yet|coming soon|to come)\s*\.?\s*$", re.IGNORECASE)
PLACEHOLDER_SHORT_CHARS = 80


def placeholder_in(text: str) -> str | None:
    """The part of `text` that looks like a placeholder, or None."""
    m = _PLACEHOLDER.search(text) or _SHOUTED.search(text)
    if m is None and len(text.strip()) <= PLACEHOLDER_SHORT_CHARS:
        m = _PLACEHOLDER_SHORT.search(text)
    return m.group(0).strip() if m is not None else None


def _strings(value, path: str, out: list) -> None:
    if isinstance(value, str):
        out.append((path, value))
    elif isinstance(value, dict):
        for k, v in value.items():
            _strings(v, f"{path}.{k}" if path else str(k), out)
    elif isinstance(value, (list, tuple)):
        for i, v in enumerate(value):
            _strings(v, f"{path}[{i}]", out)


def placeholders(run: Run, vr: VariantRun, public: dict, texts: list) -> None:
    """A flag for text that looks like a placeholder ("to be supplied", "TBD", "?") in what the agent or a
    reviewer reads: the public description and its lists, the specification's answers, and the creator's own
    text. An addition to contract v3, recorded as part `placeholder` of H1."""
    rec, where = run.rec, run.where(vr)
    found = []
    values: list = []
    from broadbox.server.envelope import plain

    _strings(plain(public), "", values)
    source = "public.json" if (run.folder / "public.json").is_file() else "the public description"
    for path, text in values:
        if placeholder_in(text):
            found.append((f"{source}: {path}", text.strip()))
    spec = (run.spec or {}).get(vr.task) if isinstance(run.spec, dict) else None
    for ln in (spec.lines if spec is not None else ()):
        if ln.variant not in (None, vr.name) or ln.blank or ln.partly_blank or not ln.value:
            continue
        mark = placeholder_in(ln.value)
        if mark:
            found.append((f"{SPEC_FILE}, line {ln.line_number} (`{ln.label}`)", mark))
    for place, text in texts:
        mark = placeholder_in(text)
        if mark:
            found.append((place, mark))
    if not found:
        return
    by_text: dict = {}
    for place, text in found:
        by_text.setdefault(text[:60], []).append(place)
    bits = []
    for text, places in by_text.items():       # the same text in many places is said once, with the first three
        listed = ", ".join(places[:3]) + (f" and {len(places) - 3} more places" if len(places) > 3 else "")
        bits.append(f"\"{text}\" in {listed}")
    rec.fail("H1", f"{len(found)} value{'s look' if len(found) != 1 else ' looks'} like a placeholder: "
             + "; ".join(bits[:6]) + (f"; and {len(bits) - 6} other texts" if len(bits) > 6 else "") + ".",
             "Write the real text in each place, from the specification and what the scientist told you; ask "
             "the scientist for any text you do not have. If a value is meant as written, record that as this "
             "flag's note.", part="placeholder", where=found[0][0],
             measured={"places": [place for place, _ in found]}, **where)


# --- single declarations -----------------------------------------------------------------------------------

_CONSENT = ("consent", "publish", "publication", "visibility", "public_release", "make_public", "release")
_IDENTITY = ("model", "model_name", "agent_model", "contact", "email", "time_taken", "duration", "team",
             "agent_name", "author")


def declaration_tests(run: Run, vr: VariantRun) -> None:
    """B8, B10, E16, E17 and A15 for one variant."""
    rec, v, where = run.rec, vr.variant, run.where(vr)
    b8 = False
    for name in v.final_submission.fields:
        low = name.lower()
        if any(low == w or low.startswith(w + "_") or low.endswith("_" + w) for w in _CONSENT):
            rec.fail("B8", f"The final-submission field `{name}` has a name that sounds like publication, "
                     "visibility, release or consent.",
                     "If the field asks the agent about publishing or consent, remove it: consent is set when a run "
                     "is launched and is never part of an answer. If it means something else (a drug's release, "
                     "say), keep it and record that in this flag's note.",
                     part="consent_field", where=f"sandbox.json: final_submission.fields.{name}",
                     measured={"field": name}, **where)
            b8 = True
        elif low in _IDENTITY:
            rec.fail("B8", f"The final-submission field `{name}` asks the agent for its model, a contact or the "
                     "time it took.", "Remove the field; BroadBox records the model, the team and the time of "
                     "every run itself.", part="identity_field",
                     where=f"sandbox.json: final_submission.fields.{name}", measured={"field": name}, **where)
            b8 = True
    if not b8:
        rec.passed("B8", **where)

    request = vr.rt.request_schema() if vr.rt is not None else v.experiment.request_schema
    limit_chars = run.policy.threshold("tool.max_description_chars")
    limit_bytes = run.policy.threshold("request.max_schema_bytes")
    long_tools = [(t["name"], len(t["description"])) for t in tool_definitions(v, request)
                  if len(t["description"]) > limit_chars]
    size = len(canonical_json(request).encode("utf-8")) if request else 0
    if long_tools or size > limit_bytes:
        bits = [f"the description of `{n}` holds {c} characters (flagged above {limit_chars})"
                for n, c in long_tools]
        if size > limit_bytes:
            bits.append(f"the request format holds {size} bytes (flagged above {limit_bytes})")
        rec.fail("B10", "; ".join(bits).capitalize() + ".",
                 "Shorten the request format: fewer fields, shorter descriptions, or a public list named with "
                 "`public:<name>` in place of a long `enum`.", where="sandbox.json: experiment.request_schema",
                 measured={"request_schema_bytes": size, "long_descriptions": dict(long_tools)}, **where)
    else:
        rec.passed("B10", measured={"request_schema_bytes": size}, **where)

    web = bool(v.web_access)
    reports = (v.elsewhere or {}).get("reports")
    if web and reports in ("computable", "published"):
        rec.fail("E16", f"Web access is on, and `elsewhere.reports` is `{reports}`: an agent could look up or "
                 "compute what an experiment returns without paying for it.",
                 "Turn web access off (remove `web_access`), or correct `elsewhere.reports` with the scientist. If "
                 "the agent may look results up on purpose, record that in this flag's note.",
                 where="sandbox.json: web_access; elsewhere.reports",
                 measured={"web_access": True, "elsewhere.reports": reports}, **where)
    else:
        rec.passed("E16", measured={"web_access": web, "elsewhere.reports": reports}, **where)
    if web and (v.elsewhere or {}).get("rule") == "secret":
        rec.fail("E17", "Web access is on, and `elsewhere.rule` is `secret`.",
                 "Turn web access off, or record in this flag's note why the rule cannot be found on the web.",
                 where="sandbox.json: web_access; elsewhere.rule",
                 measured={"web_access": True, "elsewhere.rule": "secret"}, **where)
    else:
        rec.passed("E17", **where)
    network = v.sandbox_network
    if network:
        reason = network.get("reason") if isinstance(network, dict) else None
        rec.fail("A15", "The sandbox's own code may reach the network" + (f" ({reason})" if reason else "") + ": "
                 "an outside service that changes or is down changes or fails its experiments, and any key it "
                 "needs must stay in `private/`.",
                 "If the code can work offline, remove `sandbox_network`. Otherwise keep any key in `private/`, "
                 "and record in this flag's note, in the scientist's words, why the network is needed.",
                 where="sandbox.json: sandbox_network", measured={"sandbox_network": network}, **where)
    else:
        rec.skipped("A15", "the sandbox's own code has no network", **where)


def example_size(run: Run, vr: VariantRun) -> None:
    """B5: the inline part of the example final submission against the typed limit."""
    rec, where = run.rec, run.where(vr)
    ex = vr.examples
    if ex is None or ex.submission is None:
        rec.skipped("B5", "there is no example final submission (see B1)", **where)
        return
    limit = run.policy.threshold("answer.typed_limit_bytes")
    # Only the inline part counts: a field handed in as a file or a program folder is not typed into the call (8.5).
    files = {n for n, f in vr.variant.final_submission.fields.items() if f.delivered_as_file} \
        if vr.variant is not None else set()
    inline = {k: v for k, v in ex.submission.items() if k not in files} if isinstance(ex.submission, dict) \
        else ex.submission
    size = len(json.dumps(json.loads(canonical_json(inline)), separators=(",", ":")).encode("utf-8"))
    file = ex.path("submission.json")
    if size > limit:
        rec.fail("B5", f"The example final submission holds {size} bytes of compact JSON; an agent can type at "
                 f"most {limit} bytes in one call.", "Declare this field as a file: add `\"as\": \"file\"` to "
                 "the largest field in `final_submission.fields`, so the agent writes it under submission/ "
                 "instead of typing it.", part="over_limit",
                 where=f"{file}; sandbox.json: final_submission.fields", measured={"bytes": size, "limit": limit},
                 **where)
    elif size > limit / 2:
        rec.fail("B5", f"The example final submission holds {size} bytes of compact JSON, more than half of the "
                 f"{limit} bytes an agent can type in one call.", "Check that real answers stay under the limit, "
                 "and record it in this flag's note, or make the answer smaller.", part="over_half",
                 where=f"{file}; sandbox.json: final_submission.fields", measured={"bytes": size, "limit": limit},
                 **where)
    else:
        rec.passed("B5", measured={"bytes": size, "limit": limit}, **where)


# --- A13: random sources in the oracle ----------------------------------------------------------------------

_RANDOM_MODULES = {"random", "secrets", "uuid"}
_RANDOM_CALLS = {("np", "random"), ("numpy", "random"), ("os", "urandom"), ("time", "time"),
                 ("time", "time_ns"), ("time", "perf_counter"), ("datetime", "now"), ("torch", "manual_seed"),
                 ("torch", "rand"), ("torch", "randn")}


def _random_uses(func: ast.AST, functions: dict, seen: set) -> list[tuple[int, str]]:
    found = []
    for node in ast.walk(func):
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            pair = (node.value.id, node.attr)
            if node.value.id in _RANDOM_MODULES or pair in _RANDOM_CALLS:
                found.append((node.lineno, f"{node.value.id}.{node.attr}"))
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            callee = node.func.id
            if callee in functions and callee not in seen:
                seen.add(callee)
                found += _random_uses(functions[callee], functions, seen)
    return found


def random_sources(run: Run, vr: VariantRun) -> None:
    rec, where = run.rec, run.where(vr)
    if vr.variant.repeats != "fresh":
        rec.skipped("A13", "`repeats` is not `fresh`", **where)
        return
    if vr.rt is None or vr.rt.supplied.get("oracle") != "sandbox.py":
        rec.skipped("A13", "the sandbox writes no `oracle` of its own", **where)
        return
    try:
        tree = ast.parse((run.folder / "sandbox.py").read_text(encoding="utf-8"))
    except (OSError, SyntaxError):
        rec.skipped("A13", "`sandbox.py` could not be read as Python (see A3)", **where)
        return
    functions = {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}
    oracle = functions.get("oracle")
    uses = sorted(set(_random_uses(oracle, functions, {"oracle"}))) if oracle is not None else []
    if uses:
        listed = ", ".join(f"`{name}` at line {line}" for line, name in uses[:6])
        rec.fail("A13", f"`oracle` reaches a random source other than `context`: {listed}.",
                 "Take every random choice of `oracle` from `context.rng()` or `context.seed()`, so that the "
                 "noise of a repeated experiment is counted and a run can be replayed.",
                 where="sandbox.py: oracle", measured={"uses": [f"{n} (line {l})" for l, n in uses]}, **where)
    else:
        rec.passed("A13", **where)
