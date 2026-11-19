"""The instruction file (`instructions.md`, contract 12.4, 5.4 and 15.4 rule 9): reading a creator's file, and
the default BroadBox writes from the specification.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from .numbers import find_numbers

ANSWER_FORMAT = "Answer format"
EVALUATION = "How your final submission is evaluated"
_HEADING = re.compile(r"^(?P<hashes>#{1,6})\s+(?P<text>.+?)\s*#*\s*$")


DRAFT_NOTE = ("<!-- This is BroadBox's draft from the specification. Rewrite the task in words addressed to the "
              "agent (\"you\"), with the scientist, who approves it. Add one sentence that tells the agent what kind "
              "of system it studies, as far as the scientist wants it told and consistent with the specification's "
              "line \"The agent is told it is\"; do not copy \"The system\", which may hold hidden facts. Check "
              "every number against the settings: write a number that is a setting as its variable (AGENTS.md, "
              "rule 6). This note is never shown to the agent. -->")
_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)


def strip_comments(text: str) -> str:
    """The text without HTML comments, which are notes for editors and never reach the agent."""
    out = re.sub(r"\n{3,}", "\n\n", _COMMENT.sub("", text))
    return out.strip("\n") + ("\n" if text.endswith("\n") else "")


def _norm_heading(text: str) -> str:
    text = re.sub(r"[*_`]", "", text).strip().rstrip(":").strip()
    return " ".join(text.lower().split())


@dataclass(frozen=True)
class Instructions:
    """A creator's instruction file, split into the task text and the two parts that replace generated ones.

    `answer_format` and `evaluation` are None when the file does not write them; BroadBox then generates them.
    """

    task: str
    answer_format: str | None = None
    evaluation: str | None = None
    source: str | None = None


def read_instructions(text: str, source: str | None = None) -> Instructions:
    """Split an instruction file at a heading "Answer format" or "How your final submission is evaluated"
    (any heading level, any case, an optional colon). A part runs to the next heading of the same or a higher
    level; everything else is the task text. HTML comments (`<!-- ... -->`) are notes for whoever edits the
    file and never reach the agent."""
    lines = strip_comments(text.lstrip("﻿")).splitlines()
    task, parts = [], {ANSWER_FORMAT: None, EVALUATION: None}
    current, level, buf = None, 0, []
    targets = {_norm_heading(ANSWER_FORMAT): ANSWER_FORMAT, _norm_heading(EVALUATION): EVALUATION}

    def flush():
        if current is not None:
            parts[current] = "\n".join(buf).strip()

    for line in lines:
        m = _HEADING.match(line)
        if m:
            name = targets.get(_norm_heading(m.group("text")))
            depth = len(m.group("hashes"))
            if name is not None:
                flush()
                current, level, buf = name, depth, []
                continue
            if current is not None and depth <= level:
                flush()
                current, buf = None, []
        if current is not None:
            buf.append(line)
        else:
            task.append(line)
    flush()
    return Instructions("\n".join(task).strip(), parts[ANSWER_FORMAT], parts[EVALUATION], source)


def read_instructions_file(sandbox_dir, variant) -> Instructions | None:
    """The variant's instruction file (`instructions` entry, default `instructions.md`), or None when absent."""
    path = Path(sandbox_dir) / (variant.instructions or "instructions.md")
    try:
        return read_instructions(path.read_text(encoding="utf-8"), str(path.name))
    except (OSError, UnicodeDecodeError):
        return None


# --- the default --------------------------------------------------------------------------------------------

@dataclass
class DefaultInstructions:
    """The default instruction file, and the numbers it quotes.

    The scientist's words are quoted with their numbers as written; nothing is replaced by a variable, because a
    number that merely equals a setting may mean something else ("the 3 salt levels" beside a held-out pick of
    3). `numbers` lists the numbers the draft quotes, for whoever edits it: once the file is edited, test F2
    flags any that equal a setting and a person decides.
    """

    text: str
    numbers: list[str] = field(default_factory=list)


def _sentence(text: str) -> str:
    text = " ".join(text.split()) if "\n\n" not in text else text.strip()
    if not text:
        return text
    text = text[0].upper() + text[1:]
    return text if text.endswith((".", "?", "!", ")", '"')) else text + "."


def default_instructions(spec, variant, *, hints: list[str] | None = None) -> DefaultInstructions:
    """What BroadBox writes when a variant has no instruction file: the Question (A2), the hints (A12, from
    `told.hints`, word for word), what the agent knows from the start (A4) and One experiment (A5).

    The answers are quoted with their numbers as written. "The system" (A3) is never copied: it is read at
    review and may hold hidden facts; the editor note asks for a sentence on what the agent is told it studies.
    """
    result = DefaultInstructions("")
    name = variant.name

    def answer(line_id):
        ln = spec.line(line_id, name) if spec is not None else None
        return ln.value if ln is not None and ln.answered else None

    blocks = []
    question = answer("A2")
    if question:
        # The scientist's words are quoted as written; the frame makes a third-person question read correctly.
        blocks.append("The question this task asks: " + _sentence(question))
    known = answer("A4.known")
    if known:
        blocks.append("What you know from the start: " + _sentence(known))
    if variant.budget is None or variant.budget > 0 or variant.report_is_evaluation:
        one = answer("A5")
        if one:
            label = "One experiment" if (variant.budget is None or variant.budget > 0) else "The design you hand in"
            blocks.append(f"{label}: " + _sentence(one))
    told = list(hints if hints is not None else variant.told_hints)
    if not told and spec is not None:
        a12 = spec.line("A12", name)
        if a12 is not None and a12.answered and a12.value.strip().lower() not in ("none", "none."):
            told = re.findall(r'"([^"]+)"', a12.value)
    if told:
        blocks.append("Hints:\n" + "\n".join(f"- \"{h}\"" for h in told))
    text = "\n\n".join(blocks)
    result.numbers = [n.text for n in find_numbers(text)]
    # The note to the editor sits at the top of the drafted file; read_instructions and task_text drop it.
    result.text = DRAFT_NOTE + "\n\n" + text if text else text
    return result
