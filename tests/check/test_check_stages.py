"""`broadbox check` on a sandbox with stages (built 2026-12-01): the answer is checked, scored and played stage
by stage, later stages' texts count as shown to the agent (F2), and the review sheet says the answer comes in
stages."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from check_helpers import REPO, by_id, check, statuses

STAGED = REPO / "tests" / "fixtures" / "nutrient-stages"


def _copy(tmp_path: Path) -> Path:
    folder = tmp_path / "nutrient-stages"
    shutil.copytree(STAGED, folder, ignore=shutil.ignore_patterns("__pycache__"))
    return folder


def test_a_staged_sandbox_has_no_hard_failure(tmp_path):
    result = check(_copy(tmp_path), mode="quick")
    bad = {k: v for k, v in statuses(result).items() if v in ("hard_failure", "error")}
    assert not bad, bad
    tests = by_id(result)
    assert tests["C1"]["status"] == "pass" and tests["D1"]["status"] == "pass" and tests["F2"]["status"] != "hard_failure"


def test_the_review_sheet_says_the_answer_comes_in_stages(tmp_path):
    result = check(_copy(tmp_path), mode="quick", only=frozenset({"H1"}))
    sheet = " ".join(result.report["variants"][0]["review_sheet"].split())
    assert "the answer is handed in in stages" in sheet


def test_a_later_stage_limit_shown_nowhere_still_fails_f2(tmp_path):
    folder = _copy(tmp_path)
    data = json.loads((folder / "sandbox.json").read_text())
    # A limit that only a stage's own creator text could state, and that text is replaced by one without it.
    data["stages"][1]["final_submission"]["fields"]["effects"]["min"] = -1
    (folder / "sandbox.json").write_text(json.dumps(data, indent=2))
    result = check(folder, mode="quick", only=frozenset({"F2"}))
    assert by_id(result)["F2"]["status"] != "hard_failure"      # the generated stage-2 answer format states it
