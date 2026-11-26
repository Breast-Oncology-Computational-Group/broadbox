# `broadbox.executor`: running an agent's program on prediction requests

Contract v3 section 8.7 (program answers and the executor). Tests: `uv run pytest tests/executor`; the live Docker
tests in `tests/executor/test_executor_docker_live.py` skip where no Docker daemon answers.

The executor runs an agent's program once per prediction request, each time in a fresh place, and returns one
status per request. It knows nothing about runs, worlds or truths: the box server (`server/programs.py`) gives it
a frozen program folder, the lab folder rebuilt from the log, and the keyword arguments of one call. Nothing
hidden is ever passed to it.

## Files

| File | What it holds |
|---|---|
| `driver.py` | The program that runs inside the executor. Standard library only (numpy when the program returned arrays); never imports BroadBox, so the image holds this one file. Must run on Python 3.11 (the image) and on the host's Python |
| `core.py` | `Policy`, `Job`, `Raw`, `Outcome`; `classify` (the statuses); `Executor.run` (the retries); reading the driver's stream; `decode` |
| `local.py` | `LocalExecutor`: the driver as a plain subprocess. No isolation |
| `docker.py` | `DockerExecutor`: a fresh container per request; the image recipe (`DOCKERFILE`, `requirements.lock`, `image_tag`, `prepare_context`, `build_command`); `create_command` |
| `requirements.lock` | The image's packages with hashes, from `uv pip compile --python-version 3.11 --python-platform aarch64-unknown-linux-gnu --generate-hashes` on numpy 2.1.3, scipy 1.14.1, pandas 2.2.3, scikit-learn 1.5.2 (the agent image's list in the PR #30 harness); the hashes cover every platform's wheels of those versions |

## How one request runs

1. The host writes `call.json` (`entry`, `program`, `kwargs`, `cpu_seconds`, `wall_seconds`, `memory_bytes`,
   `output_bytes`) and starts `python driver.py call.json`.
2. The driver's parent writes `{"event": "started"}` on the standard output it began with, before any program
   code is imported, then sends its own standard output to standard error.
3. It forks. The child moves to its own process group, raises its own `oom_score_adj` to 1000 (so the kernel's
   memory killer takes it, not the parent), sets `RLIMIT_CPU` (soft = `cpu_seconds`, hard = +2), changes to the
   program's folder, imports the entry file by path, calls the function with the keyword arguments, converts the
   value (numpy arrays to `.npy` bytes with `allow_pickle=False`, numpy numbers to Python numbers) and writes a
   reply through a pipe. It can claim only `ok`, `runtime_error`, `resource_limit` or `invalid_output`.
4. The parent reads the pipe with a cap and the wall clock, waits for the child (`wait4`: its signal, CPU time
   and peak memory) and writes one `done` line with the status it decided, then the payload:
   `<prediction JSON><each array as .npy>`, the JSON holding `{"__broadbox_array__": i}` markers.
5. The host (`classify`) decides from what it saw itself first, then from the `done` line.

The program's own standard output and error are the host's error tail (the last 2,000 characters, 8.7). The
program cannot write the reply: its standard output is not the reply's stream, the started line is written
before it runs, and nothing inside can produce `executor_error`.

## Statuses (8.7) and who decides them

Precedence: `executor_error`, `timeout`, `resource_limit`, `runtime_error`, `invalid_output`.

| Status | Decided by | When |
|---|---|---|
| `executor_error` | host | Nothing started (`docker create` failed, no daemon), no `started` line, the driver exited 3 (it could not read the call the host wrote), the host raised. Retried up to 3 more times |
| `timeout` | host or parent | The host killed the container at `wall_seconds` + 5 s grace (+ 30 s to start a container); the parent killed the child at `wall_seconds`; the child died of `SIGXCPU`, or of `SIGKILL` with CPU time at the limit |
| `resource_limit` | host or parent or child | `State.OOMKilled`; the child's peak memory above the limit (the only memory rule a local process has: macOS cannot hold a process to a limit); the reply over the output cap; `SIGXFSZ`; a `MemoryError`, `ENOSPC` or `EAGAIN`, or "can't start new thread", raised in the program |
| `runtime_error` | parent or child | The import or the call raised; the child died of another signal; it exited without a reply; a kill with no limit recorded, twice (the first is retried in a fresh place) |
| `invalid_output` | child or host | A value that is not JSON data, a number that is not finite, an array of a non-numeric dtype, a reply cut short or unreadable. The box server adds the prediction checks (`server/programs.py`) |

## The two backends

- **`docker`**: `docker create` with `--init --network none --read-only --cap-drop ALL --security-opt
  no-new-privileges --user 65534:65534 --pids-limit 128 --cpus N --memory M --memory-swap M --ulimit core=0
  --log-driver none --tmpfs /tmp:rw,noexec,nosuid,nodev,size=256m`, the program at `/work/submission/<folder>`,
  the lab at `/work/lab` and the call at `/input`, all read-only; `docker start --attach`; `docker inspect` for
  `OOMKilled`; `docker rm --force` in a `finally`. Containers are named `broadbox-exec-<random>` and labelled
  `broadbox.executor=1`. The program is copied into a staging folder with modes 0755/0644 first, because the
  container's user is uid 65534 (`runtime/AGENTS.md`, "Both mounts are copies").
- **`local`**: the host's Python with `-s`, a scrubbed environment (`PATH=/usr/bin:/bin`, `HOME` and `TMPDIR` in a
  fresh folder, `PYTHONHASHSEED=0`, thread counts = CPUs), a fresh copy of the program per request, the lab as a
  link to the rebuilt copy, a new session killed as a group at the wall clock. No isolation: the program runs as
  the server's user and can read the hidden files. The box server allows it only for `purpose: creator_local`
  runs and for `check` (`server/programs.py`, `check_allowed`).

## Where it has run

- **macOS (build Mac), `local`**: `tests/executor/test_executor.py` (40 tests).
- **spark06, 2026-11-24, `docker`**: Linux arm64, Docker Engine 29.2.1, cgroup v2. All 52 executor tests passed,
  the 12 live ones included (image built from the recipe, image id and architecture recorded). Seen by hand:
  memory past the limit is an OOM kill of the child with `State.OOMKilled` true and the container exiting 0
  (the parent survives and reports the child's peak); threads past the process limit raise "can't start new
  thread"; a full `/tmp` raises `ENOSPC`; a program finds no route out, no DNS, uid 65534, no `/sandbox`, can write
  only `/tmp`, and sees only the mounts `/input`, `/tmp`, `/work/lab`, `/work/submission/<folder>`. A container
  start costs about 0.3 s. The python base image sets `GPG_KEY`, the public id of Python's release-signing key;
  it is not a secret.
- The end-to-end path (run check, lock, phase 1 in containers, `evaluate`) ran on spark06 with the worker runtime
  backend and the docker executor on `tests/fixtures/program-predictor` (5 of 5 cases scored).
- **Not run**: Docker Desktop (macOS, Windows), amd64, rootless Docker, Podman.

## Deliberate differences from the contract (8.7)

1. **The reply comes back on the container's standard output, not through the archive interface.** 8.7: "an
   output directory, ... in memory ... The host reads the output through the archive interface with a size cap."
   A tmpfs is gone once the container stops, and `docker cp` cannot read a tmpfs while it runs (Docker's
   documentation; `daemon/containerfs_linux.go`). The attached stream is read with the same cap.
2. **A supervising parent inside the executor.** 8.7 has one driver process. Without a parent a `SIGXCPU` handler
   never runs inside a long numpy call and the hard limit's `SIGKILL` reads as "no limit recorded"; with one,
   `wait4` gives the signal, the CPU time and the peak memory.
3. **An output cap of its own**, `executor.output_mib` (default 128, ceiling 512): 8.7 names an output cap with no
   entry. 128 MiB holds physim's largest prediction (about 114 MiB of float64).
4. **The image is BroadBox's recipe**, not "BroadBox's agent image": the base image and the packages of the PR #30
   agent image, without its agent programs and tools. The starter has no agent image of its own.
5. **The `local` backend** exists, unisolated and labelled (`isolation: none`), for `check` and creators' own runs.
6. **What the program sees**: its folder as the working folder, `lab/` at `../../lab`, `/tmp`; `HOME=/tmp`,
   `PYTHONHASHSEED=0`, `MPLBACKEND=Agg`, thread counts set to the CPUs. 8.7 names the mounts but not these.

## Easy to get wrong

- Never trust anything from inside the executor for `executor_error`: a program that could mark its hard cases
  as the platform's would have them rerun and never scored.
- `ru_maxrss` is bytes on macOS and KiB on Linux.
- Killing the `docker start --attach` client does not stop the container: `docker kill` by name, then remove.
- tmpfs pages count against the container's memory limit.
- `numpy.random.seed` and scikit-learn refuse seeds of 2**32 or more: the box server's seeds are below 2**31.
