"""A small sandbox whose request names its specimen by free text, for the spelling half of test E7.

Five genes have a hidden expression level; two of them are held out and told to the agent. `make(folder)` writes
the sound sandbox, in which a gene must be spelled exactly as listed. `normalise(folder)` plants the defect an
adversarial review found: the validator and the oracle tidy the name first (case, Unicode compatibility forms,
and every character that is no letter or digit), so another spelling of a held-out gene is a valid request that
returns its hidden level. The runtime's same-case rule already folds case and whitespace; this sandbox tidies
more than that, as the next careless sandbox will.
"""

from __future__ import annotations

import json
from pathlib import Path

LEVELS = {"BRCA1": 42.5, "TP53": 17.25, "MYC": 63.0, "EGFR": 8.0, "KRAS": 30.0}
HELD = ["BRCA1", "TP53"]

SANDBOX = {
    "name": "gene-levels",
    "authors": ["A. Scientist"],
    "oracle": {"kind": "dry"},
    "budget": 3,
    "experiment": {
        "request_schema": {
            "type": "object",
            "properties": {"gene": {"type": "string", "minLength": 1, "maxLength": 40,
                                    "description": "The symbol of the gene to measure."}},
            "required": ["gene"], "additionalProperties": False},
        "report_schema": {"type": "object", "properties": {"level": {"type": "number"}}, "required": ["level"],
                          "additionalProperties": False},
    },
    "held_out": {"held_genes": {"mode": "listed", "kind": "new_entity", "cases": "private:held.json",
                                "same_case": ["gene"]}},
    "final_submission": {"fields": {"levels": {
        "type": "values", "keys": ["public:held_genes"], "min": 0, "max": 100,
        "description": "The expression level of each held-out gene."}}},
    "results": [{"name": "level_error", "direction": "lower",
                 "meaning": "Average distance between the stated and the true level of each held-out gene."}],
    "check_notes": [
        {"test": "E10", "variant": None, "note": "No. The genes are invented symbols and no word names the rule."},
        {"test": "D6", "variant": None, "note": "The fixture has no strategy; it exists to test held-out names."},
        {"test": "C10", "variant": None, "note": "Not relevant here."},
    ],
}

SANDBOX_PY = '''import json

from broadbox import private_file

LEVELS = json.load(open(private_file("levels.json")))


def oracle(request, hidden, context):
    return {"level": LEVELS[request["gene"]]}


def evaluate(hidden, submission, context):
    cases = hidden["held_out"]["held_genes"]
    return {"level_error": sum(abs(submission["levels"][c["input"]["gene"]] - c["truth"]) for c in cases) / len(cases)}
'''

PUBLIC_PY = '''KNOWN = {"BRCA1", "TP53", "MYC", "EGFR", "KRAS"}


def validate_request(request, public, history):
    if request["gene"] not in KNOWN:
        return [{"field": "gene", "message": "Not a gene of this panel."}]
    return []
'''

SPECIFICATION = '''# Specification: gene levels
Authors: A. Scientist
Public release: not without my consent (default)

## 1. What should the agent discover?
Question: What is the expression level of the two genes of an invented panel that cannot be measured?
Hints given to the agent: none (default)

## 2. What system will it investigate, and what stays hidden?
The system: an invented panel of five genes, each with one fixed expression level.
Oracle (where the feedback comes from): rules we wrote
The hidden system is: invented (default)
The agent is told it is: an abstract description (default)
Hidden information
- The agent knows from the start: the symbols of the three genes it may measure and of the two held-out genes.
- It learns only by experiment: the level of each gene it pays for.
- It is never shown: the levels of the two held-out genes.
- Where else this exists: nowhere. The panel was invented for this fixture.
What a well-read agent could guess with no experiments: nothing, because the panel is invented.

## 3. What experiments can it run?
One experiment: the symbol of one gene of the panel, spelled as listed; back comes its level, one number.
Example (invented numbers; only the form matters): | MYC | level 12.0 |
Results before the final answer: yes, after each experiment (default)
Budget: 3

## 4. What should it submit?
Final submission: a level for each of the two held-out genes, compared with the true levels.

## 5. How will we evaluate success?
Held-out cases: told to the agent, 2 whole genes, listed by us
Evaluation: (1) level error: the average distance between the stated and the true level of each held-out gene;
lower is better; the main result.
Shortcuts: none that I know (default)

## 6. How do we know the sandbox works?
Why the experiments are informative: they are not, in this fixture: it exists to test how held-out names are
refused.
'''

HIDDEN = '''# Hidden notes: gene levels
The hidden mechanism, in words: each gene has one fixed level, written in `private/levels.json`. There is no
rule that links the levels.
'''


def make(folder) -> Path:
    folder = Path(folder)
    for sub in ("private", "examples/refused"):
        (folder / sub).mkdir(parents=True, exist_ok=True)
    (folder / "sandbox.json").write_text(json.dumps(SANDBOX, indent=2) + "\n")
    (folder / "sandbox.py").write_text(SANDBOX_PY)
    (folder / "public.py").write_text(PUBLIC_PY)
    (folder / "public.json").write_text(json.dumps({"genes": ["EGFR", "KRAS", "MYC"]}) + "\n")
    (folder / "SPECIFICATION.md").write_text(SPECIFICATION)
    (folder / "private" / "HIDDEN.md").write_text(HIDDEN)
    (folder / "private" / "levels.json").write_text(json.dumps(LEVELS))
    (folder / "private" / "held.json").write_text(json.dumps(
        [{"input": {"gene": g}, "truth": LEVELS[g]} for g in HELD]))
    (folder / "private" / "reference.json").write_text(json.dumps({"levels": {g: LEVELS[g] for g in HELD}}))
    (folder / "examples" / "request.json").write_text('{"gene": "MYC"}\n')
    (folder / "examples" / "report.json").write_text('{"level": 12.0}\n')
    (folder / "examples" / "submission.json").write_text('{"levels": {"BRCA1": 50, "TP53": 50}}\n')
    (folder / "examples" / "refused" / "unknown_gene.json").write_text('{"gene": "NOT_A_GENE"}\n')
    return folder


def normalise(folder) -> None:
    """The planted defect: the validator and the oracle accept any spelling that tidies up to a known symbol."""
    folder = Path(folder)
    tidy = ('import re\nimport unicodedata\n\n\ndef tidy(name):\n'
            '    return re.sub(r"[^A-Za-z0-9]", "", unicodedata.normalize("NFKC", name)).upper()\n\n\n')
    text = (folder / "sandbox.py").read_text().replace('LEVELS[request["gene"]]', 'LEVELS[tidy(request["gene"])]')
    (folder / "sandbox.py").write_text(tidy + text)
    text = (folder / "public.py").read_text().replace('request["gene"] not in KNOWN',
                                                      'tidy(request["gene"]) not in KNOWN')
    (folder / "public.py").write_text(tidy + text)


def as_enum(folder) -> None:
    """The fix the report recommends: the format lists the allowed spellings."""
    folder = Path(folder)
    data = json.loads((folder / "sandbox.json").read_text())
    data["experiment"]["request_schema"]["properties"]["gene"] = {
        "enum": sorted(LEVELS), "description": "The symbol of the gene to measure."}
    (folder / "sandbox.json").write_text(json.dumps(data, indent=2) + "\n")
