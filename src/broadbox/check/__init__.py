"""`broadbox check` (contract section 13): technical validation of a sandbox, with no AI model.

    from broadbox.check import run_check
    result = run_check("sandboxes/my-sandbox")
    print(result.text)            # the readable report, the review sheet first
    result.report                 # the JSON report with fixed fields
    result.exit_code              # 0, 1 (a hard failure) or 2 (an error in BroadBox itself)

See `AGENTS.md` in this folder.
"""

from .engine import CheckResult, docker_available, run_check
from .policy import POLICY_FILE, Policy, load_policy

__all__ = ["POLICY_FILE", "CheckResult", "Policy", "docker_available", "load_policy", "run_check"]
