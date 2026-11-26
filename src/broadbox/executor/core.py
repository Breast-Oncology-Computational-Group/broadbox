"""What every executor backend shares (contract 8.7): the job, the outcome, reading the driver's stream, the
statuses, and the retries.

A backend runs the driver once per job in a fresh place (a container, or a local process) and returns what came
back; `Executor.run` turns that into one of the statuses of 8.7 and retries what was the platform's fault.

| Status | Whose | Set when |
|---|---|---|
| `ok` | | The driver returned a prediction that is JSON data with finite numbers, within the output cap |
| `runtime_error` | program | The import or the call raised; the process died of a signal other than a limit |
| `timeout` | program | The wall-clock or CPU-time limit was hit after the driver started |
| `resource_limit` | program | The memory limit (an OOM kill, a `MemoryError`, or the measured peak of a local run), the process limit, temporary space, or the output cap |
| `invalid_output` | program | No prediction, a value that is not JSON data, a number that is not finite |
| `executor_error` | platform | Nothing could be started, the driver never started, the host failed. Retried |
"""

from __future__ import annotations

import io
import json
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

from broadbox.config.model import MIB

DRIVER = Path(__file__).with_name("driver.py")
MARK = "__broadbox_array__"
PROGRAM_STATUSES = ("runtime_error", "timeout", "resource_limit", "invalid_output")
STATUSES = ("ok",) + PROGRAM_STATUSES + ("executor_error",)
PLATFORM_RETRIES = 3          # 8.7: an `executor_error` is retried up to 3 times
HEAD_BYTES = 64 * 1024
TMP_MIB = 256                 # the temporary space of one request
ERROR_CHARS = 2000            # 8.7: the last 2,000 characters of the program's error output
GRACE_SECONDS = 5             # past the wall-clock limit before the host kills what the driver did not stop
DRIVER_CALL_UNREADABLE = 3    # the driver's exit code when it cannot read the call the host wrote


@dataclass(frozen=True)
class Policy:
    """The executor block of 8.7 as numbers the backends use."""

    cpus: Decimal
    memory_bytes: int
    cpu_seconds: Decimal
    wall_seconds: Decimal
    output_bytes: int = 128 * MIB
    tmp_bytes: int = TMP_MIB * MIB

    @classmethod
    def from_config(cls, executor) -> "Policy":
        return cls(cpus=executor.cpus, memory_bytes=int(executor.memory_gib * 1024 * MIB),
                   cpu_seconds=executor.cpu_seconds, wall_seconds=executor.wall_seconds,
                   output_bytes=int(executor.output_mib * MIB))

    def to_dict(self) -> dict:
        return {"cpus": float(self.cpus), "memory_bytes": self.memory_bytes, "cpu_seconds": float(self.cpu_seconds),
                "wall_seconds": float(self.wall_seconds), "output_bytes": self.output_bytes,
                "tmp_bytes": self.tmp_bytes}


@dataclass(frozen=True)
class Job:
    """One prediction request: the program (a folder on the host, never written to), the lab folder rebuilt from
    the box server's log, and the keyword arguments of the call."""

    program: Path
    folder: str
    entry: str
    kwargs: dict
    lab: Path | None = None

    def call(self, program_path: str, policy: Policy) -> dict:
        return {"entry": self.entry, "program": program_path, "kwargs": self.kwargs,
                "cpu_seconds": float(policy.cpu_seconds), "wall_seconds": float(policy.wall_seconds),
                "memory_bytes": policy.memory_bytes, "output_bytes": policy.output_bytes}


@dataclass
class Raw:
    """What one attempt left: the driver's stream and how the process ended. Set by a backend."""

    stdout: bytes = b""
    over_cap: bool = False
    stderr_tail: str = ""
    exit_code: int | None = None
    killed_at_wall: bool = False
    oom_killed: bool = False
    seconds: float = 0.0
    cpu_seconds: float | None = None      # measured by the host (a local process), when it can
    peak_rss_bytes: int | None = None     # measured by the host (a local process), when it can
    platform_error: str | None = None     # the backend could not run the job at all


@dataclass
class Outcome:
    """One request's result. `error` and `reason` may reach the agent in a run check (the inputs are public and
    the code is its own); `detail` is for the operator only."""

    status: str
    reason: str | None = None
    error: str | None = None
    prediction: bytes | None = None       # the prediction JSON as sent, with array markers
    arrays: list = field(default_factory=list)   # `.npy` bytes, in marker order
    seconds: float | None = None
    cpu_seconds: float | None = None
    peak_rss_bytes: int | None = None
    attempts: int = 1
    detail: str | None = None

    @property
    def ok(self) -> bool:
        return self.status == "ok"

    def value(self, *, arrays_as="numpy"):
        """The prediction as Python data: arrays as numpy arrays (`"numpy"`) or nested lists (`"lists"`)."""
        return decode(self.prediction, self.arrays, arrays_as=arrays_as)

    def summary(self) -> dict:
        out = {"status": self.status, "attempts": self.attempts}
        for key in ("reason", "seconds", "cpu_seconds", "peak_rss_bytes"):
            if getattr(self, key) is not None:
                out[key] = getattr(self, key)
        return out


class Unreadable(ValueError):
    pass


def parse_stream(data: bytes):
    """(started, head, payload): the driver's two lines and the bytes after them. `head` is None when the driver
    did not finish its reply."""
    first, sep, rest = data.partition(b"\n")
    try:
        started = sep == b"\n" and json.loads(first).get("event") == "started"
    except ValueError:
        started = False
    if not started:
        return False, None, b""
    line, sep, payload = rest.partition(b"\n")
    if not sep or len(line) > HEAD_BYTES:
        return True, None, b""
    try:
        head = json.loads(line)
    except ValueError:
        return True, None, b""
    if not isinstance(head, dict) or head.get("event") != "done":
        return True, None, b""
    return True, head, payload


def split_payload(head: dict, payload: bytes) -> tuple[bytes, list]:
    sizes = [int(head.get("prediction_bytes", 0))] + [int(n) for n in head.get("arrays", [])]
    if sum(sizes) != len(payload):
        raise Unreadable("the reply is shorter or longer than the driver announced")
    parts, at = [], 0
    for n in sizes:
        parts.append(payload[at:at + n])
        at += n
    return parts[0], parts[1:]


def load_array(data: bytes):
    import numpy as np

    arr = np.load(io.BytesIO(data), allow_pickle=False)
    if arr.dtype.kind not in "biuf":
        raise Unreadable(f"an array of {arr.dtype}")
    if arr.dtype.kind == "f" and not bool(np.isfinite(arr).all()):
        raise Unreadable("an array holding a value that is not a finite number")
    return arr


def decode(prediction: bytes, arrays: list, *, arrays_as="numpy"):
    """The prediction JSON with each array marker replaced by its array. Never unpickles."""
    loaded = [load_array(a) for a in arrays]

    def walk(v):
        if isinstance(v, dict):
            if set(v) == {MARK} and isinstance(v[MARK], int) and 0 <= v[MARK] < len(loaded):
                arr = loaded[v[MARK]]
                return arr.tolist() if arrays_as == "lists" else arr
            return {k: walk(x) for k, x in v.items()}
        if isinstance(v, list):
            return [walk(x) for x in v]
        return v

    def finite(text):
        raise Unreadable(f"`{text}` is not a finite number")

    return walk(json.loads(prediction.decode("utf-8"), parse_constant=finite))


def classify(raw: Raw, policy: Policy) -> Outcome:
    """One attempt's status. The host decides from what it saw itself first (the driver never started, its own
    kill at the time limit, the container's memory kill, a reply over the cap), then from the driver's `done`
    line, which the driver's parent process wrote from what it saw of the program. Nothing written inside the
    executor can make a request `executor_error`. Precedence: executor_error, timeout, resource_limit,
    runtime_error, invalid_output."""
    started, head, payload = parse_stream(raw.stdout)
    tail = raw.stderr_tail[-ERROR_CHARS:] or None
    common = {"seconds": round(raw.seconds, 3), "cpu_seconds": raw.cpu_seconds, "peak_rss_bytes": raw.peak_rss_bytes}
    if head is not None:
        for key in ("cpu_seconds", "peak_rss_bytes"):
            if isinstance(head.get(key), (int, float)):
                common[key] = head[key]
    if not started:
        return Outcome("executor_error", "the driver never started", detail=raw.platform_error or tail, **common)
    if head is None and raw.exit_code == DRIVER_CALL_UNREADABLE:
        return Outcome("executor_error", "the driver could not read its call", detail=tail, **common)
    if raw.killed_at_wall:
        return Outcome("timeout", f"the wall-clock limit of {_n(policy.wall_seconds)} seconds", error=tail, **common)
    if raw.oom_killed:
        return Outcome("resource_limit", f"the memory limit of {_mib(policy.memory_bytes)}", error=tail, **common)
    if raw.over_cap:
        return Outcome("resource_limit", f"the output cap of {_mib(policy.output_bytes)}", error=tail, **common)
    if head is None:
        peak = raw.peak_rss_bytes
        if peak is not None and peak > policy.memory_bytes:
            return Outcome("resource_limit", f"the memory limit of {_mib(policy.memory_bytes)}", error=tail, **common)
        if raw.exit_code in (137, -9):
            return Outcome("unexplained_kill", "the executor was killed with no limit recorded", error=tail, **common)
        return Outcome("runtime_error", f"the executor ended without a reply (exit code {raw.exit_code})",
                       error=tail, **common)
    status = head.get("status")
    error = (head.get("error") or tail) if isinstance(head.get("error") or tail, str) else None
    reason = head.get("reason") if isinstance(head.get("reason"), str) else None
    if status == "killed":
        return Outcome("unexplained_kill", "the program was killed with no limit recorded", error=error, **common)
    if status in PROGRAM_STATUSES:
        return Outcome(status, reason, error=error, **common)
    if status != "ok":
        return Outcome("runtime_error", "the executor's reply could not be read", error=error, **common)
    try:
        prediction, arrays = split_payload(head, payload)
        decode(prediction, arrays)
    except (Unreadable, ValueError, UnicodeDecodeError) as e:
        return Outcome("invalid_output", "the prediction could not be read",
                       error=f"The prediction could not be read: {e}.", **common)
    return Outcome("ok", prediction=prediction, arrays=arrays, **common)


class Executor:
    """A backend plus the retry rules of 8.7. Subclasses implement `_attempt(job) -> Raw` and `close()`."""

    name = "base"
    isolation = "none"

    def __init__(self, policy: Policy):
        self.policy = policy

    def run(self, job: Job) -> Outcome:
        """One request, with its retries: an `executor_error` up to 3 more times, a kill with no limit recorded
        once more (the same twice is `runtime_error`)."""
        attempts = 0
        kills = 0
        details = []
        while True:
            attempts += 1
            try:
                raw = self._attempt(job)
            except Exception as e:  # noqa: BLE001 - any failure of the host is the platform's
                raw = Raw(platform_error=f"{type(e).__name__}: {e}")
            out = classify(raw, self.policy)
            if out.detail:
                details.append(out.detail)
            if out.status == "unexplained_kill":
                kills += 1
                if kills < 2:
                    continue
                out.status, out.reason = "runtime_error", "the process was killed twice with no limit recorded"
            elif out.status == "executor_error" and attempts <= PLATFORM_RETRIES:
                continue
            out.attempts = attempts
            out.detail = "\n---\n".join(details)[-8000:] or None
            return out

    def _attempt(self, job: Job) -> Raw:  # pragma: no cover - abstract
        raise NotImplementedError

    def describe(self) -> dict:
        """What the freeze record and the run check say about where the program ran."""
        return {"backend": self.name, "isolation": self.isolation}

    def close(self) -> None:
        pass


def _n(value) -> str:
    v = float(value)
    return str(int(v)) if v == int(v) else f"{v:g}"


def _mib(n: int) -> str:
    if n % (1024 * MIB) == 0:
        return f"{n // (1024 * MIB)} GiB"
    return f"{n / MIB:g} MiB"
