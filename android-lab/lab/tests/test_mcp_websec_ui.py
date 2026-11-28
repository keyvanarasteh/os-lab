"""Host-style proofs for the Web Sec widgets and apps (Part B).

A UI host renders the ``ui://os-lab/websec/...`` resource next to a tool result and posts
the result into the page. There is no browser in this suite, so each proof is structural
and data-contract based: the resource reads, the shared helpers are injected, the widget
reads the fields its tool actually returns, every interactive action names a real tool
with typed arguments, and no widget pastes a value into the DOM without escaping.
"""
import json
import os
import re
import sys

REPO_ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
sys.path.insert(0, os.path.join(REPO_ROOT, "console"))

import mcp_server  # noqa: E402
import mcp_ui  # noqa: E402

WEBSEC_UI = dict(mcp_ui.WEBSEC_WIDGET)
WEBSEC_UI.update({f"app:{name}": uri for name, uri in mcp_ui.WEBSEC_APP.items()})
FIXTURE = json.load(open(os.path.join(REPO_ROOT, "console", "mcp_widgets", "websec", "fixtures",
                                      "report.json"), encoding="utf-8"))


def _read(uri):
    reply = mcp_server.handle({"jsonrpc": "2.0", "id": 1, "method": "resources/read",
                               "params": {"uri": uri}})
    return reply["result"]["contents"][0]["text"]


def _tools():
    listed = mcp_server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})["result"]["tools"]
    return {tool["name"]: tool for tool in listed}


def test_every_websec_widget_and_app_reads_with_the_bridge_and_the_kit():
    for label, uri in WEBSEC_UI.items():
        text = _read(uri)
        assert "html" in uri, uri
        assert "__oslabUi" in text, uri
        assert "__oslabWebsec" in text, f"{label} does not load the shared kit"
        assert "<!-- MCP_BRIDGE -->" not in text and "<!-- WEBSEC_KIT -->" not in text, uri
        assert 'id="root"' in text, f"{label} has no mount point"


def test_every_tool_with_a_ui_links_a_resource_that_exists():
    listed = _tools()
    resources = {item["uri"] for item in
                 mcp_server.handle({"jsonrpc": "2.0", "id": 1, "method": "resources/list"})["result"]["resources"]}
    linked = 0
    for name, tool in listed.items():
        if not name.startswith("websec_"):
            continue
        uri = (tool.get("_meta") or {}).get("ui", {}).get("resourceUri")
        if not uri:
            continue
        linked += 1
        assert uri in resources, f"{name} links a missing resource: {uri}"
        assert uri in WEBSEC_UI.values(), f"{name} links a resource outside the Web Sec set: {uri}"
    assert linked >= 20, f"only {linked} Web Sec tools link a UI"


def test_widgets_read_the_fields_their_tools_return():
    """Each widget names the payload fields the console sends; this is the G6-G8 guard."""
    expected = {
        "status": ["state", "requirements", "reasons", "notes"],
        "setup": ["checks", "loaded", "errors", "storage", "scope"],
        "catalogue": ["modules"],
        "guides": ["guides", "reference"],
        "preferences": ["preferences"],
        "review": ["scope", "checks", "intrusive", "runs"],
        "job": ["state", "progress", "report", "diff", "gate"],
        "report": ["document", "findings", "modules", "content", "encoding"],
        "reports": ["reports", "latest"],
        "compare": ["grade", "score", "new", "resolved", "modules"],
        "history": ["entries"],
        "stats": ["runs", "targets", "latest"],
        "bulk": ["results", "csv"],
        "monitor": ["config", "activeWarnings", "events", "notifier"],
    }
    for name, fields in expected.items():
        text = _read(mcp_ui.WEBSEC_WIDGET[name])
        for field in fields:
            assert field in text, f"{name}.html never reads {field}"


def test_every_widget_action_names_a_real_tool():
    listed = set(_tools())
    for label, uri in WEBSEC_UI.items():
        for name in re.findall(r'callTool\("(websec_[a-z_]+)"', _read(uri)):
            assert name in listed, f"{label} calls an unknown tool: {name}"


def test_widgets_escape_target_data_and_never_use_document_write():
    for label, uri in WEBSEC_UI.items():
        text = _read(uri)
        assert "document.write" not in text, label
        assert "innerHTML = \"" not in text or "esc(" in text, label
        # every interactive widget escapes through the kit before building markup
        assert "k.esc(" in text or label in ("app:workbench",), label


def test_the_report_fixture_matches_what_the_report_widget_reads():
    for key in ("target", "grade", "score", "summary", "findings", "modules", "preset", "started_at"):
        assert key in FIXTURE, key
    assert isinstance(FIXTURE["summary"], dict) and "total" in FIXTURE["summary"]
    assert FIXTURE["findings"] and {"severity", "module", "title"} <= set(FIXTURE["findings"][0])
    assert FIXTURE["modules"] and {"id", "status", "findings"} <= set(FIXTURE["modules"][0])


def test_annotations_mark_the_open_world_and_the_local_tools():
    listed = _tools()
    for name in ("websec_scan", "websec_bulk", "websec_monitor_run"):
        assert listed[name]["annotations"]["openWorldHint"] is True, name
    for name in ("websec_status", "websec_review", "websec_report", "websec_monitor",
                 "websec_doctor", "websec_plugins", "websec_app_setup"):
        assert listed[name]["annotations"]["openWorldHint"] is False, name
        assert listed[name]["annotations"]["readOnlyHint"] is True, name
    assert listed["websec_setup"]["annotations"]["idempotentHint"] is True
    for name in ("websec_delete_runs", "websec_clear_history", "websec_scan_cancel"):
        assert listed[name]["annotations"]["destructiveHint"] is True, name
