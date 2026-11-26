"""The executor's driver (contract 8.7): runs the program's entry function once, in a child process it supervises,
and sends back the prediction. It runs inside the executor (a container, or a local process) and imports
nothing from BroadBox, so the executor image holds this one file and no BroadBox code. It must run on the
image's Python (3.11) as well as on the host's.

    python driver.py <call.json>

`call.json`: {"entry": "predictor.py:predict", "program": <folder>, "kwargs": {...}, "cpu_seconds": n,
"wall_seconds": n, "memory_bytes": n, "output_bytes": n}.

The parent writes `started` on the standard output it began with before any program code is imported, so a
program cannot make the driver look as if it never started. The child imports the program and calls it; its
standard output and standard error both go to the parent's standard error, and its reply goes through a pipe the
parent reads with a cap. The parent then decides the status from what it saw: its own kill at the wall-clock
limit, the child's signal and CPU time (`wait4`), the child's peak memory, the size of the reply, and only then
what the child said. A child can claim only `ok`, `runtime_error`, `resource_limit` or `invalid_output`, so the
platform's own status (`executor_error`) can never come from program code; the host sets it.

What the parent writes:

    {"driver": "broadbox", "event": "started"}
    {"driver": "broadbox", "event": "done", "status": ..., "prediction_bytes": n, "arrays": [n, ...], ...}
    <prediction JSON><each array as .npy>

The prediction JSON holds `{"__broadbox_array__": i}` where the program returned a numpy array; array i follows as
`.npy` bytes (never pickled). The parent exits 3, writing no `done`, when it cannot read the call: that is the
host's fault, not the program's.
"""

import errno
import importlib.util
import io
import json
import os
import select
import signal
import sys
import time
import traceback

PROTOCOL = 1
MARK = "__broadbox_array__"
ERROR_CHARS = 2000
HEAD_BYTES = 64 * 1024
CHILD_STATUSES = ("ok", "runtime_error", "resource_limit", "invalid_output")


def _write(fd, data: bytes) -> None:
    view = memoryview(data)
    while view:
        n = os.write(fd, view)
        view = view[n:]


def _line(fd, obj) -> None:
    _write(fd, (json.dumps(obj, separators=(",", ":")) + "\n").encode("utf-8"))


# --- the child: import, call, convert --------------------------------------------------------------------------

class _Invalid(Exception):
    pass


def _convert(value, arrays, path="prediction"):
    """The prediction as JSON data, with numpy arrays set aside as `.npy` bytes."""
    if value is None or isinstance(value, (bool, str, int)):
        return value
    if isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):
            raise _Invalid(f"{path} is not a finite number")
        return value
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            if not isinstance(k, str):
                raise _Invalid(f"{path} has a key that is not text: {k!r:.60}")
            out[k] = _convert(v, arrays, f"{path}.{k}")
        return out
    if isinstance(value, (list, tuple)):
        return [_convert(v, arrays, f"{path}[{i}]") for i, v in enumerate(value)]
    np = sys.modules.get("numpy")
    if np is not None and isinstance(value, np.ndarray):
        if value.dtype.kind not in "biuf":
            raise _Invalid(f"{path} is a numpy array of {value.dtype}; send numbers or booleans")
        if value.dtype.kind == "f" and not bool(np.isfinite(value).all()):
            raise _Invalid(f"{path} holds a value that is not a finite number")
        buf = io.BytesIO()
        np.save(buf, np.ascontiguousarray(value), allow_pickle=False)
        arrays.append(buf.getvalue())
        return {MARK: len(arrays) - 1}
    if np is not None and isinstance(value, np.generic):
        return _convert(value.item(), arrays, path)
    raise _Invalid(f"{path} is a {type(value).__name__}, which is not JSON data")


def _resource_error(exc):
    if isinstance(exc, MemoryError):
        return "the memory limit"
    if isinstance(exc, OSError) and exc.errno == errno.ENOSPC:
        return "the space for temporary files"
    if isinstance(exc, OSError) and exc.errno == errno.EAGAIN:
        return "the process limit"
    if isinstance(exc, RuntimeError) and "can't start new thread" in str(exc):
        return "the process limit"
    return None


def _child(call, out_fd) -> None:
    def reply(status, reason=None, error=None, prediction=b"", arrays=()):
        head = {"status": status, "prediction_bytes": len(prediction), "arrays": [len(a) for a in arrays]}
        if reason:
            head["reason"] = reason
        if error:
            head["error"] = error[-ERROR_CHARS:]
        _line(out_fd, head)
        for chunk in (prediction, *arrays):
            _write(out_fd, chunk)

    os.setpgid(0, 0)
    try:
        with open("/proc/self/oom_score_adj", "w") as f:
            f.write("1000")
    except OSError:
        pass
    try:
        import resource

        cpu = max(1, int(call["cpu_seconds"]))
        resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu + 2))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    except Exception:  # noqa: BLE001 - the parent enforces the CPU limit as well
        pass
    program = call["program"]
    filename, function = call["entry"].split(":")
    try:
        os.chdir(program)
        sys.path.insert(0, program)
        spec = importlib.util.spec_from_file_location(filename[:-3], os.path.join(program, filename))
        module = importlib.util.module_from_spec(spec)
        sys.modules[filename[:-3]] = module
        spec.loader.exec_module(module)
        fn = getattr(module, function, None)
        if not callable(fn):
            reply("runtime_error", f"{filename} defines no function `{function}`",
                  f"{filename} defines no function `{function}`.")
            return
        value = fn(**call["kwargs"])
    except BaseException as exc:  # noqa: BLE001 - whatever the program raised, SystemExit included
        limit = _resource_error(exc)
        error = traceback.format_exc()
        if limit:
            reply("resource_limit", limit, error)
        else:
            reply("runtime_error", f"the program raised {type(exc).__name__}", error)
        return
    arrays: list = []
    try:
        data = json.dumps(_convert(value, arrays), allow_nan=False, separators=(",", ":")).encode("utf-8")
    except _Invalid as e:
        reply("invalid_output", str(e), f"The returned value is not a prediction BroadBox can read: {e}.")
        return
    except (TypeError, ValueError, RecursionError) as e:
        reply("invalid_output", "the returned value is not JSON data", f"The returned value is not JSON data: {e}.")
        return
    size = len(data) + sum(len(a) for a in arrays)
    if size > int(call["output_bytes"]):
        reply("resource_limit", "the output cap",
              f"The prediction is {size:,} bytes; at most {int(call['output_bytes']):,} may be sent back.")
        return
    reply("ok", prediction=data, arrays=arrays)


# --- the parent: supervise and decide ---------------------------------------------------------------------------

def _kill_group(pid) -> None:
    for target in (-pid, pid):
        try:
            os.kill(target, signal.SIGKILL)
        except OSError:
            pass


def _read_reply(r, pid, deadline, cap):
    """(bytes, why stopped): read the child's reply until it closes the pipe, the wall clock runs out, or the reply
    passes the cap. Stops the child's process group in the last two cases."""
    chunks, size = [], 0
    while True:
        left = deadline - time.monotonic()
        if left <= 0:
            _kill_group(pid)
            return b"".join(chunks), "wall"
        ready, _, _ = select.select([r], [], [], min(left, 1.0))
        if not ready:
            continue
        chunk = os.read(r, 1 << 20)
        if not chunk:
            return b"".join(chunks), None
        size += len(chunk)
        if size > cap:
            _kill_group(pid)
            return b"", "cap"
        chunks.append(chunk)


def _wait(pid, deadline, stopped):
    """(why stopped, wait status, usage). A child that closed its pipe and runs on is still stopped at the wall
    clock."""
    while True:
        done, wstatus, usage = os.wait4(pid, os.WNOHANG)
        if done:
            return stopped, wstatus, usage
        if time.monotonic() >= deadline:
            _kill_group(pid)
            _, wstatus, usage = os.wait4(pid, 0)
            return "wall", wstatus, usage
        time.sleep(0.02)


def _decide(call, data, stopped, wstatus, usage, seconds):
    """The `done` line's fields and the payload, from what the parent saw (precedence: wall clock, CPU time,
    memory, output cap, a signal, then the child's own reply)."""
    cpu = round(usage.ru_utime + usage.ru_stime, 3)
    peak = usage.ru_maxrss * (1 if sys.platform == "darwin" else 1024)
    base = {"seconds": round(seconds, 3), "cpu_seconds": cpu, "peak_rss_bytes": peak}
    limit_cpu = float(call["cpu_seconds"])
    if stopped == "wall":
        return {**base, "status": "timeout", "reason": f"the wall-clock limit of {call['wall_seconds']:g} seconds"}, b""
    sig = os.WTERMSIG(wstatus) if os.WIFSIGNALED(wstatus) else None
    if sig == signal.SIGXCPU or (sig == signal.SIGKILL and cpu >= limit_cpu):
        return {**base, "status": "timeout", "reason": f"the CPU-time limit of {call['cpu_seconds']:g} seconds"}, b""
    if peak > int(call["memory_bytes"]):
        return {**base, "status": "resource_limit", "reason": "the memory limit"}, b""
    if stopped == "cap":
        return {**base, "status": "resource_limit", "reason": "the output cap"}, b""
    if sig == signal.SIGXFSZ:
        return {**base, "status": "resource_limit", "reason": "the file-size limit"}, b""
    if sig == signal.SIGKILL:
        return {**base, "status": "killed", "reason": "the program was killed"}, b""
    if sig is not None:
        return {**base, "status": "runtime_error", "reason": f"the program died of signal {sig}"}, b""
    line, sep, payload = data.partition(b"\n")
    try:
        head = json.loads(line) if sep and len(line) <= HEAD_BYTES else None
    except ValueError:
        head = None
    if not isinstance(head, dict) or head.get("status") not in CHILD_STATUSES:
        code = os.WEXITSTATUS(wstatus) if os.WIFEXITED(wstatus) else None
        return {**base, "status": "runtime_error", "reason": f"the program ended without a reply (exit code {code})"}, b""
    out = {**base, "status": head["status"]}
    for key in ("reason", "error"):
        if isinstance(head.get(key), str):
            out[key] = head[key][-ERROR_CHARS:]
    if head["status"] != "ok":
        return out, b""
    try:
        sizes = [int(head["prediction_bytes"])] + [int(n) for n in head["arrays"]]
    except (KeyError, TypeError, ValueError):
        sizes = None
    if sizes is None or sum(sizes) != len(payload):
        return {**base, "status": "invalid_output", "reason": "the reply was cut short"}, b""
    out["prediction_bytes"], out["arrays"] = sizes[0], sizes[1:]
    return out, payload


def main(argv) -> int:
    started = time.monotonic()
    out = os.dup(1)
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    _line(out, {"driver": "broadbox", "event": "started", "protocol": PROTOCOL})
    try:
        with open(argv[1], encoding="utf-8") as f:
            call = json.load(f)
        call["entry"].split(":")[1]
        for key in ("program", "kwargs", "cpu_seconds", "wall_seconds", "memory_bytes", "output_bytes"):
            call[key]
    except Exception:  # noqa: BLE001 - a call the host wrote wrong is the host's fault
        traceback.print_exc()
        return 3
    r, w = os.pipe()
    pid = os.fork()
    if pid == 0:
        os.close(r)
        os.close(out)
        try:
            _child(call, w)
        finally:
            os._exit(0)
    os.close(w)
    deadline = started + float(call["wall_seconds"])
    data, stopped = _read_reply(r, pid, deadline, int(call["output_bytes"]) + HEAD_BYTES)
    os.close(r)
    stopped, wstatus, usage = _wait(pid, deadline, stopped)
    _kill_group(pid)
    head, payload = _decide(call, data, stopped, wstatus, usage, time.monotonic() - started)
    head.setdefault("prediction_bytes", 0)
    head.setdefault("arrays", [])
    _line(out, {"driver": "broadbox", "event": "done", "protocol": PROTOCOL, **head})
    _write(out, payload)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
