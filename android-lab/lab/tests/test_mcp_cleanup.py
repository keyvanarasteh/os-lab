"""CUX-10: the Cleanup Lab MCP tools run the same engine and guards as the dashboard."""
import json
import os
import sys

import pytest

REPO_ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
sys.path.insert(0, os.path.join(REPO_ROOT, "console"))
sys.path.insert(0, os.path.join(REPO_ROOT, "cleanup-lab", "engine"))
sys.path.insert(0, os.path.dirname(__file__))

import mcp_server  # noqa: E402
from test_cleanup_console import catalog_cache_target, clean_jobs, limit_review_catalog  # noqa: E402,F401


def rpc(name, args=None):
    reply = mcp_server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "args": args or {}}})
    payload = json.loads(reply["result"]["content"][0]["text"])
    return reply["result"]["isError"], payload


def test_every_cleanup_tool_is_listed_with_a_schema():
    listed = mcp_server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})["result"]["tools"]
    names = {tool["name"] for tool in listed}
    expected = {"cleanup_status", "cleanup_catalog", "cleanup_volumes", "cleanup_monitor", "cleanup_permissions", "cleanup_bookmarks",
                "cleanup_history", "cleanup_widget", "cleanup_preferences", "cleanup_job", "cleanup_scan", "cleanup_suggest",
                "cleanup_review", "cleanup_quick_clean_plan", "cleanup_plan", "cleanup_clean", "cleanup_job_cancel",
                "cleanup_preferences_save", "cleanup_monitor_config", "cleanup_monitor_evaluate", "cleanup_bookmark_add",
                "cleanup_bookmark_update", "cleanup_bookmark_remove", "cleanup_reveal", "cleanup_permissions_open",
                "cleanup_permissions_reveal_app", "cleanup_permissions_reset", "cleanup_widget_refresh",
                "cleanup_app_overview", "cleanup_app_review", "cleanup_app_settings",
                "cleanup_recommendations", "cleanup_recommendations_apply",
                "cleanup_trash_preview", "cleanup_trash_empty"}
    assert expected <= names
    assert "macos_stop" in names  # the macOS tools are still there
    assert "macos_request_access" in names
    assert all(tool["inputSchema"]["type"] == "object" for tool in listed)
    cleanup = [tool for tool in listed if tool["name"].startswith("cleanup_")]
    assert all("annotations" in tool for tool in cleanup)
    assert any(tool.get("_meta", {}).get("ui", {}).get("resourceUri", "").startswith("ui://os-lab/cleanup/")
               for tool in cleanup)


def test_cleanup_widgets_and_apps_are_declared_resources():
    caps = mcp_server.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})["result"]["capabilities"]
    assert "resources" in caps
    assert "io.modelcontextprotocol/ui" in caps.get("extensions", {})
    resources = mcp_server.handle({"jsonrpc": "2.0", "id": 2, "method": "resources/list"})["result"]["resources"]
    uris = {item["uri"] for item in resources}
    assert "ui://os-lab/cleanup/widgets/review.html" in uris
    assert "ui://os-lab/cleanup/apps/overview.html" in uris
    body = mcp_server.handle({"jsonrpc": "2.0", "id": 3, "method": "resources/read",
                              "params": {"uri": "ui://os-lab/cleanup/widgets/status.html"}})
    html = body["result"]["contents"][0]["text"]
    assert "html" in body["result"]["contents"][0]["mimeType"]
    assert "__oslabUi" in html


def test_permissions_reset_needs_confirm(tmp_path, monkeypatch):
    catalog_cache_target(tmp_path, monkeypatch)
    failed, payload = rpc("cleanup_permissions_reset", {"confirm": False})
    assert failed and payload["code"] == "CONFIRM_REQUIRED"


def test_prompts_and_verification_registry_are_advertised():
    caps = mcp_server.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})["result"]["capabilities"]
    assert "prompts" in caps
    prompts = mcp_server.handle({"jsonrpc": "2.0", "id": 2, "method": "prompts/list"})["result"]["prompts"]
    names = {item["name"] for item in prompts}
    assert {"cleanup_review_flow", "mcp_coverage_status", "mcp_gap_plan", "mcp_verify_tool"} <= names
    got = mcp_server.handle({"jsonrpc": "2.0", "id": 3, "method": "prompts/get",
                             "params": {"name": "mcp_coverage_status", "arguments": {"section": "cleanup"}}})
    text = got["result"]["messages"][0]["content"]["text"]
    assert "cleanup" in text.lower()
    import mcp_ui  # noqa: F401
    from pathlib import Path
    registry = json.loads(Path(mcp_server.REPO_ROOT, "console", "mcp_verification.json").read_text())
    assert registry["tools"]["cleanup_review"]["engineUsage"]["status"] in ("none", "pending", "verified", "n/a")
    assert registry["sections"]["android"]["engineUsage"]["status"] in ("pending", "verified")
    assert "android_status" in registry["tools"]


def test_review_scans_suggests_and_plans_but_never_cleans(tmp_path, monkeypatch):
    target = catalog_cache_target(tmp_path, monkeypatch)
    limit_review_catalog(monkeypatch)
    with open(os.path.join(target, "big.bin"), "wb") as handle:
        handle.write(b"x" * (2 * 1024 * 1024))
    failed, review = rpc("cleanup_review", {"entryIds": ["system.user-caches"], "timeoutSeconds": 120})  # the plan is limited to the temp tree
    assert not failed
    assert review["stage"] == "plan"
    assert "system.user-caches" in [item["id"] for item in review["suggestion"]["items"]]
    assert {row["entryId"] for row in review["plan"]["result"]["items"]} == {"system.user-caches"}
    assert review["plan"]["state"] == "done" and review["plan"]["result"]["totals"]["ready"] >= 1
    assert os.path.exists(os.path.join(target, "big.bin")), "review must not remove anything"
    # Cleaning needs an explicit confirmation, and refuses without it.
    failed, refusal = rpc("cleanup_clean", {"planId": review["plan"]["result"]["planId"], "confirm": False})
    assert failed and refusal["code"] == "CONFIRM_REQUIRED"
    assert os.path.exists(os.path.join(target, "big.bin"))
    failed, result = rpc("cleanup_clean", {"planId": review["plan"]["result"]["planId"], "confirm": True, "timeoutSeconds": 120})
    assert not failed and result["state"] == "done", result["error"]
    assert result["result"]["mode"] == "trash"
    assert not os.path.exists(os.path.join(target, "big.bin"))


def test_tools_refuse_paths_unknown_arguments_and_unknown_ids(tmp_path, monkeypatch):
    catalog_cache_target(tmp_path, monkeypatch)
    for name, args in (("cleanup_scan", {"entryIds": ["no.such-entry"]}), ("cleanup_reveal", {"entryId": "/etc"}),
                       ("cleanup_status", {"path": "/"}), ("cleanup_clean", {"planId": "x", "confirm": True, "mode": "delete"}),
                       ("cleanup_suggest", {"jobId": "nope"})):
        failed, payload = rpc(name, args)
        assert failed and payload["error"], name


def test_preferences_and_monitor_settings_round_trip_through_the_tools(tmp_path, monkeypatch):
    catalog_cache_target(tmp_path, monkeypatch)
    failed, saved = rpc("cleanup_preferences_save", {"suggestion": {"mode": "extended", "exclude": ["developers.npm"]}})
    assert not failed and saved["suggestion"]["mode"] == "extended"
    assert rpc("cleanup_preferences")[1]["suggestion"]["exclude"] == ["developers.npm"]
    failed, bad = rpc("cleanup_preferences_save", {"suggestion": {"mode": "wild"}})
    assert failed
    config = {"enabled": False, "intervalSeconds": 300, "cooldownSeconds": 3600, "reminderSeconds": 3600, "notify": False,
              "volumes": [{"mountPoint": "", "minFreeBytes": 1, "minFreePercent": 5, "criticalFreeBytes": 1, "enabled": True}]}
    failed, monitor = rpc("cleanup_monitor_config", {"config": config})
    assert not failed and monitor["reminderSeconds"] == 3600 and monitor["notify"] is False


def test_cleanup_tools_do_not_run_inside_a_macos_task():
    result = mcp_server.run_task({"steps": [{"tool": "cleanup_clean", "args": {"planId": "x", "confirm": True}}]})
    assert result["failures"] == 1
    assert "not available inside macos_task" in result["transcript"][0]["error"]


def test_cached_scan_answers_at_once_and_feeds_a_suggestion(tmp_path, monkeypatch):
    target = catalog_cache_target(tmp_path, monkeypatch)
    with open(os.path.join(target, "big.bin"), "wb") as handle:
        handle.write(b"x" * (2 * 1024 * 1024))
    failed, empty = rpc("cleanup_scan", {"cached": True})
    assert not failed and empty["available"] is False
    failed, refusal = rpc("cleanup_suggest", {})
    assert failed and "cached scan" in refusal["error"]
    failed, job = rpc("cleanup_scan", {"entryIds": ["system.user-caches"], "timeoutSeconds": 120})
    assert not failed and job["state"] == "done"
    failed, cached = rpc("cleanup_scan", {"cached": True})
    assert not failed and cached["available"] and not cached["complete"]
    assert cached["entries"][0]["id"] == "system.user-caches" and cached["entries"][0]["sizeBytes"] >= 2 * 1024 * 1024
    assert "developers.npm" in cached["unmeasured"]
    failed, suggestion = rpc("cleanup_suggest", {})
    assert not failed and [item["id"] for item in suggestion["items"]] == ["system.user-caches"]
    assert "developers.npm" in suggestion["cache"]["unmeasured"]


def test_recommendations_preview_then_confirmed_apply(tmp_path, monkeypatch):
    target = catalog_cache_target(tmp_path, monkeypatch)
    with open(os.path.join(target, "big.bin"), "wb") as handle:
        handle.write(b"x" * (2 * 1024 * 1024))
    assert not rpc("cleanup_scan", {"entryIds": ["system.user-caches"], "timeoutSeconds": 120})[0]
    failed, report = rpc("cleanup_recommendations")
    assert not failed, report
    assert report["monitor"]["config"]["enabled"] and report["monitor"]["config"]["showApp"]
    assert rpc("cleanup_bookmarks")[1]["bookmarks"] == [], "a recommendation changes nothing"
    failed, refusal = rpc("cleanup_recommendations_apply", {"sections": ["monitor"], "confirm": False})
    assert failed and refusal["code"] == "CONFIRM_REQUIRED"
    failed, applied = rpc("cleanup_recommendations_apply",
                          {"sections": ["monitor", "preferences", "bookmarks"], "confirm": True})
    assert not failed, applied
    assert rpc("cleanup_monitor")[1]["enabled"] is True
    failed, bad = rpc("cleanup_recommendations_apply", {"sections": ["everything"], "confirm": True})
    assert failed


def test_large_job_answers_are_summarised():
    import mcp_compact

    ids = ["developers.%d" % index for index in range(100)]
    scan = mcp_compact.job({"kind": "scan", "state": "done", "request": {"entryIds": ids},
                            "result": {"entries": [{"id": item, "sizeBytes": 1} for item in ids], "totals": {}}})
    assert scan["request"] == {"entryCount": 100} and len(scan["result"]["largest"]) == mcp_compact.TOP
    items = [{"status": "installed" if index % 2 else "orphan", "sizeBytes": index} for index in range(500)]
    left = mcp_compact.job({"kind": "macos-leftovers", "state": "done", "result": {"items": items}})["result"]
    assert len(left["items"]) == mcp_compact.MAX_LEFTOVERS and left["omittedItems"] == 500 - mcp_compact.MAX_LEFTOVERS
    assert left["statusCounts"] == {"installed": 250, "orphan": 250}
    node = {"children": [{"sizeBytes": 1, "children": [{"sizeBytes": 1, "children": [{"sizeBytes": 1, "children": [{}]}]}]}]}
    tree = mcp_compact.job({"kind": "explorer", "state": "done", "result": {"tree": node}})["result"]["tree"]
    assert tree["children"][0]["children"][0]["omittedChildren"] == 1


def test_a_waiting_cleanup_call_does_not_block_the_server(monkeypatch):
    import io
    import threading

    release = threading.Event()
    real = mcp_server.handle

    def slow(message):
        if (message.get("params") or {}).get("name") == "cleanup_scan":
            assert release.wait(30), "the next request never got through"
            return {"jsonrpc": "2.0", "id": message["id"], "result": {}}
        reply = real(message)
        release.set()
        return reply

    lines = [{"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "cleanup_scan"}},
             {"jsonrpc": "2.0", "id": 2, "method": "ping"}]
    out = io.StringIO()
    monkeypatch.setattr(mcp_server, "handle", slow)
    monkeypatch.setattr(sys, "stdin", io.StringIO("".join(json.dumps(line) + "\n" for line in lines)))
    monkeypatch.setattr(sys, "stdout", out)
    mcp_server.main()
    assert [json.loads(line)["id"] for line in out.getvalue().splitlines()] == [2, 1]


def test_emptying_the_trash_needs_a_preview_and_confirmation(tmp_path, monkeypatch):
    catalog_cache_target(tmp_path, monkeypatch)
    from cleanup_lab import trash

    runs = []
    monkeypatch.setattr(trash, "preview", lambda: trash.Preview("trash.empty", 3, ("fake",), __import__("time").time(), "macos"))
    monkeypatch.setattr(trash, "execute", lambda plan: runs.append(plan) or {
        "kind": "trash", "actionId": plan.action_id, "status": "completed", "candidateCount": plan.count,
        "devices": [], "command": ["fake"], "bytesFreed": 5, "finishedAt": 1})
    failed, preview = rpc("cleanup_trash_preview")
    assert not failed and preview["candidateCount"] == 3
    failed, refusal = rpc("cleanup_trash_empty", {"previewId": preview["previewId"], "confirm": False})
    assert failed and refusal["code"] == "CONFIRM_REQUIRED" and not runs
    failed, job = rpc("cleanup_trash_empty", {"previewId": preview["previewId"], "confirm": True})
    assert not failed and job["state"] == "done" and len(runs) == 1
    failed, used = rpc("cleanup_trash_empty", {"previewId": preview["previewId"], "confirm": True})
    assert failed and len(runs) == 1
