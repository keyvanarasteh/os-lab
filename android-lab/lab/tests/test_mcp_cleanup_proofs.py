"""The proof behind every Cleanup Lab "verified" slot in console/mcp_verification.json.

Each tool is called through the MCP server, the way a host calls it. Everything runs on
a temporary HOME. Where a tool would reach outside it (containers, simulators,
emulators, elevation, relocation, the Trash, System Settings), the engine's last step
is replaced by a fake: that proves the wiring, the confirm gate, single-use previews and
the audit record, **not** the external program. Widget and app proofs check that the
answer links the registered ui:// resource and that the resource is served.
"""
import json
import os
import re
import subprocess
import sys
import time
from types import SimpleNamespace

import pytest

REPO_ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
sys.path.insert(0, os.path.join(REPO_ROOT, "console"))
sys.path.insert(0, os.path.join(REPO_ROOT, "cleanup-lab", "engine"))
sys.path.insert(0, os.path.dirname(__file__))

import cleanup_api  # noqa: E402
import mcp_server  # noqa: E402
from cleanup_lab import containers, emulators, permissions, privilege, relocation, simulators, trash  # noqa: E402
from test_cleanup_console import catalog_cache_target, clean_jobs, limit_review_catalog  # noqa: E402,F401

REGISTRY = os.path.join(REPO_ROOT, "console", "mcp_verification.json")
PROOF = "android-lab/lab/tests/test_mcp_cleanup_proofs.py"


def rpc(method, params):
    return mcp_server.handle({"jsonrpc": "2.0", "id": 1, "method": method, "params": params})


def call(name, args=None):
    """Call one tool; a successful answer must carry the UI resource the registry names."""
    result = rpc("tools/call", {"name": name, "arguments": args or {}})["result"]
    payload = json.loads(result["content"][0]["text"])
    if not result["isError"]:
        with open(REGISTRY, encoding="utf-8") as handle:
            slots = json.load(handle)["tools"][name]
        for kind in ("widget", "app"):
            if slots[kind]["status"] == "verified":
                uri = slots[kind]["resourceUri"]
                assert result["_meta"]["ui"]["resourceUri"] == uri, name
                assert isinstance(result.get("structuredContent"), dict), name
                assert rpc("resources/read", {"uri": uri})["result"]["contents"][0]["text"], name
    return result["isError"], payload


def ok(name, args=None):
    failed, payload = call(name, args)
    assert not failed, (name, payload)
    return payload


def refused(name, args=None):
    failed, payload = call(name, args)
    assert failed and payload["error"], (name, payload)
    return payload


def finished(job):
    assert job["state"] == "done", job
    return job


@pytest.fixture
def home(tmp_path, monkeypatch):
    target = catalog_cache_target(tmp_path, monkeypatch)
    os.makedirs(os.path.join(target, "app"))
    with open(os.path.join(target, "app", "big.bin"), "wb") as handle:
        handle.write(b"x" * (2 * 1024 * 1024))
    return tmp_path


def test_status_and_inventory_tools(home):
    assert ok("cleanup_status")["state"]
    assert ok("cleanup_catalog")["entries"]
    assert ok("cleanup_volumes")["volumes"] is not None
    assert "permissions" in ok("cleanup_permissions")
    assert "entries" in ok("cleanup_history")
    assert ok("cleanup_widget")["schemaVersion"]
    assert ok("cleanup_widget_refresh")["schemaVersion"]
    assert ok("cleanup_app_overview")["status"]
    assert "bookmarks" in ok("cleanup_app_settings")


def test_scan_suggest_plan_review_clean_and_jobs(home, monkeypatch):
    limit_review_catalog(monkeypatch)
    scan = finished(ok("cleanup_scan", {"entryIds": ["system.user-caches"], "timeoutSeconds": 120}))
    assert ok("cleanup_job", {"jobId": scan["id"]})["state"] == "done"
    assert ok("cleanup_job_cancel", {"jobId": scan["id"]})["id"] == scan["id"]
    assert ok("cleanup_suggest", {"jobId": scan["id"]})["items"]
    assert ok("cleanup_recommendations")["bookmarks"] is not None
    refused("cleanup_recommendations_apply", {"sections": ["preferences"], "confirm": False})
    assert ok("cleanup_recommendations_apply", {"sections": ["preferences"], "confirm": True})["applied"]
    assert ok("cleanup_review", {"entryIds": ["system.user-caches"], "timeoutSeconds": 120})["stage"] == "plan"
    assert ok("cleanup_app_review", {"entryIds": ["system.user-caches"], "timeoutSeconds": 120})["plan"]
    plan = ok("cleanup_plan", {"entryIds": ["system.user-caches"], "timeoutSeconds": 120})["plan"]
    plan_id = plan["result"]["planId"]
    refused("cleanup_clean", {"planId": plan_id, "confirm": False})
    finished(ok("cleanup_clean", {"planId": plan_id, "confirm": True, "timeoutSeconds": 120}))
    refused("cleanup_clean", {"planId": plan_id, "confirm": True})


def test_preferences_monitor_and_bookmarks(home):
    ok("cleanup_preferences_save", {"suggestion": {"mode": "extended"}})
    assert ok("cleanup_preferences")["suggestion"]["mode"] == "extended"
    config = {"enabled": False, "intervalSeconds": 300, "cooldownSeconds": 3600,
              "volumes": [{"mountPoint": "", "minFreeBytes": 1, "minFreePercent": 5, "enabled": True}]}
    assert ok("cleanup_monitor_config", {"config": config})["showApp"] is True
    assert ok("cleanup_monitor")["enabled"] is False
    ok("cleanup_monitor_evaluate")
    ok("cleanup_bookmark_add", {"entryId": "system.user-caches"})
    ok("cleanup_bookmark_update", {"entryId": "system.user-caches", "quickClean": True})
    assert ok("cleanup_bookmarks")["bookmarks"][0]["quickClean"] is True
    assert ok("cleanup_quick_clean_plan", {"timeoutSeconds": 120})["plan"]["state"] == "done"
    assert ok("cleanup_bookmark_remove", {"entryId": "system.user-caches"})["bookmarks"] == []


def test_explorer_deep_and_measurement_jobs(home):
    roots = ok("cleanup_explorer_roots")["roots"]
    deep = ok("cleanup_deep_roots")["roots"]
    os.makedirs(os.path.join(str(home), "Documents"), exist_ok=True)
    available = [item["id"] for item in ok("cleanup_explorer_roots")["roots"] if item["available"]]
    assert roots is not None and deep is not None and available
    finished(ok("cleanup_explorer_scan", {"rootId": available[0], "timeoutSeconds": 120}))
    deep_ids = [item["id"] for item in ok("cleanup_deep_roots")["roots"] if item["available"]]
    finished(ok("cleanup_deep_scan", {"rootIds": deep_ids[:1], "timeoutSeconds": 120}))
    for name in ("cleanup_vms_scan", "cleanup_packages_scan", "cleanup_leftovers_scan"):
        assert ok(name, {"timeoutSeconds": 120})["kind"]


def test_reveal_and_permission_helpers_open_only_fixed_targets(home, monkeypatch):
    opened = []

    def run(argv, **_kwargs):
        opened.append(argv)
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(cleanup_api.subprocess, "run", run)
    monkeypatch.setattr(cleanup_api, "_host_app", lambda: {"path": "/Applications/os-lab.app", "bundleId": "demo.id"})
    monkeypatch.setattr(permissions, "settings_urls", lambda *_a, **_k: ["x-apple.systempreferences:demo"])
    ok("cleanup_reveal", {"entryId": "system.user-caches"})
    ok("cleanup_permissions_open", {"permissionId": "macos-full-disk-access"})
    ok("cleanup_permissions_reveal_app")
    refused("cleanup_permissions_reset", {"confirm": False})
    ok("cleanup_permissions_reset", {"confirm": True})
    assert ["tccutil", "reset", "SystemPolicyAllFiles", "demo.id"] in opened
    assert len(opened) >= 4


def preview_then_run(preview_tool, run_tool, preview_args):
    preview = ok(preview_tool, preview_args)
    run = {"previewId": preview["previewId"], "timeoutSeconds": 60}
    refused(run_tool, dict(run, confirm=False))
    finished(ok(run_tool, dict(run, confirm=True)))
    refused(run_tool, dict(run, confirm=True))  # single use


def completed(kind):
    return lambda *_a, **_k: {"kind": kind, "actionId": "demo", "status": "completed", "candidateCount": 1,
                              "devices": [], "command": ["demo"], "bytesFreed": 1, "bytesRemoved": 1}


def plan_fake(**extra):
    return SimpleNamespace(action_id="demo", risk="low", count=1, bytes=1, devices=(), argv=("demo",),
                           created_at=time.time(), **extra)


def test_container_simulator_and_emulator_flows(home, monkeypatch):
    for name in ("cleanup_containers", "cleanup_simulators", "cleanup_emulators"):
        ok(name)
    monkeypatch.setattr(containers, "preview",
                        lambda *_a, **_k: (plan_fake(engine="docker", prune_argv=("prune",)), []))
    monkeypatch.setattr(containers, "execute", completed("containers"))
    preview_then_run("cleanup_containers_preview", "cleanup_containers_prune", {"actionId": "demo"})
    for module, kind in ((simulators, "simulators"), (emulators, "emulators")):
        monkeypatch.setattr(module, "preview", lambda *_a, **_k: plan_fake())
        monkeypatch.setattr(module, "execute", completed(kind))
        preview_then_run("cleanup_{0}_preview".format(kind), "cleanup_{0}_run".format(kind), {"actionId": "demo"})


def test_privileged_trash_and_relocation_flows(home, monkeypatch):
    ok("cleanup_privileged")
    monkeypatch.setattr(privilege, "preview", lambda *_a, **_k: (
        plan_fake(elevation="osascript", total_bytes=1, elevation_argv=("demo",), platform="macos"), {}))
    monkeypatch.setattr(privilege, "execute", completed("privileged"))
    preview_then_run("cleanup_privileged_preview", "cleanup_privileged_run", {"actionId": "demo"})
    monkeypatch.setattr(trash, "preview", lambda: trash.Preview("trash.empty", 1, ("demo",), time.time(), "macos"))
    monkeypatch.setattr(trash, "execute", completed("trash"))
    preview_then_run("cleanup_trash_preview", "cleanup_trash_empty", {})

    assert "entries" in ok("cleanup_relocation")
    monkeypatch.setattr(relocation, "build_plan", lambda *_a, **_k: {"entryId": "developers.npm", "action": "move"})
    monkeypatch.setattr(relocation, "execute", lambda *_a, **_k: {
        "entryId": "developers.npm", "action": "move", "status": "completed", "cancelled": False})
    job = finished(ok("cleanup_relocation_plan",
                      {"action": "move", "entryId": "developers.npm", "destination": "/demo", "timeoutSeconds": 60}))
    run = {"previewId": job["result"]["previewId"], "timeoutSeconds": 60}
    refused("cleanup_relocation_run", dict(run, confirm=False))
    finished(ok("cleanup_relocation_run", dict(run, confirm=True)))


def test_storage_config_and_custom_entries(home):
    report = ok("cleanup_simulator_storage")
    if report["available"]:
        ok("cleanup_simulator_storage_save", {"config": {"destination": None, "suggest": False}})
    else:  # no simulators on this host: the save says why instead of writing
        refused("cleanup_simulator_storage_save", {"config": {"suggest": False}})
    folder = os.path.join(str(home), "MyCache")
    os.makedirs(folder)
    entry_id = ok("cleanup_custom_entries_add", {"name": "My Cache", "path": folder})["entries"][0]["id"]
    refused("cleanup_custom_entries_remove", {"entryId": entry_id, "confirm": False})
    assert ok("cleanup_custom_entries_remove", {"entryId": entry_id, "confirm": True})["entries"] == []


def test_every_cleanup_tool_is_proven_here_and_the_registry_says_so():
    with open(__file__, encoding="utf-8") as handle:
        source = handle.read()
    named = set(re.findall(r'"(cleanup_[a-z_]+)"', source))
    named |= {"cleanup_{0}_{1}".format(kind, step) for kind in ("simulators", "emulators")
              for step in ("preview", "run")}
    tools = {tool["name"] for tool in mcp_server.TOOLS if tool["name"].startswith("cleanup_")}
    assert tools - named == set(), "tools without a call in this file"
    with open(REGISTRY, encoding="utf-8") as handle:
        registry = json.load(handle)["tools"]
    for name in sorted(tools):
        slot = registry[name]["engineUsage"]
        assert slot["status"] == "verified" and slot["proof"] == PROOF, name
