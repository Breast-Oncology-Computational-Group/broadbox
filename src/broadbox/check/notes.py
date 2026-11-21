"""Notes on flags (contract 13.8) and exception requests on hard failures: `check_notes` in `sandbox.json`.

A note is `{test, variant, note, measured}`, with an optional `"by": "assistant"`. The coding assistant writes
the first three, as the scientist confirmed them; `variant` is `null` when the note covers every variant. With
`"by": "assistant"` the assistant answered a technical flag itself and the scientist never saw the note (an
addition of 2026-11-21). `check` writes `measured` the first time it sees the note beside its findings. A note on
a flag answers it, except that a note by the assistant answers only a flag the policy routes to the assistant
(`answered_by`). A note on a hard failure is an exception request: the scientist and their assistant hold that
`check` is wrong for this sandbox, or met a case it did not foresee, and the core team decides; a note by the
assistant is never one. Either kind is shown as new again only when what it was written for changes. A note
never changes a severity or a status.
"""

from __future__ import annotations

import re

from .context import Run
from .jsonedit import insert_member
from .outcome import FLAG, HARD_FAILURE, clean
from .policy import ASSISTANT

# Two numbers this close, relative to their size, are the same measured value. Scores of random uninformed
# answers move a little with the number of draws that fit the time allowance; a note is asked for again only
# when what was measured changed by more than that.
TOLERANCE = 0.02
NOTED = (FLAG, HARD_FAILURE)


def _same(a, b) -> bool:
    if isinstance(a, bool) or isinstance(b, bool) or a is None or b is None:
        return a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(a - b) <= TOLERANCE * max(1.0, abs(a), abs(b))
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_same(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b))
    return a == b


def _key(f) -> str:
    bits = [f.variant or "every variant"]
    if f.part:
        bits.append(f.part)
    if f.result:
        bits.append(f.result)
    return ", ".join(bits)


def _measured(f) -> dict:
    """What a note records of one finding. For a flag, its measured values, which are the same in quick and in
    full mode. For a hard failure, its part and place: many hard failures measure counts that grow with the
    number of check worlds (3 in quick mode, 5 in full mode, which `pack` runs with Docker) or timings, and a
    request confirmed after a quick run must still hold in full mode. Line numbers are left out of the place, so
    an edit elsewhere in the file does not ask the scientist again."""
    if f.status == FLAG:
        return clean(f.measured or {})
    out = {}
    if f.part:
        out["part"] = f.part
    if f.where:
        out["where"] = re.sub(r",?\s*(?:near )?line \d+", "", f.where)
    return out


def _now(found: list):
    if len(found) == 1:
        return _measured(found[0])
    by_key: dict = {}
    for f in found:
        by_key.setdefault(_key(f), []).append(_measured(f))
    # Several findings of one test in one variant (H1 often has several) keep each one, in report order.
    return {k: v[0] if len(v) == 1 else v for k, v in by_key.items()}


def by_assistant(note) -> bool:
    return isinstance(note, dict) and note.get("by") == ASSISTANT


def _assistant_may_answer(f) -> bool:
    """A note by the assistant answers a flag the policy routes to the assistant, and nothing else: a question
    for the scientist needs their confirmed answer, and an exception request always does."""
    return f.status == FLAG and f.answered_by == ASSISTANT


def _pick(notes: list, f) -> int | None:
    """The note that stands beside one finding: one for its own variant before one for every variant (`null`),
    then the first in the file. A finding the scientist must answer prefers a note the scientist confirmed over a
    note by the assistant; one the assistant may answer prefers the assistant's own. So a test whose parts go to
    different people can carry one note of each kind."""
    assistant_ok = _assistant_may_answer(f)
    candidates = []
    for i, note in enumerate(notes):
        if not isinstance(note, dict) or note.get("test") != f.test:
            continue
        if note.get("variant") == f.variant and f.variant is not None:
            exact = 0
        elif note.get("variant") is None:
            exact = 1
        else:
            continue
        mine = 0 if by_assistant(note) == assistant_ok else 1
        # Only a confirmed note answers the scientist's finding, so it wins over a closer note by the assistant.
        candidates.append(((exact, mine, i) if assistant_ok else (mine, exact, i), i))
    return min(candidates)[1] if candidates else None


def attach(run: Run, write: bool = True) -> list[str]:
    """Attach each note to its flags and hard failures, decide whether it still answers them, and write
    `measured` into `sandbox.json` for a note that has none. Returns sentences about notes that match nothing."""
    raw = run.sandbox.raw.get("check_notes") if run.sandbox is not None else None
    notes = raw if isinstance(raw, list) else []
    noted = [f for f in run.rec.findings if f.status in NOTED]
    by_note: dict[int, list] = {}
    for f in noted:
        best = _pick(notes, f)
        if best is not None:
            by_note.setdefault(best, []).append(f)
    to_write = []
    for i, found in by_note.items():
        note = notes[i]
        if not isinstance(note.get("note"), str) or not note["note"].strip():
            continue   # an entry with no words answers nothing
        now = _now(found)
        if "measured" not in note:
            state = "answered"
            to_write.append((i, now))
        else:
            state = "answered" if _same(clean(_plain(note["measured"])), now) else "changed"
        for f in found:
            f.note, f.note_state = note, state
            if by_assistant(note) and not _assistant_may_answer(f):
                f.note_state = "needs_scientist"
    if write and to_write:
        path = run.folder / "sandbox.json"
        try:
            text = path.read_text(encoding="utf-8")
            written = 0
            for i, measured in to_write:
                new = insert_member(text, ["check_notes", i], "measured", measured)
                if new is not None:
                    text, written = new, written + 1
            if written:
                path.write_text(text, encoding="utf-8")
                run.drafts.append(f"Wrote the measured values beside {written} note(s) in `sandbox.json` "
                                  "(`check_notes[].measured`). A noted flag or hard failure is shown as new again "
                                  "only when these values change.")
        except OSError:
            pass
    unused = []
    for i, note in enumerate(notes):
        if not isinstance(note, dict) or i in by_note:
            continue
        test = str(note.get("test"))
        if test[:1] == "V" and test[1:].isdigit():
            continue   # a note on a reviewer's question (review/rubric.toml); the reviewer reads it
        variant = f", variant {note['variant']}" if note.get("variant") else ""
        if any(f.test == test and note.get("variant") in (None, f.variant) for f in noted):
            # A test whose parts go to different people may carry two notes; the one that answers each finding
            # stands beside it (`_pick`).
            unused.append(f"The note on {test}{variant} is not used: another note on the same test stands beside "
                          "its findings.")
            continue
        unused.append(f"The note on {test}{variant} matches no flag or hard failure of this run.")
    return unused


def _plain(value):
    from decimal import Decimal

    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_plain(v) for v in value]
    return value


def answered(f) -> bool:
    """A flag with a note that still answers it, or a hard failure with an exception request that still holds."""
    return f.note is not None and f.note_state == "answered"
