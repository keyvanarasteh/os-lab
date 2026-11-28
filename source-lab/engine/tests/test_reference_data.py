"""The generated Source engine map is deterministic, bounded and drift-checked."""

import importlib.util
import json
import os
import sys

REPO_ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
SCRIPT = os.path.join(REPO_ROOT, "source-lab", "scripts", "build_reference_data.py")


def load_script():
    spec = importlib.util.spec_from_file_location("build_reference_data", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_reference_in_the_repository_is_current():
    script = load_script()
    assert script.check() == 0


def test_the_map_is_deterministic_and_covers_the_engine_package():
    script = load_script()
    first = script.build_engine_map()
    second = script.build_engine_map()
    assert first == second
    assert first["kind"] == "source-engine-map"
    assert first["moduleCount"] == len(first["nodes"]) > 50
    assert first["symbolCount"] == sum(len(node["data"]["symbols"]) for node in first["nodes"])
    assert [node["id"] for node in first["nodes"]] == sorted(node["id"] for node in first["nodes"])
    assert all(node["data"]["path"].startswith("source-lab/engine/source_lab/") for node in first["nodes"])
    assert not any("/tests/" in node["data"]["path"] for node in first["nodes"])
    assert first["digest"].startswith("sha256:")


def test_edges_only_point_at_real_modules():
    script = load_script()
    engine_map = script.build_engine_map()
    known = {node["id"] for node in engine_map["nodes"]}
    for edge in engine_map["edges"]:
        assert edge["source"] in known
        assert edge["target"] in known or any(item.startswith(edge["target"] + ".") for item in known)
        assert edge["type"] == "import"


def test_curated_blocks_survive_and_the_dead_graph_goes(tmp_path):
    script = load_script()
    document = json.loads(open(script.REFERENCE, encoding="utf-8").read())
    updated = script.compose(document, script.build_engine_map(), date="2026-01-01")
    assert "graph" not in updated["data"]
    assert updated["data"]["engineMap"]["kind"] == "source-engine-map"
    for key in script.CURATED:
        assert updated["data"][key] == document["data"][key], key
    assert updated["generated"]["date"] == "2026-01-01"
    assert updated["generated"]["curated"] == list(script.CURATED)


def test_a_new_module_changes_the_digest(tmp_path):
    script = load_script()
    package = tmp_path / "engine" / "source_lab"
    (package / "nested").mkdir(parents=True)
    (package / "__init__.py").write_text('"""Root."""\n')
    (package / "alpha.py").write_text('"""Alpha."""\nfrom . import beta\n\n\ndef run():\n    return 1\n')
    (package / "beta.py").write_text('"""Beta."""\nfrom source_lab import alpha\n')
    (package / "nested" / "__init__.py").write_text('"""Nested."""\n')
    before = script.build_engine_map(str(package))
    assert [node["id"] for node in before["nodes"]] == [
        "source_lab", "source_lab.alpha", "source_lab.beta", "source_lab.nested"]
    # `from source_lab import alpha` runs the package __init__ and imports the submodule.
    assert {edge["target"] for edge in before["edges"]} == {
        "source_lab", "source_lab.alpha", "source_lab.beta"}
    (package / "gamma.py").write_text('"""Gamma."""\n')
    after = script.build_engine_map(str(package))
    assert after["moduleCount"] == before["moduleCount"] + 1
    assert after["digest"] != before["digest"]


def test_a_broken_module_is_a_clear_error_not_a_traceback(tmp_path):
    script = load_script()
    package = tmp_path / "source_lab"
    package.mkdir()
    (package / "bad.py").write_text("def broken(:\n")
    try:
        script.build_engine_map(str(package))
    except SystemExit as error:
        assert "cannot parse" in str(error)
    else:  # pragma: no cover - the guard must fire
        raise AssertionError("a syntax error must stop generation")
