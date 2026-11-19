"""A minimal stand-in for the box server: serves reports through the runtime and counts a budget.

It is only what the strategy tests need; the real box server does far more (charging writes, the log, text).
"""

import jsonschema

from broadbox.config import canonical_json, parse_json
from broadbox.runtime import Call, Fault, Refusal, Report


class FakeBox:
    def __init__(self, runtime, world, *, budget=None, name="strategy"):
        self.rt, self.world, self.name = runtime, world, name
        self.budget = int(budget if budget is not None else runtime.variant.budget)
        self.log, self.notebook, self.counts = [], [], {}
        self.refusals, self.locked = [], None
        self.validator = jsonschema.Draft202012Validator(runtime.request_schema())
        self.report_validator = jsonschema.Draft202012Validator(runtime.variant.experiment.report_schema)
        self.matcher = runtime.matcher(world)

    def _budget(self):
        return {"experiments_run": len(self.log), "experiments_left": self.budget - len(self.log)}

    def _refuse(self, code, problems):
        self.refusals.append(code)
        return {"ok": False, "charged": False, "code": code, "problems": problems, "budget": self._budget()}

    def describe(self, section=None):
        return {"ok": True, "public": self.rt.public(self.world), "budget": self._budget()}

    def status(self, **paging):
        return {"ok": True, "recent": self.log[-5:], "budget": self._budget()}

    def write_notebook(self, entry):
        self.notebook.append({"entry": len(self.notebook) + 1, "text": entry, "after": len(self.log)})
        return {"ok": True, "entry": len(self.notebook), "budget": self._budget()}

    def run_experiment(self, request, rationale=None):
        rationale = rationale or f"Scripted strategy {self.name}: no stated reason."
        if not self.notebook:
            self.write_notebook(f"Scripted strategy {self.name}: starting.")
        request = parse_json(canonical_json(request))  # the box server reads requests with exact decimals
        errors = [e.message for e in self.validator.iter_errors(request)]
        if errors:
            return self._refuse("invalid_request", errors)
        public = self.rt.public(self.world)
        checked = self.rt.validate_request(request, public, [{"request": h["request"]} for h in self.log])
        if isinstance(checked, Fault):
            return self._refuse("server_fault", [])
        if checked.problems:
            return self._refuse("invalid_request", checked.problems)
        matches = self.matcher.match(request)
        if matches:
            return self._refuse("held_out", [m.to_dict() for m in matches])
        key = self.rt.canonical_request(request)
        if self.rt.variant.repeats == "same":
            for h in self.log:
                if h["key"] == key:
                    return {"ok": True, "experiment": h["experiment"], "repeat_of": h["experiment"], "cost": 0,
                            "report": h["report"], "budget": self._budget()}
        if len(self.log) >= self.budget:
            return self._refuse("over_budget", [])
        out = self.rt.oracle(self.world, request, Call(log=list(self.log), counts=dict(self.counts)))
        if isinstance(out, Refusal):
            return self._refuse("invalid_request", out.problems)
        if not isinstance(out, Report) or list(self.report_validator.iter_errors(out.report)):
            return self._refuse("server_fault", [])
        for k, n in out.draws.items():
            self.counts[k] = self.counts.get(k, 0) + n
        number = len(self.log) + 1
        self.log.append({"experiment": number, "request": request, "rationale": rationale, "report": out.report,
                         "cost": 1, "key": key})
        return {"ok": True, "experiment": number, "cost": 1, "report": out.report, "budget": self._budget()}

    def check_submission(self, answer):
        return {"ok": isinstance(answer, dict), "budget": self._budget()}

    def submit(self, answer):
        if self.locked is not None:
            return self._refuse("run_closed", [])
        if not any(n["after"] == len(self.log) for n in self.notebook):
            self.write_notebook(f"Scripted strategy {self.name}: done.")
        self.locked = answer
        return {"ok": True, "locked": True, "budget": self._budget()}
