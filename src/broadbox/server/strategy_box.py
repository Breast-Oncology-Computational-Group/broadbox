"""The box a scripted strategy plays through (contract 6.9, and change 3 of 2026-11-18), and `run_strategy`,
which plays one strategy on a fresh run.

A strategy has no reasoning. `StrategyBox` offers the six tools under their own names, returns each result as a
dict, and fills the three things the platform asks of an agent with fixed text that names the strategy: the
rationale of every experiment, the notebook entry before the first experiment, and the entry after the last
charged experiment before `submit` (unless the strategy wrote one there itself).
"""

from __future__ import annotations

import json
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from broadbox import strategy as strategies
from broadbox.text import results as words

from .envelope import plain
from .opening import open_run
from .server import BoxServer


class StrategyBox:
    def __init__(self, server: BoxServer, name: str = "strategy"):
        self._server = server
        self.name = name
        self._entries = 0
        self._experiments_run = 0
        self._entry_at = None      # the count of charged experiments when the last entry was written

    def _see(self, content: dict) -> dict:
        made = (content.get("budget") or {}).get("experiments_run")
        if isinstance(made, int):
            self._experiments_run = made
        return content

    def describe(self, section: str | None = None) -> dict:
        """`describe` as the agent gets it, except that `public` is always the whole public description. An
        agent's `describe` may shorten a large one to a summary because the agent can read every list in full in
        `lab/public/`; a strategy plays in the agent's position and has no lab folder, so it gets the lists."""
        content = self._server.describe({} if section is None else {"section": section}).content
        if content.get("ok") and "public" in content:
            content = {**content, "public": self._server.description()["public"]}
        return self._see(content)

    def status(self, **paging) -> dict:
        return self._see(self._server.status(paging).content)

    def read_file(self, path: str) -> bytes:
        """The bytes of a file a report names (`lab/experiments/0001/trace.npz`), as the agent reads it from its lab
        folder: a strategy has none of its own. Only paths under `lab/experiments/`."""
        lab = Path(self._server._lab.folder).resolve()
        if not isinstance(path, str) or not path.startswith("lab/experiments/"):
            raise ValueError("read_file reads only a file a report names, under lab/experiments/")
        target = (lab / path.removeprefix("lab/")).resolve()
        if (lab / "experiments") not in target.parents or not target.is_file():
            raise ValueError(f"no such report file: {path}")
        return target.read_bytes()

    def write_notebook(self, entry: str) -> dict:
        content = self._see(self._server.write_notebook({"entry": entry}).content)
        if content.get("ok"):
            self._entries += 1
            self._entry_at = content["stamp"]["experiments_run"]
        return content

    def run_experiment(self, request: dict, rationale: str | None = None) -> dict:
        """The result of one experiment. A slow one (`state: running`, 7.5) is waited for with `status` and
        `wait_seconds`, so a strategy always gets the report, or the refusal or fault the experiment ended in."""
        if self._entries == 0 and "run_experiment" in self._server.tools:
            self.write_notebook(words.strategy_first_entry(self.name))
        arguments = {"request": request, "rationale": rationale or words.strategy_rationale(self.name)}
        content = self._see(self._server.run_experiment(arguments).content)
        if content.get("ok") and content.get("state") == "running":
            return self._await(content["experiment"])
        return content

    def _await(self, number: int) -> dict:
        from broadbox.text.platform import STATUS_WAIT_SECONDS

        while True:
            status = self._see(self._server.status({"experiment": number,
                                                    "wait_seconds": STATUS_WAIT_SECONDS}).content)
            view = status.get("experiment") or {}
            if view.get("state") != "running":
                break
        budget = status.get("budget")
        if view.get("state") in ("faulted", "refused", "stopped") or not view:
            code = view.get("code") or "run_closed"
            return {"ok": False, "charged": False, "code": code, "experiment": number,
                    "problems": view.get("problems") or [], "fault_id": view.get("fault_id"), "budget": budget}
        report = view.get("report")
        if report is None and "report_text" in view:
            text, offset = view["report_text"], view.get("next_offset")
            while offset is not None:
                page = self._server.status({"experiment": number, "offset": offset}).content.get("experiment") or {}
                text += page.get("report_text", "")
                offset = page.get("next_offset")
            report = json.loads(text)
        return {"ok": True, "experiment": number, "cost": view.get("cost"), "report": report,
                "files": view.get("files", []), "budget": budget}

    def check_submission(self, answer: dict) -> dict:
        parts = self._server.stage_parts(answer)
        if parts is not None:
            answer = parts.get(self._server.remaining_stages()[0], {})
        return self._see(self._server.check_submission({"answer": self._staged(answer)}).content)

    def submit(self, answer: dict) -> dict:
        """Hand in the answer. With stages a strategy may hand in each stage's answer in turn, or the whole answer
        at once (keyed by stage name or `<stage>.<field>`), which locks every remaining stage in order and stops
        at the first that is refused."""
        if self._entry_at != self._experiments_run:
            self.write_notebook(words.strategy_final_entry(self.name))
        parts = self._server.stage_parts(answer)
        if parts is None:
            return self._see(self._server.submit({"answer": self._staged(answer)}).content)
        out = {}
        for stage in self._server.remaining_stages():
            out = self._see(self._server.submit({"answer": self._staged(parts.get(stage, {}))}).content)
            if not out.get("locked"):
                break
        return out

    def _staged(self, answer):
        """A strategy hands in the whole answer as one value. A field the declaration hands in as a file is
        written to `submission/` first, as an agent would write it (8.5): a `file` field's value is its bytes,
        its text, or the path of a file."""
        return self._server.stage_answer(answer)


@dataclass(frozen=True)
class StrategyOutcome:
    """One strategy played on a fresh run. `submission` is the locked answer in canonical form, as plain JSON
    values (None when nothing valid was locked); `evaluation` is the evaluation record; `results` its
    per-result entries."""

    name: str
    role: str
    ok: bool
    error: str | None
    answer: object
    receipt: dict | None
    submission: dict | None
    evaluation: dict | None
    run_record: dict = field(repr=False, default_factory=dict)
    run_dir: Path | None = None

    @property
    def results(self) -> dict:
        return (self.evaluation or {}).get("results", {})

    @property
    def experiments_charged(self) -> int:
        return self.run_record.get("experiments", {}).get("charged", 0)


def run_strategy(sandbox, strategy, *, task: str = "default", variant: str = "default", world=None, seed=None,
                 run_dir=None, rng_seed: int = 0, backend: str = "inline", sample: bool = False,
                 **open_options) -> StrategyOutcome:
    """Play one scripted strategy on a fresh run, through the real box server, then evaluate what it locked.

    `sandbox` is a sandbox folder or an open `Runtime`. `strategy` is a `broadbox.strategy.Strategy` or the
    name of one of the sandbox's strategies. `run_dir` is the run folder to keep; without one the run lives in
    a temporary folder that is removed afterwards. `sample=True` evaluates a wet sandbox against its sample
    results (every number labelled `sample_only`). Other options go to `open_run`.
    """
    temp = None
    if run_dir is None:
        temp = tempfile.TemporaryDirectory(prefix="broadbox-run-")
        run_dir = temp.name
    server = open_run(sandbox, task=task, variant=variant, world=world, seed=seed, run_dir=run_dir,
                      backend=backend, **open_options)
    try:
        if isinstance(strategy, str):
            found = [s for s in server.rt.strategies() if s.name == strategy]
            if not found:
                raise ValueError(f"the sandbox has no strategy named `{strategy}`")
            strategy = found[0]
        run = strategies.run_strategy(strategy, StrategyBox(server, strategy.name), seed=rng_seed)
        if not run.ok:
            server.close("agent_program_error")
        evaluation = server.evaluate(sample=sample)
        return StrategyOutcome(name=run.name, role=run.role, ok=run.ok, error=run.error, answer=run.answer,
                               receipt=run.receipt, submission=plain(server.locked_submission()),
                               evaluation=evaluation,
                               run_record=server.run_record(), run_dir=None if temp else Path(run_dir))
    finally:
        server.shutdown()
        if temp is not None:
            temp.cleanup()

