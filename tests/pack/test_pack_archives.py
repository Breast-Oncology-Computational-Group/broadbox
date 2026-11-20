"""`broadbox pack` (contract 15.8): two archives, their digests, the ready status and the lines for the form.
Nothing under `private/` may reach the public archive, also not through a link."""

from __future__ import annotations

import os
import shutil
import tarfile
from pathlib import Path

import pytest

from broadbox import cli
from broadbox.pack import PackError, archive_name, collect, write_archives

REPO = Path(__file__).resolve().parents[2]
IGNORE = shutil.ignore_patterns("__pycache__", ".broadbox", "*.tar.gz", "runs")


@pytest.fixture
def folder(tmp_path) -> Path:
    target = tmp_path / "sandbox"
    shutil.copytree(REPO / "tests" / "fixtures" / "nutrient-effects-fixed", target, ignore=IGNORE)
    return target


def names(path) -> list[str]:
    with tarfile.open(path, "r:gz") as tar:
        return sorted(m.name for m in tar.getmembers())


def test_the_public_archive_holds_everything_except_private_and_the_private_archive_only_private(folder):
    packed = write_archives(folder, "nutrient-effects")
    assert packed.public.path == folder / "nutrient-effects.public.tar.gz"
    assert packed.private.path == folder / "nutrient-effects.private.tar.gz"
    public, private = names(packed.public.path), names(packed.private.path)
    assert public == ["SPECIFICATION.md", "examples/refused/extra_field.json",
                      "examples/refused/missing_nutrients.json", "examples/refused/nutrients_not_a_list.json",
                      "examples/refused/repeated_nutrient.json", "examples/refused/unknown_nutrient.json",
                      "examples/report.json", "examples/request.json", "examples/submission.json", "public.json",
                      "sandbox.json", "sandbox.py", "strategies/one_at_a_time.py"]
    assert private == ["private/HIDDEN.md", "private/reference.json", "private/world.json"]
    assert not any(n.startswith("private") for n in public)
    assert packed.public.files == public and packed.private.files == private
    # Unpacking the two in one place gives the sandbox back.
    out = folder.parent / "unpacked"
    for archive in (packed.public, packed.private):
        with tarfile.open(archive.path, "r:gz") as tar:
            tar.extractall(out, filter="data")
    for rel in public + private:
        assert (out / rel).read_bytes() == (folder / rel).read_bytes()


def test_what_broadbox_commands_write_and_caches_are_in_neither_archive(folder):
    (folder / ".broadbox").mkdir()
    (folder / ".broadbox" / "check-report.json").write_text("{}")
    (folder / "runs" / "r1" / "host").mkdir(parents=True)
    (folder / "runs" / "r1" / "host" / "box.sqlite").write_text("x")
    (folder / "__pycache__").mkdir()
    (folder / "__pycache__" / "sandbox.cpython-312.pyc").write_bytes(b"x")
    (folder / "strategies" / "__pycache__").mkdir()
    (folder / "strategies" / "__pycache__" / "s.pyc").write_bytes(b"x")
    (folder / "private" / "__pycache__").mkdir()
    (folder / "private" / "__pycache__" / "p.pyc").write_bytes(b"x")
    (folder / ".DS_Store").write_bytes(b"x")
    (folder / "old.public.tar.gz").write_bytes(b"x")
    (folder / "old.private.tar.gz").write_bytes(b"x")
    first = write_archives(folder, "nutrient-effects")
    second = write_archives(folder, "nutrient-effects")          # the first run's archives are not packed again
    for packed in (first, second):
        both = names(packed.public.path) + names(packed.private.path)
        assert not any(".broadbox" in n or "runs/" in n or "__pycache__" in n or n.endswith((".pyc", ".tar.gz"))
                       or ".DS_Store" in n for n in both)
    assert first.public.digest == second.public.digest


def test_the_same_files_give_the_same_digest(folder, tmp_path):
    a = write_archives(folder, "nutrient-effects", tmp_path / "a")
    os.utime(folder / "sandbox.json", (1, 1))                    # another time on the file, the same bytes
    b = write_archives(folder, "nutrient-effects", tmp_path / "b")
    assert a.public.digest == b.public.digest and a.private.digest == b.private.digest
    assert a.public.digest.startswith("sha256:") and len(a.public.digest) == 71
    (folder / "sandbox.py").write_text((folder / "sandbox.py").read_text() + "\n# changed\n")
    c = write_archives(folder, "nutrient-effects", tmp_path / "c")
    assert c.public.digest != a.public.digest and c.private.digest == a.private.digest


@pytest.mark.parametrize("plant, words", [
    (lambda f: os.symlink(f / "private" / "world.json", f / "world.json"), "`world.json` is a link to `private/world.json`"),
    (lambda f: os.symlink("../private/reference.json", f / "examples" / "truth.json"), "examples/truth.json"),
    (lambda f: os.symlink(f / "private", f / "data"), "`data` is a link to a folder inside `private/`"),
    (lambda f: os.link(f / "private" / "world.json", f / "copy.json"), "`copy.json` is a hard link to `private/world.json`"),
    (lambda f: shutil.copy(f / "private" / "HIDDEN.md", f / "examples" / "notes.md"),
     "`examples/notes.md` is a copy of `private/HIDDEN.md`"),
], ids=["link to a private file", "relative link", "link to the private folder", "hard link", "copy"])
def test_nothing_under_private_can_reach_the_public_archive(folder, plant, words):
    plant(folder)
    with pytest.raises(PackError) as error:
        write_archives(folder, "nutrient-effects")
    assert words in str(error.value)
    assert not list(folder.glob("*.tar.gz"))                     # nothing was written


def test_a_link_out_of_the_sandbox_folder_is_refused_and_a_link_inside_it_is_packed_as_the_file(folder, tmp_path):
    outside = tmp_path / "elsewhere.txt"
    outside.write_text("other data")
    os.symlink(outside, folder / "notes.txt")
    with pytest.raises(PackError, match="outside the sandbox folder"):
        collect(folder)
    (folder / "notes.txt").unlink()
    os.symlink(folder / "public.json", folder / "lists.json")
    packed = write_archives(folder, "nutrient-effects")
    with tarfile.open(packed.public.path, "r:gz") as tar:
        member = tar.getmember("lists.json")
        assert member.isfile() and tar.extractfile(member).read() == (folder / "public.json").read_bytes()
        assert all(m.isfile() for m in tar.getmembers())          # regular files only: no link, no folder entry


def test_a_sandbox_without_a_private_folder_gets_no_private_archive(folder):
    shutil.rmtree(folder / "private")
    packed = write_archives(folder, "nutrient-effects")
    assert packed.private is None and not (folder / "nutrient-effects.private.tar.gz").exists()


def test_archive_names_are_plain():
    assert archive_name("drug response (v2)") == "drug-response-v2" and archive_name("") == "sandbox"


def test_pack_checks_then_writes_the_archives_and_prints_the_lines_for_the_form(folder, capsys, monkeypatch):
    monkeypatch.setattr("broadbox.check.docker_available", lambda: False)
    code = cli.main(["pack", str(folder)])
    out = capsys.readouterr().out
    assert code == 0
    assert out.startswith("Checking in quick mode, since Docker, which the full test needs, is not on this computer.")
    assert "Your sandbox as BroadBox understood it" in out       # the report, review sheet first
    public = folder / "nutrient-effects.public.tar.gz"
    private = folder / "nutrient-effects.private.tar.gz"
    assert public.is_file() and private.is_file()
    tail = out[out.index("\nPacked\n"):]
    import hashlib

    for path in (public, private):
        digest = "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()
        assert tail.count(digest) == 2 and str(path) in tail      # once with the path, once for the form
    assert "Not ready for review: 1 flag without a note." in tail
    assert ("Problems that block submission (hard failures): 0. Questions for you (flags): 1, not answered yet. "
            "Lines you answered \"not sure\", left at BroadBox's standard setting: 0.") in " ".join(tail.split())
    assert ("In plain words: 1 question from the checks still needs an answer you confirm.") in " ".join(tail.split())
    form = tail[tail.index("Lines to paste into the form"):]
    assert "  Sandbox: nutrient-effects\n" in form
    assert "  Checked with: check 0.1.0, policy 1.0 (hackathon), quick mode\n" in form
    assert "  Status: Not ready for review: 1 flag without a note.\n" in form
    # The private upload holds a hidden world and a reference answer, so the form asks who permitted sharing.
    assert "The scientist adds on the form: who permitted sharing the data with BroadBox; on a resubmission, one " \
           "line on what changed and why; any AI company whose models should not run this sandbox." in form
    # Not ready, so the closing line says what to resolve and not to upload (trial of 2026-11-20).
    closing = " ".join(form[form.index("What to do now:"):].split())
    assert closing == ("What to do now: do not upload these archives. First resolve what the status above names: for "
                       "each flag without a note in part 2 of the report, draft a note, show it to the scientist, then "
                       "change the sandbox or record the note they confirmed. Then run `broadbox pack` again, and "
                       "upload only when its status starts with \"Ready for review\" or \"Waiting for the core "
                       "team\".")
    assert "upload the two archives" not in form
    assert "private" not in " ".join(names(public))
    # The report and the instruction draft that `check` wrote: the draft is public, the report is not packed.
    assert "instructions.md" in names(public) and not any(".broadbox" in n for n in names(public))


def test_pack_stops_with_the_report_on_a_hard_failure(folder, capsys, monkeypatch):
    monkeypatch.setattr("broadbox.check.docker_available", lambda: False)
    text = (folder / "SPECIFICATION.md").read_text().replace("Budget: 8", "Budget: 9")
    (folder / "SPECIFICATION.md").write_text(text)
    code = cli.main(["pack", str(folder)])
    out = capsys.readouterr().out
    assert code == 1 and "1. Hard failures: fix each one, or ask the core team for an exception" in out
    assert "Not packed: 1 hard failure." in out and "Lines to paste into the form" not in out
    assert "record an exception request as part 1 says, once the scientist has confirmed it" in " ".join(out.split())
    assert not list(folder.glob("*.tar.gz"))


def test_pack_refuses_a_private_link_after_a_clean_check_would_have_missed_nothing(folder, capsys, monkeypatch):
    # `check` reports the link as a hard failure (E3), so `pack` stops there; `write_archives` refuses it too.
    monkeypatch.setattr("broadbox.check.docker_available", lambda: False)
    os.symlink(folder / "private" / "world.json", folder / "world.json")
    code = cli.main(["pack", str(folder)])
    out = capsys.readouterr().out
    assert code == 1 and "is a link into `private/`" in " ".join(out.split())
    assert not list(folder.glob("*.tar.gz"))


def test_pack_says_when_it_checked_in_full_mode(folder, capsys, monkeypatch):
    # Docker itself cannot run here: the full-mode run is replaced by a recorded quick one, to test what `pack`
    # says and passes on.
    from broadbox.check import run_check

    calls = []

    def fake(target, *, mode, backend, **kw):
        calls.append((mode, backend))
        return run_check(target, mode="quick", backend="inline")

    monkeypatch.setattr("broadbox.check.docker_available", lambda: True)
    monkeypatch.setattr("broadbox.check.run_check", fake)
    assert cli.main(["pack", str(folder)]) == 0
    assert capsys.readouterr().out.startswith("Checking in full mode (Docker is available).")
    assert calls == [("full", "docker")]


# --- found by an adversarial review ---------------------------------------------------------------------------

def test_a_copy_of_a_private_file_is_refused_whatever_its_line_endings_or_trailing_spaces(folder):
    from broadbox.pack import content_digest

    hidden = (folder / "private" / "HIDDEN.md").read_bytes()
    (folder / "notes").mkdir()
    for name, data in (("crlf.md", hidden.replace(b"\n", b"\r\n")),
                       ("spaces.md", hidden.replace(b"\n", b"  \t\n") + b"\n\n"),
                       ("bom.md", b"\xef\xbb\xbf" + hidden)):
        target = folder / "notes" / name
        target.write_bytes(data)
        assert data != hidden and content_digest(data) == content_digest(hidden)
        with pytest.raises(PackError, match=f"`notes/{name}` is a copy of `private/HIDDEN.md`"):
            collect(folder)
        target.unlink()
    collect(folder)                                    # with the copies gone the sandbox packs again
    # Content too short to tell a copy from a coincidence is no copy: two files may both hold an empty object.
    (folder / "private" / "variants.json").write_text("{}\n")
    (folder / "empty.json").write_text("{}")
    assert content_digest(b"{}\n") is None
    public, private = collect(folder)
    assert "empty.json" in [rel for rel, _ in public] and "private/variants.json" in [rel for rel, _ in private]


def test_the_recorded_table_saved_with_windows_line_endings_is_a_copy(tmp_path):
    target = tmp_path / "sandbox"
    shutil.copytree(REPO / "examples" / "recorded-measurements", target, ignore=IGNORE)
    (target / "notes").mkdir()
    (target / "notes" / "table.csv").write_bytes(
        (target / "private" / "viability.csv").read_bytes().replace(b"\n", b"\r\n"))
    with pytest.raises(PackError, match="`notes/table.csv` is a copy of `private/viability.csv`"):
        write_archives(target, "drug-response-replay")
    assert not list(target.glob("*.tar.gz"))


def test_a_private_folder_in_another_case_is_private_and_never_public(folder):
    os.rename(folder / "private", folder / "Private")
    public, private = collect(folder)
    assert not [rel for rel, _ in public if rel.lower().startswith("private")]
    assert [rel for rel, _ in private] == ["private/HIDDEN.md", "private/reference.json", "private/world.json"]
    packed = write_archives(folder, "nutrient-effects")
    assert names(packed.private.path) == ["private/HIDDEN.md", "private/reference.json", "private/world.json"]
    assert not [n for n in names(packed.public.path) if n.lower().startswith("private")]
    # A link into it is refused like a link into `private/`.
    os.symlink(folder / "Private" / "world.json", folder / "world.json")
    with pytest.raises(PackError, match="so the public archive would carry a private file"):
        collect(folder)


def test_a_run_folder_is_left_out_under_any_name(folder):
    from broadbox.server import open_run

    box = open_run(folder, run_dir=folder / "trial-runs" / "r1", backend="inline")
    box.write_notebook({"entry": "x"})
    box.shutdown()
    assert (folder / "trial-runs" / "r1" / "host" / "box.sqlite").is_file()
    public, private = collect(folder)
    assert not [rel for rel, _ in public + private if "trial-runs" in rel]
    packed = write_archives(folder, "nutrient-effects")
    assert not [n for n in names(packed.public.path) if "trial-runs" in n or "hidden" in n.lower()]


# --- found by the usability trials -------------------------------------------------------------------------------

def test_pack_asks_for_the_scientists_yes_before_the_private_archive_is_uploaded(tmp_path, capsys, monkeypatch):
    # Two trials: the scientist's strongest objection was that nobody had asked whether BroadBox may receive
    # the private archive (unpublished data, an unpublished model).
    from broadbox.commands.pack import data_files

    monkeypatch.setattr("broadbox.check.docker_available", lambda: False)
    asked = "who permitted sharing the data with BroadBox"
    consent = ("The private archive holds the hidden data, and it goes to BroadBox's core team with the "
               "submission. Do not upload until the scientist has said yes to that")

    def packed(source, name):
        target = tmp_path / name
        shutil.copytree(source, target, ignore=IGNORE)
        code = cli.main(["pack", str(target), "--out", str(tmp_path / f"out-{name}")])
        out = capsys.readouterr().out
        assert code == 0, out[-800:]
        return out[out.index("\nPacked\n"):]

    # Recorded measurements: the table is data, and the name on the form is the scientist's to give.
    recorded = packed(REPO / "examples" / "recorded-measurements", "recorded")
    flat = " ".join(recorded.split())
    assert consent + "; the name on the \"who permitted sharing\" line is the scientist's to give." in flat
    assert recorded.index("Before you upload") < recorded.index("Lines to paste into the form")
    import re

    said = flat[flat.index("The private archive holds"):flat.index("Lines to paste")].strip()
    assert len(re.findall(r"\.(?:\s|$)", said)) == 2                    # two sentences, no more
    form = recorded[recorded.index("Lines to paste into the form"):]
    assert f"The scientist adds on the form: {asked}; on a resubmission, one line on what changed and why; any " \
           "AI company whose models should not run this sandbox." in form
    # The plain line stands under the status; the lines for the form hold the status alone.
    assert ("In plain words: nothing found blocks submission, and the checks raised no question for you. After you "
            "submit, BroadBox repeats these checks itself, which needs nothing from you.") \
        in " ".join(recorded[:recorded.index("Lines to paste into the form")].split())
    assert "In plain words" not in form
    # An invented enzyme whose private upload is the hidden notes only: the scientist is still asked for a yes,
    # and no name is asked for.
    enzyme = packed(REPO / "tests" / "check" / "fixtures" / "enzyme-inhibitor", "enzyme")
    assert consent + "." in " ".join(enzyme.split()) and "the scientist's to give" not in enzyme
    assert asked not in enzyme and "The scientist adds on the form: on a resubmission" in enzyme
    assert " ".join(enzyme.split()).endswith(
        "What to do now: nothing has been sent. Once the scientist has said yes to sharing the private archive, "
        "upload the two archives as they are with the submission form, and paste the lines under \"Lines to paste into the form\" into it. Until then, do not upload. The form does not exist yet; its "
        "link will be in `SETUP.md`.")
    assert data_files(["private/HIDDEN.md", "private/variants.json"]) == []
    assert data_files(["private/HIDDEN.md", "private/model.pkl"]) == ["private/model.pkl"]


def test_a_sandbox_with_no_private_folder_is_asked_nothing_about_a_private_archive(tmp_path):
    from types import SimpleNamespace

    from broadbox.commands.pack import form_lines
    from broadbox.pack import Archive, Packed

    report = {"readiness": {"status": "Ready", "flags": 0, "flags_without_note": 0, "hard_failures": 0,
                            "defaults_without_decision": 0, "plain": None},
              "backend": "inline", "mode": "quick", "sandbox": {"name": "x"}, "check_version": "0.1.0",
              "policy": {"version": "1.0", "profile": "hackathon"}, "counts": {"error": 0}}
    packed = Packed("x", Archive(tmp_path / "x.public.tar.gz", "sha256:0", ["sandbox.json"], 10), None)
    text = "\n".join(form_lines(SimpleNamespace(report=report), packed))
    assert "Before you upload" not in text and "who permitted sharing" not in text
    assert "What to do now: nothing has been sent. Upload the archive as it is with the submission form" in text


# --- found by the creator trials of 2026-11-20 ----------------------------------------------------------------

def closing_of(tmp_path, status, *, flags_without_note=0, error=0, private=True, requested=0):
    """`pack`'s lines for the form on a made-up report: the closing line flattened, and the whole text.
    `requested` hard failures each have an exception request."""
    from types import SimpleNamespace

    from broadbox.commands.pack import form_lines
    from broadbox.pack import Archive, Packed

    report = {"readiness": {"status": status, "flags": flags_without_note, "flags_without_note": flags_without_note,
                            "hard_failures": requested, "hard_failures_with_request": requested,
                            "hard_failures_without_request": 0, "defaults_without_decision": 0, "plain": None},
              "backend": "inline", "mode": "quick", "sandbox": {"name": "x"}, "check_version": "0.1.0",
              "policy": {"version": "1.0", "profile": "hackathon"}, "counts": {"error": error}}
    hidden = Archive(tmp_path / "x.private.tar.gz", "sha256:1", ["private/HIDDEN.md", "private/data.csv"], 10)
    packed = Packed("x", Archive(tmp_path / "x.public.tar.gz", "sha256:0", ["sandbox.json"], 10),
                    hidden if private else None)
    text = "\n".join(form_lines(SimpleNamespace(report=report), packed))
    return " ".join(text[text.index("What to do now:"):].split()), text


def test_pack_never_says_upload_while_the_sandbox_is_not_ready(tmp_path):
    # The organoid trial: `pack` printed "Not ready for review" and "Do not upload until the scientist has said
    # yes", then ended with "What to do now: upload the two archives as they are".
    closing, text = closing_of(tmp_path, "Not ready for review: 1 flag without a note.", flags_without_note=1)
    assert closing == ("What to do now: do not upload these archives. First resolve what the status above names: for "
                       "each flag without a note in part 2 of the report, draft a note, show it to the scientist, then "
                       "change the sandbox or record the note they confirmed. Then run `broadbox pack` again, and "
                       "upload only when its status starts with \"Ready for review\" or \"Waiting for the core "
                       "team\".")
    assert "Before you upload" in text and text.index("Before you upload") < text.index("What to do now:")
    # Not ready only because a test failed inside BroadBox: the report goes to BroadBox, the archives wait.
    closing, text = closing_of(tmp_path, "Not ready for review: 1 test failed inside BroadBox itself (A5). That is "
                                         "BroadBox's to fix, and nothing in the sandbox causes it. Send "
                                         "`.broadbox/check-report.json` to BroadBox.", error=1)
    assert closing == ("What to do now: do not upload these archives. First resolve what the status above names: "
                       "send `.broadbox/check-report.json` to BroadBox, because a test failed inside BroadBox itself. "
                       "Then run `broadbox pack` again, and upload only when its status starts with \"Ready for "
                       "review\" or \"Waiting for the core team\".")
    assert "A test failed inside BroadBox itself (see the report above). The archives were written all the same." \
        in text and "with them" not in text


def test_pack_says_to_upload_only_after_the_scientists_yes_when_the_sandbox_is_ready(tmp_path):
    from broadbox.spec.ready import ONCE_FULL

    for status in (ONCE_FULL, "Ready for review: 0 hard failures; 0 flags; 0 defaults taken without a decision."):
        closing, text = closing_of(tmp_path, status)
        assert closing == ("What to do now: nothing has been sent. Once the scientist has said yes to sharing the "
                           "private archive, upload the two archives as they are with the submission form, and paste the lines under \"Lines to paste into the form\" into it. Until then, do not upload. "
                           "The form does not exist yet; its link will be in `SETUP.md`.")
        assert "Before you upload" in text
    closing, text = closing_of(tmp_path, ONCE_FULL, private=False)
    assert closing == ("What to do now: nothing has been sent. Upload the archive as it is with the submission form, and paste the lines under \"Lines to paste into the form\" into it. The form does not "
                       "exist yet; its link will be in `SETUP.md`.")
    assert "Before you upload" not in text


# --- exception requests on hard failures (2026-11-20) ---------------------------------------------------------

def test_pack_says_to_upload_as_usual_when_every_hard_failure_has_an_exception_request(tmp_path):
    from broadbox.spec.ready import WAITING

    status = (f"{WAITING}: 1 hard failure with an exception request; 0 flags; 0 defaults taken without a "
              "decision.")
    closing, text = closing_of(tmp_path, status, requested=1)
    assert closing == ("What to do now: nothing has been sent. Once the scientist has said yes to sharing the private "
                       "archive, upload the two archives as they are with the submission form, as usual, and paste "
                       "the lines under \"Lines to paste into the form\" into it. Until then, do not upload. The core "
                       "team decides on the exception request before it reviews the sandbox. The form does not exist "
                       "yet; its link will be in `SETUP.md`.")
    assert "Before you upload" in text and f"  Status: {status}" in text
    assert ("Problems that block submission (hard failures): 1, with a request for an exception. Questions for you "
            "(flags): 0.") in " ".join(text.split())
    closing, text = closing_of(tmp_path, status.replace("1 hard failure with an exception request",
                                                        "2 hard failures, both with exception requests"),
                               requested=2, private=False)
    assert closing == ("What to do now: nothing has been sent. Upload the archive as it is with the submission form, "
                       "as usual, and paste the lines under \"Lines to paste into the form\" into it. The core team "
                       "decides on each exception request before it reviews the sandbox. The form does not exist "
                       "yet; its link will be in `SETUP.md`.")


def _request(folder, note) -> None:
    """Add the exception request, and a note on the fixture's one flag (E10) so that only the request decides."""
    import json

    notes = [note, {"test": "E10", "variant": None, "note": "The nutrients are letters; no word names the rule."}]
    data = (folder / "sandbox.json").read_text()
    (folder / "sandbox.json").write_text(data.rstrip()[:-1].rstrip() + ',\n  "check_notes": '
                                         + json.dumps(notes) + "\n}\n")


def test_pack_writes_the_archives_when_every_hard_failure_has_an_exception_request(folder, capsys, monkeypatch):
    # `check` is code that reasons over nothing: a sound sandbox outside what it foresaw is submitted with a
    # request the scientist confirmed, and the core team decides. `check` itself still exits with 1.
    from broadbox.check import run_check

    monkeypatch.setattr("broadbox.check.docker_available", lambda: False)
    (folder / "SPECIFICATION.md").write_text((folder / "SPECIFICATION.md").read_text().replace("Budget: 8",
                                                                                               "Budget: 9"))
    _request(folder, {"test": "H1", "variant": None, "note": "The scientist wants 9 written and 8 run."})
    code = cli.main(["pack", str(folder), "--out", str(folder.parent / "out")])
    out = capsys.readouterr().out
    assert code == 0, out[-1500:]
    assert (folder.parent / "out" / "nutrient-effects.public.tar.gz").is_file()
    assert (folder.parent / "out" / "nutrient-effects.private.tar.gz").is_file()
    tail = " ".join(out[out.index("\nPacked\n"):].split())
    assert ("Status: Waiting for the core team: 1 hard failure with an exception request; 1 flag, with a note; 0 "
            "defaults taken without a decision.") in tail
    assert "The core team decides on the exception request before it reviews the sandbox." in tail
    assert "Do not upload until the scientist has said yes to that" in tail      # consent is unchanged
    assert run_check(folder, write=False).exit_code == 1


def test_pack_refuses_while_one_hard_failure_has_no_exception_request(folder, capsys, monkeypatch):
    monkeypatch.setattr("broadbox.check.docker_available", lambda: False)
    (folder / "SPECIFICATION.md").write_text((folder / "SPECIFICATION.md").read_text().replace("Budget: 8",
                                                                                               "Budget: 9"))
    os.symlink(folder / "private" / "world.json", folder / "world.json")          # an E3 hard failure
    _request(folder, {"test": "H1", "variant": None, "note": "The scientist wants 9 written and 8 run."})
    code = cli.main(["pack", str(folder)])
    out = " ".join(capsys.readouterr().out.split())
    assert code == 1 and "Not packed: 1 hard failure without an exception request." in out
    assert not list(folder.glob("*.tar.gz"))


def test_an_exception_request_never_lets_a_private_file_into_the_public_archive(folder, capsys, monkeypatch):
    # `pack`'s own refusals have no exception: a request on E3 lets `check` pass, and `write_archives` still stops.
    monkeypatch.setattr("broadbox.check.docker_available", lambda: False)
    os.symlink(folder / "private" / "world.json", folder / "world.json")
    _request(folder, {"test": "E3", "variant": None, "note": "We think this is fine."})
    code = cli.main(["pack", str(folder)])
    captured = capsys.readouterr()
    assert code == 1 and "is a link to `private/world.json`" in captured.err
    assert not list(folder.glob("*.tar.gz"))


# --- the third round of creator trials (2026-11-20): `local/` --------------------------------------------------

def put_local(folder: Path) -> None:
    """Trial 8's files that must stay on the scientist's computer: the key to real names and the raw export."""
    (folder / "local").mkdir()
    (folder / "local" / "carbon_codes.json").write_text('{"glucose": "Carbon source 07"}\n')
    (folder / "local" / "raw").mkdir()
    (folder / "local" / "raw" / "screen_export.csv").write_text("carbon_source,rep1\nglucose,0.41\n")


def test_local_goes_into_neither_archive(folder):
    put_local(folder)
    public, private = collect(folder)
    assert not [rel for rel, _ in public + private if "local" in rel.split("/")[0].lower()]
    packed = write_archives(folder, "nutrient-effects")
    for archive in (packed.public, packed.private):
        assert not [n for n in names(archive.path) if n.lower().startswith("local")]
    assert packed.local == ["local/carbon_codes.json", "local/raw/screen_export.csv"]
    # The rest of the sandbox is packed as before.
    assert "sandbox.py" in names(packed.public.path) and "private/HIDDEN.md" in names(packed.private.path)


def test_local_in_another_case_is_local_too(folder):
    put_local(folder)
    os.rename(folder / "local", folder / "Local")
    public, private = collect(folder)
    assert not [rel for rel, _ in public + private if rel.lower().startswith("local")]


def test_a_link_into_local_is_refused_from_public_and_from_private(folder):
    put_local(folder)
    os.symlink(folder / "local" / "carbon_codes.json", folder / "codes.json")
    with pytest.raises(PackError, match=r"`codes.json` is a link into `local/`, which stays on this computer"):
        collect(folder)
    os.remove(folder / "codes.json")
    os.symlink(folder / "local" / "raw" / "screen_export.csv", folder / "private" / "export.csv")
    with pytest.raises(PackError, match=r"`private/export.csv` is a link into `local/`"):
        collect(folder)


def test_pack_says_that_local_stayed_on_this_computer(folder, capsys, monkeypatch):
    monkeypatch.setattr("broadbox.check.docker_available", lambda: False)
    put_local(folder)
    cli.main(["pack", str(folder)])
    out = capsys.readouterr().out
    tail = out[out.index("\nPacked\n"):]
    assert "  Kept on this computer: local/ (2 files), in neither archive.\n" in tail
    assert not [n for n in names(folder / "nutrient-effects.public.tar.gz") if n.startswith("local")]


def test_the_sandbox_image_leaves_local_out(folder, tmp_path):
    from broadbox.runtime import docker

    put_local(folder)
    wheel = tmp_path / "broadbox-0.1.0-py3-none-any.whl"
    wheel.write_bytes(b"not a real wheel")
    context = docker.prepare_context(folder, wheel, tmp_path / "context")
    assert (context / "sandbox" / "sandbox.py").is_file()
    assert not (context / "sandbox" / "local").exists() and not (context / "sandbox" / "private").exists()
    # The image's tag follows the code it copies, so a file in `local/` does not change it.
    tag = docker.image_tag(folder)
    (folder / "local" / "more.txt").write_text("x")
    assert docker.image_tag(folder) == tag
