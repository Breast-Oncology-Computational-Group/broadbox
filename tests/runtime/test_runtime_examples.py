"""Example files per variant, and what `broadbox` commands write into a sandbox folder (found while building
`check` and `pack`)."""

from __future__ import annotations

import json
import shutil

from runtime_paths import NUTRIENT

from broadbox.runtime import open_runtime
from broadbox.runtime.docker import image_tag, prepare_context
from broadbox.runtime.examples import example_path, relative_example
from broadbox.runtime.worlds import tree_digest


def test_a_variants_own_example_replaces_the_shared_one(tmp_path):
    folder = tmp_path / "sandbox"
    shutil.copytree(NUTRIENT, folder, ignore=shutil.ignore_patterns("__pycache__", ".broadbox"))
    assert example_path(folder, "default", "request.json") == folder / "examples" / "request.json"
    assert relative_example(folder, "default", "report.json") == "examples/report.json"
    (folder / "examples" / "default").mkdir()
    (folder / "examples" / "default" / "request.json").write_text('{"nutrients": ["B"]}')
    assert relative_example(folder, "default", "request.json") == "examples/default/request.json"
    assert relative_example(folder, "default", "report.json") == "examples/report.json"     # still the shared one
    assert relative_example(folder, "other", "request.json") == "examples/request.json"
    assert example_path(folder, "refused", "request.json") == folder / "examples" / "request.json"
    rt = open_runtime(folder)
    try:
        assert rt.example_requests() == [{"nutrients": ["B"]}]
    finally:
        rt.close()


def test_what_broadbox_commands_write_is_no_part_of_the_code_digest_or_the_image(tmp_path):
    folder = tmp_path / "sandbox"
    shutil.copytree(NUTRIENT, folder, ignore=shutil.ignore_patterns("__pycache__", ".broadbox"))
    skip = ("private", "strategies", "examples", ".git")
    digest, tag = tree_digest(folder, skip=skip), image_tag(folder)
    (folder / ".broadbox").mkdir()
    (folder / ".broadbox" / "check-report.json").write_text(json.dumps({"report": "broadbox-check"}))
    (folder / "runs" / "r1").mkdir(parents=True)
    (folder / "runs" / "r1" / "run.json").write_text("{}")
    (folder / "nutrient-effects.public.tar.gz").write_bytes(b"archive")
    (folder / "nutrient-effects.private.tar.gz").write_bytes(b"archive")
    assert tree_digest(folder, skip=skip) == digest and image_tag(folder) == tag
    wheel = tmp_path / "broadbox-0.1.0-py3-none-any.whl"
    wheel.write_bytes(b"wheel")
    context = prepare_context(folder, wheel, tmp_path / "context")
    names = sorted(p.relative_to(context / "sandbox").as_posix() for p in (context / "sandbox").rglob("*"))
    assert not any(n.startswith((".broadbox", "runs", "private", "strategies")) or n.endswith(".tar.gz")
                   for n in names)
    assert "sandbox.py" in names


def test_describe_shows_a_variants_own_example_report(tmp_path):
    from runtime_paths import ROOT

    from broadbox.server import open_run

    server = open_run(ROOT / "examples" / "gene-network", run_dir=tmp_path / "run", variant="large", seed=1,
                      backend="inline")
    try:
        assert '"G9"' in server.describe({}).content["experiments"]       # examples/large/report.json
    finally:
        server.shutdown()
    server = open_run(ROOT / "examples" / "gene-network", run_dir=tmp_path / "run2", variant="small", seed=1,
                      backend="inline")
    try:
        assert '"G9"' not in server.describe({}).content["experiments"]   # the shared examples/report.json
    finally:
        server.shutdown()
