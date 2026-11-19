"""A scripted strategy plays in the agent's position and reads the whole public description from
`box.describe()["public"]`, even when an agent's `describe` would shorten it to a summary (contract 6.9)."""

import json
import shutil
import textwrap

from server_helpers import NUTRIENT_FIXED

from broadbox.server import run_strategy

CATALOGUE = [f"Medium {i:04d} with a long descriptive name for the catalogue" for i in range(400)]

READS_THE_LISTS = '''
from broadbox.strategy import strategy


@strategy(role="uninformed", knows="nothing beyond the task description")
def play(box, rng):
    public = box.describe()["public"]
    catalogue, nutrients = public["catalogue"], public["nutrients"]
    assert isinstance(catalogue, list) and len(catalogue) == 400, catalogue
    assert box.describe("experiments")["public"]["catalogue"] == catalogue
    return {"effects": {name: 0 for name in nutrients}}
'''


def test_a_strategy_reads_a_public_list_longer_than_an_agents_describe_shows(tmp_path, open_box):
    folder = tmp_path / "sandbox"
    shutil.copytree(NUTRIENT_FIXED, folder, ignore=shutil.ignore_patterns("__pycache__"))
    public = json.loads((folder / "public.json").read_text())
    (folder / "public.json").write_text(json.dumps({**public, "catalogue": CATALOGUE}))
    (folder / "strategies" / "reads_the_lists.py").write_text(textwrap.dedent(READS_THE_LISTS))

    # An agent's describe over MCP shortens the list, which it can read in full in lab/public/.
    agent_view = open_box(folder).describe({}).content["public"]["catalogue"]
    assert agent_view == "a list of 400 items"

    out = run_strategy(folder, "reads_the_lists", run_dir=tmp_path / "run")
    assert out.ok, out.error
    assert out.receipt["locked"] is True
    assert sorted(out.submission["effects"]) == public["nutrients"]
