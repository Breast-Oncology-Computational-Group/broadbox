"""The two pointers of contract section 5.1: `private:<file>` with `{variant}`, and `public:<name>`."""

import os

import pytest

from broadbox.config import (
    PointerError, PrivatePointer, PublicPointer, parse_pointer, resolve_private, resolve_public, substitute_public,
)


def test_parse_pointer():
    assert parse_pointer("private:{variant}/suite.json") == PrivatePointer("{variant}/suite.json")
    assert parse_pointer("private:{variant}/suite.json").for_variant("small") == "small/suite.json"
    assert parse_pointer("public:dose") == PublicPointer("dose")
    assert str(parse_pointer("public:dose")) == "public:dose"
    for value in ("private:", "public:", "dose", 3, None, ["public:x"]):
        assert parse_pointer(value) is None


def test_resolve_private_substitutes_the_variant(tmp_path):
    path = resolve_private("private:{variant}/suite.json", tmp_path, "small")
    assert path == (tmp_path / "private" / "small" / "suite.json").resolve()
    assert resolve_private(PrivatePointer("viability.csv"), tmp_path, "x") == \
        (tmp_path / "private" / "viability.csv").resolve()
    assert resolve_private("a/./b.json", tmp_path, "x") == (tmp_path / "private" / "a" / "b.json").resolve()


@pytest.mark.parametrize("spec, variant", [
    ("private:../sandbox.json", "x"),
    ("private:a/../../x", "x"),
    ("private:/etc/passwd", "x"),
    ("private:{variant}/x.json", ".."),
    ("private:{variant}", ".."),
    ("private:", "x"),
    ("private:.", "x"),
    ("private:{task}/x.json", "x"),
    ("private:a\\..\\..\\x", "x"),
])
def test_resolve_private_refuses_paths_that_escape(tmp_path, spec, variant):
    with pytest.raises(PointerError):
        resolve_private(spec, tmp_path, variant)


def test_resolve_private_refuses_a_symbolic_link_out(tmp_path):
    (tmp_path / "private").mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    os.symlink(outside, tmp_path / "private" / "link")
    with pytest.raises(PointerError):
        resolve_private("private:link/secret.txt", tmp_path, "x")


def test_resolve_public():
    description = {"dose": ["0.01", "0.1"], "held_out_compounds": ["Compound 31"]}
    assert resolve_public("public:dose", description) == ["0.01", "0.1"]
    assert resolve_public(PublicPointer("held_out_compounds"), description) == ["Compound 31"]
    with pytest.raises(PointerError):
        resolve_public("public:nutrients", description)
    with pytest.raises(PointerError):
        resolve_public("dose", description)


def test_substitute_public_replaces_keyword_values_only():
    schema = {"type": "array", "maxItems": "public:n", "items": {"enum": "public:alphabet"},
              "description": "public:n", "properties": {"description": {"maxLength": "public:n"}}}
    out = substitute_public(schema, {"n": 4, "alphabet": ["A", "C"]})
    assert out == {"type": "array", "maxItems": 4, "items": {"enum": ["A", "C"]}, "description": "public:n",
                   "properties": {"description": {"maxLength": 4}}}
    assert schema["maxItems"] == "public:n"
