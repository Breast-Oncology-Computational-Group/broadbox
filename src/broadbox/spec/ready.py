"""The "Ready for review" status (contract 15.7 and 13.8), computed from counts."""

from __future__ import annotations

# Contract 15.7's sentence, with one clause that says what the full test is and who runs it: scientists who read
# the bare sentence asked both (trial of 2026-11-20).
ONCE_FULL = ("Ready for review once BroadBox's full test passes on the submitted version: after you submit, BroadBox "
             "itself runs these checks again inside a sealed copy of the sandbox (`broadbox check --full`).")
NOT_READY = "Not ready for review"


def _count(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def _with_notes(n: int, one: str, many: str) -> str:
    if n == 0:
        return f"0 {many}"
    if n == 1:
        return f"1 {one}, with a note"
    if n == 2:
        return f"2 {many}, both with notes"
    return f"{n} {many}, all with notes"


def ready_status(*, hard_failures: int, flags: int, flags_without_note: int = 0,
                 defaults_without_decision: int = 0, full_mode: bool = True,
                 reviewer_fails: int | None = None, reviewer_fails_without_note: int = 0,
                 reviewer_unanswered: int = 0) -> str:
    """The status line `check`, the reviewer and `pack` print.

    Ready when there is no hard failure, every flag has a note and, where a reviewer ran, it answered every
    question and every `fail` or `unclear` has a note. Defaults taken without a decision never block; they are
    counted. Without a full-mode run the status waits for BroadBox's own full run. `reviewer_fails` is None
    when no reviewer ran; then the reviewer's part is left out, as in `check`'s own line.
    """
    missing = []
    if hard_failures:
        missing.append(_count(hard_failures, "hard failure", "hard failures"))
    if flags_without_note:
        missing.append(_count(flags_without_note, "flag without a note", "flags without a note"))
    if reviewer_fails is not None:
        if reviewer_fails_without_note:
            missing.append(_count(reviewer_fails_without_note, "reviewer fail without a note",
                                  "reviewer fails without a note"))
        if reviewer_unanswered:
            missing.append(_count(reviewer_unanswered, "reviewer question unanswered",
                                  "reviewer questions unanswered"))
    if missing:
        return f"{NOT_READY}: " + "; ".join(missing) + "."
    if not full_mode:
        return ONCE_FULL
    parts = [_count(0, "hard failure", "hard failures"), _with_notes(flags, "flag", "flags")]
    if reviewer_fails is not None:
        parts.append(_with_notes(reviewer_fails, "reviewer fail", "reviewer fails"))
    parts.append(_count(defaults_without_decision, "default taken without a decision",
                        "defaults taken without a decision"))
    return "Ready for review: " + "; ".join(parts) + "."
