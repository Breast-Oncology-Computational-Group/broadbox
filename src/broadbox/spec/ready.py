"""The "Ready for review" status (contract 15.7 and 13.8), computed from counts."""

from __future__ import annotations

# Contract 15.7's sentence, with one clause that says what the full test is and who runs it: scientists who read
# the bare sentence asked both (trial of 2026-11-20). It names no command, since the assistant reads it out.
ONCE_FULL = ("Ready for review once BroadBox's full test passes on the submitted version: after you submit, BroadBox "
             "itself runs these checks again inside a sealed copy of the sandbox.")
PLAIN = "In plain words: "
NOT_READY = "Not ready for review"
# Every hard failure has an exception request and nothing else is missing: the sandbox is submitted as usual, and
# the core team decides on each request before it reviews the sandbox (an addition to 15.7).
WAITING = "Waiting for the core team"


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


def _with_requests(n: int) -> str:
    if n == 1:
        return "1 hard failure with an exception request"
    return f"{n} hard failures, {'both' if n == 2 else 'all'} with exception requests"


def ready_status(*, hard_failures: int, flags: int, flags_without_note: int = 0,
                 defaults_without_decision: int = 0, full_mode: bool = True,
                 reviewer_fails: int | None = None, reviewer_fails_without_note: int = 0,
                 reviewer_unanswered: int = 0, hard_failures_without_request: int | None = None) -> str:
    """The status line `check`, the reviewer and `pack` print.

    Ready when there is no hard failure, every flag has a note and, where a reviewer ran, it answered every
    question and every `fail` or `unclear` has a note. Defaults taken without a decision never block; they are
    counted. Without a full-mode run the status waits for BroadBox's own full run. `reviewer_fails` is None
    when no reviewer ran; then the reviewer's part is left out, as in `check`'s own line.

    A hard failure with an exception request (a note the scientist confirmed) no longer blocks. When every hard
    failure has one and nothing else is missing, the status starts with `WAITING` and gives the usual counts.
    `hard_failures_without_request` is None when the caller knows of no requests: every hard failure then counts
    as without one.
    """
    without = hard_failures if hard_failures_without_request is None else hard_failures_without_request
    missing = []
    if without:
        # Plain "hard failures" while none has a request; once some have one, the words say which still block.
        what = "" if without == hard_failures else " without an exception request"
        missing.append(_count(without, f"hard failure{what}", f"hard failures{what}"))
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
    if not hard_failures and not full_mode:
        return ONCE_FULL
    parts = [_with_requests(hard_failures) if hard_failures else _count(0, "hard failure", "hard failures"),
             _with_notes(flags, "flag", "flags")]
    if reviewer_fails is not None:
        parts.append(_with_notes(reviewer_fails, "reviewer fail", "reviewer fails"))
    parts.append(_count(defaults_without_decision, "default taken without a decision",
                        "defaults taken without a decision"))
    lead = WAITING if hard_failures else "Ready for review"
    return f"{lead}: " + "; ".join(parts) + "."


def plain_status(*, hard_failures: int, flags: int, flags_without_note: int = 0, full_mode: bool = True,
                 reviewer_fails: int | None = None, reviewer_fails_without_note: int = 0,
                 reviewer_unanswered: int = 0, hard_failures_without_request: int | None = None,
                 errors: int = 0, flags_for_scientist: int | None = None, flags_for_assistant: int = 0,
                 flags_without_note_for_scientist: int | None = None,
                 flags_without_note_for_assistant: int = 0) -> str:
    """The line printed under every status: what it means for the scientist, in words they know. Scientists who
    heard the status read out understood none of its terms (rehearsals of 2026-11-20).

    It takes the counts `ready_status` takes, and `errors`, the tests that failed inside BroadBox itself, which
    `check` adds to the status. Since 2026-11-21 a flag is a question for the scientist or a technical point for
    the assistant (`check`'s `answered_by`); `flags_for_*` and `flags_without_note_for_*` count each kind. Left
    out, every flag counts as a question for the scientist."""
    asked = flags if flags_for_scientist is None else flags_for_scientist
    open_questions = flags_without_note if flags_without_note_for_scientist is None \
        else flags_without_note_for_scientist
    without = hard_failures if hard_failures_without_request is None else hard_failures_without_request
    parts = []
    if without:
        parts.append(f"{_count(without, 'problem blocks', 'problems block')} submission. Your assistant fixes what "
                     "it can; where BroadBox's test does not fit your sandbox, it drafts a request for an exception "
                     "for you to confirm.")
    if open_questions:
        one = open_questions == 1
        parts.append(f"{_count(open_questions, 'question', 'questions')} from the checks still "
                     f"{'needs' if one else 'need'} an answer you confirm. An answer is enough; nothing has to be "
                     "fixed.")
    if flags_without_note_for_assistant:
        one = flags_without_note_for_assistant == 1
        parts.append(f"{_count(flags_without_note_for_assistant, 'technical point', 'technical points')} from the "
                     f"checks {'is' if one else 'are'} still open for your assistant, who fixes "
                     f"{'it' if one else 'each'} or notes why it is intended.")
    if reviewer_fails is not None:
        if reviewer_fails_without_note:
            one = reviewer_fails_without_note == 1
            parts.append(f"The second AI that read your sandbox found "
                         f"{_count(reviewer_fails_without_note, 'problem', 'problems')} that still "
                         f"{'needs' if one else 'need'} an answer you confirm.")
        if reviewer_unanswered:
            parts.append(f"The second AI that read your sandbox left "
                         f"{_count(reviewer_unanswered, 'question', 'questions')} unanswered.")
    if errors:
        parts.append(("A test" if errors == 1 else f"{errors} tests") + " broke inside BroadBox itself. Your sandbox "
                     "did not cause it, and your assistant sends the report to BroadBox.")
    if parts:
        text = " ".join(parts)
        return PLAIN + text[0].lower() + text[1:] + " Do not submit yet."
    if hard_failures:
        one = hard_failures == 1
        text = (f"{_count(hard_failures, 'problem', 'problems')} would normally block submission, but "
                f"{'it has' if one else 'each has'} your request for an exception, saying why BroadBox's test does "
                f"not fit this sandbox. You can submit; the core team decides on {'the' if one else 'each'} request "
                "before it reviews the sandbox.")
        also = " also"
    else:
        who = "the checks" if reviewer_fails is None else "the checks and the second AI that read your sandbox"
        text = "nothing found blocks submission, and " + (
            f"every question {who} raised has an answer you confirmed." if asked or reviewer_fails
            else f"{who} raised no question for you.")
        if flags_for_assistant:
            text += (" The technical point the checks raised for your assistant has its answer." if
                     flags_for_assistant == 1 else f" The {flags_for_assistant} technical points the checks raised "
                     "for your assistant have their answers.")
        also = ""
    if not full_mode:
        text += f" After you submit, BroadBox{also} repeats these checks itself, which needs nothing from you."
    return PLAIN + text
