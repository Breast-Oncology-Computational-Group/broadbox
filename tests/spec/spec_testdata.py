"""Paths and helpers for the specification tests."""

from pathlib import Path

from broadbox.config import parse_json, read_sandbox, read_sandbox_data
from broadbox.spec import read_specification, read_specification_text

ROOT = Path(__file__).resolve().parents[2]
RECORDED = ROOT / "examples" / "recorded-measurements"
NUTRIENT = ROOT / "tests" / "fixtures" / "nutrient-effects"
NUTRIENT_FIXED = ROOT / "tests" / "fixtures" / "nutrient-effects-fixed"
FIXTURES = [RECORDED, NUTRIENT, NUTRIENT_FIXED]
TEMPLATE = ROOT / "SPECIFICATION-TEMPLATE.md"


def spec_text(folder: Path) -> str:
    return (folder / "SPECIFICATION.md").read_text(encoding="utf-8")


def raw_config(folder: Path) -> dict:
    return parse_json((folder / "sandbox.json").read_text(encoding="utf-8"))


def sandbox_of(folder: Path, raw: dict | None = None):
    result = read_sandbox(folder) if raw is None else read_sandbox_data(raw, folder)
    assert result.sandbox is not None
    return result.sandbox


def edited_spec(folder: Path, old: str, new: str):
    text = spec_text(folder)
    assert old in text, old
    return read_specification_text(text.replace(old, new, 1))


def spec_of(folder: Path):
    return read_specification(folder)
