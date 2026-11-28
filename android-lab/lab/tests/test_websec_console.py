"""Web Sec Lab console contracts: readiness, typed plans and API validation."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
CONSOLE = ROOT / "console"
if str(CONSOLE) not in sys.path:
    sys.path.insert(0, str(CONSOLE))

import oslab  # noqa: E402
import websec_api  # noqa: E402
import websec_control  # noqa: E402

READY = {"version": "0.1.0", "python": "3.9.6", "storage": "/tmp/websec",
         "storage_writable": True, "modules": 29, "plugins": 13, "ready": True,
         "scope": {"valid": True, "name": "unit", "hosts": 1, "expires": "2099-01-01"}}


def test_lab_status_is_ready_with_storage_and_scope(monkeypatch):
    monkeypatch.setattr(websec_control, "readiness", lambda root: dict(READY))
    status = websec_control.lab_status(str(ROOT), "macos")
    assert status["state"] == "ready"
    assert status["provider"] == "native-python"
    assert [action["id"] for action in status["actions"]] == ["status", "doctor", "setup"]
    assert all(item["found"] for item in status["requirements"])


def test_lab_status_needs_a_scope(monkeypatch):
    payload = dict(READY, scope={"valid": False, "reason": "no scope declared"})
    monkeypatch.setattr(websec_control, "readiness", lambda root: payload)
    status = websec_control.lab_status(str(ROOT), "linux")
    assert status["state"] == "needs-setup"
    assert any("scope" in reason.lower() for reason in status["reasons"])


def test_lab_status_is_unavailable_without_the_lab(tmp_path, monkeypatch):
    monkeypatch.setattr(websec_control, "readiness", lambda root: {})
    status = websec_control.lab_status(str(tmp_path), "linux")
    assert status["state"] == "unavailable"
    assert status["provider"] is None


def test_build_plan_returns_a_typed_command():
    plan = websec_control.build_plan(str(ROOT), {"lab": "websec", "action": "doctor"})
    assert plan["program"]
    assert plan["args"][0].endswith("web-sec/run.py")
    assert plan["args"][1] == "doctor"
    assert plan["privileged"] is False
    assert "doctor" in plan["display"]


def test_build_plan_refuses_unknown_actions_and_options():
    with pytest.raises(oslab.PlanError):
        websec_control.build_plan(str(ROOT), {"lab": "websec", "action": "scan"})
    with pytest.raises(oslab.PlanError):
        websec_control.build_plan(str(ROOT), {"lab": "websec", "action": "status",
                                              "options": {"target": "example.test"}})
    with pytest.raises(oslab.PlanError):
        websec_control.build_plan(str(ROOT), {"lab": "other", "action": "status"})


def test_api_validates_a_scan_payload(tmp_path):
    api = websec_api.WebSecAPI(str(tmp_path))
    options = api._validate({"target": "Example.test", "preset": "quick",
                             "modules": ["dns_records"], "scheme": "http"})
    assert options["target"] == "example.test"
    assert options["preset"] == "quick"
    with pytest.raises(websec_api.WebSecError):
        api._validate({"target": "example.test", "extra": True})
    with pytest.raises(websec_api.WebSecError):
        api._validate({"target": "-oops"})
    with pytest.raises(websec_api.WebSecError):
        api._validate({"target": "example.test", "preset": "everything"})
    with pytest.raises(websec_api.WebSecError):
        api._validate({"target": "example.test", "modules": ["../etc/passwd"]})


def test_api_refuses_a_second_scan_and_unknown_routes(tmp_path):
    api = websec_api.WebSecAPI(str(tmp_path))
    api.jobs["running"] = {"id": "running", "state": "running", "target": "example.test",
                           "started": 0.0, "process": None}
    with pytest.raises(websec_api.WebSecError) as conflict:
        api.start_scan({"target": "example.test"})
    assert conflict.value.status == 409
    with pytest.raises(websec_api.WebSecError) as missing:
        api.get("/api/websec/unknown", {})
    assert missing.value.status == 404
    with pytest.raises(websec_api.WebSecError):
        api.job("nope")


def test_api_refuses_report_name_traversal(tmp_path):
    api = websec_api.WebSecAPI(str(tmp_path))
    with pytest.raises(websec_api.WebSecError):
        api.report("example.test", "../../secret.json", "json")
    with pytest.raises(websec_api.WebSecError):
        api.report("example.test", "20260101T000000Z-90.json", "exe")


def test_api_for_is_one_object_per_checkout(tmp_path):
    first = websec_api.api_for(str(tmp_path))
    second = websec_api.api_for(str(tmp_path))
    assert first is second
    assert first.jobs is second.jobs


def test_api_validates_pacing_overrides(tmp_path):
    api = websec_api.WebSecAPI(str(tmp_path))
    options = api._validate({"target": "example.test", "timeout": 12, "deadline": "120"})
    assert options["timeout"] == 12.0
    assert options["deadline"] == 120.0
    with pytest.raises(websec_api.WebSecError):
        api._validate({"target": "example.test", "timeout": 0.5})
    with pytest.raises(websec_api.WebSecError):
        api._validate({"target": "example.test", "timeout": "soon"})
    with pytest.raises(websec_api.WebSecError):
        api._validate({"target": "example.test", "deadline": 900})


def test_start_scan_passes_pacing_to_the_engine(tmp_path, monkeypatch):
    api = websec_api.WebSecAPI(str(tmp_path))
    api.runner = tmp_path / "run.py"
    api.runner.write_text("", encoding="utf-8")
    api.storage = tmp_path / "storage"
    seen = {}

    class FakeProcess:
        pid = 4242

        def poll(self):
            return None

    def fake_popen(args, **kwargs):
        seen["args"] = args
        return FakeProcess()

    monkeypatch.setattr(websec_api.subprocess, "Popen", fake_popen)
    job = api.start_scan({"target": "example.test", "timeout": 12, "deadline": 120})
    assert job["state"] == "running"
    args = seen["args"]
    assert args[args.index("--timeout") + 1] == "12.0"
    assert args[args.index("--deadline") + 1] == "120.0"


def test_running_job_reports_module_progress(tmp_path, monkeypatch):
    api = websec_api.WebSecAPI(str(tmp_path))
    api.runner = tmp_path / "run.py"
    api.runner.write_text("", encoding="utf-8")
    api.storage = tmp_path / "storage"

    class FakeProcess:
        pid = 4243

        def poll(self):
            return None

    monkeypatch.setattr(websec_api.subprocess, "Popen", lambda args, **kwargs: FakeProcess())
    job = api.start_scan({"target": "example.test"})
    progress_path = api.storage / "jobs" / job["id"] / "progress.jsonl"
    progress_path.write_text(
        json.dumps({"modules": ["dns_records", "security_analysis"]}) + "\n"
        + json.dumps({"id": "dns_records", "status": "ok", "duration_ms": 5}) + "\n",
        encoding="utf-8")
    view = api.job(job["id"])
    assert view["progress"]["modules"] == [
        {"id": "dns_records", "status": "ok"},
        {"id": "security_analysis", "status": None},
    ]


def test_start_scan_refuses_an_out_of_scope_target_before_spawning(tmp_path, monkeypatch):
    api = websec_api.WebSecAPI(str(tmp_path))
    monkeypatch.setattr(api, "_scope_refusal", lambda target: "Refused: host is outside the lab scope")
    with pytest.raises(websec_api.WebSecError) as refused:
        api.start_scan({"target": "example.test"})
    assert refused.value.status == 403
    assert "outside the lab scope" in str(refused.value)
    assert api.jobs == {}


def test_api_status_reports_the_console_view(tmp_path, monkeypatch):
    monkeypatch.setattr(websec_api, "lab_status",
                        lambda root, platform: {"state": "needs-setup", "provider": None,
                                                "requirements": [], "reasons": ["declare a scope"],
                                                "notes": [], "version": "0.1.0"})
    api = websec_api.WebSecAPI(str(tmp_path))
    status = api.status()
    assert status["state"] == "needs-setup"
    assert status["reasons"] == ["declare a scope"]
    assert status["storage"].endswith("web-sec/storage")


def test_oslab_registers_the_lab():
    assert "websec" in oslab.LABS
    assert oslab.LABS["websec"]["dir"] == "web-sec"
    assert oslab.provider_for("websec", "linux") == "native-python"
    assert oslab.provider_for("websec", "windows") == "native-python"
    assert oslab.provider_for("websec", "android") is None


def test_oslab_dispatches_readiness_and_plans(monkeypatch):
    monkeypatch.setattr(websec_control, "lab_status",
                        lambda root, os_name: {"id": "websec", "state": "ready"})
    monkeypatch.setattr(websec_control, "plan",
                        lambda root, request: {"lab": "websec", "action": request["action"]})
    host = {"root": str(ROOT), "os": "linux", "arch": "x86_64", "tools": [],
            "runtime": False, "kvm": {"usable": False}}
    assert oslab.lab_status("websec", host)["state"] == "ready"
    assert oslab.plan(str(ROOT), {"lab": "websec", "action": "status"}, host)["action"] == "status"


def test_api_validates_a_bulk_payload(tmp_path):
    api = websec_api.WebSecAPI(str(tmp_path))
    options = api._validate_bulk({"targets": ["Example.test", "example.test", "other.test"],
                                  "preset": "quick"})
    assert options["targets"] == ["example.test", "other.test"]
    assert options["preset"] == "quick"
    with pytest.raises(websec_api.WebSecError):
        api._validate_bulk({"targets": []})
    with pytest.raises(websec_api.WebSecError):
        api._validate_bulk({"targets": ["-oops"]})
    with pytest.raises(websec_api.WebSecError):
        api._validate_bulk({"targets": ["example.test"], "preset": "everything"})
    with pytest.raises(websec_api.WebSecError):
        api._validate_bulk({"targets": ["example.test"], "extra": True})
    with pytest.raises(websec_api.WebSecError):
        api._validate_bulk({"targets": ["example.test"] * (websec_api.MAX_BULK + 1)})


def test_start_bulk_shares_the_one_running_job_slot(tmp_path):
    api = websec_api.WebSecAPI(str(tmp_path))
    api.jobs["running"] = {"id": "running", "state": "running", "target": "example.test",
                           "preset": "quick", "started": 0.0, "process": None}
    with pytest.raises(websec_api.WebSecError) as conflict:
        api.start_bulk({"targets": ["example.test"]})
    assert conflict.value.status == 409


def test_job_view_distinguishes_bulk_results_from_scan_reports(tmp_path):
    api = websec_api.WebSecAPI(str(tmp_path))
    api.jobs["b1"] = {"id": "b1", "state": "done", "kind": "bulk", "target": "",
                      "preset": "quick", "active": False, "started": 0.0, "process": None,
                      "results": {"targets": [], "count": 0}}
    view = api.job("b1")
    assert view["kind"] == "bulk"
    assert "results" in view
    assert "report" not in view


def forbid_scans(monkeypatch, module):
    """Let readiness/plan subprocesses run, but fail on any spawned scan or bulk job."""
    real = module.subprocess.Popen

    def guarded(args, *rest, **kwargs):
        if isinstance(args, (list, tuple)) and len(args) > 2 and args[2] in ("scan", "bulk"):
            pytest.fail("this path must never start a scan")
        return real(args, *rest, **kwargs)

    monkeypatch.setattr(module.subprocess, "Popen", guarded)


# ── workbench endpoints: saved choices, review plan, compare, guides ─────────

def _engine_api(tmp_path, monkeypatch, hosts=("localhost",)):
    """A console API over the real engine, with private storage and a test scope."""
    scope = tmp_path / "scope.json"
    scope.write_text(json.dumps({
        "version": 1, "name": "console test", "author" "ization": "unit test only",
        "expires": "2099-01-01", "hosts": list(hosts), "packages": [], "devices": [], "paths": [],
    }), encoding="utf-8")
    monkeypatch.setenv("OSLAB_SCOPE_FILE", str(scope))
    monkeypatch.setenv("WEBSEC_STORAGE", str(tmp_path / "storage"))
    return websec_api.WebSecAPI(str(ROOT))


def test_preferences_round_trip_through_the_engine(tmp_path, monkeypatch):
    api = _engine_api(tmp_path, monkeypatch)
    assert api.get("/api/websec/preferences", {})["preferences"]["scan"]["preset"] == "standard"
    saved = api.post("/api/websec/preferences", {"scan": {"target": "localhost", "preset": "quick",
                                                          "modules": ["dns_records"]}})
    assert saved["preferences"]["scan"]["preset"] == "quick"
    assert api.get("/api/websec/preferences", {})["preferences"]["scan"]["modules"] == ["dns_records"]
    assert (tmp_path / "storage" / "preferences.json").is_file()
    with pytest.raises(websec_api.WebSecError) as refused:
        api.post("/api/websec/preferences", {"scan": {"preset": "loud"}})
    assert refused.value.status == 400 and "preset" in str(refused.value)
    with pytest.raises(websec_api.WebSecError) as refused:
        api.post("/api/websec/preferences", {"scan": {"active": True}})
    assert refused.value.status == 400
    with pytest.raises(websec_api.WebSecError):
        api.post("/api/websec/preferences", {"monitor": {}})


def test_plan_reviews_without_scanning_and_reports_a_refusal(tmp_path, monkeypatch):
    api = _engine_api(tmp_path, monkeypatch)
    forbid_scans(monkeypatch, websec_api)
    plan = api.post("/api/websec/plan", {"target": "localhost", "preset": "full"})
    assert plan["scope"]["allowed"] is True
    assert plan["intrusive"] == [] and "port_exposure" in plan["available_intrusive"]
    active = api.post("/api/websec/plan", {"target": "localhost", "preset": "full", "active": True})
    assert "port_exposure" in active["intrusive"]
    outside = api.post("/api/websec/plan", {"target": "example.com"})
    assert outside["scope"]["allowed"] is False and outside["runs"] == 0
    with pytest.raises(websec_api.WebSecError) as refused:
        api.post("/api/websec/plan", {"target": "localhost", "modules": ["no_such_check"]})
    assert refused.value.status == 400
    assert api.jobs == {}


def _store_report(tmp_path, name, score, grade, findings):
    folder = tmp_path / "storage" / "reports" / "localhost"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(json.dumps({
        "target": "localhost", "started_at": "2026-11-24T00:00:00+00:00", "preset": "quick",
        "score": score, "grade": grade, "summary": {"total": len(findings)}, "findings": findings,
        "modules": []}), encoding="utf-8")


def test_compare_diffs_two_stored_runs(tmp_path, monkeypatch):
    api = _engine_api(tmp_path, monkeypatch)
    hsts = {"module": "security_analysis", "kind": "hsts", "severity": "high", "title": "HSTS is missing"}
    _store_report(tmp_path, "20261101T000000Z-80.json", 80, "B", [hsts])
    _store_report(tmp_path, "20261124T000000Z-96.json", 96, "A+", [])
    diff = api.get("/api/websec/compare", {"target": ["localhost"], "old": ["20261101T000000Z-80.json"],
                                           "new": ["20261124T000000Z-96.json"]})
    assert diff["score"]["delta"] == 16
    assert [item["title"] for item in diff["resolved"]] == ["HSTS is missing"]
    for query in ({"target": ["localhost"], "old": ["../x.json"], "new": ["y.json"]},
                  {"target": ["localhost"], "old": ["a.json"], "new": ["a.json"]},
                  {"target": ["-x"], "old": ["a.json"], "new": ["b.json"]}):
        with pytest.raises(websec_api.WebSecError) as refused:
            api.get("/api/websec/compare", query)
        assert refused.value.status == 400


def test_guides_come_from_the_engine(tmp_path, monkeypatch):
    api = _engine_api(tmp_path, monkeypatch)
    payload = api.get("/api/websec/guides", {})
    assert {guide["id"] for guide in payload["guides"]} >= {"scope", "headers", "tls", "dns"}
    assert payload["byCheck"]["security_analysis"] == "headers"


# ── monitor ──────────────────────────────────────────────────────────────────

def test_monitor_status_config_and_refusals(tmp_path, monkeypatch):
    api = _engine_api(tmp_path, monkeypatch)
    status = api.get("/api/websec/monitor", {})
    assert status["config"]["enabled"] is False and status["activeWarnings"] == []
    saved = api.post("/api/websec/monitor/config", {"config": {"enabled": True, "targets": ["localhost"],
                                                               "intervalMinutes": 360}})
    assert saved["config"]["intervalMinutes"] == 360
    for body in ({"config": {"preset": "full"}}, {"config": {"active": True}}, {"enabled": True}):
        with pytest.raises(websec_api.WebSecError) as refused:
            api.post("/api/websec/monitor/config", body)
        assert refused.value.status == 400


def test_monitor_ticks_never_overlap_a_scan(tmp_path, monkeypatch):
    api = websec_api.WebSecAPI(str(tmp_path))
    api.runner = tmp_path / "run.py"
    api.runner.write_text("", encoding="utf-8")
    api.storage = tmp_path / "storage"
    ticks = []
    monkeypatch.setattr(api, "_run", lambda args, timeout=20.0: ticks.append(args) or type("R", (), {
        "returncode": 0, "stdout": "{}", "stderr": ""})())

    class Running:
        pid = 1

        def poll(self):
            return None

    monkeypatch.setattr(websec_api.subprocess, "Popen", lambda args, **kwargs: Running())
    monkeypatch.setattr(api, "_scope_refusal", lambda target: "")
    api.start_scan({"target": "example.test"})
    assert api.monitor.tick_once() is False and ticks == []
    with pytest.raises(websec_api.WebSecError) as busy:
        api.run_monitor()
    assert busy.value.status == 409
    api.jobs.clear()
    assert api.monitor.tick_once() is True and ticks[-1][:2] == ["monitor", "tick"]
    # while the monitor scans, the workbench waits
    api.monitor_running = True
    with pytest.raises(websec_api.WebSecError) as busy:
        api.start_scan({"target": "example.test"})
    assert busy.value.status == 409 and "monitor" in str(busy.value)


def test_reports_export_as_pdf_and_docx(tmp_path, monkeypatch):
    import base64
    api = _engine_api(tmp_path, monkeypatch)
    _store_report(tmp_path, "20261124T000000Z-96.json", 96, "A+", [])
    for fmt, magic in (("pdf", b"%PDF"), ("docx", b"PK")):
        payload = api.get("/api/websec/report", {"target": ["localhost"], "name": ["20261124T000000Z-96.json"],
                                                 "format": [fmt]})
        assert payload["encoding"] == "base64"
        assert base64.b64decode(payload["content"]).startswith(magic)
    assert list((tmp_path / "storage" / "exports").iterdir()) == []  # temp files are removed
    with pytest.raises(websec_api.WebSecError) as missing:
        api.get("/api/websec/report", {"target": ["localhost"], "name": ["20200101T000000Z-1.json"], "format": ["pdf"]})
    assert missing.value.status == 404


# ── honest readiness, first launch and cancellation ──────────────────────────

def test_lab_status_reports_nothing_checked_when_the_engine_does_not_answer(monkeypatch):
    monkeypatch.setattr(websec_control, "readiness",
                        lambda root: {"state": "unavailable", "reason": "the engine did not report readiness (exit 1)"})
    status = websec_control.lab_status(str(ROOT), "macos")
    assert status["state"] == "unavailable"
    assert status["requirements"] == []  # nothing was checked, so nothing is reported
    assert "did not report readiness" in status["reasons"][0]
    assert not any("Python" in reason or "storage" in reason for reason in status["reasons"])


def test_lab_status_reads_the_guard_counts_in_its_scope_note(monkeypatch):
    payload = dict(READY, scope={"valid": True, "name": "unit", "expires": "2099-01-01",
                                 "counts": {"hosts": 3, "packages": 0, "devices": 0, "paths": 0}})
    monkeypatch.setattr(websec_control, "readiness", lambda root: payload)
    notes = websec_control.lab_status(str(ROOT), "linux")["notes"]
    assert any("covers 3 host rule(s)" in note for note in notes)


def test_lab_status_points_at_in_app_actions_instead_of_terminal_commands(monkeypatch):
    payload = dict(READY, storage_writable=False, scope={"valid": False, "reason": "no scope declared"})
    monkeypatch.setattr(websec_control, "readiness", lambda root: payload)
    status = websec_control.lab_status(str(ROOT), "linux")
    reasons = " ".join(status["reasons"])
    assert "labctl" not in reasons and "scope.example.json" not in reasons
    assert any("Setup in Readiness & setup" in reason for reason in status["reasons"])
    assert [item["checked"] for item in status["requirements"]] == [True, True, True]


def test_the_engine_runs_on_the_interpreter_the_console_uses(monkeypatch):
    """No second setup path: the lab runs on whatever Python the app already uses."""
    monkeypatch.delenv("WEBSEC_PYTHON", raising=False)
    assert websec_control.python() == sys.executable
    payload = websec_control.readiness(str(ROOT))
    assert payload["python"].startswith(f"{sys.version_info[0]}.{sys.version_info[1]}")


class FakeProcess:
    pid = 4242

    def __init__(self):
        self.waits = []

    def poll(self):
        return None

    def wait(self, timeout=None):
        self.waits.append(timeout)
        return 0


def test_cancel_stops_a_scan_tree_with_taskkill_on_windows(monkeypatch):
    calls = []

    def fake_run(argv, **kwargs):
        calls.append(list(argv))
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(websec_api.subprocess, "run", fake_run)
    assert websec_api.stop_process_tree(FakeProcess(), platform="nt") == ""
    assert calls[0] == ["taskkill", "/T", "/F", "/PID", "4242"]


def test_cancel_reports_a_taskkill_failure_instead_of_raising(monkeypatch):
    monkeypatch.setattr(websec_api.subprocess, "run",
                        lambda argv, **kwargs: subprocess.CompletedProcess(argv, 128, "", "ERROR: not found"))
    reason = websec_api.stop_process_tree(FakeProcess(), platform="nt")
    assert "not found" in reason


def test_cancel_stops_the_process_group_elsewhere(monkeypatch):
    killed = []
    monkeypatch.setattr(websec_api.os, "killpg", lambda pgid, sig: killed.append((pgid, sig)))
    monkeypatch.setattr(websec_api.os, "getpgid", lambda pid: pid)
    assert websec_api.stop_process_tree(FakeProcess(), platform="posix") == ""
    assert killed and killed[0][1] == websec_api.signal.SIGTERM


def test_portfolio_add_list_verify_and_remove(tmp_path, monkeypatch):
    api = _engine_api(tmp_path, monkeypatch)
    assert api.get("/api/websec/portfolio", {})["count"] == 0
    added = api.post("/api/websec/portfolio", {"action": "add", "host": "localhost", "label": "Local",
                                               "environment": "staging", "tags": ["test"]})
    assert added["domain"]["host"] == "localhost"
    assert added["domain"]["activeAuthorized"] is False
    listed = api.get("/api/websec/portfolio", {})
    assert listed["count"] == 1 and listed["domains"][0]["label"] == "Local"
    shown = api.get("/api/websec/portfolio/domain", {"host": ["localhost"]})
    assert shown["domain"]["environment"] == "staging"
    proof = api.post("/api/websec/portfolio", {"action": "verify", "host": "localhost"})
    assert proof["proof"]["location"] == "TXT _oslab-websec.localhost"
    assert proof["proof"]["value"]
    with pytest.raises(websec_api.WebSecError) as refused:
        api.post("/api/websec/portfolio", {"action": "active", "host": "localhost", "enable": True})
    assert refused.value.status == 400 and "verify the domain" in str(refused.value)
    removed = api.post("/api/websec/portfolio", {"action": "remove", "host": "localhost"})
    assert removed["removed"] == "localhost"
    assert api.get("/api/websec/portfolio", {})["count"] == 0


def test_portfolio_unverify_is_a_console_action(tmp_path, monkeypatch):
    api = _engine_api(tmp_path, monkeypatch)
    api.post("/api/websec/portfolio", {"action": "add", "host": "localhost"})
    stored = tmp_path / "storage" / "portfolio.json"
    payload = json.loads(stored.read_text(encoding="utf-8"))
    payload["domains"][0]["verified"] = {"method": "dns-txt",
                                         "value": "oslab-websec-k7Qp2vR9xT4mB8nL",
                                         "at": "2026-12-01T00:00:00Z"}
    payload["domains"][0]["activeAuthorized"] = True
    stored.write_text(json.dumps(payload), encoding="utf-8")
    # The list is the status view now: each domain carries what the scheduler knows.
    listed = api.get("/api/websec/portfolio", {})
    assert listed["domains"][0]["summary"]["lastRun"] is None
    assert listed["domains"][0]["summary"]["certificate"] == {}
    withdrawn = api.post("/api/websec/portfolio", {"action": "unverify", "host": "localhost"})
    assert withdrawn["domain"]["verified"] is None
    assert withdrawn["domain"]["activeAuthorized"] is False
    with pytest.raises(websec_api.WebSecError) as refused:
        api.post("/api/websec/portfolio", {"action": "unverify"})
    assert refused.value.status == 400


def test_portfolio_refuses_an_uncovered_host_and_bad_bodies(tmp_path, monkeypatch):
    api = _engine_api(tmp_path, monkeypatch)
    with pytest.raises(websec_api.WebSecError) as refused:
        api.post("/api/websec/portfolio", {"action": "add", "host": "example.test"})
    assert refused.value.status == 400 and "not covered by scope.json" in str(refused.value)
    for body in ({"action": "shout"},
                 {"action": "add"},
                 {"action": "add", "host": "not a host"},
                 {"action": "add", "host": "localhost", "environment": "loud"},
                 {"action": "add", "host": "localhost", "tags": "test"},
                 {"action": "add", "host": "localhost", "label": "x" * 201},
                 {"action": "add", "host": "localhost", "unknown": 1},
                 {"action": "active", "host": "localhost"},
                 {"action": "import", "source": "csv"},
                 {"action": "verify", "host": "localhost", "method": "email"}):
        with pytest.raises(websec_api.WebSecError) as refused:
            api.post("/api/websec/portfolio", body)
        assert refused.value.status == 400, body


def test_a_scan_fills_the_detected_stack_of_a_portfolio_domain(tmp_path, monkeypatch):
    api = _engine_api(tmp_path, monkeypatch)
    api.post("/api/websec/portfolio", {"action": "add", "host": "localhost"})
    api._record_stack({"target": "localhost", "generated_at": "2026-12-01T00:00:00+00:00",
                       "modules": [{"id": "web_technologies", "status": "ok",
                                    "data": {"server": "nginx/1.24.0"}}]})
    stored = api.get("/api/websec/portfolio/domain", {"host": ["localhost"]})["domain"]
    assert any(entry["product"] == "nginx" and entry["version"] == "1.24.0"
               for entry in stored["stack"]["detected"])
    assert stored["stack"]["declared"] == []


def test_a_scan_of_an_unknown_host_leaves_the_portfolio_alone(tmp_path, monkeypatch):
    api = _engine_api(tmp_path, monkeypatch)
    api._record_stack({"target": "localhost", "generated_at": "2026-12-01T00:00:00+00:00",
                       "modules": [{"id": "web_technologies", "status": "ok",
                                    "data": {"server": "nginx/1.24.0"}}]})
    assert api.get("/api/websec/portfolio", {})["count"] == 0


def test_notifications_are_readable_configurable_and_move_through_the_inbox(tmp_path, monkeypatch):
    api = _engine_api(tmp_path, monkeypatch)
    view = api.get("/api/websec/notifications", {})
    assert view["inbox"]["items"] == [] and "passwordEnv" not in json.dumps(view)
    api.post("/api/websec/notifications",
             {"action": "config", "config": {"quietHours": {"from": "22:00", "to": "07:00"}}})
    api.post("/api/websec/notifications",
             {"action": "config", "config": {"channels": {"desktop": {"enabled": False}}}})
    saved = api.get("/api/websec/notifications", {})["config"]
    assert saved["quietHours"]["from"] == "22:00" and saved["channels"]["desktop"]["enabled"] is False
    (tmp_path / "storage" / "inbox.json").write_text(json.dumps({"version": 1, "state": {}, "items": [
        {"id": "ntf-0123456789", "at": 1, "target": "localhost", "severity": "high", "message": "worse",
         "signal": "monitor|localhost", "status": "open"}]}), encoding="utf-8")
    assert api.post("/api/websec/notifications", {"action": "ack", "ids": ["ntf-0123456789"]})["acknowledged"] == 1
    assert api.get("/api/websec/notifications", {"status": ["open"]})["inbox"]["items"] == []
    assert len(api.get("/api/websec/notifications", {"status": ["all"]})["inbox"]["items"]) == 1
    api.post("/api/websec/notifications", {"action": "resolve", "id": "ntf-0123456789"})
    assert api.get("/api/websec/notifications", {"status": ["resolved"]})["inbox"]["items"]
    for body in ({"action": "shout"}, {"action": "ack"}, {"action": "ack", "ids": ["--all"]},
                 {"action": "snooze", "id": "ntf-0123456789", "days": 99}, {"action": "test", "channel": "inbox"},
                 {"action": "config", "config": {"channels": {"email": {"passwordEnv": "HOME"}}}}):
        with pytest.raises(websec_api.WebSecError) as refused:
            api.post("/api/websec/notifications", body)
        assert refused.value.status == 400


def test_domain_checks_queue_one_behind_another(tmp_path, monkeypatch):
    api = _engine_api(tmp_path, monkeypatch)
    ran = []
    monkeypatch.setattr(api, "_run", lambda args, **kwargs: ran.append(args) or
                        websec_api.subprocess.CompletedProcess(args, 0, "{}", ""))
    runner = websec_api.MonitorRunner(api)
    runner.wake(domain="a.test")
    runner.wake(domain="b.test")
    runner.wake(force=True)
    for _ in range(3):
        assert runner.tick_once()
    assert [args[3:] for args in ran] == [["--domain", "a.test"], ["--domain", "b.test"], ["--force"]]


def test_the_cve_routes_validate_and_answer_from_the_engine(tmp_path, monkeypatch):
    monkeypatch.setenv("OSLAB_CVE_STORE", str(tmp_path / "cve"))
    api = _engine_api(tmp_path, monkeypatch)
    assert api.get("/api/websec/cve/status", {})["ready"] is False
    assert api.get("/api/websec/cve/matches", {})["count"] == 0
    assert api.get("/api/websec/cve/export", {"format": ["csv"]})["body"].startswith("domain,cve,")
    saved = api.post("/api/websec/cve/schedule", {"enabled": True, "hours": 12})
    assert saved["enabled"] is True and api.get("/api/websec/cve/status", {})["schedule"]["hours"] == 12
    for path, body in (("sync", {"sources": ["exploitdb"]}), ("sync", {"sources": "kev"}),
                       ("schedule", {"enabled": "yes"}), ("schedule", {"enabled": True, "hours": 1}),
                       ("triage", {"host": "localhost", "cve": "--help", "status": "open"}),
                       ("triage", {"host": "localhost", "cve": "CVE-2024-0001", "status": "not-affected"}),
                       ("triage", {"command": "x"})):
        with pytest.raises(websec_api.WebSecError) as refused:
            api.post(f"/api/websec/cve/{path}", body)
        assert refused.value.status == 400, (path, body)


def test_a_scheduled_sync_runs_once_per_period_and_announces_what_is_new(tmp_path, monkeypatch):
    monkeypatch.setenv("OSLAB_CVE_STORE", str(tmp_path / "cve"))
    sent = []
    cve = websec_api.cve_api.CveAPI(str(ROOT), sys.executable, sent.extend)
    replies = {"sync": {"stored": 3, "sources": {"kev": {"status": "ok"}}},
               "warnings": {"events": [{"kind": "warning", "signal": "cve|a"}]}}
    calls = []
    monkeypatch.setattr(cve, "_json", lambda args, timeout=60.0: calls.append(args) or replies[args[0]])
    assert cve.tick(now=100000) is False                      # off until a person turns it on
    cve.save_schedule(True, 24)
    assert cve.tick(now=100000) is True
    cve.thread.join(timeout=10)
    assert cve.job["state"] == "done" and cve.job["warnings"] == {"sent": 1, "error": ""}
    assert [args[:2] for args in calls] == [["sync", "--json"], ["warnings", "--json"],
                                            ["warnings", "--commit"]]
    assert sent == replies["warnings"]["events"]
    assert cve.tick(now=100000 + 3600) is False


def test_a_warning_is_not_recorded_when_the_inbox_refuses_it(tmp_path, monkeypatch):
    def refuse(events):
        raise websec_api.WebSecError(502, "inbox unreadable")
    cve = websec_api.cve_api.CveAPI(str(ROOT), sys.executable, refuse)
    calls = []
    monkeypatch.setattr(cve, "_json", lambda args, timeout=60.0:
                        calls.append(args) or {"events": [{"kind": "warning"}]})
    assert "inbox unreadable" in cve.warn()["error"]
    assert all("--commit" not in args for args in calls)
