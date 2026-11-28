"""Web Sec Lab first run and the dashboard's scope editor."""
import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
CONSOLE = ROOT / "console"
if str(CONSOLE) not in sys.path:
    sys.path.insert(0, str(CONSOLE))

import scope_guard  # noqa: E402
import websec_api  # noqa: E402
import websec_control  # noqa: E402

STATEMENT = "I own this host and may test it"


@pytest.fixture
def root(tmp_path, monkeypatch):
    """An empty installation: no manifest, no storage, no overrides."""
    monkeypatch.delenv("OSLAB_SCOPE_FILE", raising=False)
    monkeypatch.delenv("WEBSEC_STORAGE", raising=False)
    return str(tmp_path)


def manifest(root):
    return Path(root) / "scope.json"


def test_the_starter_scope_covers_only_this_computer(root):
    assert websec_control.ensure_scope(root)["created"] is True
    scope = scope_guard.load_scope(root=root)
    assert list(scope.rules["hosts"]) == ["127.0.0.0/8", "::1", "localhost"]
    assert scope.rules["packages"] == [] and scope.rules["devices"] == [] and scope.rules["paths"] == []
    assert scope_guard.check("host", "127.0.0.1", scope).allowed
    assert not scope_guard.check("host", "192.168.1.10", scope).allowed
    assert not scope_guard.check("host", "example.com", scope).allowed
    view = websec_control.scope_view(root)
    assert view["starter"] and view["createdByOsLab"] and view["editable"]
    if os.name == "posix":
        assert manifest(root).stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize("content", ["not json", '{"version": 1}', ""])
def test_an_existing_manifest_is_never_overwritten(root, content):
    manifest(root).write_text(content, encoding="utf-8")
    assert websec_control.ensure_scope(root)["created"] is False
    assert manifest(root).read_text(encoding="utf-8") == content
    view = websec_control.scope_view(root)
    assert view["editable"] is False and view["readOnlyReason"]
    with pytest.raises(scope_guard.ScopeManifestError):
        websec_control.add_scope_hosts(root, ["app.test"], STATEMENT)
    assert manifest(root).read_text(encoding="utf-8") == content


def test_a_manifest_named_by_the_environment_is_not_created(root, tmp_path, monkeypatch):
    chosen = tmp_path / "elsewhere.json"
    monkeypatch.setenv("OSLAB_SCOPE_FILE", str(chosen))
    assert websec_control.ensure_scope(root) == {"path": str(chosen), "created": False}
    assert not chosen.exists() and not manifest(root).exists()


def test_adding_and_removing_hosts_validates_and_records_the_statement(root):
    websec_control.ensure_scope(root)
    view = websec_control.add_scope_hosts(root, ["App.Test", "10.0.0.5"], STATEMENT)
    assert {"app.test", "10.0.0.5"} <= set(view["hosts"])
    assert STATEMENT in view["authorization"] and not view["starter"] and view["createdByOsLab"]
    view = websec_control.remove_scope_host(root, "app.test")
    assert "app.test" not in view["hosts"]
    assert scope_guard.check("host", "10.0.0.5", scope_guard.load_scope(root=root)).allowed
    assert list(Path(root).glob(".scope-*")) == []


@pytest.mark.parametrize("hosts, statement", [
    ([], STATEMENT), (["app.test"], ""), (["app.test"], "ok"), (["8.8.8.8"], STATEMENT),
    (["*"], STATEMENT), (["0.0.0.0/0"], STATEMENT), (["localhost"], STATEMENT), ("app.test", STATEMENT),
])
def test_a_refused_addition_leaves_the_file_alone(root, hosts, statement):
    websec_control.ensure_scope(root)
    before = manifest(root).read_bytes()
    with pytest.raises(scope_guard.ScopeManifestError):
        websec_control.add_scope_hosts(root, hosts, statement)
    assert manifest(root).read_bytes() == before


def test_removing_an_unlisted_host_is_refused(root):
    websec_control.ensure_scope(root)
    with pytest.raises(scope_guard.ScopeManifestError):
        websec_control.remove_scope_host(root, "example.com")


def test_first_run_creates_storage_once(root, monkeypatch):
    monkeypatch.setenv("WEBSEC_STORAGE", str(Path(root) / "private"))
    calls = []

    class Done:
        returncode, stdout, stderr = 0, "", ""

    def run(args, **kwargs):
        calls.append(args)
        (Path(root) / "private").mkdir()
        return Done()

    (Path(root) / "web-sec").mkdir()
    (Path(root) / "web-sec/run.py").write_text("", encoding="utf-8")
    monkeypatch.setattr(websec_control.subprocess, "run", run)
    first = websec_control.ensure_ready(root)
    assert first["storageCreated"] and first["scopeCreated"] and first["error"] == ""
    second = websec_control.ensure_ready(root)
    assert not second["storageCreated"] and not second["scopeCreated"] and len(calls) == 1


def test_first_run_does_nothing_without_the_lab(root):
    assert websec_control.ensure_ready(root)["error"]
    assert not manifest(root).exists()


def test_the_console_routes_read_and_edit_the_scope(root):
    websec_control.ensure_scope(root)
    api = websec_api.WebSecAPI(root)
    assert api.get("/api/websec/scope", {})["starter"]
    view = api.post("/api/websec/scope/hosts", {"hosts": ["app.test"], "statement": STATEMENT})
    assert "app.test" in view["hosts"]
    view = api.post("/api/websec/scope/hosts/remove", {"host": "app.test"})
    assert "app.test" not in view["hosts"]
    for path, body in (("/api/websec/scope/hosts", {"hosts": ["app.test"], "statement": STATEMENT, "allowPublic": True}),
                       ("/api/websec/scope/hosts/remove", {"host": "nowhere.test"})):
        with pytest.raises(websec_api.WebSecError) as refused:
            api.post(path, body)
        assert refused.value.status == 400
    assert "allowPublic" not in json.loads(manifest(root).read_text(encoding="utf-8"))
