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
                    "ready status and the lines for the form. With a hard failure it prints the report and "
                    "writes nothing.")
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
        print("Checking in quick mode: Docker is not available on this computer. BroadBox runs full mode itself "
              "on the submitted version.")
        result = run_check(args.folder, mode="quick", backend="inline")
    print(result.text)
    counts = result.counts
    if counts["hard_failure"]:
        print(f"\nNot packed: {counts['hard_failure']} hard failure"
              f"{'s' if counts['hard_failure'] != 1 else ''}. Fix what part 1 lists, then run `broadbox pack` "
              "again.")
        return 1
    name = result.report["sandbox"]["name"] or result.folder.name
    try:
        packed = write_archives(result.folder, name, args.out)
    except PackError as e:
        print(f"\nNot packed: {e}", file=sys.stderr)
        return 1
    print("\n".join(form_lines(result, packed)))
    return result.exit_code


def form_lines(result, packed) -> list[str]:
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
    noted = readiness["flags"] - readiness["flags_without_note"]
    asks_who = packed.private is not None and bool(data_files(packed.private.files))
    out += ["", readiness["status"],
            f"  {readiness['hard_failures']} hard failures; {readiness['flags']} flags, {noted} with a note; "
            f"{readiness['defaults_without_decision']} defaults taken without a decision."]
    if packed.private is not None:
        # The scientist decides whether BroadBox may receive what is hidden. Nobody uploads before that.
        out += ["", "Before you upload", *_wrapped(
            "The private archive holds the hidden data, and it goes to BroadBox's core team with the submission. "
            "Do not upload until the scientist has said yes to that"
            + ("; the name on the \"who permitted sharing\" line is the scientist's to give." if asks_who
               else "."))]
    out += ["", "Lines to paste into the form",
            f"  Sandbox: {report['sandbox']['name'] or packed.name}",
            f"  Public archive: {packed.public.path.name} {packed.public.digest}"]
    if packed.private is not None:
        out.append(f"  Private archive: {packed.private.path.name} {packed.private.digest}")
    out += [f"  Checked with: check {report['check_version']}, policy {report['policy']['version']} "
            f"({report['policy']['profile']}), {mode}",
            f"  Status: {readiness['status']}"]
    if readiness.get("plain"):
        out.append(f"  {readiness['plain']}")
    adds = []
    if asks_who:
        # Asked where the private upload holds a file besides the hidden notes and the variants' settings:
        # measurements, a model, a reference answer. An invented system's files count too, since an unpublished
        # model of an invented system is still the scientist's to share.
        adds.append("who permitted sharing the data with BroadBox")
    adds += ["on a resubmission, one line on what changed and why", "any model provider the team declines"]
    out += ["", "The scientist adds on the form: " + "; ".join(adds) + "."]
    if report["counts"].get("error"):
        out.append("A test failed inside BroadBox itself (see the report above). The archives were written all the "
                   "same.")
    out += ["", *_wrapped(what_to_do(readiness, packed, errors=bool(report["counts"].get("error"))), indent="")]
    return out


def what_to_do(readiness: dict, packed, *, errors: bool = False) -> str:
    """The closing line. It follows the ready status: a sandbox that is not ready is not uploaded, and a private
    archive is uploaded only after the scientist has said yes to sharing it (trial of 2026-11-20)."""
    from broadbox.spec.ready import NOT_READY

    if readiness["status"].startswith(NOT_READY):
        steps = []
        if readiness.get("hard_failures"):
            steps.append("fix what part 1 of the report lists")
        if readiness.get("flags_without_note"):
            steps.append("for each flag without a note in part 2 of the report, ask the scientist its question, "
                         "then change the sandbox or write the scientist's answer as that flag's note")
        if errors:
            steps.append("send `.broadbox/check-report.json` to BroadBox, because a test failed inside BroadBox "
                         "itself")
        named = (": " + "; ".join(steps)) if steps else ""
        return (f"What to do now: do not upload these archives. First resolve what the status above names{named}. "
                "Then run `broadbox pack` again, and upload only when its status says ready.")
    where = "with the hackathon submission form (`SETUP.md` says where it is), and paste the lines above into it"
    if packed.private is None:
        return f"What to do now: upload the archive as it is {where}."
    return ("What to do now: once the scientist has said yes to sharing the private archive, upload the two "
            f"archives as they are {where}. Until then, do not upload.")


NOT_DATA = {"HIDDEN.md", "variants.json"}


def _wrapped(text: str, indent: str = "  ", width: int = 112) -> list[str]:
    import textwrap

    return textwrap.wrap(text, width=width, initial_indent=indent, subsequent_indent=indent,
                         break_long_words=False, break_on_hyphens=False)


def data_files(private_files) -> list[str]:
    """The files of the private upload that hold data: everything except the hidden notes and the private
    settings of the variants."""
    return [name for name in private_files if name.rsplit("/", 1)[-1] not in NOT_DATA]
