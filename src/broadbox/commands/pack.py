"""`broadbox pack [folder]` (contract 15.8): check the sandbox, then write the two archives to submit."""

from __future__ import annotations

import sys

from .check import NO_DOCKER  # noqa: F401 - one sentence about Docker, shared with `check`


def register(subparsers) -> None:
    parser = subparsers.add_parser(
        "pack", help="Check the sandbox, then write the public and the private archive to submit.",
        description="Run `check` on the sandbox in FOLDER (full mode with Docker, quick mode without), then write "
                    "two archives: a public one with everything except private/ and local/, and a private one "
                    "with private/ only. local/ is for files that stay on this computer, such as the key from "
                    "coded names to real names, and goes into neither archive. Prints each archive's digest, the "
                    "ready status and the lines for the form. With a hard failure that has no exception request "
                    "(a note in check_notes, confirmed by the scientist, that says why check is wrong for this "
                    "sandbox) it prints the report and writes nothing. Exit status: 0 when packed, 2 when packed "
                    "beside a test that failed inside BroadBox itself, 1 when not packed.")
    parser.add_argument("folder", nargs="?", default=".", help="the sandbox's folder (default: the current folder)")
    parser.add_argument("--out", default=None, help="where to write the archives (default: the sandbox's folder)")
    parser.set_defaults(func=run)


def run(args) -> int:
    from broadbox.check import docker_available, run_check
    from broadbox.pack import PackError, write_archives

    full = docker_available()
    if full:
        print("Checking in full mode (Docker is available).")
        result = run_check(args.folder, mode="full", backend="docker")
    else:
        print("Checking in quick mode, since Docker, which the full test needs, is not on this computer. That is "
              "fine: BroadBox runs the full test itself after you submit.")
        result = run_check(args.folder, mode="quick", backend="inline")
    print(result.text)
    counts = result.counts
    blocking = counts.get("hard_failures_without_request", counts["hard_failure"])
    if blocking:
        print("\n" + not_packed(blocking, counts["hard_failure"]))
        return 1
    name = result.report["sandbox"]["name"] or result.folder.name
    try:
        packed = write_archives(result.folder, name, args.out)
    except PackError as e:
        print(f"\nNot packed: {e}", file=sys.stderr)
        return 1
    print("\n".join(form_lines(result, packed)))
    # `check` exits with 1 on any hard failure, also one with an exception request. `pack`'s 1 means "not packed".
    return 2 if counts.get("error") else 0


def not_packed(blocking: int, hard_failures: int) -> str:
    """Why nothing was written: the hard failures that have no exception request, and the two ways forward."""
    what = f"{blocking} hard failure{'s' if blocking != 1 else ''}"
    if blocking != hard_failures:
        what += " without an exception request"
    return (f"Not packed: {what}. Fix what part 1 lists. Where `check` is wrong for this sandbox or did not foresee "
            "its case, record an exception request as part 1 says, once the scientist has confirmed it. Then run "
            "`broadbox pack` again.")


def form_lines(result, packed) -> list[str]:
    from broadbox.check.report import counts_line

    report = result.report
    readiness = report["readiness"]
    mode = {"inline": "quick mode", "docker": "full mode"}.get(report["backend"], report["mode"] + " mode")
    out = ["", "Packed"]
    out.append(f"  Public archive:  {packed.public.path}")
    out.append(f"    {len(packed.public.files)} files, {packed.public.size} bytes, {packed.public.digest}")
    if packed.private is not None:
        out.append(f"  Private archive: {packed.private.path}")
        out.append(f"    {len(packed.private.files)} files, {packed.private.size} bytes, {packed.private.digest}")
    else:
        out.append("  Private archive: none. The sandbox has no private/ folder.")
    if packed.local:
        n = len(packed.local)
        out.append(f"  Kept on this computer: local/ ({n} file{'s' if n != 1 else ''}), in neither archive.")
    asks_who = packed.private is not None and bool(data_files(packed.private.files))
    # The same three lines as the end of `check`'s report: the counts, the status, and what it means.
    out += ["", *_wrapped(counts_line(readiness), indent=""), *_wrapped(readiness["status"], indent="")]
    if readiness.get("plain"):
        out += _wrapped(readiness["plain"], indent="")
    if packed.private is not None:
        # The scientist decides whether BroadBox may receive what is hidden. Nobody uploads before that.
        out += ["", "Before you upload", *_wrapped(
            "The private archive holds the hidden data, and it goes to BroadBox's core team with the submission. "
            "Do not upload until the scientist has said yes to that"
            + ("; the name on the \"who permitted sharing\" line is the scientist's to give." if asks_who
               else "."))]
    out += ["", "Lines to paste into the form (each archive's name and its digest, a fingerprint that shows the file "
                "arrived unchanged)",
            f"  Sandbox: {report['sandbox']['name'] or packed.name}",
            f"  Public archive: {packed.public.path.name} {packed.public.digest}"]
    if packed.private is not None:
        out.append(f"  Private archive: {packed.private.path.name} {packed.private.digest}")
    out += [f"  Checked with: check {report['check_version']}, policy {report['policy']['version']} "
            f"({report['policy']['profile']}), {mode}",
            f"  Status: {readiness['status']}"]
    adds = []
    if asks_who:
        # Asked where the private upload holds a file besides the hidden notes and the variants' settings:
        # measurements, a model, a reference answer. An invented system's files count too, since an unpublished
        # model of an invented system is still the scientist's to share.
        adds.append("who permitted sharing the data with BroadBox")
    adds += ["on a resubmission, one line on what changed and why",
             "any AI company whose models should not run this sandbox"]
    out += ["", "The scientist adds on the form: " + "; ".join(adds) + "."]
    if report["counts"].get("error"):
        out.append("A test failed inside BroadBox itself (see the report above). The archives were written all the "
                   "same.")
    out += ["", *_wrapped(what_to_do(readiness, packed, errors=bool(report["counts"].get("error"))), indent="")]
    return out


def what_to_do(readiness: dict, packed, *, errors: bool = False) -> str:
    """The closing line. It follows the ready status: a sandbox that is not ready is not uploaded, and a private
    archive is uploaded only after the scientist has said yes to sharing it (trial of 2026-11-20). A sandbox whose
    every hard failure has an exception request is uploaded as usual; the core team decides on the requests."""
    from broadbox.spec.ready import NOT_READY, WAITING

    if readiness["status"].startswith(NOT_READY):
        steps = []
        if readiness.get("hard_failures_without_request", readiness.get("hard_failures")):
            steps.append("for each hard failure in part 1 of the report without an exception request, fix it, or "
                         "record the exception request the scientist confirmed")
        if readiness.get("blocking_flags_without_note_for_scientist",
                         readiness.get("flags_without_note_for_scientist", readiness.get("flags_without_note"))):
            steps.append("for each flag without a note in part 2 of the report, draft a note, show it to the "
                         "scientist, then change the sandbox or record the note they confirmed")
        if readiness.get("blocking_flags_without_note_for_assistant", readiness.get("flags_without_note_for_assistant")):
            steps.append("for each technical flag marked \"For the assistant\" without a note, fix it, or record a "
                         "note with \"by\": \"assistant\" that says why it is intended")
        if errors:
            steps.append("send `.broadbox/check-report.json` to BroadBox, because a test failed inside BroadBox "
                         "itself")
        named = (": " + "; ".join(steps)) if steps else ""
        return (f"What to do now: do not upload these archives. First resolve what the status above names{named}. "
                "Then run `broadbox pack` again, and upload only when its status starts with \"Ready for review\" "
                f"or \"{WAITING}\".")
    # `SETUP.md` holds only a placeholder for the form's link, so the line says the form does not exist yet.
    where = "with the submission form"
    paste = ", and paste the lines under \"Lines to paste into the form\" into it"
    decides = ""
    if readiness["status"].startswith(WAITING):
        many = readiness.get("hard_failures", 0) != 1
        where += ", as usual"
        decides = (f" The core team decides on {'each' if many else 'the'} exception request before it reviews "
                   "the sandbox.")
    form = " The form does not exist yet; its link will be in `SETUP.md`."
    if packed.private is None:
        return f"What to do now: nothing has been sent. Upload the archive as it is {where}{paste}.{decides}{form}"
    return ("What to do now: nothing has been sent. Once the scientist has said yes to sharing the private archive, "
            f"upload the two archives as they are {where}{paste}. Until then, do not upload.{decides}{form}")


NOT_DATA = {"HIDDEN.md", "variants.json"}


def _wrapped(text: str, indent: str = "  ", width: int = 112) -> list[str]:
    import textwrap

    return textwrap.wrap(text, width=width, initial_indent=indent, subsequent_indent=indent,
                         break_long_words=False, break_on_hyphens=False)


def data_files(private_files) -> list[str]:
    """The files of the private upload that hold data: everything except the hidden notes and the private
    settings of the variants."""
    return [name for name in private_files if name.rsplit("/", 1)[-1] not in NOT_DATA]
