"""`broadbox check` (contract 13): runs every test on a sandbox folder and builds the report.

    from broadbox.check import run_check
    result = run_check("sandboxes/my-sandbox")      # quick mode, in this process
    print(result.text); result.exit_code

Quick mode imports the creator's functions and runs the real box server in this process. Full mode runs the
same tests through the sandbox worker: in the sandbox's image with Docker, or, for BroadBox's maintainers, as a
local worker process with no container.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import time
import traceback
from dataclasses import dataclass
from pathlib import Path

from broadbox import __version__
from broadbox.config import digest, read_sandbox
from broadbox.runtime import Fault
from broadbox.text import tool_definitions

from . import drafts, functional, leak, notes, semantic, static
from .context import Run, VariantRun
from .outcome import ERROR, HARD_FAILURE, NOT_RUN, Recorder
from .policy import Policy, load_policy
from .report import build_report, render_text
from .sheet import review_sheets

QUICK, FULL = "quick", "full"
BACKENDS = {"inline": "in this process", "worker": "worker process, no container", "docker": "Docker"}
FULL_ONLY_REASON = "this test runs only in full mode (`broadbox check --full`, which needs Docker)"
NO_CONTAINER_REASON = "this run uses a worker process with no container, so there is no image to build"


@dataclass
class CheckResult:
    report: dict
    text: str
    exit_code: int
    folder: Path
    report_path: Path | None = None

    @property
    def counts(self) -> dict:
        return self.report["counts"]

    @property
    def readiness(self) -> dict:
        return self.report["readiness"]


def docker_available() -> bool:
    """Docker is installed and its daemon answers."""
    if shutil.which("docker") is None:
        return False
    try:
        return subprocess.run(["docker", "info"], capture_output=True, timeout=30).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _guard(run: Run, vr: VariantRun | None, tests, fn, *args) -> None:
    """Run one group of tests. A failure of `check` itself is an `error` for each test of the group that has
    no finding yet, never an exception and never a creator's failure."""
    try:
        fn(*args)
    except Exception as e:  # noqa: BLE001
        detail = traceback.format_exc()
        run.faults.add(f"check itself, in {fn.__name__}", Fault("exception", detail, "check"))
        where = run.where(vr) if vr is not None else {}
        for test in tests:
            if not run.rec.for_test(test, vr.name if vr is not None else None):
                run.rec.error(test, f"`check` itself failed while running this test ({type(e).__name__} in "
                              f"`{fn.__name__}`).", **where)


def _git(folder: Path) -> tuple[str | None, bool | None]:
    if shutil.which("git") is None:
        return None, None
    try:
        commit = subprocess.run(["git", "-C", str(folder), "rev-parse", "HEAD"], capture_output=True, text=True,
                                timeout=10)
        if commit.returncode != 0:
            return None, None
        status = subprocess.run(["git", "-C", str(folder), "status", "--porcelain", "--", "."],
                                capture_output=True, text=True, timeout=10)
        return commit.stdout.strip(), bool(status.stdout.strip()) if status.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired):
        return None, None


# --- full mode with Docker: the image (test A1) ---------------------------------------------------------------

def build_image(run: Run) -> bool:
    """Build the sandbox's image, record its digest, and start it once with no network (test A1)."""
    from broadbox.runtime import docker

    rec = run.rec
    source = Path(__file__).resolve().parents[3]
    wheels = run.scratch("wheel")
    wheel = None
    if (source / "pyproject.toml").is_file() and shutil.which("uv"):
        built = subprocess.run(["uv", "build", "--wheel", "--out-dir", str(wheels)], cwd=source,
                               capture_output=True, text=True)
        found = sorted(wheels.glob("broadbox-*.whl")) if built.returncode == 0 else []
        wheel = found[-1] if found else None
    if wheel is None:
        rec.error("A1", "The `broadbox` package could not be built into a wheel for the sandbox's image (it needs "
                  "`uv` and BroadBox's source folder).")
        return False
    context = docker.prepare_context(run.folder, wheel, run.scratch("context"))
    tag = docker.image_tag(run.folder)
    out = subprocess.run(docker.build_command(context, tag), capture_output=True, text=True)
    if out.returncode != 0:
        tail = docker.build_failure((out.stdout or "") + "\n" + (out.stderr or ""))
        rec.fail("A1", f"The sandbox's image did not build. Docker said: {tail}",
                 "Correct `requirements.txt`: it lists the packages the sandbox's code imports, one per line, "
                 "each installable with no network access at run time.", where="requirements.txt")
        return False
    inspect = subprocess.run(["docker", "image", "inspect", "--format", "{{.Id}}", tag], capture_output=True,
                             text=True)
    digest = inspect.stdout.strip() or None
    started = subprocess.run(docker.probe_command(tag, docker.container_name(run.folder, "probe")),
                             capture_output=True, text=True, timeout=120)
    try:
        found = json.loads(started.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        found = None
    if started.returncode != 0 or not isinstance(found, dict):
        tail = " ".join((started.stderr or started.stdout).strip().splitlines()[-3:])[:400]
        rec.error("A1", f"The sandbox's image built, and a container started from it with no network did not run "
                  f"BroadBox's start-up probe. Docker's last lines: {tail}")
        return False
    if not docker.probe_has_no_network(found):
        rec.error("A1", "A container started from the sandbox's image with `--network none` could still reach the "
                  f"network ({found}).", measured=found)
        return False
    run.image_tag = tag
    run.image_context = str(context)
    run.image_digest = digest
    rec.passed("A1", measured={"interfaces": found["interfaces"], "connection": found["connection"]})
    return True


# --- one variant ------------------------------------------------------------------------------------------------

def _public_of(vr: VariantRun) -> dict:
    if vr.worlds:
        return vr.worlds[0].world.public
    return dict(vr.variant.public_lists or {})


def _possible_requests(vr: VariantRun) -> None:
    """For a recorded table: how many measured conditions the agent may ask for, and how many are refused
    because they name a held-out case."""
    rt = vr.rt
    if rt is None or rt.kit is None or not vr.worlds:
        return
    matcher = rt.matcher(vr.worlds[0].world)
    kit = rt.kit
    refused = sum(1 for key in kit.cells
                  if matcher.match({c: kit.typed(c, t) for c, t in zip(kit.key_columns, key)}))
    vr.facts["refused_requests"] = refused
    vr.facts["possible_requests"] = len(kit.cells) - refused


def _digests(run: Run, vr: VariantRun) -> None:
    """F4: what a resubmitted version is compared by."""
    v = vr.variant
    request = vr.rt.request_schema() if vr.rt is not None else v.experiment.request_schema
    vr.digests = {
        "effective_config": v.config_digest,
        "instructions": vr.opening.instructions_digest if vr.opening is not None else None,
        "tools": digest(tool_definitions(v, request)),
        "public_description": digest(_public_of(vr)) if vr.worlds else None,
    }
    run.rec.info("F4", "Digests recorded: effective configuration, instructions_digest, tool text, public "
                 "description" + (", image" if run.image_digest else "") + ", and the hidden state of each "
                 "check world.", measured={k: v for k, v in vr.digests.items()}, **run.where(vr))


def check_variant(run: Run, vr: VariantRun, human: list) -> None:
    where = run.where(vr)
    _guard(run, vr, ("B8", "B10", "E16", "E17"), static.declaration_tests, run, vr)
    _guard(run, vr, ("B5",), static.example_size, run, vr)
    _guard(run, vr, ("A13",), static.random_sources, run, vr)
    public = _public_of(vr)
    try:
        vr.opening = leak.compose(run, vr, public)
    except Exception:  # noqa: BLE001 - reported by the tests that read the message
        run.faults.add("check itself, composing the opening message",
                       Fault("exception", traceback.format_exc(), "check"))
        vr.opening = None
    _guard(run, vr, ("B6", "F1", "F2", "F3", "E10"), static.text_tests, run, vr, public, vr.opening, None)
    _guard(run, vr, ("F4",), _digests, run, vr)
    if vr.rt is None or vr.blocked or not vr.worlds:
        return
    _guard(run, vr, ("B1",), functional.examples_pass, run, vr)
    _guard(run, vr, ("A3", "A7", "A8", "A10", "H2"), functional.oracle_tests, run, vr)
    if vr.facts.get("timed_out"):
        vr.blocked = "an experiment ran past its time limit, and every later test would wait for it again (see A3)"
        return
    _guard(run, vr, ("A4",), functional.repeatability, run, vr)
    _guard(run, vr, ("A5",), functional.repeats, run, vr)
    _guard(run, vr, ("A6",), functional.charging, run, vr)
    _guard(run, vr, ("B2",), functional.near_miss_test, run, vr)
    _guard(run, vr, ("B4", "C7", "E12", "G3"), functional.pipeline, run, vr)
    _guard(run, vr, (), semantic.first_answer, run, vr)
    _guard(run, vr, ("D1",), functional.strategies, run, vr)
    _guard(run, vr, ("C1", "C2", "C3", "C4", "C5", "C8", "C9", "C10", "C11", "C12", "D2", "D3", "D4", "D5", "D6",
                     "D7"), semantic.run_semantic, run, vr, human)
    _guard(run, vr, ("E5", "E6"), functional.held_out, run, vr)
    _guard(run, vr, ("E7",), functional.spelling_variants, run, vr)
    token = leak.new_token()
    _guard(run, vr, ("E2",), functional.crash_paths, run, vr, token)

    def surface():
        for cw in vr.worlds:
            vr.surface.extend(leak.build_surface(run, vr, cw, token))

    _guard(run, vr, ("E1",), surface)
    if not run.rec.for_test("E1", vr.name):
        _guard(run, vr, ("E1",), leak.planted_token, run, vr, token)
    _guard(run, vr, ("E3",), leak.never_shown, run, vr)
    _guard(run, vr, ("E10",), leak.giveaway_words, run, vr)
    if run.mode == FULL:
        _guard(run, vr, ("E15",), leak.container_contents, run, vr)
    del where


# --- every test gets one status ----------------------------------------------------------------------------------

def _fill(run: Run) -> None:
    """Give every test of the policy at least one finding for every variant: `not_run` for a test this version
    does not build, `skipped` with its reason for one that could not run."""
    rec, policy = run.rec, run.policy
    targets = run.variants or [None]
    config_broken = run.sandbox is None or run.config_broken
    for test_id, entry in policy.tests.items():
        if not entry.built:
            rec._add(test_id, NOT_RUN, reason="this test is not run in this version of BroadBox")
            continue
        sandbox_level = bool([f for f in rec.findings if f.test == test_id and f.variant is None])
        for vr in targets:
            name = vr.name if vr is not None else None
            if [f for f in rec.findings if f.test == test_id and f.variant == name and name is not None]:
                continue
            if sandbox_level:
                continue
            where = run.where(vr) if vr is not None else {}
            if run.mode not in entry.modes and run.mode == QUICK:
                rec.skipped(test_id, FULL_ONLY_REASON, **where)
            elif test_id == "A1" and run.backend != "docker":
                rec.skipped(test_id, NO_CONTAINER_REASON, **where)
            elif config_broken:
                rec.skipped(test_id, "the configuration does not load (see H5)", **where)
            elif vr is not None and vr.blocked:
                rec.skipped(test_id, vr.blocked, **where)
            elif test_id == "A1":
                rec.passed(test_id, **where)
            else:
                rec.skipped(test_id, "an earlier test failed, so this one did not run", **where)


def run_check(folder=".", *, mode: str = QUICK, backend: str | None = None, policy: Policy | None = None,
              write: bool = True) -> CheckResult:
    """Check the sandbox in `folder` and return the report.

    - `mode`: `quick` or `full`.
    - `backend`: how creator code is reached: `inline` (quick mode), `docker` (full mode) or `worker` (full
      mode's test set through a local worker process with no container; for BroadBox's maintainers).
    - `write`: write the report into `.broadbox/`, the drafts and the `measured` values of notes. With `False`
      nothing in the folder is written.
    """
    folder = Path(folder).resolve()
    policy = policy or load_policy()
    backend = backend or ("inline" if mode == QUICK else "docker")
    started = time.time()
    run = Run(folder=folder, policy=policy, mode=mode, backend=backend, rec=Recorder(policy))
    unused_notes: list = []
    read = None
    try:
        if not (folder / "sandbox.json").is_file():
            run.rec.fail("H5", f"There is no `sandbox.json` in `{folder.name}/`.",
                         "Run `broadbox check` from the sandbox's own folder, or name the folder: "
                         "`broadbox check sandboxes/<your-sandbox-name>`.", where="sandbox.json")
        else:
            if write:
                run.drafts += drafts.draft_report_schema(folder)
            read = read_sandbox(folder)
            problems = list(read.problems)
            run.pending_budget = static.pending_budget(run, read)
            if run.pending_budget is not None:
                # No `budget` in the settings and a Budget line that says `not sure` or is not answered yet: one
                # finding names the number to write.
                problems = [p for p in problems if not (p.kind == "missing_entry" and str(p.path) == "budget")]
                static.pending_budget_finding(run, run.pending_budget)
            static.config_problems(run, problems)
            run.sandbox = read.sandbox
            static.private_folder_name(run)
            static.local_folder_uses(run)
        loads = read is not None and run.sandbox is not None and not read.problems
        if run.sandbox is not None and not loads:
            # A configuration with problems is only half read: an entry the reader dropped has no value. The
            # tests that need the configuration wait until it loads; the specification's own lines can still be
            # checked for completeness.
            run.several_tasks = len(run.sandbox.tasks) > 1
            run.several_variants = len(run.sandbox.variants) > 1
            try:
                static.specification(run)
            except Exception:  # noqa: BLE001 - the agreement half cannot run on a half-read configuration
                run.rec.findings = [f for f in run.rec.findings if f.test not in ("H1", "H3")]
            run.config_broken = True
        if loads:
            sandbox = run.sandbox
            run.several_tasks = len(sandbox.tasks) > 1
            run.several_variants = len(sandbox.variants) > 1
            if backend == "docker":
                _guard(run, None, ("A1",), build_image, run)
            image_ok = backend != "docker" or run.image_tag is not None
            for task in sandbox.tasks:
                for variant in task.variants:
                    if not image_ok:
                        vr = VariantRun(task=task.name, name=variant.name, variant=variant)
                        vr.examples = functional.Examples.read(folder, variant.name)
                        vr.blocked = "the sandbox's image did not build (see A1)"
                    else:
                        vr = functional.open_variant(run, task.name, variant, read.problems)
                    run.variants.append(vr)
                    if vr.rt is not None and not vr.blocked:
                        _guard(run, vr, ("A2",), functional.build_worlds, run, vr)
                        _guard(run, vr, (), _possible_requests, vr)
            _guard(run, None, ("G4",), static.external_problems, run)
            _guard(run, None, ("H1", "H3"), static.specification, run)
            _guard(run, None, (), drafts.draft_instructions, run, write)
            if write:
                _guard(run, None, (), drafts.draft_submissions, run)
            for vr in run.variants:
                vr.examples = functional.Examples.read(folder, vr.name)
                vr.facts["example_is_draft"] = drafts.is_submission_draft(run, vr)
            human = semantic.read_human_baselines(run)
            for vr in run.variants:
                check_variant(run, vr, human)
            if write:
                _guard(run, None, (), drafts.write_agent_view, run)
            if not any(f.test == "H5" for f in run.rec.findings):
                run.rec.passed("H5")
            if not any(f.test == "H4" for f in run.rec.findings):
                if run.several_variants:
                    run.rec.passed("H4")
                else:
                    run.rec.skipped("H4", "the sandbox has no variants")
            unused_notes = notes.attach(run, write=write)
        _fill(run)
        sheets = review_sheets(run) if run.variants else {}
        commit, dirty = _git(folder)
        report = build_report(run, sheets, commit=commit, dirty=dirty, unused_notes=unused_notes,
                              seconds=time.time() - started, version=__version__)
        text = render_text(run, report, sheets)
        statuses = {f.status for f in run.rec.findings}
        # A hard failure with an exception request still exits with 1: only the core team can accept the request.
        exit_code = 1 if HARD_FAILURE in statuses else 2 if ERROR in statuses else 0
        result = CheckResult(report=report, text=text, exit_code=exit_code, folder=folder)
        if write:
            out = folder / ".broadbox"
            try:
                out.mkdir(exist_ok=True)
                result.report_path = out / "check-report.json"
                result.report_path.write_text(canonical_json_pretty(report), encoding="utf-8")
                (out / "check-report.txt").write_text(text + "\n", encoding="utf-8")
                faults = out / "check-faults.log"
                if run.faults.entries:
                    faults.write_text(run.faults.text(), encoding="utf-8")
                elif faults.exists():
                    faults.unlink()
            except OSError:
                result.report_path = None
        return result
    finally:
        run.close()


def canonical_json_pretty(value) -> str:
    import json

    return json.dumps(value, indent=1, ensure_ascii=False) + "\n"
