"""Render proofs for MCP widgets: real tool output in, real HTML out, no raw JSON dump.

The widget is a small HTML file whose inline script reads window.__oslabUi. Before this test the
suite only proved that the resource loads and that the tool attaches structuredContent (L3). Here
the widget's own script runs under a stub host (tests/widget_render.mjs, Node) with the payload the
tool really returns, and the assertions are about what a person sees: named fields, escaped data,
an error state, and a Refresh button that sends the arguments the tool requires.

Node is skipped with a clear reason on a host without it; CI's unit runner has it.
"""
import json
import os
import shutil
import subprocess

import pytest

REPO_ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
WIDGETS = os.path.join(REPO_ROOT, "console", "mcp_widgets")
HARNESS = os.path.join(os.path.dirname(__file__), "widget_render.mjs")
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(NODE is None, reason="node is not installed, so widgets cannot be rendered")

# The fields source_plan / android_plan really return, captured from the tools on 2026-11-28.
PLAN_PAYLOAD = {
    "lab": "source",
    "action": "status",
    "provider": "native-python",
    "workspace": "/srv/os-lab",
    "engineArgs": ["/srv/os-lab/source-lab/run.py", "status"],
    "program": "/srv/os-lab/.venv/bin/python",
    "args": ["/srv/os-lab/console/source_worker.py", "--run", "/srv/os-lab", "{}"],
    "effects": ["Reads readiness without changing state.", "Records the action in private local job history."],
    "timeoutSec": 30,
    "privileged": False,
    "runnable": True,
    "manualCommand": None,
    "setup": None,
    "display": "/srv/os-lab/.venv/bin/python /srv/os-lab/console/source_worker.py --run /srv/os-lab {}",
}


def render(widget: str, payload: dict, click: str | None = None) -> dict:
    """Run one widget with one payload and return its rendered HTML plus the tool calls it made."""
    completed = subprocess.run(
        [NODE, HARNESS, os.path.join(WIDGETS, widget), json.dumps(payload), *([click] if click else [])],
        capture_output=True, text=True, timeout=60, check=False,
    )
    assert completed.returncode == 0, f"{widget}: {completed.stderr.strip() or completed.returncode}"
    return json.loads(completed.stdout)


@pytest.mark.parametrize("widget", ["source/plan.html", "android/plan.html"])
def test_plan_widget_renders_the_plan_instead_of_raw_json(widget):
    rendered = render(widget, PLAN_PAYLOAD)
    html = rendered["html"]
    # The plan's own fields, in words a person reads.
    assert "Runnable preview" in html
    assert "Reads readiness without changing state." in html
    assert "30 s" in html
    assert "source-worker" in html or "console/source_worker.py" in html
    # A JSON blob pasted into a <pre> is exactly what this replaced.
    assert '{"lab"' not in html and '"effects":' not in html
    assert "JSON.stringify" not in html


@pytest.mark.parametrize("widget", ["source/plan.html", "android/plan.html"])
def test_plan_widget_refresh_sends_the_required_action(widget):
    """The plan tools require `action`; Refresh used to send {} and answer Missing argument(s)."""
    tool = "source_plan" if widget.startswith("source/") else "android_plan"
    rendered = render(widget, PLAN_PAYLOAD, click="refresh")
    assert rendered["calls"] == [{"name": tool, "args": {"action": "status"}}]


@pytest.mark.parametrize("widget", ["source/plan.html", "android/plan.html"])
def test_plan_widget_shows_a_refusal_instead_of_a_stack(widget):
    rendered = render(widget, {"error": "Unsupported Source Lab action or options"})
    html = rendered["html"]
    assert "Refused" in html
    assert "Unsupported Source Lab action or options" in html


@pytest.mark.parametrize("widget", ["source/plan.html", "android/plan.html"])
def test_plan_widget_escapes_tool_data(widget):
    hostile = dict(PLAN_PAYLOAD, action='<img src=x onerror="alert(1)">', effects=["<script>bad()</script>"])
    html = render(widget, hostile)["html"]
    assert "<img src=x" not in html and "<script>bad()" not in html
    assert "&lt;img src=x" in html and "&lt;script&gt;bad()" in html


@pytest.mark.parametrize("widget", ["source/plan.html", "android/plan.html"])
def test_plan_widget_has_an_empty_state(widget):
    html = render(widget, {})["html"]
    assert "No plan was returned" in html
    assert "innerHTML" not in html


LINUX_STATUS = {
    "id": "linux",
    "label": "Linux Lab",
    "summary": "Linux in Docker with KVM, a web console, SSH and shared storage.",
    "state": "unavailable",
    "provider": None,
    "reasons": ["This lab needs a Linux/KVM host (or Windows with WSL2). Use a remote Linux machine."],
    "requirements": [],
    "notes": [],
    "actions": [],
    "installed": True,
}

LINUX_DOCTOR = {
    "host": {
        "os": "macos", "arch": "aarch64", "virt": None,
        "kvm": {"present": False, "usable": False},
        "wsl": {"guest": False, "distributions": []},
        "docker": None,
        "disk": {"total": 1023999787008, "free": 158269911040},
    },
    "status": LINUX_STATUS,
    "doctorPlan": {"display": "docker compose -f docker-compose.yml run --rm linux doctor", "runnable": True},
    "note": "Observe-only doctor depth. Run the real doctor via the dashboard confirm flow or linux_plan + console start.",
}


def test_linux_status_widget_renders_state_and_reasons():
    html = render("linux/status.html", LINUX_STATUS)["html"]
    assert "unavailable" in html
    assert "This lab needs a Linux/KVM host" in html
    assert "No actions are available on this host." in html
    assert '"state"' not in html


def test_linux_doctor_widget_renders_the_host_report():
    html = render("linux/doctor.html", LINUX_DOCTOR)["html"]
    assert "macos · aarch64" in html
    assert "KVM usable" in html and "no" in html
    assert "not in WSL" in html
    assert "docker compose -f docker-compose.yml run --rm linux doctor" in html
    assert "Observe-only doctor depth" in html
    assert '"host"' not in html


@pytest.mark.parametrize("widget", ["linux/status.html", "linux/doctor.html"])
def test_linux_widgets_escape_tool_data(widget):
    payload = dict(LINUX_DOCTOR if widget.endswith("doctor.html") else LINUX_STATUS)
    payload["reasons"] = ['<img src=x onerror="alert(1)">']
    if widget.endswith("doctor.html"):
        payload["status"] = dict(LINUX_STATUS, reasons=payload["reasons"])
    html = render(widget, payload)["html"]
    assert "<img src=x" not in html
    assert "&lt;img src=x" in html


@pytest.mark.parametrize("widget,tool", [
    ("linux/status.html", "linux_status"),
    ("linux/doctor.html", "linux_doctor"),
])
def test_linux_widgets_refresh_without_arguments(widget, tool):
    payload = LINUX_DOCTOR if widget.endswith("doctor.html") else LINUX_STATUS
    assert render(widget, payload, click="refresh")["calls"] == [{"name": tool, "args": {}}]


def test_linux_widgets_show_an_error_state():
    for widget in ("linux/status.html", "linux/doctor.html"):
        html = render(widget, {"error": "The console is not reachable"})["html"]
        assert "Refused" in html and "The console is not reachable" in html


# ── F2: the twenty views that used to dump raw JSON ──────────────────────────────
#
# Payloads are the structuredContent the tools really returned on 2026-11-28 on the
# capture host (a mac without Docker/KVM, no booted iOS Simulator and no Web Lab
# engine build), trimmed where a list repeated the same row. ios_screenshot and the
# engine-backed web tools refused on that host, so their real error payloads stand in
# for the error state; populated list rows follow the fields the serving code returns
# (oslab.JobService, source_control.candidates, web_api.py / the engine's HTTP API).

ANDROID_STATUS = {
    "id": "android", "label": "Android Lab",
    "summary": "Docker-Android emulator, MobSF, mitmproxy and Frida for mobile security work.",
    "state": "needs-setup", "provider": "macos-containers",
    "reasons": ["Missing: Working Docker or Podman with Compose."],
    "requirements": [{"id": "docker", "label": "Docker or Podman", "found": False, "required": True}],
    "notes": [], "actions": [{"id": "doctor", "label": "Doctor", "description": "Run the lab preflight."}],
    "installed": True,
}

ANDROID_JOBS = {"jobs": [], "source": "console", "port": 5050}

FRIDA_INVENTORY = {
    "schema": "oslab.frida-inventory/1", "generatedAt": "2026-11-28T18:58:56Z", "readOnly": True,
    "backend": "cli",
    "query": {"usb": False, "device": None, "host": None, "apps": False, "processes": True, "filter": None},
    "tools": {"frida-ls-devices": {"found": False, "path": None}, "frida-ps": {"found": False, "path": None},
              "frida-python": {"found": False, "version": None}},
    "devices": [], "summary": {"devices": 0, "usb": 0, "tcp": 0, "processes": 0},
    "errors": [{"stage": "devices", "message": "frida-ls-devices not found (pip install frida-tools)"}],
}

IOS_STATUS = {
    "id": "ios", "label": "iOS Lab",
    "summary": "Run the iOS Simulator with this Mac's Xcode; Appium automation optional.",
    "state": "needs-setup", "provider": "native-macos",
    "reasons": ["Missing: iOS Simulator runtime, Available iOS Simulator device."],
    "requirements": [{"id": "xcode", "label": "Xcode", "found": True, "required": True}],
    "notes": [], "actions": [{"id": "doctor", "label": "Doctor"}, {"id": "setup", "label": "Set up"}],
    "installed": True,
}

IOS_DEVICES = {
    "available": True, "reason": None,
    "devices": [
        {"udid": "C2AC1E99-DB20-5F29-BC57-4EE540DCFEBA", "name": "Aysan", "osVersion": "26.6.1",
         "state": "unavailable", "paired": True, "transport": None, "lastSeen": "2026-11-28T03:00:00.000Z"},
        {"udid": "3D76C3E1-52DC-5645-BBA3-23E5501BDF28", "name": "dr.voidX", "osVersion": "27.2",
         "state": "disconnected", "paired": True, "transport": "localNetwork", "lastSeen": "2026-11-28T15:42:00.000Z"},
    ],
}

IOS_SIMULATOR = {"available": True, "reason": None, "devices": [], "runtimes": [], "booted": [], "configuredDevice": None}

IOS_RESOURCES = {
    "available": True, "reason": None,
    "cpu": {"percent": None, "warn": 85.0, "critical": 95.0},
    "memory": {"totalBytes": 17179869184, "usedBytes": 12282265600, "percent": 71.5, "warn": 85.0, "critical": 92.0},
    "simulator": {"running": False, "cpuPercent": 0.0, "rssBytes": None},
}

SOURCE_STATUS = {
    "id": "source", "label": "Source Lab",
    "summary": "Local source and package analysis across five platforms.",
    "state": "ready", "provider": "native-python",
    "reasons": [], "requirements": [], "notes": [],
    "actions": [{"id": "status", "label": "Status"}, {"id": "doctor", "label": "Doctor"}, {"id": "setup", "label": "Set up"}],
    "installed": True, "capabilities": {"semgrep": {}, "ripgrep": {}},
}

SOURCE_ANALYZER = {
    "run": None, "report": None, "summaryCount": 0, "summaryRows": [], "sourceFiles": [],
    "sourceFilesTruncated": False, "jobsSource": "console",
    "note": "Observe only. Start crawl/analyze from the dashboard confirm flow or source_plan.",
}

WEB_STATUS = {
    "lab": {
        "id": "web", "label": "Web Lab",
        "summary": "Embedded in-app browser with JavaScript injection for webview security work.",
        "state": "needs-setup", "provider": "native-rust",
        "reasons": ["The Web Lab engine is not built. Install dependencies (cargo build --release)."],
        "requirements": [{"id": "cargo", "label": "Rust (Cargo)", "found": True, "required": True}],
        "notes": ["The engine runs locally on 127.0.0.1 and starts from the console when needed."],
        "actions": [{"id": "status", "label": "Status"}],
    },
    "engine": {"state": "needs-setup", "port": 5077, "binary": False, "engine": None},
}

# The engine-backed tools refuse while the engine is down; mcp_server turns the PlanError
# into exactly this payload shape ("isError": True on the wire).
ENGINE_DOWN = {"error": "The Web Lab engine is not running — start it from the Web Lab page"}

IOS_SCREENSHOT_REFUSAL = {"error": "No iOS Simulator is booted; attach one first"}

# Populated rows follow the serving code: WebWindowState / WebInjection / WebProfile in
# dashboard/src/lib/api.ts, oslab.JobService rows, source_control.candidates.
POPULATED_WINDOWS = {"windows": [{"id": 1, "url": "https://example.test/login", "profile": "default",
                                  "user_agent": None, "viewport": "1280x800", "size": [1280, 800],
                                  "created_at": 1795482000}]}
POPULATED_INJECTIONS = {"injections": [{"id": "inj-1", "name": "csrf-probe<script>",
                                        "code": "fetch('/whoami').then(r=>r.text())", "enabled": True}]}
POPULATED_PROFILES = {"profiles": [{"id": "p-1", "name": "shopping", "ephemeral": False}]}
POPULATED_JOBS = {"jobs": [
    {"id": "job-9", "label": "Android Lab · Static analysis", "lab": "android", "action": "static", "state": "running"},
    {"id": "job-8", "label": "Android Lab · Doctor", "lab": "android", "action": "doctor", "state": "done"},
], "source": "console", "port": 5050}
POPULATED_CANDIDATES = {"targets": [{"key": "cloned-repos/openssl", "name": "openssl", "slug": "openssl",
                                     "kind": "directory", "source": "cloned-repos"}]}
POPULATED_ANALYZER = {"run": {"id": "job-3", "label": "Source Lab · Crawl", "state": "done"}, "report": None,
                      "summaryCount": 2, "summaryRows": [{"path": "src/<script>.js", "findings": "3"}],
                      "sourceFiles": ["a", "b"], "sourceFilesTruncated": False, "jobsSource": "console",
                      "note": "Observe only."}

F2_WIDGETS = [
    ("android/status.html", "android_status"), ("android/jobs.html", "android_jobs"),
    ("android/frida.html", "android_frida_inventory"), ("ios/status.html", "ios_status"),
    ("ios/devices.html", "ios_devices"), ("ios/simulator.html", "ios_simulator"),
    ("ios/resources.html", "ios_resources"), ("ios/screenshot.html", "ios_screenshot"),
    ("source/status.html", "source_status"), ("source/candidates.html", "source_candidates"),
    ("source/analyzer.html", "source_analyzer"), ("web/status.html", "web_status"),
    ("web/engine.html", "web_status"), ("web/windows.html", "web_windows"),
    ("web/injections.html", "web_injections"), ("web/profiles.html", "web_profiles"),
]

F2_APPS = [
    ("../mcp_apps/android/overview.html", "android_app_overview"),
    ("../mcp_apps/ios/overview.html", "ios_app_overview"),
    ("../mcp_apps/source/overview.html", "source_app_overview"),
    ("../mcp_apps/web/overview.html", "web_app_overview"),
]


@pytest.mark.parametrize("widget,tool", F2_WIDGETS + F2_APPS)
def test_f2_widgets_refresh_send_the_tool_arguments(widget, tool):
    payload = {"error": "not running"}  # every state wires the same Refresh handler
    assert render(widget, payload, click="refresh")["calls"] == [{"name": tool, "args": {}}]


HOSTILE = "<img src=x onerror=alert(1)>"
SCRIPT = "<script>alert(1)</script>"

# A payload per widget whose fields actually reach esc(), so the test proves every
# view escapes instead of only the status ones.
HOSTILE_PAYLOADS = {
    "android/status.html": {"label": HOSTILE, "state": "ready", "summary": SCRIPT, "reasons": [SCRIPT]},
    "android/jobs.html": {"source": HOSTILE, "jobs": [{"id": HOSTILE, "label": HOSTILE, "lab": SCRIPT,
                                                      "action": SCRIPT, "state": SCRIPT}]},
    "android/frida.html": {"schema": HOSTILE, "backend": SCRIPT, "readOnly": True,
                           "summary": {"devices": 0}, "query": {"device": HOSTILE},
                           "tools": {"frida-ps": {"found": False, "path": HOSTILE}},
                           "devices": [{"name": HOSTILE, "id": SCRIPT}],
                           "errors": [{"stage": SCRIPT, "message": HOSTILE}]},
    "ios/status.html": {"label": HOSTILE, "state": "ready", "summary": SCRIPT, "reasons": [SCRIPT]},
    "ios/devices.html": {"available": True, "reason": HOSTILE,
                         "devices": [{"udid": SCRIPT, "name": HOSTILE, "osVersion": SCRIPT, "state": SCRIPT,
                                      "transport": SCRIPT, "lastSeen": SCRIPT, "paired": True}]},
    "ios/simulator.html": {"available": True, "reason": None, "booted": [{"name": HOSTILE, "state": SCRIPT}],
                           "runtimes": [HOSTILE], "devices": [SCRIPT], "configuredDevice": {"name": HOSTILE}},
    "ios/resources.html": {"available": True, "reason": HOSTILE,
                           "cpu": {"percent": None, "warn": 1, "critical": 2},
                           "memory": {"totalBytes": 100, "usedBytes": 10, "percent": 10, "warn": 20, "critical": 30},
                           "simulator": {"running": False, "cpuPercent": 0, "rssBytes": None}},
    "ios/screenshot.html": {"error": HOSTILE},
    "source/status.html": {"label": HOSTILE, "state": "ready", "summary": SCRIPT, "reasons": [SCRIPT]},
    "source/candidates.html": {"targets": [{"name": HOSTILE, "key": SCRIPT, "kind": SCRIPT,
                                            "source": SCRIPT, "slug": SCRIPT}]},
    "source/analyzer.html": {"note": HOSTILE, "jobsSource": SCRIPT, "summaryCount": 1,
                             "summaryRows": [{"path": HOSTILE, "findings": SCRIPT}],
                             "sourceFiles": [HOSTILE], "run": {"label": SCRIPT, "state": SCRIPT}},
    "web/status.html": {"lab": {"label": HOSTILE, "state": "ready", "summary": SCRIPT, "reasons": [SCRIPT]},
                        "engine": {"state": SCRIPT, "port": HOSTILE, "binary": False,
                                   "engine": {"engine": SCRIPT, "version": HOSTILE, "windows": 0, "eventCount": 0}}},
    "web/engine.html": {"lab": {"label": HOSTILE, "state": "ready", "summary": SCRIPT, "reasons": [SCRIPT]},
                        "engine": {"state": SCRIPT, "port": HOSTILE, "binary": False,
                                   "engine": {"engine": SCRIPT, "version": HOSTILE, "windows": 0, "eventCount": 0}}},
    "web/windows.html": {"windows": [{"id": HOSTILE, "url": SCRIPT, "profile": HOSTILE,
                                      "user_agent": SCRIPT, "viewport": HOSTILE, "created_at": SCRIPT}]},
    "web/injections.html": {"injections": [{"id": HOSTILE, "name": HOSTILE, "code": SCRIPT, "enabled": True}]},
    "web/profiles.html": {"profiles": [{"id": HOSTILE, "name": HOSTILE, "ephemeral": SCRIPT}]},
    "../mcp_apps/android/overview.html": {"status": {"label": HOSTILE, "state": "ready", "summary": SCRIPT,
                                                     "reasons": [SCRIPT], "actions": [], "provider": SCRIPT},
                                          "note": SCRIPT},
    "../mcp_apps/ios/overview.html": {"status": {"label": HOSTILE, "state": "ready", "summary": SCRIPT,
                                                 "reasons": [SCRIPT], "actions": [], "provider": SCRIPT},
                                      "note": SCRIPT},
    "../mcp_apps/source/overview.html": {"status": {"label": HOSTILE, "state": "ready", "summary": SCRIPT,
                                                    "reasons": [SCRIPT], "actions": [], "provider": SCRIPT},
                                         "note": SCRIPT},
    "../mcp_apps/web/overview.html": {"status": {"label": HOSTILE, "state": "ready", "summary": SCRIPT,
                                                 "reasons": [SCRIPT], "actions": [], "provider": SCRIPT},
                                      "engine": {"state": SCRIPT, "port": HOSTILE, "binary": False}, "note": SCRIPT},
}


@pytest.mark.parametrize("widget,tool", F2_WIDGETS + F2_APPS)
def test_f2_widgets_escape_hostile_tool_data(widget, tool):
    html = render(widget, HOSTILE_PAYLOADS[widget])["html"]
    assert HOSTILE not in html and SCRIPT not in html
    assert "&lt;img src=x" in html or "&lt;script&gt;" in html


def test_android_status_widget_renders_state_and_reasons():
    html = render("android/status.html", ANDROID_STATUS)["html"]
    assert "Android Lab" in html and "needs-setup" in html
    assert "Missing: Working Docker or Podman with Compose." in html
    assert "Docker or Podman" in html and "missing" in html
    assert '"state"' not in html


def test_android_jobs_widget_lists_console_jobs():
    html = render("android/jobs.html", ANDROID_JOBS)["html"]
    assert "No Android Lab job has run" in html
    html = render("android/jobs.html", POPULATED_JOBS)["html"]
    assert "Android Lab · Static analysis" in html
    assert "running" in html and "console" in html


def test_frida_inventory_widget_renders_tools_gaps_and_devices():
    html = render("android/frida.html", FRIDA_INVENTORY)["html"]
    assert "oslab.frida-inventory/1" in html and "read-only" in html
    assert "frida-ls-devices" in html and "missing" in html
    assert "frida-ls-devices not found (pip install frida-tools)" in html
    assert "No Android device is visible to Frida" in html


def test_ios_devices_widget_renders_the_real_pairing_table():
    html = render("ios/devices.html", IOS_DEVICES)["html"]
    assert "Aysan" in html and "dr.voidX" in html
    assert "C2AC1E99-DB20-5F29-BC57-4EE540DCFEBA" in html
    assert "unavailable" in html and "paired" in html and "localNetwork" in html


def test_ios_simulator_widget_shows_honest_empty_states():
    html = render("ios/simulator.html", IOS_SIMULATOR)["html"]
    assert "nothing booted" in html
    assert "No simulator is booted" in html and "No simulator runtime is installed" in html


def test_ios_resources_widget_renders_gauges_from_the_host_report():
    html = render("ios/resources.html", IOS_RESOURCES)["html"]
    assert "not reported" in html  # cpu percent is null on the capture host
    assert "71.5%" in html and "11.4 GB of 16 GB" in html
    assert "stopped" in html  # simulator


def test_ios_screenshot_widget_reports_the_refusal():
    html = render("ios/screenshot.html", IOS_SCREENSHOT_REFUSAL)["html"]
    assert "No iOS Simulator is booted; attach one first" in html
    assert "JSON.stringify" not in html


def test_source_status_widget_renders_ready_with_capabilities():
    html = render("source/status.html", SOURCE_STATUS)["html"]
    assert "Source Lab" in html and "ready" in html
    assert "2 reported" in html  # capabilities count


def test_source_candidates_widget_lists_staged_targets():
    html = render("source/candidates.html", {"targets": []})["html"]
    assert "No analysis target is staged" in html
    html = render("source/candidates.html", POPULATED_CANDIDATES)["html"]
    assert "openssl" in html and "cloned-repos" in html and "directory" in html


def test_source_analyzer_widget_renders_the_report_table():
    html = render("source/analyzer.html", SOURCE_ANALYZER)["html"]
    assert "No analysis report exists yet" in html
    assert "Start crawl/analyze from the dashboard confirm flow" in html
    html = render("source/analyzer.html", POPULATED_ANALYZER)["html"]
    assert "src/&lt;script&gt;.js" in html and "Source Lab · Crawl" in html


def test_web_status_widget_splits_lab_and_engine():
    html = render("web/status.html", WEB_STATUS)["html"]
    assert "Web Lab" in html and "needs-setup" in html
    assert "not built" in html
    assert "The engine is not running, so there is no health report." in html
    assert "The Web Lab engine is not built" in html


def test_web_engine_widget_explains_why_the_engine_is_missing():
    html = render("web/engine.html", WEB_STATUS)["html"]
    assert "Web Lab engine" in html and "needs-setup" in html
    assert "Start it from the Web Lab page; setup stays confirm-gated there." in html


def test_web_window_widgets_show_the_engine_refusal_then_the_rows():
    for widget in ("web/windows.html", "web/injections.html", "web/profiles.html"):
        html = render(widget, ENGINE_DOWN)["html"]
        assert "The Web Lab engine is not running" in html
        assert "JSON.stringify" not in html
    html = render("web/windows.html", POPULATED_WINDOWS)["html"]
    assert "https://example.test/login" in html and "1280x800" in html
    html = render("web/injections.html", POPULATED_INJECTIONS)["html"]
    assert "csrf-probe&lt;script&gt;" in html and "fetch(&#39;/whoami&#39;)" in html
    html = render("web/profiles.html", POPULATED_PROFILES)["html"]
    assert "shopping" in html and "persistent" in html


def test_app_overviews_render_the_lab_status():
    html = render("../mcp_apps/android/overview.html", {"status": ANDROID_STATUS})["html"]
    assert "Android Lab overview" in html and "needs-setup" in html
    html = render("../mcp_apps/ios/overview.html",
                  {"status": IOS_STATUS, "note": "Device drive stays confirm-gated on the dashboard; there is no MCP arm tool."})["html"]
    assert "confirm-gated" in html
    html = render("../mcp_apps/source/overview.html", {"status": SOURCE_STATUS})["html"]
    assert "ready" in html
    html = render("../mcp_apps/web/overview.html",
                  {"status": WEB_STATUS["lab"], "engine": WEB_STATUS["engine"]})["html"]
    assert "Engine" in html and "5077" in html and "not built" in html
