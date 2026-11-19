"""The recorded-measurement example's derived pieces, built by hand (the replay kit derives them in a run)."""

from decimal import Decimal
from pathlib import Path

from broadbox.config import derive, parse_json, read_sandbox, read_sandbox_data
from broadbox.spec import read_specification

ROOT = Path(__file__).resolve().parents[2]
RECORDED = ROOT / "examples" / "recorded-measurements"
NUTRIENT = ROOT / "tests" / "fixtures" / "nutrient-effects"

COMPOUNDS = [f"Compound {i:02d}" for i in range(1, 41)]
DOSES = [Decimal(d) for d in ("0.01", "0.03", "0.1", "0.3", "1", "3", "10", "30")]
HELD_OUT = ["Compound 03", "Compound 06", "Compound 09", "Compound 10", "Compound 19", "Compound 21",
            "Compound 23", "Compound 30", "Compound 39", "Compound 40"]

REQUEST_SCHEMA = {
    "type": "object",
    "properties": {
        "compound": {"enum": COMPOUNDS, "description": "Compound to measure."},
        "dose": {"enum": DOSES, "description": "Dose in micromolar."},
    },
    "required": ["compound", "dose"],
    "additionalProperties": False,
}
REPORT_SCHEMA = {
    "type": "object",
    "properties": {"viability": {"type": "array", "items": {"type": "number"},
                                 "description": "Fraction of cells alive, one number per replicate well."}},
    "required": ["viability"],
    "additionalProperties": False,
}
PUBLIC_LISTS = {"compound": COMPOUNDS, "dose": DOSES, "held_out_compounds": HELD_OUT}
EXAMPLE_REQUEST = {"compound": "Compound 17", "dose": 1}
EXAMPLE_REPORT = parse_json('{"viability": [0.40, 0.45, 0.43]}')


def recorded_raw() -> dict:
    return parse_json((RECORDED / "sandbox.json").read_text(encoding="utf-8"))


def recorded_variant(raw: dict | None = None):
    """The recorded example's variant with the kit's derived schemas and lists filled in."""
    result = read_sandbox(RECORDED) if raw is None else read_sandbox_data(raw, RECORDED)
    v = result.sandbox.variants[0]
    return derive(v, request_schema=REQUEST_SCHEMA, report_schema=REPORT_SCHEMA, public_lists=PUBLIC_LISTS)


def recorded_spec():
    return read_specification(RECORDED)
