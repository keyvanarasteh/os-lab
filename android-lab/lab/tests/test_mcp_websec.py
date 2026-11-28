"""Web Sec Lab MCP tools run the same console API, engine and scope guard as the workbench."""
import json
import os
import sys
from pathlib import Path

import pytest

REPO_ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
sys.path.insert(0, os.path.join(REPO_ROOT, "console"))
sys.path.insert(0, os.path.dirname(__file__))

import mcp_server  # noqa: E402
import mcp_websec  # noqa: E402
from test_websec_console import forbid_scans  # noqa: E402
import websec_api  # noqa: E402

EXPECTED = {"websec_status", "websec_catalogue", "websec_guides", "websec_preferences", "websec_history",
            "websec_reports", "websec_report", "websec_compare", "websec_job", "websec_review", "websec_scan",
            "websec_scan_cancel", "websec_bulk", "websec_preferences_save", "websec_monitor",
            "websec_monitor_config", "websec_monitor_run", "websec_stats", "websec_favourite",
            "websec_delete_runs", "websec_clear_history", "websec_doctor", "websec_setup", "websec_plugins", "websec_scope",
            "websec_app_workbench", "websec_app_scan", "websec_app_reports", "websec_app_history",
            "websec_app_monitor", "websec_app_setup", "websec_portfolio", "websec_portfolio_edit",
            "websec_portfolio_verify", "websec_notify", "websec_notify_ack",
            "websec_notify_snooze", "websec_notify_config",
            "websec_cve_status", "websec_cve_matches", "websec_cve_triage"}


def rpc(name, args=None, key="arguments"):
    reply = mcp_server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                               "params": {"name": name, key: args or {}}})
    return reply["result"]["isError"], json.loads(reply["result"]["content"][0]["text"])


@pytest.fixture
def lab(tmp_path, monkeypatch):
    scope = tmp_path / "scope.json"
    scope.write_text(json.dumps({
        "version": 1, "name": "mcp test", "author" "ization": "unit test only",
        "expires": "2099-01-01", "hosts": ["localhost"], "packages": [], "devices": [], "paths": [],
    }), encoding="utf-8")
    monkeypatch.setenv("OSLAB_SCOPE_FILE", str(scope))
    monkeypatch.setenv("WEBSEC_STORAGE", str(tmp_path / "storage"))
    api = websec_api.api_for(REPO_ROOT)
    monkeypatch.setattr(api, "storage", tmp_path / "storage")
    monkeypatch.setattr(api, "jobs", {})
    return api


def test_every_websec_ability_is_a_listed_tool_with_a_schema():
    listed = mcp_server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})["result"]["tools"]
    names = {tool["name"] for tool in listed}
    assert EXPECTED <= names
    assert "cleanup_review" in names and "macos_stop" in names  # the other tools are still there
    for tool in listed:
        if tool["name"].startswith("websec_"):
            assert tool["inputSchema"]["type"] == "object"
            assert tool["inputSchema"]["additionalProperties"] is False


def test_read_only_tools_answer_from_the_engine(lab):
    failed, catalogue = rpc("websec_catalogue")
    assert not failed
    by_id = {module["id"]: module for module in catalogue["modules"]}
    assert by_id["port_exposure"]["active"] is True and by_id["tls_health"]["guide"] == "tls"
    failed, guides = rpc("websec_guides")
    assert not failed and guides["guides"]
    failed, prefs = rpc("websec_preferences")
    assert not failed and prefs["preferences"]["scan"]["preset"] == "standard"
    failed, saved = rpc("websec_preferences_save", {"preferences": {"scan": {"preset": "quick"}}})
    assert not failed and saved["preferences"]["scan"]["preset"] == "quick"
    # the legacy "args" key still works
    failed, prefs = rpc("websec_preferences", key="args")
    assert not failed and prefs["preferences"]["scan"]["preset"] == "quick"


def test_review_never_scans_and_an_active_scan_needs_confirmation(lab, monkeypatch):
    forbid_scans(monkeypatch, websec_api)
    failed, plan = rpc("websec_review", {"target": "localhost", "preset": "full", "active": True})
    assert not failed
    assert "port_exposure" in plan["intrusive"] and "confirm: true" in plan["next"]
    failed, refusal = rpc("websec_scan", {"target": "localhost", "active": True})
    assert failed and refusal["code"] == "CONFIRM_REQUIRED"
    failed, refusal = rpc("websec_scan", {"target": "localhost", "active": True, "confirm": False})
    assert failed and refusal["code"] == "CONFIRM_REQUIRED"
    assert lab.jobs == {}


def test_scan_waits_for_the_job_and_returns_a_graded_summary(lab, monkeypatch):
    report = {"target": "localhost", "grade": "B", "score": 84, "summary": {"total": 1}, "refused": False,
              "refusal": "", "modules": [{"id": "dns_records", "status": "ok", "findings": 1, "data": {"big": "x"}}],
              "findings": [{"severity": "medium", "module": "dns_records", "title": "No CAA record",
                            "remediation": "Add a CAA record.", "evidence": "..."}]}
    sent = {}

    def start(payload):
        sent.update(payload)
        return {"id": "j1", "state": "running", "kind": "scan", "target": "localhost",
                "preset": "quick", "active": False, "started": 1}

    monkeypatch.setattr(lab, "start_scan", start)
    monkeypatch.setattr(lab, "job", lambda job_id: {"id": job_id, "state": "done", "kind": "scan",
                                                     "target": "localhost", "preset": "quick", "active": False,
                                                     "started": 1, "report": report})
    failed, result = rpc("websec_scan", {"target": "localhost", "preset": "quick", "timeoutSeconds": 5})
    assert not failed
    assert sent == {"target": "localhost", "preset": "quick", "active": False}
    assert result["report"]["grade"] == "B"
    assert result["report"]["findings"] == [{"severity": "medium", "module": "dns_records",
                                             "title": "No CAA record", "remediation": "Add a CAA record."}]
    assert "data" not in result["report"]["modules"][0]


def test_tools_refuse_unknown_arguments_paths_and_out_of_scope_targets(lab, monkeypatch):
    forbid_scans(monkeypatch, websec_api)
    for name, args in (("websec_status", {"path": "/"}), ("websec_scan", {"target": "localhost", "command": "nmap"}),
                       ("websec_report", {"target": "localhost", "name": "../../etc/passwd"}),
                       ("websec_scan", {"target": "localhost", "timeoutSeconds": 0}),
                       ("websec_history", {"limit": "all"}), ("websec_job", {})):
        failed, payload = rpc(name, args)
        assert failed, (name, args)
        assert payload["code"] in ("INVALID_ARGS", "WEBSEC_400"), payload
    failed, payload = rpc("websec_scan", {"target": "example.com"})
    assert failed and payload["code"] == "WEBSEC_403"


def test_compare_defaults_to_the_latest_two_runs(lab, tmp_path):
    folder = tmp_path / "storage" / "reports" / "localhost"
    folder.mkdir(parents=True)
    for name, score, grade in (("20261101T000000Z-80.json", 80, "B"), ("20261124T000000Z-96.json", 96, "A+")):
        (folder / name).write_text(json.dumps({"target": "localhost", "score": score, "grade": grade,
                                               "summary": {}, "findings": [], "modules": []}), encoding="utf-8")
        os.utime(folder / name, (int(name[:8]), int(name[:8])))
    failed, diff = rpc("websec_compare", {"target": "localhost"})
    assert not failed, diff
    assert diff["grade"] == {"current": "A+", "previous": "B"}
    failed, payload = rpc("websec_compare", {"target": "nothing.here"})
    assert failed


def test_monitor_tools_configure_and_run_through_the_engine(lab, monkeypatch):
    forbid_scans(monkeypatch, websec_api)
    failed, status = rpc("websec_monitor")
    assert not failed and status["config"]["enabled"] is False and status["runner"]["alive"] is False
    failed, refusal = rpc("websec_monitor_config", {"config": {"enabled": True, "targets": ["localhost"], "preset": "full"}})
    assert failed and refusal["code"] == "WEBSEC_400"
    failed, saved = rpc("websec_monitor_config", {"config": {"enabled": False, "targets": ["localhost"]}})
    assert not failed and saved["config"]["targets"] == ["localhost"]
    # a check now with the monitor off still runs a forced tick (the scan itself is the engine's)
    monkeypatch.setattr(lab, "_run", lambda args, timeout=20.0: type("R", (), {
        "returncode": 0, "stdout": json.dumps({"newEvents": [], "scanned": ["localhost"]}), "stderr": ""})())
    failed, ran = rpc("websec_monitor_run")
    assert not failed and ran["queued"] is False and ran["lastTick"]["scanned"] == 1


def test_run_management_needs_confirmation_to_delete(lab, tmp_path):
    folder = tmp_path / "storage" / "reports" / "localhost"
    folder.mkdir(parents=True)
    (folder / "20261124T000000Z-96.json").write_text(json.dumps({"target": "localhost", "findings": []}), encoding="utf-8")
    failed, stats = rpc("websec_stats")
    assert not failed and "runs" in stats
    failed, marked = rpc("websec_favourite", {"target": "localhost", "name": "20261124T000000Z-96.json"})
    assert not failed and marked["favourite"] is True
    for name, args in (("websec_delete_runs", {"target": "localhost", "names": ["20261124T000000Z-96.json"]}),
                       ("websec_clear_history", {"all": True, "confirm": False})):
        failed, refusal = rpc(name, args)
        assert failed and refusal["code"] in ("CONFIRM_REQUIRED", "INVALID_ARGS")
    assert (folder / "20261124T000000Z-96.json").exists()
    failed, done = rpc("websec_delete_runs", {"target": "localhost", "names": ["20261124T000000Z-96.json"], "confirm": True})
    assert not failed and done["deleted"] == 1
    failed, refusal = rpc("websec_clear_history", {"confirm": True})
    assert failed and refusal["code"] == "WEBSEC_400"


# ── reports, gates and bulk summaries ────────────────────────────────────────

def _stored(lab, name, **fields):
    folder = lab.storage / "reports" / "localhost"
    folder.mkdir(parents=True, exist_ok=True)
    document = {"target": "localhost", "grade": "B+", "score": 88, "summary": {"total": 2}, "findings": [],
                "modules": [], **fields}
    (folder / name).write_text(json.dumps(document), encoding="utf-8")
    return folder / name


def test_report_returns_a_bounded_document_and_the_cover(lab):
    fixture = json.loads((Path(REPO_ROOT) / "console" / "mcp_widgets" / "websec" / "fixtures" / "report.json")
                         .read_text(encoding="utf-8"))
    fixture["target"] = "localhost"
    _stored(lab, "20261128T120000Z-88.json", **fixture)
    failed, payload = rpc("websec_report", {"target": "localhost", "name": "20261128T120000Z-88.json",
                                            "cover": {"client": "Example Co"}})
    assert not failed, payload
    document = payload["document"]
    assert document["grade"] == fixture["grade"] and document["findings"]
    assert document["cover"]["client"] == "Example Co"
    assert any(module["guide"] for module in document["modules"])
    failed, binary = rpc("websec_report", {"target": "localhost", "name": "20261128T120000Z-88.json",
                                           "format": "pdf"})
    assert not failed and binary["encoding"] == "base64" and binary["bytes"] > 500


def test_scan_compares_with_a_baseline_and_reports_a_gate(lab, monkeypatch):
    baseline = "20261101T000000Z-80.json"
    _stored(lab, baseline, grade="B", score=80, summary={"total": 0}, findings=[])
    report = {"target": "localhost", "grade": "A", "score": 96, "summary": {"total": 1}, "refused": False,
              "refusal": "", "modules": [],
              "findings": [{"severity": "high", "module": "security_analysis", "title": "HSTS is missing"}]}

    def start(payload):
        _stored(lab, "20261128T120000Z-96.json", **report)
        return {"id": "j1", "state": "running", "kind": "scan", "target": "localhost",
                "preset": "quick", "active": False, "started": 1}

    monkeypatch.setattr(lab, "start_scan", start)
    monkeypatch.setattr(lab, "job", lambda job_id: {"id": job_id, "state": "done", "kind": "scan",
                                                     "target": "localhost", "preset": "quick",
                                                     "active": False, "started": 1, "report": report})
    failed, result = rpc("websec_scan", {"target": "localhost", "baseline": baseline, "failOn": "high",
                                         "timeoutSeconds": 5})
    assert not failed, result
    assert result["gate"] == {"failOn": "high", "passed": False, "refused": False, "count": 1,
                              "findings": [{"severity": "high", "module": "security_analysis",
                                            "title": "HSTS is missing"}]}
    assert result["diff"]["grade"] == {"current": "A", "previous": "B"}
    failed, refusal = rpc("websec_scan", {"target": "localhost", "failOn": "urgent"})
    assert failed and refusal["code"] == "INVALID_ARGS"


def test_bulk_csv_and_concurrency_reach_the_console(lab, monkeypatch):
    sent = {}

    def start(payload):
        sent.update(payload)
        return {"id": "b1", "state": "running", "kind": "bulk", "target": "", "preset": "quick",
                "active": False, "started": 1}

    monkeypatch.setattr(lab, "start_bulk", start)
    monkeypatch.setattr(lab, "job", lambda job_id: {
        "id": job_id, "state": "done", "kind": "bulk", "target": "", "preset": "quick", "active": False,
        "started": 1, "results": {"count": 2, "targets": [
            {"target": "a.test", "grade": "A", "score": 96, "summary": {"total": 1}, "error": ""},
            {"target": "b.test", "grade": "", "score": 0, "summary": {}, "error": "outside the declared scope"}]}})
    failed, result = rpc("websec_bulk", {"targets": ["a.test", "b.test"], "format": "csv", "concurrency": 2})
    assert not failed, result
    assert result["csv"].startswith("target,grade,score,findings,error")
    assert '"b.test"' in result["csv"] and "outside the declared scope" in result["csv"]
    assert sent == {"targets": ["a.test", "b.test"], "preset": "quick", "concurrency": 2}
    failed, refusal = rpc("websec_bulk", {"targets": ["a.test"], "concurrency": 99})
    assert failed and refusal["code"] in ("INVALID_ARGS", "WEBSEC_400")


# ── setup, scope, apps and refusals ──────────────────────────────────────────

def test_doctor_setup_and_plugins_answer_from_the_engine(lab):
    failed, setup = rpc("websec_setup")
    assert not failed and setup["storage"]
    failed, doctor = rpc("websec_doctor")
    assert not failed and {"python", "storage", "scope", "dns"} <= {item["check"] for item in doctor["checks"]}
    failed, plugins = rpc("websec_plugins")
    assert not failed and isinstance(plugins["loaded"], list) and plugins["errors"] == []


def test_the_scope_is_readable_and_no_tool_can_change_it(lab):
    path = Path(os.environ["OSLAB_SCOPE_FILE"])
    before = path.read_bytes()
    failed, scope = rpc("websec_scope")
    assert not failed and scope["hosts"] == ["localhost"] and scope["valid"]
    failed, refusal = rpc("websec_scope", {"hosts": ["example.com"]})
    assert failed and refusal["code"] == "INVALID_ARGS"
    listed = mcp_server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})["result"]["tools"]
    assert [tool["name"] for tool in listed if "scope" in tool["name"] and tool["name"].startswith("websec_")] \
        == ["websec_scope"]
    assert path.read_bytes() == before


@pytest.mark.parametrize("name, keys", [
    ("websec_app_workbench", {"status", "preferences", "history", "monitor", "stats"}),
    ("websec_app_scan", {"status", "preferences", "presets", "modules"}),
    ("websec_app_history", {"entries", "stats"}),
    ("websec_app_monitor", {"monitor"}),
    ("websec_app_setup", {"status", "doctor", "plugins", "scope"}),
])
def test_apps_return_what_their_pages_read(lab, name, keys):
    failed, payload = rpc(name)
    assert not failed, payload
    assert keys <= set(payload)


def test_the_reports_app_needs_a_target_or_a_stored_run(lab):
    failed, refusal = rpc("websec_app_reports")
    assert failed and refusal["code"] == "INVALID_ARGS"
    _stored(lab, "20261128T120000Z-88.json")
    failed, payload = rpc("websec_app_reports", {"target": "localhost"})
    assert not failed and payload["reports"][0]["name"] == "20261128T120000Z-88.json"


def test_an_unknown_baseline_is_refused_before_the_scan_starts(lab, monkeypatch):
    started = []
    monkeypatch.setattr(lab, "start_scan", lambda payload: started.append(payload))
    failed, refusal = rpc("websec_scan", {"target": "localhost", "baseline": "20200101T000000Z-1.json"})
    assert failed and refusal["code"] == "WEBSEC_404" and started == []


def test_a_refused_scan_never_passes_a_gate():
    gate = mcp_websec._gate({"refused": True, "findings": []}, "high")
    assert gate["passed"] is False and gate["refused"] is True


def test_portfolio_tools_list_edit_and_verify(lab):
    is_error, payload = rpc("websec_portfolio")
    assert not is_error and payload["count"] == 0
    is_error, refused = rpc("websec_portfolio_edit", {"action": "add", "host": "localhost"})
    assert is_error and "confirm" in json.dumps(refused).lower()
    is_error, added = rpc("websec_portfolio_edit",
                          {"action": "add", "host": "localhost", "label": "Local", "confirm": True})
    assert not is_error, added
    is_error, listed = rpc("websec_portfolio")
    assert not is_error and listed["count"] == 1
    is_error, one = rpc("websec_portfolio", {"target": "localhost"})
    assert not is_error and one["domain"]["label"] == "Local"
    is_error, proof = rpc("websec_portfolio_verify", {"host": "localhost"})
    assert not is_error and proof["proof"]["location"] == "TXT _oslab-websec.localhost"
    is_error, refused = rpc("websec_portfolio_verify",
                            {"host": "localhost", "check": True, "value": "k7Qp2vR9xT4mB8nL1sW6yZ3d"})
    assert is_error and "confirm" in json.dumps(refused).lower()
    is_error, refused = rpc("websec_portfolio_edit", {"action": "add", "host": "example.test", "confirm": True})
    assert is_error and "not covered" in json.dumps(refused)
    is_error, removed = rpc("websec_portfolio_edit",
                            {"action": "remove", "host": "localhost", "confirm": True})
    assert not is_error and removed["removed"] == "localhost"


def test_mcp_cannot_authorize_intrusive_checks(lab):
    rpc("websec_portfolio_edit", {"action": "add", "host": "localhost", "confirm": True})
    failed, refusal = rpc("websec_portfolio_edit", {"action": "active", "host": "localhost", "confirm": True})
    assert failed and refusal["code"] == "INVALID_ARGS"


def test_notification_tools_need_confirmation_and_never_choose_where_a_secret_goes(lab):
    is_error, view = rpc("websec_notify")
    assert not is_error and view["inbox"]["items"] == [] and "passwordEnv" not in json.dumps(view)
    for name, args in (("websec_notify_ack", {"all": True}),
                       ("websec_notify_snooze", {"id": "ntf-0123456789", "days": 1}),
                       ("websec_notify_config", {"config": {}})):
        is_error, refused = rpc(name, args)
        assert is_error and "confirm" in json.dumps(refused).lower()
    for channels in ({"email": {"host": "smtp.example.com"}}, {"email": {"username": "someone"}},
                     {"email": {"passwordEnv": "OSLAB_WEBSEC_SMTP_OTHER"}},
                     {"webhook": {"urlEnv": "OSLAB_WEBSEC_WEBHOOK_OTHER"}}):
        is_error, refused = rpc("websec_notify_config", {"config": {"channels": channels}, "confirm": True})
        assert is_error and refused["code"] == "PERSON_ONLY"
    is_error, saved = rpc("websec_notify_config",
                          {"config": {"quietHours": {"from": "23:00", "to": "06:00"}}, "confirm": True})
    assert not is_error, saved
    is_error, acknowledged = rpc("websec_notify_ack", {"all": True, "confirm": True})
    assert not is_error and acknowledged["acknowledged"] == 0
    is_error, refused = rpc("websec_notify_snooze", {"id": "ntf-0123456789", "days": 1, "confirm": True})
    assert is_error and "not in the inbox" in json.dumps(refused)


def test_cve_tools_read_the_engine_and_triage_needs_confirmation(lab, tmp_path, monkeypatch):
    monkeypatch.setenv("OSLAB_CVE_STORE", str(tmp_path / "cve"))
    is_error, status = rpc("websec_cve_status")
    assert not is_error, status
    assert status["ready"] is False and status["schedule"]["enabled"] is False
    assert {source["id"] for source in status["sources"]} == {"kev", "epss", "nvd", "ghsa", "osv"}
    is_error, matches = rpc("websec_cve_matches")
    assert not is_error and matches["matches"] == []
    decision = {"host": "localhost", "cve": "CVE-2024-0001", "status": "not-affected",
                "reason": "The component is not deployed here."}
    is_error, refused = rpc("websec_cve_triage", decision)
    assert is_error and "confirm" in json.dumps(refused).lower()
    is_error, saved = rpc("websec_cve_triage", {**decision, "confirm": True})
    assert not is_error and saved["entry"]["status"] == "not-affected" and saved["warnings"]["error"] == ""
