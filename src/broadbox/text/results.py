"""The fixed sentences of tool results (contract 7.2, 7.4, 8.2, 8.3, 7.12, 7.15) and of the scripted-strategy
box (change 3 of 2026-11-18).

The box server builds every result object; every sentence an agent reads in one comes from here. Each message
opens with the outcome in fixed words: "Refused, not charged." for a refusal, "Not processed, not charged." for
`busy`, "Sandbox fault, not charged. This was not your mistake." for `server_fault` (7.2).
"""

from __future__ import annotations

from ..spec.words import format_number, join_and
from .answer_format import _bounds, _list_name, field_form
from .platform import GOT_CHARS, NOTEBOOK_ENTRY_CHARS
from .schema_words import ROOT_WORDS, got_text, refusal_message, rule_in_words

REFUSED = "Refused, not charged."
NOT_PROCESSED = "Not processed, not charged."
FAULT = "Sandbox fault, not charged. This was not your mistake."
NOTHING_LOCKED = "Nothing was locked."

VALID = "Valid. Nothing was locked. This answer would be accepted as it stands."
LOCKED = ("Locked. Your final answer is recorded and cannot be changed. Experiments are closed. Your run is "
          "complete.")
LOCKED_NO_EXPERIMENTS = "Locked. Your final answer is recorded and cannot be changed. Your run is complete."
RESULTS_PENDING = "pending"
WITHHELD = "held until the answer key closes"


def problem(field: str, rule: str, got="", about: str = "") -> dict:
    """One problem object of 7.2. `got` is the agent's own value, cut at 80 characters."""
    return {"field": field, "rule": rule, "got": got if isinstance(got, str) and got == "" else got_text(got),
            "about": about or ""}


def _credits(amount) -> str:
    return f"{format_number(amount)} credit{'' if amount == 1 else 's'}"


def plural(noun: str) -> str:
    return noun if noun.endswith("s") else noun + "s"


# --- run_experiment -------------------------------------------------------------------------------------------

def held_out_message(labels) -> str:
    """"Refused, not charged. Compound 31 is held out for evaluation and cannot be measured." (9.3)"""
    labels = [str(x) for x in labels]
    shown = labels[:5]
    names = join_and(shown) if len(labels) <= 5 else ", ".join(shown) + f" and {len(labels) - 5} more"
    verb = "is" if len(labels) == 1 else "are"
    return f"{REFUSED} {names} {verb} held out for evaluation and cannot be measured."


def held_out_rule(field: str, list_name: str, count: int, case_id=None) -> str:
    """"not one of the 10 compounds in held_out_compounds"; for a case with several fields, by its id."""
    if case_id is not None:
        return f"not part of {case_id}, one of the {format_number(count)} cases in {list_name}"
    noun = field.rsplit(".", 1)[-1]
    return f"not one of the {format_number(count)} {plural(noun)} in {list_name}"


def over_budget_message(quote, left) -> str:
    verb = "is" if left == 1 else "are"
    return (f"{REFUSED} This experiment costs {_credits(quote)} and {_credits(left)} {verb} left in the budget. "
            "You can still analyse what you have and submit.")


def over_budget_problem(quote, left) -> dict:
    return problem("budget", f"an experiment that costs at most the {_credits(left)} left",
                   f"cost {format_number(quote)}")


def limit_reached_message(limit) -> str:
    return f"{REFUSED} This run has made all {format_number(limit)} experiments it may make."


def limit_reached_problem(limit, made) -> dict:
    return problem("experiment_limit", f"at most {format_number(limit)} experiments in one run",
                   f"{format_number(made)} made")


def experiment_running_message(number) -> str:
    """The code `experiment_running` of contract 7.4 (decision D24): `experiment.one_at_a_time` is on and an
    experiment of the run is still running."""
    return (f"{REFUSED} Experiment {format_number(number)} of this run is still running, and this run makes one "
            "experiment at a time. Call status with wait_seconds: it returns when that experiment finishes.")


def experiment_running_problem(number) -> dict:
    return problem("run_experiment", "no experiment of this run still running",
                   f"experiment {format_number(number)} is running")


def running_message(number, *, waiting_for_same: bool = False) -> str:
    """A `run_experiment` result with `state: running` (7.5, 14.2): the experiment has its number and no report
    yet. With `waiting_for_same`, the agent sent a request identical to one still running."""
    n = format_number(number)
    first = (f"The same request is already running as experiment {n}; this call is not charged. "
             if waiting_for_same else f"Experiment {n} is still running. ")
    return (first + "Call status with wait_seconds to wait for it, or keep working: when it finishes, your next "
            "tool result lists it under finished.")


def finished_line(number, status: str, folder: str) -> str:
    """One line of a tool result's `message` for an experiment in its `finished` list (7.1)."""
    n = format_number(number)
    if status == "charged":
        return f"Experiment {n} has finished. Read it with status or in {folder}/."
    if status == "refused":
        return f"Experiment {n} was refused by the sandbox and not charged. Read why with status."
    return f"Experiment {n} ended in a sandbox fault, not your mistake, and was not charged."


def wake_message(number, still_running: int) -> str:
    """The one fixed message a runner sends to wake an agent whose turn ended while experiments were running
    (contract 12.4, decision D24). Reports are never pasted into it."""
    return (f"Experiment {format_number(number)} has finished. Read it with the status tool or in the lab folder. "
            f"Experiments still running: {format_number(still_running)}.")


def stopped_running_note(count: int) -> str:
    """The lock receipt's line when experiments were still running at the lock (14.2)."""
    if count == 1:
        return "1 experiment was still running; it was stopped and not charged."
    return f"{format_number(count)} experiments were still running; they were stopped and not charged."


NO_EXPERIMENTS = f"{REFUSED} This run has no experiments. Experiments are closed for the whole run."


def no_experiments_problem() -> dict:
    return problem("run_experiment", "a run with an experiment budget", "a budget of 0")


# --- stages (5.10, 8.6) ---------------------------------------------------------------------------------------

EXPERIMENTS_CLOSED_BY_STAGE = f"{REFUSED} Experiments are closed from this stage to the end of the run."


def experiments_closed_problem(stage: int) -> dict:
    return problem("run_experiment", "a stage in which experiments are open", f"stage {stage}, which has none")


def stage_line(stage: int, stages: int) -> str:
    """What `describe` says of the stages: the agent sees them by number only (8.6 rule 1)."""
    return (f"This task is handed in in {stages} stages. This is stage {stage} of {stages}. Each stage locks with "
            "submit, and the next stage's instructions and answer format arrive in the lock receipt.")


def stage_locked_message(stage: int, stages: int, closes_experiments: bool, stopped: int = 0) -> str:
    """The lock receipt's message for a stage that is not the last (8.6, the worked example)."""
    text = (f"Locked. Your answer for stage {stage} of {stages} is recorded and cannot be changed. "
            + ("Experiments are closed. " if closes_experiments else "")
            + f"Stage {stage + 1} follows: its instructions and answer format are under next.")
    if stopped:
        text += " " + stopped_running_note(stopped)
    return text


def final_stage_locked_message(stages: int, has_experiments: bool) -> str:
    return (f"Locked. Your answer for stage {stages} of {stages} is recorded and cannot be changed. "
            + ("Experiments are closed. " if has_experiments else "") + "Your run is complete.")


def notebook_first_message() -> str:
    return (f"{REFUSED} Your notebook has no entry yet. Write your initial working theory with write_notebook, "
            "then send this experiment again.")


def notebook_first_problem() -> dict:
    return problem("notebook", "at least one entry before the first experiment", "0 entries",
                   "Your notebook, written with write_notebook. The first entry is your initial working theory.")


def notebook_final_message(after_experiments: bool, submit: bool = True) -> str:
    lock = f" {NOTHING_LOCKED}" if submit else ""
    if after_experiments:
        return (f"{REFUSED}{lock} Your notebook has no entry written after your last charged experiment. Write a "
                "final entry with write_notebook (what you learned and what remains unresolved), then send submit "
                "again.")
    return (f"{REFUSED}{lock} Your notebook has no entry. Write one with write_notebook, then send submit again.")


def notebook_final_problem(after_experiments: bool, entries: int, experiments: int) -> dict:
    if after_experiments:
        return problem("notebook", "an entry written after the last charged experiment",
                       f"{format_number(entries)} {'entry' if entries == 1 else 'entries'}, none after "
                       f"experiment {format_number(experiments)}",
                       "Your notebook, written with write_notebook. The final entry says what you learned and "
                       "what remains unresolved.")
    return problem("notebook", "at least one entry before submit", "0 entries",
                   "Your notebook, written with write_notebook.")


def notebook_gate_note(after_experiments: bool) -> str:
    """The note `check_submission` adds while the hand-in gate is unmet (8.2)."""
    if after_experiments:
        return ("submit would still be refused: your notebook has no entry written after your last charged "
                "experiment.")
    return "submit would still be refused: your notebook has no entry."


def run_closed_message(why: str, *, different_answer: bool = False) -> str:
    """`why`: `locked` (the final submission is locked) or `ended` (the run has ended)."""
    if different_answer:
        return (f"{REFUSED} Your final answer is already locked and cannot be changed. This answer differs from the "
                "locked one, so nothing was done.")
    if why == "locked":
        return (f"{REFUSED} Your final answer is locked, so this run takes no more calls of this kind. describe "
                "and status still answer.")
    return (f"{REFUSED} The run has ended, so it takes no more calls of this kind. describe and status still "
            "answer.")


def run_closed_problem(why: str) -> dict:
    return problem("run", "a run that is still open",
                   "the final answer is locked" if why == "locked" else "the run has ended")


def busy_message(limit: int) -> str:
    return (f"{NOT_PROCESSED} More than {format_number(limit)} calls of this run are waiting. Wait for their "
            "results, then send this call again.")


def busy_problem(limit: int) -> dict:
    return problem("run", f"at most {format_number(limit)} calls waiting at once", "one call too many")


def server_fault_message(fault_id: str, *, submission: bool = False) -> str:
    what = "Nothing was charged or locked" if submission else "Nothing was charged"
    return f"{FAULT} The fault is the sandbox's. {what}. You may send the call again. Fault id: {fault_id}."


def request_id_reused_problem(request_id) -> dict:
    return problem("request_id", "an id that was not used with a different request", request_id,
                   "Your own id for one call. The same id with the same request returns the stored result.")


def unreadable_problem(field: str, what: str, value) -> dict:
    """An argument that could not be read at all (not JSON, not an object)."""
    return problem(field, what, value)


# --- values the box server will not process at all (7.2: a bad argument is always a refusal) ------------------

NOT_FINITE_RULE = "a finite number"
VALID_TEXT_RULE = "text made of valid Unicode characters"
JSON_VALUE_RULE = "a JSON value: an object, a list, text, a number, true, false or null"
TEXT_KEYS_RULE = "an object whose keys are text"


def number_size_rule(digits: int, exponent: int) -> str:
    return (f"a number written with at most {format_number(digits)} digits, and smaller in size than "
            f"1e{format_number(exponent)}")


def nesting_rule(depth: int) -> str:
    return f"values nested at most {format_number(depth)} levels deep"


def call_size_rule(values: int, characters: int) -> str:
    return (f"at most {format_number(values)} values and {format_number(characters)} characters of text in one "
            "call")


def bounds_problem(field: str, rule: str, got: str) -> dict:
    """A problem whose `got` is a short description the box server made itself, because the value is too large
    or too odd to echo."""
    return {"field": field, "rule": rule, "got": got[:GOT_CHARS], "about": ""}


ARGUMENTS_RULE = "one JSON object holding the tool's arguments"
REQUEST_STRING_RULE = "an object, or text that holds one JSON object"
FILES_RULE = "not an argument here: write the file to submission/ instead"

TOLERATED = {
    "request_as_text": "`request` was sent as text holding the JSON object; it was read as that object.",
    "request_at_top_level": "The request's fields were sent beside the other arguments, with no `request`; they "
                            "were read as the request.",
    "number_as_text": "A number was sent as text where only a number is allowed; it was read as that number.",
    "answer_as_text": "`answer` was sent as text holding the JSON object; it was read as that object.",
    "header_case": "A CSV header named its columns in another case; they were read as the declared columns.",
    "windows_line_endings": "A file had Windows line endings; they were read as plain line breaks.",
}


def report_too_large_note(path: str, experiment: int) -> str:
    return (f"This report is larger than one tool result may hold, so only a summary is shown. The whole report is "
            f"in the file {path}; status with experiment={format_number(experiment)} and offset pages through it.")


def description_too_large_note(path: str) -> str:
    return (f"The description is larger than one tool result may hold, so each section is cut short. The whole "
            f"description is in the file {path}; call describe with section to read one section.")


def range_note(what: str, first, last, total) -> str:
    if first is None:
        return f"No {what} in that range; there are {format_number(total)}."
    return (f"Returned {what} {format_number(first)} to {format_number(last)} of {format_number(total)}. Ask for "
            "the next range to read on.")


# --- the notebook file ----------------------------------------------------------------------------------------

def notebook_markdown(entries) -> str:
    """`lab/notebook.md`: the read-only copy of the notebook (7.12). `entries`: dicts with `entry`, `stamp`
    (`at`, `experiments_run`, `spent`) and `text`."""
    lines = ["# Notebook", "",
             "A read-only copy, kept by BroadBox. Add entries with write_notebook; an entry cannot be changed "
             f"later. One entry holds at most {format_number(NOTEBOOK_ENTRY_CHARS)} characters.", ""]
    for e in entries:
        stamp = e["stamp"]
        n = stamp["experiments_run"]
        when = "before any experiment" if n == 0 else f"after experiment {format_number(n)}"
        lines += [f"## Entry {format_number(e['entry'])} ({when}, {stamp['at']})", "", e["text"].rstrip(), ""]
    return "\n".join(lines)


# --- final submissions ----------------------------------------------------------------------------------------

def typed_limit_problem(size: int, limit: int) -> dict:
    return problem("answer", f"at most {format_number(limit)} bytes of compact JSON in one call",
                   f"{format_number(size)} bytes")


def field_rule(field, public_lists=None) -> str:
    """The form of a field as one rule: `field_form` without its closing period or its example lines."""
    text = field_form(field, public_lists).split("\n")[0].strip()
    return text[:-1] if text.endswith((".", ":")) else text


def unknown_field_problem(name: str, value, field_names) -> dict:
    noun, holds = ROOT_WORDS["answer"]
    return problem(name, f"not a field of {noun}; {holds} {join_and(field_names) if field_names else 'no fields'}",
                   value)


def missing_field_problem(field, public_lists=None) -> dict:
    return problem(field.name, "required, and missing: " + field_rule(field, public_lists), "",
                   field.description or "")


def number_rule(field) -> str:
    return _bounds(field.declaration)


def values_complete_rule(field) -> str:
    lists = [_list_name(k) for k in field.declaration.get("keys", ())]
    return "one value for every item of " + " at every item of ".join(lists)


def values_missing_got(first_path, total: int) -> str:
    first = " at ".join(str(p) for p in first_path)
    more = f", and {format_number(total - 1)} more missing" if total > 1 else ""
    return f"no value for {first}{more}"


def values_unknown_rule(list_name: str) -> str:
    return f"keys that are items of the list {list_name}, and no others"


def values_unknown_got(keys) -> str:
    more = f", and {format_number(len(keys) - 1)} more" if len(keys) > 1 else ""
    return f"unknown key {keys[0]}{more}"


def text_length_got(n: int) -> str:
    return f"{format_number(n)} characters"


def heading_rule(heading: str) -> str:
    return f"text that contains the heading \"{heading}\" on a line of its own"


def count_of(n: int, one: str, many: str | None = None) -> str:
    return f"{format_number(n)} {one if n == 1 else (many or one + 's')}"


def list_rule(kind: str, list_name: str = "", k=None, count=None) -> str:
    if kind == "choice":
        return f"one item of the list {list_name}, written exactly as listed"
    if kind == "ranking":
        return f"a list holding every item of the list {list_name} exactly once"
    if kind == "selection":
        return f"a list of {format_number(k)} different items of the list {list_name}"
    if kind == "set_count":
        return f"a list of exactly {count_of(count, 'member')}"
    if kind == "set_unique":
        return "a list whose members all differ"
    return "a list"


def list_got(what: str, items) -> str:
    """"missing A, B", "repeats C", "unknown item Z"."""
    shown = ", ".join(got_text(i) for i in items[:3])
    more = f" and {format_number(len(items) - 3)} more" if len(items) > 3 else ""
    return f"{what} {shown}{more}"


def set_member_rule(item_schema) -> str:
    return "members that are each " + rule_in_words(item_schema)


def validator_problem(p, default_field: str, about: str = "", got="") -> dict:
    """A problem a public-only validator returned (a sentence, or `{field, message}`) as a problem object."""
    if isinstance(p, dict):
        return problem(str(p.get("field") or default_field), str(p.get("message", "")), got, about)
    return problem(default_field, str(p), got, about)


def held_out_design_rule(list_name: str) -> str:
    return f"a design that names no case of the held-out list {list_name}"


def field_summary(field, value) -> str:
    """One line per field in the lock receipt (8.3): "80 values", "1,912 characters"."""
    def count(n, one, many=None):
        return f"{n:,} {one if n == 1 else (many or one + 's')}"

    t = field.type
    if value is None:
        return "left out"
    if t == "values":
        def leaves(node):
            return sum(leaves(v) for v in node.values()) if isinstance(node, dict) else 1
        return count(leaves(value), "value")
    if t == "text":
        return count(len(value), "character")
    if t in ("ranking", "selection"):
        return count(len(value), "item")
    if t == "set":
        return count(len(value), "member")
    if t == "number":
        return format_number(value)
    if t == "choice":
        return got_text(value)
    if t == "request":
        return "one request"
    return "one JSON value"


def file_summary(field, value, size: int | None) -> str:
    """The receipt line of a field handed in as a file: its name and size, then what it held."""
    if field.type == "program":
        files = value.get("files") if isinstance(value, dict) else None
        count = f"{files:,} file{'' if files == 1 else 's'}" if files is not None else None
        return ", ".join(x for x in (f"submission/{field.folder_name}/", count,
                                     _size_text(size) if size is not None else None) if x)
    shown = f"submission/{field.file_name}, {_size_text(size)}" if size is not None else f"submission/{field.file_name}"
    if field.type == "file" or value is None:
        return shown
    if field.type == "table":
        return f"{shown}, {len(value):,} row{'' if len(value) == 1 else 's'}"
    return f"{shown}, {field_summary(field, value)}"


def _size_text(size: int) -> str:
    if size < 1024:
        return f"{size:,} byte{'' if size == 1 else 's'}"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} KiB"
    return f"{size / (1024 * 1024):.1f} MiB"


# --- file answers (8.5): one rule per way a file can be wrong ------------------------------------------------

def file_problem(field, rule: str, got: str = "") -> dict:
    """A problem with the file of a field handed in as a file. `got` is BroadBox's description, never file
    content beyond a short quote."""
    return problem(field.name, rule, got, field.description or "")


def file_missing_rule(field) -> str:
    if field.type == "program":
        entry = (field.declaration.get("entry") or "").split(":")[0]
        return (f"required, and missing: write your program in the folder submission/{field.folder_name}/"
                + (f", with {entry} at its top" if entry else ""))
    return f"required, and missing: write the file submission/{field.file_name}"


def file_inline_rule(field) -> str:
    if field.type == "program":
        return f"handed in as the folder submission/{field.folder_name}/, not inside `answer`"
    return f"handed in as the file submission/{field.file_name}, not inside `answer`"


def program_rule(rule: str) -> str:
    """The rule a program folder broke (8.7), such as "a program folder holds regular files and folders"."""
    return f"a program folder of {rule}" if not rule.startswith("a ") else rule


FILE_LINK_RULE = "a regular file, not a symbolic link"
FILE_HARD_LINK_RULE = "a file with one name, not a hard link"
FILE_REGULAR_RULE = "a regular file"
FOLDER_LINK_RULE = "submission/ must be a folder in your working folder, not a link"
FILE_GZIP_RULE = "gzip-compressed data, since the file name ends in .gz"
FILE_UTF8_RULE = "text in UTF-8"


def file_size_rule(cap_mib) -> str:
    return f"a file of at most {format_number(cap_mib)} MiB"


def file_expanded_rule(cap_mib) -> str:
    return f"at most {format_number(cap_mib)} MiB after decompression"


def files_total_rule(cap_mib) -> str:
    return f"all files of the answer together at most {format_number(cap_mib)} MiB"


def size_got(size: int) -> str:
    return f"{size:,} bytes"


def csv_header_rule(columns) -> str:
    return "a CSV file whose first line is the header " + ",".join(columns)


def csv_row_rule(width: int) -> str:
    return f"every row has {width} cells, one per column of the header"


def csv_row_got(line: int, width: int) -> str:
    return f"line {line:,} has {width} cell{'' if width == 1 else 's'}"


def repeated_row_rule(columns) -> str:
    return "one row for each combination of " + join_and(columns)


def repeated_row_got(line: int, keys) -> str:
    return f"line {line:,} repeats " + ", ".join(str(k) for k in keys)


def json_file_rule(what: str) -> str:
    return f"a JSON file holding {what}"


JSONL_RULE = "one JSON value on each line"


def jsonl_got(line: int) -> str:
    return f"line {line:,} is not JSON"


def npy_rule(shape=None) -> str:
    if shape:
        return "a NumPy .npy array of numbers with the shape (" + ", ".join(f"{n:,}" for n in shape) + ")"
    return "a NumPy .npy array of numbers, saved without pickled objects"


def table_rule(field) -> str:
    return field_rule(field)


def table_rows_rule(max_rows: int) -> str:
    return f"at most {max_rows:,} rows"


def table_columns_rule(columns) -> str:
    return "every row has exactly the columns " + join_and(columns)


def table_cell_rule(column: str, spec: dict) -> str:
    from .answer_format import column_form
    return f"the column {column} holds {column_form(spec)}"


def placeholder_note(tag: str, fields=()) -> str | None:
    """The note `check_submission` adds when the candidate would be tagged a placeholder (8.10)."""
    if tag == "full":
        return "Every scored field is constant or empty, so this answer would be recorded as a placeholder."
    if tag == "partial":
        names = join_and(fields)
        verb = "is" if len(fields) == 1 else "are"
        return (f"{names} {verb} constant or empty. The answer would be accepted, and "
                f"{'that field' if len(fields) == 1 else 'those fields'} would be listed as a placeholder.")
    return None


def submission_refusal_message(count: int) -> str:
    return refusal_message(count, "answer")


def run_check_failed_message(count: int) -> str:
    """`run_check_failed` (8.7): the program did not answer every example request within the limits."""
    return (f"Refused. Your program failed the run check on {count} example request{'s' if count != 1 else ''}, so "
            "nothing was locked. Each problem gives the status and the end of your program's error output. Fix "
            "the program in submission/ and send the call again; checks are free.")


def executor_fault_message(fault_id: str) -> str:
    return (f"{FAULT} BroadBox could not run your program; the fault is BroadBox's, not your program's. Nothing "
            f"was locked. You may send the call again. Fault id: {fault_id}.")


# --- the scripted-strategy box (change 3 of 2026-11-18) -------------------------------------------------------

def strategy_rationale(name: str) -> str:
    return (f"Scripted strategy {name}: this experiment was chosen by a fixed script, which states no reason and "
            "no expectation.")


def strategy_first_entry(name: str) -> str:
    return (f"Scripted strategy {name}: a fixed script with no working theory. BroadBox wrote this entry so the "
            "run meets the notebook rule before the first experiment.")


def strategy_final_entry(name: str) -> str:
    return (f"Scripted strategy {name}: the script has finished and hands in its answer. BroadBox wrote this entry "
            "so the run meets the notebook rule before submit.")
