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

from . import drafts, functional, leak, notes, programs, semantic, static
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
    no finding yet, never an exception and never a creator's failure. Its time goes into `run.timings`."""
    started = time.perf_counter()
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
    finally:
        run.timings.append([vr.name if vr is not None else None, list(tests), fn.__name__,
                            round(time.perf_counter() - started, 3)])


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


def build_executor_image(run: Run) -> bool:
    """Build BroadBox's executor image (8.7), in which full mode runs every program answer with the `docker`
    executor. It holds none of the sandbox's code, so a build that fails is BroadBox's problem: an `error` on
    B11."""
    from broadbox.executor import docker as executor_docker
    from broadbox.runtime import docker

    context = executor_docker.prepare_context(run.scratch("executor-context"))
    tag = executor_docker.image_tag()
    out = subprocess.run(executor_docker.build_command(context, tag), capture_output=True, text=True)
    if out.returncode != 0:
        tail = docker.build_failure((out.stdout or "") + "\n" + (out.stderr or ""))
        run.rec.error("B11", f"BroadBox's executor image, in which a program answer runs, did not build. Docker "
                      f"said: {tail}")
        return False
    run.executor_image = tag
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
    _guard(run, vr, ("B8", "B10", "E16", "E17", "A15"), static.declaration_tests, run, vr)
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
    token = leak.new_token()

    def surface():
        for cw in vr.worlds:
            vr.surface.extend(leak.build_surface(run, vr, cw, token))

    def planted():
        if not run.rec.for_test("E1", vr.name):
            leak.planted_token(run, vr, token)

    semantic_tests = ("C1", "C2", "C3", "C4", "C5", "C8", "C9", "C10", "C11", "C12", "D2", "D3", "D5", "D6", "D7")
    # The stages that call the sandbox's code, in order: (name, tests it records, function, arguments, stages
    # whose results it reads). `--only` runs the stages of the named tests and what they read (2026-11-25).
    stages = [
        ("examples", ("B1",), functional.examples_pass, (run, vr), ()),
        ("oracle", ("A3", "A7", "A8", "A10", "H2"), functional.oracle_tests, (run, vr), ()),
        ("repeatability", ("A4",), functional.repeatability, (run, vr), ("oracle",)),
        ("repeats", ("A5",), functional.repeats, (run, vr), ()),
        ("charging", ("A6",), functional.charging, (run, vr), ()),
        ("near_miss", ("B2",), functional.near_miss_test, (run, vr), ()),
        ("pipeline", ("B4", "C7", "E12", "G3"), functional.pipeline, (run, vr), ()),
        ("programs", ("B11",), programs.program_tests, (run, vr), ()),
        ("first_answer", (), semantic.first_answer, (run, vr), ()),
        ("strategies", ("D1",), functional.strategies, (run, vr), ("first_answer",)),
        ("semantic", semantic_tests, semantic.run_semantic, (run, vr, human),
         ("first_answer", "strategies", "repeatability")),
        ("held_out", ("E5", "E6"), functional.held_out, (run, vr), ()),
        ("spelling", ("E7",), functional.spelling_variants, (run, vr), ()),
        ("secret_cases", ("E8",), functional.secret_cases, (run, vr), ()),
        ("crash_paths", ("E2",), functional.crash_paths, (run, vr, token), ()),
        ("surface", ("E1",), surface, (), ("crash_paths", "held_out", "spelling")),
        ("planted_token", ("E1",), planted, (), ("surface",)),
        ("never_shown", ("E3",), leak.never_shown, (run, vr), ("surface",)),
        ("giveaway_words", ("E10",), leak.giveaway_words, (run, vr), ("surface",)),
    ]
    if run.mode == FULL:
        stages.append(("one_at_a_time", ("A14",), functional.one_at_a_time, (run, vr), ()))
        stages.append(("container", ("E15",), leak.container_contents, (run, vr), ()))
    wanted = _wanted_stages(stages, run.only)
    for name, tests, fn, args, _ in stages:
        if name not in wanted:
            continue
        _guard(run, vr, tests, fn, *args)
        if name == "oracle" and vr.facts.get("timed_out"):
            vr.blocked = ("an experiment ran past its time limit, and every later test would wait for it again "
                          "(see A3)")
            return
    del where


def _wanted_stages(stages: list, only) -> set:
    """Every stage when `only` is None; otherwise the stages that record a named test, and the stages they read."""
    if only is None:
        return {name for name, *_ in stages}
    needs = {name: deps for name, _, _, _, deps in stages}
    wanted = {name for name, tests, *_ in stages if set(tests) & set(only)}
    todo = list(wanted)
    while todo:
        for dep in needs.get(todo.pop(), ()):
            if dep not in wanted:
                wanted.add(dep)
                todo.append(dep)
    return wanted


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


PARTIAL_STATUS = ("Partial run: no ready status. Run `broadbox check` without `--only` before `pack`; `pack` runs "
                  "every test itself.")
LIGHT_STATUS = ("Light run: no ready status. Run `broadbox check` at the standard depth before you show the scientist "
                "the review sheet; `pack` runs every test at the standard depth itself.")
LIGHT_NOTICE = ("Light run (`--depth light`): every test ran, with fewer generated requests, fewer random answers "
                "and fewer repeats, and E8 simulated the first and the last hidden case of each set. ")
DEPTHS = ("standard", "light")


def resolve_only(policy: Policy, names) -> tuple[frozenset, list]:
    """Test ids for `--only`: ids (any case) and levels (`static`, `functional`, `semantic`, `leak`, 13.4 rule 4).
    Returns the ids and the names that are neither."""
    levels: dict = {}
    for test_id, entry in policy.tests.items():
        levels.setdefault(entry.level, set()).add(test_id)
    by_upper = {t.upper(): t for t in policy.tests}
    ids, unknown = set(), []
    for name in names:
        key = name.strip()
        if not key:
            continue
        if key.upper() in by_upper:
            ids.add(by_upper[key.upper()])
        elif key.lower() in levels:
            ids |= levels[key.lower()]
        else:
            unknown.append(key)
    return frozenset(ids), unknown


def run_check(folder=".", *, mode: str = QUICK, backend: str | None = None, policy: Policy | None = None,
              write: bool = True, only=None, depth: str = "standard", gpus: str | None = None) -> CheckResult:
    """Check the sandbox in `folder` and return the report.

    - `mode`: `quick` or `full`.
    - `backend`: how creator code is reached: `inline` (quick mode), `docker` (full mode) or `worker` (full
      mode's test set through a local worker process with no container; for BroadBox's maintainers).
    - `write`: write the report into `.broadbox/`, the drafts and the `measured` values of notes. With `False`
      nothing in the folder is written.
    - `only`: test ids for a partial run (`--only`): the stages of those tests and what they read run, the report
      holds those tests alone and has no ready status, and it is written to `.broadbox/check-partial.txt` and
      `.json`, never over the complete report; no draft and no note is written.
    - `gpus`: the GPUs the sandbox's code may use (`all`, `1`, `device=0`) with the `worker` or `docker`
      backend; its calls then run inside the worker's own process.
    - `depth`: `standard`, or `light` (policy `sampling.depth.light`): every test with fewer requests, random
      answers and repeats, for the assistant's runs while it fixes things. Like a partial run it has no ready
      status and writes `.broadbox/check-light.txt` and `.json`, no draft and no note, so that notes'
      `measured` values always come from the standard depth.
    """
    if depth not in DEPTHS:
        raise ValueError(f"unknown depth {depth!r}: one of {', '.join(DEPTHS)}")
    folder = Path(folder).resolve()
    policy = policy or load_policy()
    backend = backend or ("inline" if mode == QUICK else "docker")
    started = time.time()
    run = Run(folder=folder, policy=policy, mode=mode, backend=backend, rec=Recorder(policy),
              only=frozenset(only) if only is not None else None, depth=depth, gpus=gpus)
    partial = run.only is not None
    side = partial or depth != "standard"   # a partial or light run writes only its own report
    files = write and not side
    unused_notes: list = []
    read = None
    try:
        if not (folder / "sandbox.json").is_file():
            run.rec.fail("H5", f"There is no `sandbox.json` in `{folder.name}/`.",
                         "Run `broadbox check` from the sandbox's own folder, or name the folder: "
                         "`broadbox check sandboxes/<your-sandbox-name>`.", where="sandbox.json")
        else:
            if files:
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
            with_programs = any(v.final_submission.program_fields for t in sandbox.tasks for v in t.variants)
            if backend == "docker" and image_ok and with_programs:
                _guard(run, None, ("B11",), build_executor_image, run)
            executor_ok = backend != "docker" or run.executor_image is not None
            for task in sandbox.tasks:
                for variant in task.variants:
                    if not image_ok or (variant.final_submission.program_fields and not executor_ok):
                        vr = VariantRun(task=task.name, name=variant.name, variant=variant)
                        vr.examples = functional.Examples.read(folder, variant.name)
                        vr.blocked = ("the sandbox's image did not build (see A1)" if not image_ok else
                                      "BroadBox's executor image did not build, so no program answer can run (see "
                                      "B11)")
                    else:
                        vr = functional.open_variant(run, task.name, variant, read.problems)
                    run.variants.append(vr)
                    if vr.rt is not None and not vr.blocked:
                        _guard(run, vr, ("A2",), functional.build_worlds, run, vr)
                        _guard(run, vr, (), _possible_requests, vr)
            _guard(run, None, ("G4",), static.external_problems, run)
            _guard(run, None, ("H1", "H3"), static.specification, run)
            _guard(run, None, (), drafts.draft_instructions, run, files)
            if files:
                _guard(run, None, (), drafts.draft_submissions, run)
                _guard(run, None, (), drafts.draft_submission_files, run)
            for vr in run.variants:
                vr.examples = functional.Examples.read(
                    folder, vr.name, fields=vr.variant.final_submission.fields if vr.variant is not None else None,
                    public=vr.worlds[0].world.public if vr.worlds else None)
                vr.facts["example_is_draft"] = drafts.is_submission_draft(run, vr)
            human = semantic.read_baselines(run)
            for vr in run.variants:
                check_variant(run, vr, human)
            if files:
                _guard(run, None, (), drafts.write_agent_view, run)
            if not any(f.test == "H5" for f in run.rec.findings):
                run.rec.passed("H5")
            if not any(f.test == "H4" for f in run.rec.findings):
                if run.several_variants:
                    run.rec.passed("H4")
                else:
                    run.rec.skipped("H4", "the sandbox has no variants")
            unused_notes = notes.attach(run, write=files)
            if side:
                unused_notes = []      # a side run checks no note; none is unused
        if partial:
            from dataclasses import replace

            run.rec.findings = [f for f in run.rec.findings if f.test in run.only]
            run.policy = replace(policy, tests={t: e for t, e in policy.tests.items() if t in run.only})
            run.notices.insert(0, "Partial run (`--only`): " + ", ".join(sorted(run.only)) + ". " + PARTIAL_STATUS)
        if depth == "light":
            run.notices.insert(0, LIGHT_NOTICE + LIGHT_STATUS)
        _fill(run)
        sheets = review_sheets(run) if run.variants else {}
        commit, dirty = _git(folder)
        report = build_report(run, sheets, commit=commit, dirty=dirty, unused_notes=unused_notes,
                              seconds=time.time() - started, version=__version__)
        if partial:
            report["partial"] = sorted(run.only)
        if side:
            status = PARTIAL_STATUS if partial else LIGHT_STATUS
            report["readiness"]["status"] = status
            report["readiness"]["plain"] = status
        text = render_text(run, report, sheets)
        statuses = {f.status for f in run.rec.findings}
        # A hard failure with an exception request still exits with 1: only the core team can accept the request.
        exit_code = 1 if HARD_FAILURE in statuses else 2 if ERROR in statuses else 0
        result = CheckResult(report=report, text=text, exit_code=exit_code, folder=folder)
        if write and side:
            out = folder / ".broadbox"
            stem = "check-partial" if partial else "check-light"
            try:
                out.mkdir(exist_ok=True)
                result.report_path = out / f"{stem}.json"
                result.report_path.write_text(canonical_json_pretty(report), encoding="utf-8")
                (out / f"{stem}.txt").write_text(text + "\n", encoding="utf-8")
            except OSError:
                result.report_path = None
        elif write:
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
