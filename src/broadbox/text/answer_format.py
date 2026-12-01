"""Parts 3 and 4 of the opening message (contract 8.1, 8.9, 10.9, 12.4): the answer format, generated from
`final_submission`, and the evaluation text, the final-evaluation statement as told to the agent.
"""

from __future__ import annotations

import json
from decimal import Decimal

from broadbox.config import first_stage_view

from ..spec.statement import final_evaluation_statement, questions_for, rubric_view
from ..spec.words import format_number, join_and
from .creator import fill_creator_text, filled_variant
from .platform import FILE_EXPANDED_MIB, FILE_MIB, FILE_MIB_CEILING, STAGE_FILES_MIB, TABLE_MAX_ROWS, TYPED_LIMIT
from .schema_words import render_rules, rule_in_words

_ROLE = {"reviewed": "read by reviewers, not scored", "recorded": "kept in the record only, not scored"}

# File answers (contract 8.5): a field the declaration hands in as a file is written by the agent under
# `submission/` and read from there; the answer format and `describe` say so.
FILE_ANSWERS_BUILT = True


def delivered_as_file(field) -> bool:
    """Whether the agent hands this field in as a file under `submission/`."""
    return field.delivered_as_file


def column_form(spec: dict) -> str:
    """What one column of a `table` holds, in words."""
    kind = (spec or {}).get("type")
    if kind == "number":
        return _bounds(spec)
    if kind == "choice":
        choices = spec.get("from")
        if isinstance(choices, str):
            return f"one item of the list `{_list_name(choices)}`"
        return "one of " + join_and(_key_text(c) for c in choices or ())
    hi = (spec or {}).get("max_chars")
    return f"text of at most {format_number(hi)} characters" if hi is not None else "text"


def _list_name(key: str) -> str:
    return key[len("public:"):] if isinstance(key, str) and key.startswith("public:") else str(key)


def _key_text(item) -> str:
    if isinstance(item, (int, float, Decimal)) and not isinstance(item, bool):
        return format_number(item)
    if isinstance(item, dict) and "id" in item:
        return str(item["id"])
    return str(item)


def _bounds(decl, base="a number") -> str:
    lo, hi = decl.get("min"), decl.get("max")
    if decl.get("integer"):
        base = "a whole number"
    if lo is not None and hi is not None:
        return f"{base} from {format_number(lo)} to {format_number(hi)}"
    if lo is not None:
        return f"{base} of at least {format_number(lo)}"
    if hi is not None:
        return f"{base} of at most {format_number(hi)}"
    return base


def field_form(field, public_lists: dict | None = None) -> str:
    """The form of one final-submission field, in words."""
    d = field.declaration
    t = field.type
    if t == "values":
        lists = [_list_name(k) for k in d.get("keys", ())]
        nested = "".join("{" + f"\"<{name} item>\": " for name in lists) + "<number>" + "}" * len(lists)
        text = (f"one value for every combination of an item of {join_and(f'the list `{n}`' for n in lists)}, "
                f"as an object nested in that order: {nested}. Each value is {_bounds(d)}. Keys are written as "
                "text, numbers in their shortest form (\"1\", \"0.01\").")
        if d.get("incomplete", "refuse") == "refuse":
            text += " Every combination must be present."
        return text
    if t == "number":
        return _bounds(d) + "."
    if t == "text":
        lo, hi = d.get("min_chars"), d.get("max_chars")
        if lo is not None and hi is not None:
            text = f"text of {format_number(lo)} to {format_number(hi)} characters."
        elif hi is not None:
            text = f"text of at most {format_number(hi)} characters."
        elif lo is not None:
            text = f"text of at least {format_number(lo)} characters."
        else:
            text = "text."
        if d.get("headings"):
            text += " It must contain the headings " + join_and(f"\"{h}\"" for h in d["headings"]) + "."
        return text
    if t == "choice":
        return f"one item of the list `{_list_name(d.get('from'))}`, written exactly as listed."
    if t == "ranking":
        return f"a list holding every item of the list `{_list_name(d.get('of'))}` exactly once, in your order."
    if t == "selection":
        order = "in order" if d.get("ordered") else "in any order"
        return (f"a list of {format_number(d.get('k'))} different items of the list "
                f"`{_list_name(d.get('from'))}`, {order}.")
    if t == "json":
        rules = render_rules(d.get("schema") or {}, root="answer")
        return "a JSON value with these rules:\n" + rules if rules else "a JSON value."
    if t == "request":
        return "one request in the request format of the experiments (see `describe`, section experiments)."
    if t == "set":
        count = d.get("count")
        size = f"{format_number(count)} " if isinstance(count, (int, Decimal)) and not isinstance(count, bool) else ""
        different = "different " if d.get("unique", True) else ""
        text = f"a list of {size}{different}specimens whose order carries no meaning"
        item = d.get("item")
        if isinstance(item, dict) and item:
            text += "; each one is " + rule_in_words(item)
        return text + "."
    if t == "table":
        columns = d.get("columns") if isinstance(d.get("columns"), dict) else {}
        rows = d.get("max_rows") or TABLE_MAX_ROWS
        parts = [f"`{c}` ({column_form(spec)})" for c, spec in columns.items()]
        return (f"a table of rows with the columns {join_and(parts)}, as many rows as you decide, at most "
                f"{format_number(rows)}.")
    if t == "file":
        suffix = d.get("suffix")
        return "a file" + (f" ending in {suffix}" if suffix else "") + "."
    if t == "program":
        file, _, function = (d.get("entry") or "").partition(":")
        return (f"a folder of Python code, `submission/{field.folder_name}/`, with `{file}` at its top defining "
                f"the function `{function}`.")
    return f"a {t} answer."


def _exact(value):
    """An exact decimal from the configuration or an example file, printed as the number it is."""
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    raise TypeError(f"{type(value).__name__} is not JSON")


def _call_text(field) -> str:
    d = field.declaration
    function = (d.get("entry") or ":").partition(":")[2]
    args = ["**request"] + [f"{k}={json.dumps(v, default=_exact)}" for k, v in (d.get("arguments") or {}).items()]
    if d.get("seed_argument"):
        args.append(f"{d['seed_argument']}=<seed>")
    text = (f"Your function is called as `{function}({', '.join(args)})`: the fields of one request, in the request "
            "format of the experiments, as keyword arguments")
    if d.get("arguments"):
        text += ", then the fixed arguments shown"
    if d.get("seed_argument"):
        text += (f", then `{d['seed_argument']}`, a whole number from 0 to 2,147,483,647 that is the same each time "
                 "the same experiment is predicted. Use it for any randomness, so the same seed gives the same output")
    return text + "."


def program_form(field, executor, example_requests=None) -> str:
    """How a `program` answer is called, where it runs, its limits and its run check (contract 8.7)."""
    from broadbox.config.model import PROGRAM_MAX_FILES
    from broadbox.executor.core import TMP_MIB
    from broadbox.executor.docker import PACKAGES

    d = field.declaration
    schema = d.get("prediction_schema")
    rules = render_rules(schema, root="prediction") if schema else ""
    returns = ("It returns one prediction with these rules:\n" + "\n".join("  " + line for line in rules.splitlines())
               if rules else "It returns one prediction in the report format of the experiments.")
    gib = executor.memory_gib
    memory = f"{format_number(gib)} GiB" if gib >= 1 else f"{format_number(gib * 1024)} MiB"
    lines = [
        "  " + _call_text(field),
        "  " + returns,
        "  A prediction is JSON data: objects with text keys, lists, text, numbers, true, false and null. numpy "
        "arrays of numbers and numpy numbers are accepted and kept as they are; every number must be finite. "
        "Nothing else is read back, and nothing is unpickled.",
        f"  Where it runs: a fresh process for every call, with no network. The software is {PACKAGES}, and "
        "nothing else can be installed. "
        f"The working folder is your program's folder, everything is read-only except `/tmp` "
        f"({format_number(TMP_MIB)} MiB), and `lab/` is readable at `../../lab`, as in your own folder. Load your "
        "own files relative to the program, for example with `pathlib.Path(__file__).parent`.",
        f"  Limits for each call: {format_number(executor.cpus)} CPU{'s' if executor.cpus != 1 else ''}, "
        f"{memory} of memory, {format_number(executor.cpu_seconds)} seconds of CPU time, "
        f"{format_number(executor.wall_seconds)} seconds in all, and {format_number(executor.output_mib)} MiB of "
        f"prediction. The folder: at most {format_number(executor.artifact_mib)} MiB in all, "
        f"{format_number(executor.file_mib)} MiB for one file, and {PROGRAM_MAX_FILES:,} files; "
        "regular files and folders only, no links. Python's caches (`__pycache__`) are left out.",
        "  The run check: check_submission and submit run your program on the example requests below, under the "
        "same limits, and refuse it with `run_check_failed` (free, nothing locked) unless every call returns a "
        "valid prediction" + (", and the first example, run again with the same seed, gives the same output"
                              if d.get("seed_argument") else "")
        + ". They report the time and memory used, whether the same seed gave the same output, and "
        "the end of your program's error output. They never say how accurate it is.",
        "  Scoring: after your run ends, your locked program is run once on each hidden experiment, which you "
        "never see and which is the same for every agent. If any of them gets no valid prediction (an error, a "
        "time or memory limit, or a prediction that breaks these rules), the result has no number.",
    ]
    if example_requests:
        lines.append("  Example requests for the run check:")
        lines += [f"  {i}. {json.dumps(r, ensure_ascii=False, default=_exact)}" for i, r in enumerate(example_requests, 1)]
    return "\n".join(lines)


def file_form(field, public_lists: dict | None = None) -> str:
    """How the file of a field handed in as a file is written: its format, read from the file name's suffix."""
    name = field.file_name or ""
    lower = name.lower()
    gz = lower.endswith(".gz")
    suffix = lower[:-3] if gz else lower
    suffix = suffix[suffix.rfind("."):] if "." in suffix else ""
    t = field.type
    text = ""
    if t == "values":
        lists = [_list_name(k) for k in field.declaration.get("keys", ())]
        if suffix == ".csv":
            text = (f"A CSV file whose first line is the header {','.join(lists + [field.name])}, then one row for "
                    f"each combination: the item of each list, then the value.")
        elif suffix == ".npy":
            sizes = [len(public_lists[n]) for n in lists] if public_lists and all(n in public_lists for n in lists) \
                else None
            shape = f" of shape ({', '.join(str(n) for n in sizes)})" if sizes else ""
            text = (f"A NumPy .npy array of numbers{shape}, one axis per list in the order {join_and(lists)}, each "
                    "axis in the list's own order, saved without pickled objects.")
        else:
            text = "A JSON file holding the nested object described above."
    elif t == "set":
        text = {".jsonl": "One member per line, each written as JSON.",
                ".txt": "One member per line, as plain text.",
                ".json": "A JSON file holding one list of the members."}.get(suffix, "")
    elif t == "table":
        columns = list((field.declaration.get("columns") or {}))
        text = {".csv": f"A CSV file whose first line is the header {','.join(columns)}, then one line per row.",
                ".jsonl": "One row per line, each a JSON object with exactly those columns.",
                ".json": "A JSON file holding one list of row objects with exactly those columns."}.get(suffix, "")
    elif t == "text":
        text = "A UTF-8 text file."
    elif t == "request":
        text = "A JSON file holding one request object."
    if gz:
        text += " Compress it with gzip."
    cap = field.declaration.get("max_mib") if t == "file" else None
    cap = min(Decimal(str(cap)), Decimal(FILE_MIB_CEILING)) if cap is not None else FILE_MIB
    limit = f"At most {format_number(cap)} MiB"
    if gz:
        limit += f", and {format_number(FILE_EXPANDED_MIB)} MiB once decompressed"
    return (text + " " + limit + ".").strip()


def _example_value(field, public_lists):
    d = field.declaration
    if field.type == "values":
        lists = [_list_name(k) for k in d.get("keys", ())]
        if not public_lists or not all(n in public_lists for n in lists):
            return None

        def nest(i):
            if i == len(lists):
                return None
            return {_key_text(item): nest(i + 1) for item in public_lists[lists[i]]}
        return nest(0)
    if field.type == "text":
        return ""
    if field.type in ("ranking", "selection", "set"):
        return []
    return None


def answer_format_text(variant, public_lists: dict | None = None, example_requests=None) -> str:
    """The generated "Answer format" part for the variant's final submission (one stage). `example_requests`:
    the requests a program answer's run check uses (8.7). With stages, the first stage's unless `variant` is a
    view at a later stage (`broadbox.config.stage_view`)."""
    variant = filled_variant(first_stage_view(variant))
    fields = variant.final_submission.fields
    lines = ["Hand in your final submission with the tool submit. Its argument `answer` is one object with the "
             "fields below. check_submission tests an answer the same way without handing it in. Once submit "
             "accepts an answer, it is locked: stored so that it can never change.", ""]
    files = []
    single_files = False
    for f in fields.values():
        used = (f.declaration.get("used_for") or "compared with the hidden truth").strip().rstrip(".")
        role = "scored: " + used if f.role == "scored" else _ROLE.get(f.role, f.role)
        need = "" if f.required else "optional; "
        desc = (f.description or "").strip()
        lines.append(f"- `{f.name}` ({need}{role}). {desc}".rstrip())
        lines.append(f"  Form: {field_form(f, public_lists)}")
        if f.type == "program":
            files.append(f"`submission/{f.folder_name}/`")
            lines.append(f"  Write this field as the folder `submission/{f.folder_name}/`, not inside `answer`.")
            lines.append(program_form(f, variant.executor, example_requests))
        elif delivered_as_file(f):
            name = f.file_name
            single_files = True
            files.append(f"`submission/{name}`")
            lines.append(f"  Write this field as the file `submission/{name}`, not inside `answer`. "
                         f"{file_form(f, public_lists)}")
    lines.append("")
    lines.append(f"The inline part of one check_submission or submit call holds at most {TYPED_LIMIT} of JSON.")
    if files:
        lines.append("Files are read from the folder `submission/` in your working folder, beside `lab/`, when you "
                     "call check_submission or submit; the call carries no file content. Write each file where its "
                     "name says, as a regular file, not a link. Files are copied when you call: an edit after the "
                     "lock changes nothing."
                     + (" All the files of one answer together hold at most "
                        f"{format_number(STAGE_FILES_MIB)} MiB." if single_files else ""))
    example = {}
    for f in fields.values():
        if delivered_as_file(f):
            continue
        value = _example_value(f, public_lists)
        if value is None and f.type == "values":
            example = None
            break
        example[f.name] = value
    if example:
        lines.append("")
        lines.append("The form of an answer, with empty values:")
        lines.append(json.dumps(example, ensure_ascii=False))
    elif example is not None and fields:
        lines.append("")
        lines.append("Every field is read from `submission/`, so send `answer` as an empty object: {}.")
    return "\n".join(lines).strip()


def evaluation_text(variant, *, rubrics: dict | None = None) -> str:
    """The generated "How your final submission is evaluated" part: the ten-line final-evaluation statement,
    plus, for each judged result whose rubric is shown to the agent, the questions that count toward that result
    (10.9). `rubrics` maps a result's name to a `broadbox.config.Rubric` or the parsed rubric dict."""
    variant = first_stage_view(variant)
    agent = fill_creator_text(variant, rubrics=rubrics)
    variant, rubrics = agent.variant, (agent.rubrics or rubrics)
    lines = final_evaluation_statement(variant, rubrics=rubrics)
    for result in variant.results:
        if result.method != "judged":
            continue
        view = rubric_view((rubrics or {}).get(result.name))
        if not view or not view.get("shown_to_agent"):
            continue
        questions = questions_for(view, result.name)
        if questions:
            lines.append(f"The questions the judges answer for {result.name}:")
            lines.extend(f"- {q.get('text', '')}" for q in questions)
    return "\n".join(lines)
