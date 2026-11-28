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


def render(widget: str, payload: dict, click: str | None = None, input: dict | None = None) -> dict:
    """Run one widget with one payload and return its rendered HTML plus the tool calls it made.

    `input` is the call's arguments as a host replays them, so an action widget's Refresh
    (which re-sends the call) can be exercised.
    """
    argv = [NODE, HARNESS, os.path.join(WIDGETS, widget), json.dumps(payload)]
    if click or input is not None:
        argv.append(click or "")
    if input is not None:
        argv.append(json.dumps(input))
    completed = subprocess.run(argv, capture_output=True, text=True, timeout=60, check=False)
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


# ── F3: Windows VM lab, Linux jobs/app, Firewall, Windows Apps and the Web window tools ──
#
# The payloads are what the tools returned on 2026-11-28 where this host could answer (the
# Windows VM lab, Linux jobs, the firewall catalog and the Firewall Lab app), trimmed to one
# or two rows; field names and types are unchanged. Where the target cannot run on this mac
# (the Windows Apps mirror, a Web Lab browser action) the payload follows the serving code:
# winapps_guard for the mirror's rows and web-lab/browser for the engine's replies.

WINDOWS_STATUS = {
    "id": "windows", "label": "Windows Lab",
    "summary": "Windows in Docker with KVM, a web desktop, RDP and shared storage.",
    "state": "unavailable", "provider": None,
    "reasons": ["This lab needs a Linux/KVM host (or Windows with WSL2). Use a remote Linux machine."],
    "requirements": [], "notes": [], "actions": [], "installed": True,
}

WINDOWS_DOCTOR = {
    "host": {"os": "macos", "arch": "aarch64", "virt": None,
             "kvm": {"present": False, "usable": False},
             "wsl": {"guest": False, "distributions": []}, "docker": None,
             "disk": {"total": 1023999787008, "free": 146276999168}},
    "status": WINDOWS_STATUS,
    "doctorPlan": {"error": WINDOWS_STATUS["reasons"][0], "code": None},
    "note": "Observe-only doctor depth. Run the real doctor via the dashboard confirm flow or windows_plan + console start.",
}

WINDOWS_PLAN = {
    "lab": "windows", "action": "doctor", "provider": "linux-kvm", "workspace": "/srv/os-lab",
    "program": "/usr/bin/docker",
    "args": ["compose", "-f", "win-lab/docker-compose.yml", "run", "--rm", "windows", "doctor"],
    "display": "docker compose -f win-lab/docker-compose.yml run --rm windows doctor",
    "effects": ["Reads the VM readiness and the nested desktop.", "Records the action in local job history."],
    "timeoutSec": 120, "privileged": False, "runnable": True, "manualCommand": None, "setup": None,
}

EMPTY_LAB_JOBS = {"jobs": [], "source": "console", "port": 5050}
POPULATED_WINDOWS_JOBS = {"jobs": [
    {"id": "job-9", "label": "Windows Lab · Doctor", "lab": "windows", "action": "doctor", "state": "done"},
    {"id": "job-8", "label": "Windows Lab · Boot", "lab": "windows", "action": "boot", "state": "running"},
], "source": "console", "port": 5050}

FIREWALL_STATUS = {
    "available": True, "dataSource": "downloaded", "dataVersion": "2026.11.16+4df5722c6",
    "companies": 19, "firewalls": 96, "products": 191,
    "provenance": "Specs and prices are quoted by students in firewall-lab coursework, not taken from vendor "
                  "datasheets. Throughput may be raw or with threat protection on, and prices may or may not "
                  "include licences. Check the vendor's current datasheet and quote before buying.",
}

FIREWALL_GUIDES = {"guides": ["monitoring.md", "product-selection.md", "rule-ordering.md", "segmentation.md"]}

FIREWALL_DEVICES = {
    "dataSource": "downloaded", "dataVersion": "2026.11.16+4df5722c6",
    "total": 96, "offset": 0, "returned": 2, "nextOffset": 20,
    "devices": [
        {"deviceId": "acme-academy--istanbul-hq--perimeter", "vendor": "Fortinet", "product": "FortiGate 100F",
         "model": "FortiGate 100F", "productKey": "fortinet-fortigate-100f", "category": "firewall", "ha": False,
         "openSource": False, "throughputGbps": 10, "priceUsd": 3500, "segment": "perimeter",
         "company": "ACME Academy", "companySlug": "acme-academy", "branch": "İstanbul (Genel Merkez)",
         "branchId": "istanbul-hq", "role": "headquarters", "location": "İstanbul, TR", "downMbps": 1000,
         "upMbps": 1000, "people": 260, "ruleCount": 7,
         "dashboardPath": "/firewall/device/?id=acme-academy--istanbul-hq--perimeter"},
        {"deviceId": "acme-academy--ankara--perimeter", "vendor": "Fortinet", "product": "FortiGate 60F",
         "model": "FortiGate 60F", "productKey": "fortinet-fortigate-60f", "category": "firewall", "ha": False,
         "openSource": False, "throughputGbps": 1, "priceUsd": 700, "segment": "perimeter",
         "company": "ACME Academy", "companySlug": "acme-academy", "branch": "Ankara", "branchId": "ankara",
         "role": "branch", "location": "Ankara, TR", "downMbps": 500, "upMbps": 500, "people": 40,
         "ruleCount": 5, "dashboardPath": "/firewall/device/?id=acme-academy--ankara--perimeter"},
    ],
}

FIREWALL_PRODUCT = {
    "key": "fortinet-fortigate-200f", "vendor": "Fortinet", "model": "FortiGate 200F", "category": "firewall",
    "openSource": False, "throughputGbps": {"median": 3.0, "min": 3.0, "max": 3.0, "quotes": 17},
    "priceUsd": {"single": {"median": 5500, "min": 4087, "max": 14500, "quotes": 13},
                 "haPair": {"median": 14500, "min": 14500, "max": 14500, "quotes": 5}},
    "timesChosen": 19, "timesQuoted": 21, "confidence": "high",
    "segments": {"perimeter": 17}, "roles": {"branch": 14},
}

FIREWALL_PRODUCTS = {
    "dataSource": "downloaded", "dataVersion": "2026.11.16+4df5722c6", "total": 191, "offset": 0,
    "returned": 1, "nextOffset": 20, "products": [FIREWALL_PRODUCT], "facets": {"devices": 96},
}

FIREWALL_CATALOG = {
    "dataSource": "downloaded", "dataVersion": "2026.11.16+4df5722c6",
    "devices": FIREWALL_DEVICES["devices"], "products": [FIREWALL_PRODUCT],
    "provenance": FIREWALL_STATUS["provenance"],
}

FIREWALL_DEVICE = {
    "dataSource": "downloaded", "dataVersion": "2026.11.16+4df5722c6",
    "device": {
        **FIREWALL_DEVICES["devices"][0],
        "reason": "Headroom over the 1 Gbps link with IPS on, SD-WAN for branch VPN, mature logging to the SIEM.",
        "alternatives": [
            {"vendor": "Netgate", "product": "pfSense Plus (Netgate 6100)",
             "productKey": "netgate-pfsense-plus-netgate-6100", "throughputGbps": 18.6, "priceUsd": 1395,
             "reason": "Cheaper and fast, but IPS/UTM and support are weaker for a regulated org."},
        ],
        "rules": ["Allow 443 to the LMS proxy.", "Deny management from the student VLAN."],
    },
}

FIREWALL_COMPANY = {
    "slug": "acme-academy", "files": ["README.md", "company.json"],
    "readme": {"name": "README.md", "text": "# ACME Academy — seed submission\n\nHQ in İstanbul.", "truncated": False},
}

FIREWALL_COMPARE = {
    "dataSource": "downloaded", "dataVersion": "2026.11.16+4df5722c6",
    "products": [{**FIREWALL_PRODUCT, "evidence": {
        "chosenIn": [{"deviceId": "aegisai-global--new-york--perimeter", "company": "AegisAI & CyberSystems Global",
                      "branch": "New York Office", "role": "branch", "segment": "perimeter",
                      "quotedAs": "FortiGate 200F (HA)", "throughputGbps": 3.0, "priceUsd": 14500,
                      "reason": "Enough threat-protection throughput for the 2 Gbps link."}],
        "passedOverIn": [{"deviceId": "orbit--london--perimeter", "company": "Orbit", "branch": "London",
                          "role": "branch", "segment": "perimeter", "quotedAs": "FortiGate 200F",
                          "throughputGbps": 3.0, "priceUsd": 6000, "reason": "Over budget for the branch."}],
        "omitted": {"chosenIn": 18, "passedOverIn": 1},
    }}],
}

FIREWALL_RECOMMEND = {
    "dataSource": "downloaded", "dataVersion": "2026.11.16+4df5722c6",
    "requirement": {"category": "firewall", "priority": "balanced", "requiredThroughputGbps": 0.75,
                    "linkMbps": 500, "headroom": 1.5, "budgetUsd": 8000, "haRequired": False,
                    "role": "branch", "segment": None},
    "considered": 165, "eligible": 58, "excluded": {"belowThroughput": 10, "overBudget": 64},
    "recommendations": [{
        "rank": 1, "score": 91.2, "productKey": "fortinet-fortigate-60f", "vendor": "Fortinet",
        "model": "FortiGate 60F", "throughputGbps": {"median": 1.0, "min": 1.0, "max": 10, "quotes": 6},
        "price": {"usd": 700, "basis": "single-unit-quotes"}, "openSource": False, "confidence": "high",
        "scoreParts": {"fit": 1.0, "price": 0.9}, "why": ["1.0 Gbps against 0.75 Gbps required (1.3x).",
                                                          "About $700."],
        "warnings": ["Only one quote backs these figures."],
        "evidence": {"chosenIn": [{"company": "ACME Academy", "deviceId": "acme-academy--ankara--perimeter"}]},
    }],
    "similarDeployments": [{"deviceId": "acme-academy--ankara--perimeter", "product": "FortiGate 60F",
                            "company": "ACME Academy", "branch": "Ankara", "segment": "perimeter"}],
    "provenance": FIREWALL_STATUS["provenance"],
}

FIREWALL_OVERVIEW = {
    "dataSource": FIREWALL_STATUS["dataSource"], "dataVersion": FIREWALL_STATUS["dataVersion"],
    "companies": 19, "firewalls": 96, "products": 191, "guides": FIREWALL_GUIDES["guides"],
    "provenance": FIREWALL_STATUS["provenance"],
    "note": "The advisor is read-only: it searches and ranks the catalog, it never changes a firewall.",
}

# The shape winapps_guard returns on a Windows host; this mac answers NOT_SUPPORTED instead.
WINAPPS_APPS = {"available": True, "reason": None, "withheld": 3, "windows": [
    {"windowId": 41, "app": "notepad.exe", "title": "Untitled - Notepad", "elevated": False,
     "x": 10, "y": 20, "width": 800, "height": 600},
    {"windowId": 42, "app": "calc.exe", "title": "Calculator", "elevated": None,
     "x": 100, "y": 120, "width": 400, "height": 500},
]}

WINAPPS_SCREENSHOT = {"ok": True, "windowId": 41, "bytes": 91234}

WINAPPS_DOCTOR = {"available": True, "desktop": True, "sessionId": 1, "elevated": False,
                  "capture": True, "windows": 2, "checkedAt": 1795482000, "reason": None}

WINAPPS_CAPABILITIES = {
    "allowedApps": 3, "restrictedApps": 2, "restrictedTitles": 1, "policyError": None, "exists": True,
    "audience": "agent", "inputSupported": False,
    "inputGate": {"armedIn": "console", "allowlistRequired": True, "confirmForSubmit": True,
                  "agentCanArm": False, "elevatedTargetsRefused": True},
}

WINAPPS_AUDIT = {"recording": True, "persistent": True, "rows": [
    {"seq": 2, "ts": 1795482000, "kind": "list", "code": "ok", "tool": "winapps_apps", "audience": "agent"},
    {"seq": 3, "ts": 1795482060, "kind": "refused", "code": "POLICY_REFUSED",
     "tool": "winapps_screenshot", "audience": "agent"},
]}

# The engine replies (web-lab/browser/src/server.rs); this mac has no engine build to call.
WEB_OPEN = {"ok": True, "windowId": 4}
WEB_CLOSE = {"ok": True, "closed": True}
WEB_NAVIGATE = {"ok": True, "applied": True}
WEB_CLICK = {"evalId": "c-1", "ok": True,
             "value": '{"clicked":true,"tag":"BUTTON","id":"login"}'}
WEB_EVAL = {"evalId": "e-1", "ok": True, "value": '{"user":"ada"}'}
WEB_COOKIES = {"cookies": [{"name": "sid", "domain": "example.test", "path": "/", "httpOnly": True,
                            "secure": True, "value": "<redacted>"}]}
WEB_STORAGE = {"evalId": "s-1", "ok": True, "value": '{"local":{"theme":"dark"},"session":{}}'}
WEB_EVENTS = {"events": [{"seq": 7, "ts": 1795482000, "window_id": 4, "kind": "eval-result",
                          "payload": {"evalId": "c-1", "ok": True, "value": '{"clicked":true}'}}]}
WEB_SCREENSHOT = {"windowId": 4, "format": "jpeg", "bytes": 4321}
ENGINE_DOWN = {"error": "The Web Lab engine is not running — start it from the Web Lab page",
               "code": "WEB_503", "retry": "reobserve"}

LINUX_APP = {"status": LINUX_STATUS}

F3_VIEWS = [
    ("windows/status.html", WINDOWS_STATUS, ["Windows Lab", "unavailable", "This lab needs a Linux/KVM host"],
     ['"state"']),
    ("windows/doctor.html", WINDOWS_DOCTOR,
     ["Windows VM doctor depth", "macos · aarch64", "KVM usable", "not in WSL", "This lab needs a Linux/KVM host"],
     ['"host"']),
    ("windows/plan.html", WINDOWS_PLAN,
     ["Runnable preview", "docker compose -f win-lab/docker-compose.yml", "120 s", "Reads the VM readiness"],
     ['"effects"']),
    ("windows/jobs.html", POPULATED_WINDOWS_JOBS, ["Windows VM Lab jobs", "Windows Lab · Doctor", "done", "running"],
     ['"jobs"']),
    ("linux/jobs.html", EMPTY_LAB_JOBS, ["No Linux Lab job has run on this console yet."], ['"jobs"']),
    ("firewall/status.html", FIREWALL_STATUS,
     ["Firewall catalog", "2026.11.16+4df5722c6", "Companies", "19", "96", "191", "students"], ['"dataSource"']),
    ("firewall/catalog.html", FIREWALL_CATALOG,
     ["2 deployments", "acme-academy--istanbul-hq--perimeter", "FortiGate 100F", "1 distinct products"],
     ['"devices"']),
    ("firewall/company.html", FIREWALL_COMPANY, ["Company acme-academy", "README.md", "ACME Academy"], ['"readme"']),
    ("firewall/guides.html", FIREWALL_GUIDES, ["Knowledge guides", "product-selection.md"], ['"guides"']),
    ("firewall/devices.html", FIREWALL_DEVICES,
     ["96 total", "acme-academy--istanbul-hq--perimeter", "FortiGate 100F", "headquarters", "$3,500",
      "offset 20"], ['"devices"']),
    ("firewall/device.html", FIREWALL_DEVICE,
     ["FortiGate 100F", "Deployment", "Why this firewall", "Quoted alternatives", "Rule set", "perimeter"],
     ['"device"']),
    ("firewall/products.html", FIREWALL_PRODUCTS,
     ["191 total", "FortiGate 200F", "5,500", "14,500", "Chosen / quoted", "high"], ['"products"']),
    ("firewall/compare.html", FIREWALL_COMPARE,
     ["Compare", "Chosen in", "Passed over in", "Throughput (median)", "$5,500", "AegisAI", "18 more chosen"],
     ['"products"']),
    ("firewall/recommend.html", FIREWALL_RECOMMEND,
     ["Recommendations", "Requirement", "FortiGate 60F", "score", "Chosen by", "Similar deployments", "students"],
     ['"recommendations"']),
    ("winapps/apps.html", WINAPPS_APPS,
     ["2 visible", "Untitled - Notepad", "notepad.exe", "800×600 at 10,20", "unknown", "withheld"], ['"windows"']),
    ("winapps/screenshot.html", WINAPPS_SCREENSHOT, ["captured", "#41"], []),
    ("winapps/doctor.html", WINAPPS_DOCTOR,
     ["available", "Interactive desktop", "Capture works", "Checked"], ['"sessionId"']),
    ("winapps/capabilities.html", WINAPPS_CAPABILITIES,
     ["Allowlisted apps", "no — read-only mirror", "Elevated targets refused"], ['"inputGate"']),
    ("winapps/audit.html", WINAPPS_AUDIT, ["2 rows", "POLICY_REFUSED", "winapps_apps", "never carry window titles"],
     ['"rows"']),
    ("web/open.html", WEB_OPEN, ["opened", "#4"], []),
    ("web/close.html", WEB_CLOSE, ["closed", "was closed"], []),
    ("web/navigate.html", WEB_NAVIGATE, ["applied"], []),
    ("web/click.html", WEB_CLICK, ["delivered", "BUTTON", "login"], []),
    ("web/eval.html", WEB_EVAL, ["Evaluate", "ada"], []),
    ("web/cookies.html", WEB_COOKIES, ["1 stored", "sid", "example.test", "httpOnly", "&lt;redacted&gt;"], []),
    ("web/storage.html", WEB_STORAGE, ["localStorage", "theme", "dark", "sessionStorage is empty"], []),
    ("web/events.html", WEB_EVENTS, ["Seq", "eval-result", "#4", "evalId: c-1"], []),
    ("web/screenshot.html", WEB_SCREENSHOT, ["#4", "jpeg"], []),
    ("../mcp_apps/linux/overview.html", LINUX_APP,
     ["Linux Lab overview", "unavailable", "This lab needs a Linux/KVM host"], ['"status"']),
    ("../mcp_apps/firewall/overview.html", FIREWALL_OVERVIEW,
     ["Firewall Lab overview", "19", "96", "191", "product-selection.md"], []),
]

F3_ALL_WIDGETS = [widget for widget, _payload, _must, _must_not in F3_VIEWS]


@pytest.mark.parametrize("widget,payload,must,must_not", F3_VIEWS,
                         ids=[widget for widget, _p, _m, _n in F3_VIEWS])
def test_f3_views_render_the_tools_real_fields(widget, payload, must, must_not):
    html = render(widget, payload)["html"]
    missing = [text for text in must if text not in html]
    assert not missing, (widget, missing)
    leaked = [text for text in must_not if text in html]
    assert not leaked, (widget, leaked)
    assert "JSON.stringify" not in html


NO_ARG_REFRESH = [
    ("windows/status.html", WINDOWS_STATUS, "windows_status"),
    ("windows/doctor.html", WINDOWS_DOCTOR, "windows_doctor"),
    ("windows/jobs.html", EMPTY_LAB_JOBS, "windows_jobs"),
    ("linux/jobs.html", EMPTY_LAB_JOBS, "linux_jobs"),
    ("firewall/status.html", FIREWALL_STATUS, "firewall_status"),
    ("firewall/catalog.html", FIREWALL_CATALOG, "firewall_catalog"),
    ("firewall/guides.html", FIREWALL_GUIDES, "firewall_guides"),
    ("firewall/devices.html", FIREWALL_DEVICES, "firewall_devices"),
    ("firewall/products.html", FIREWALL_PRODUCTS, "firewall_products"),
    ("winapps/apps.html", WINAPPS_APPS, "winapps_apps"),
    ("winapps/doctor.html", WINAPPS_DOCTOR, "winapps_doctor"),
    ("winapps/capabilities.html", WINAPPS_CAPABILITIES, "winapps_capabilities"),
    ("winapps/audit.html", WINAPPS_AUDIT, "winapps_audit"),
    ("../mcp_apps/linux/overview.html", LINUX_APP, "linux_app_overview"),
    ("../mcp_apps/firewall/overview.html", FIREWALL_OVERVIEW, "firewall_app_overview"),
]


@pytest.mark.parametrize("widget,payload,tool", NO_ARG_REFRESH,
                         ids=[widget for widget, _p, _t in NO_ARG_REFRESH])
def test_f3_fixed_views_refresh_without_arguments(widget, payload, tool):
    assert render(widget, payload, click="refresh")["calls"] == [{"name": tool, "args": {}}]


DERIVED_REFRESH = [
    ("firewall/company.html", FIREWALL_COMPANY, None, [{"name": "firewall_company", "args": {"slug": "acme-academy"}}]),
    ("firewall/device.html", FIREWALL_DEVICE, None,
     [{"name": "firewall_device", "args": {"deviceId": "acme-academy--istanbul-hq--perimeter"}}]),
    ("firewall/compare.html", FIREWALL_COMPARE, None,
     [{"name": "firewall_compare", "args": {"productKeys": ["fortinet-fortigate-200f"]}}]),
    ("firewall/guides.html", {"name": "monitoring.md", "text": "# Monitoring"},
     None, [{"name": "firewall_guides", "args": {"name": "monitoring.md"}}]),
    ("windows/plan.html", WINDOWS_PLAN, {"action": "doctor"},
     [{"name": "windows_plan", "args": {"action": "doctor"}}]),
    ("firewall/recommend.html", FIREWALL_RECOMMEND, {"linkMbps": 500, "role": "branch"},
     [{"name": "firewall_recommend", "args": {"linkMbps": 500, "role": "branch"}}]),
    ("winapps/screenshot.html", WINAPPS_SCREENSHOT, {"windowId": 41},
     [{"name": "winapps_screenshot", "args": {"windowId": 41}}]),
    ("web/open.html", WEB_OPEN, {"url": "https://example.test/login", "confirm": True},
     [{"name": "web_open_window", "args": {"url": "https://example.test/login", "confirm": True}}]),
    ("web/close.html", WEB_CLOSE, {"windowId": 4, "confirm": True},
     [{"name": "web_close_window", "args": {"windowId": 4, "confirm": True}}]),
    ("web/navigate.html", WEB_NAVIGATE, {"windowId": 4, "url": "https://example.test/next", "confirm": True},
     [{"name": "web_navigate", "args": {"windowId": 4, "url": "https://example.test/next", "confirm": True}}]),
    ("web/click.html", WEB_CLICK, {"windowId": 4, "x": 0.5, "y": 0.5, "confirm": True},
     [{"name": "web_click", "args": {"windowId": 4, "x": 0.5, "y": 0.5, "confirm": True}}]),
    ("web/eval.html", WEB_EVAL, {"windowId": 4, "code": "1+1", "confirm": True},
     [{"name": "web_eval", "args": {"windowId": 4, "code": "1+1", "confirm": True}}]),
    ("web/cookies.html", WEB_COOKIES, {"windowId": 4, "confirm": True},
     [{"name": "web_cookies", "args": {"windowId": 4, "confirm": True}}]),
    ("web/storage.html", WEB_STORAGE, {"windowId": 4, "confirm": True},
     [{"name": "web_storage", "args": {"windowId": 4, "confirm": True}}]),
    ("web/screenshot.html", WEB_SCREENSHOT, {"windowId": 4},
     [{"name": "web_screenshot", "args": {"windowId": 4}}]),
]


@pytest.mark.parametrize("widget,payload,call_input,calls", DERIVED_REFRESH,
                         ids=[widget + ":" + str(calls[0]["args"]) for widget, _p, _i, calls in DERIVED_REFRESH])
def test_f3_action_views_refresh_with_the_original_arguments(widget, payload, call_input, calls):
    """A Refresh that dropped an argument would fail with Missing argument(s) — the L2 bug class."""
    assert render(widget, payload, click="refresh", input=call_input)["calls"] == calls


def test_web_events_refreshes_after_the_last_sequence():
    assert render("web/events.html", WEB_EVENTS, click="refresh")["calls"] == [
        {"name": "web_events", "args": {"since": 8}}]


def test_f3_action_views_without_host_input_do_not_offer_a_dead_button():
    for widget, payload in (("web/close.html", WEB_CLOSE), ("winapps/screenshot.html", WINAPPS_SCREENSHOT)):
        html = render(widget, payload)["html"]
        assert 'id="refresh"' not in html
        assert "Refresh needs the original call arguments" in html


F3_EMPTY = [
    ("windows/plan.html", {}, "No plan was returned."),
    ("windows/jobs.html", EMPTY_LAB_JOBS, "No Windows VM Lab job has run"),
    ("firewall/catalog.html", {"devices": [], "products": []}, "no deployed firewall"),
    ("firewall/company.html", {"slug": "acme", "files": []}, "No file ships in this pack."),
    ("firewall/guides.html", {"guides": []}, "No guide ships with this catalog."),
    ("firewall/devices.html", {"devices": [], "total": 0}, "No deployment matches this search."),
    ("firewall/products.html", {"products": [], "total": 0}, "No product matches this search."),
    ("firewall/compare.html", {"products": []}, "No product was compared."),
    ("firewall/recommend.html", {"recommendations": []}, "Nothing qualified"),
    ("winapps/apps.html", {"available": True, "windows": []}, "No allowlisted window is on screen."),
    ("winapps/audit.html", {"rows": []}, "No audit row was recorded"),
    ("web/cookies.html", {"cookies": []}, "This window has no cookie."),
    ("web/events.html", {"events": []}, "No event was captured"),
    ("../mcp_apps/linux/overview.html", {}, "No Linux Lab status was returned."),
]


@pytest.mark.parametrize("widget,payload,message", F3_EMPTY, ids=[w for w, _p, _m in F3_EMPTY])
def test_f3_views_have_an_empty_state(widget, payload, message):
    assert message in render(widget, payload)["html"]


@pytest.mark.parametrize("widget", F3_ALL_WIDGETS)
def test_f3_views_show_a_tool_error_escaped(widget):
    html = render(widget, {"error": HOSTILE, "code": "WEB_503"})["html"]
    assert HOSTILE not in html and SCRIPT not in html
    assert "&lt;img src=x" in html


HOSTILE_VIEWS = {
    "windows/status.html": {"label": HOSTILE, "state": "ready", "summary": SCRIPT, "reasons": [SCRIPT],
                            "requirements": [{"label": HOSTILE, "found": False}],
                            "actions": [{"label": HOSTILE}]},
    "windows/doctor.html": {"host": {"os": HOSTILE, "arch": SCRIPT, "kvm": {"present": False},
                                     "wsl": {"guest": True}, "disk": {"free": 1}},
                            "status": {"state": "unavailable", "summary": SCRIPT, "reasons": [HOSTILE]},
                            "doctorPlan": {"display": HOSTILE}, "note": SCRIPT},
    "windows/plan.html": {"action": HOSTILE, "display": SCRIPT, "effects": [HOSTILE], "setup": SCRIPT,
                          "runnable": True, "timeoutSec": 5},
    "windows/jobs.html": {"jobs": [{"id": HOSTILE, "label": SCRIPT, "lab": HOSTILE, "action": SCRIPT,
                                    "state": HOSTILE}], "source": HOSTILE},
    "linux/jobs.html": {"jobs": [{"id": HOSTILE, "label": SCRIPT, "lab": HOSTILE, "action": SCRIPT,
                                  "state": HOSTILE}], "source": HOSTILE},
    "firewall/status.html": {"dataSource": HOSTILE, "dataVersion": SCRIPT, "companies": 1, "firewalls": 2,
                             "products": 3, "provenance": HOSTILE},
    "firewall/catalog.html": {"dataSource": HOSTILE,
                              "devices": [{"deviceId": HOSTILE, "vendor": SCRIPT, "product": HOSTILE,
                                           "segment": SCRIPT, "company": HOSTILE}],
                              "products": [{}]},
    "firewall/company.html": {"slug": "safe", "files": [HOSTILE],
                              "readme": {"name": SCRIPT, "text": HOSTILE, "truncated": False}},
    "firewall/guides.html": {"guides": [HOSTILE]},
    "firewall/devices.html": {"dataSource": HOSTILE,
                              "devices": [{"deviceId": HOSTILE, "branch": SCRIPT, "role": HOSTILE,
                                           "product": SCRIPT, "vendor": HOSTILE, "segment": SCRIPT,
                                           "company": HOSTILE, "throughputGbps": 1, "priceUsd": 2}],
                              "total": 1},
    "firewall/device.html": {"dataSource": HOSTILE,
                             "device": {"deviceId": "x", "product": HOSTILE, "segment": SCRIPT,
                                        "company": HOSTILE, "branch": SCRIPT, "role": HOSTILE,
                                        "reason": SCRIPT,
                                        "alternatives": [{"vendor": HOSTILE, "product": SCRIPT,
                                                          "reason": HOSTILE, "throughputGbps": 1,
                                                          "priceUsd": 2}],
                                        "rules": [HOSTILE], "dashboardPath": SCRIPT}},
    "firewall/products.html": {"dataSource": HOSTILE,
                               "products": [{"key": "k", "model": HOSTILE, "vendor": SCRIPT,
                                             "confidence": HOSTILE,
                                             "throughputGbps": {"median": 1, "min": 1, "max": 2},
                                             "priceUsd": {"single": {"median": 1}, "haPair": {"median": 2}}}],
                               "total": 1},
    "firewall/compare.html": {"dataSource": HOSTILE,
                              "products": [{"key": "k", "model": HOSTILE, "vendor": SCRIPT,
                                            "confidence": HOSTILE, "throughputGbps": {"median": 1},
                                            "priceUsd": {"single": {"median": 1}, "haPair": {"median": 2}},
                                            "evidence": {
                                                "chosenIn": [{"company": HOSTILE, "branch": SCRIPT,
                                                              "quotedAs": HOSTILE, "reason": SCRIPT,
                                                              "priceUsd": 1}],
                                                "passedOverIn": [{"company": SCRIPT, "branch": HOSTILE}],
                                                "omitted": {"chosenIn": 1, "passedOverIn": 2}}}]},
    "firewall/recommend.html": {"dataSource": HOSTILE,
                                "requirement": {"role": HOSTILE, "segment": SCRIPT, "priority": HOSTILE},
                                "recommendations": [{"rank": 1, "score": 91.2, "vendor": HOSTILE,
                                                     "model": SCRIPT, "confidence": HOSTILE,
                                                     "throughputGbps": {"median": 1},
                                                     "price": {"usd": 10, "basis": "single-unit-quotes"},
                                                     "why": [HOSTILE], "warnings": [SCRIPT],
                                                     "evidence": {"chosenIn": [{"company": HOSTILE}]}}],
                                "similarDeployments": [{"product": HOSTILE, "company": SCRIPT,
                                                        "branch": HOSTILE, "segment": SCRIPT}],
                                "provenance": HOSTILE,
                                "nearestMisses": {"cheapestMeetingThroughput": {"vendor": HOSTILE,
                                                                                "model": SCRIPT},
                                                  "fastestWithinBudget": None}},
    "winapps/apps.html": {"available": True, "windows": [{"windowId": 1, "app": HOSTILE, "title": SCRIPT,
                                                          "elevated": True, "x": 1, "y": 2, "width": 3,
                                                          "height": 4}]},
    "winapps/screenshot.html": {"ok": True, "windowId": HOSTILE, "bytes": 3},
    "winapps/doctor.html": {"available": False, "reason": HOSTILE, "desktop": False, "sessionId": 0,
                            "elevated": None, "capture": False, "windows": 0, "checkedAt": None},
    "winapps/capabilities.html": {"allowedApps": 1, "restrictedApps": 2, "restrictedTitles": 3,
                                  "policyError": HOSTILE, "exists": True, "inputGate": {"armedIn": HOSTILE}},
    "winapps/audit.html": {"persistent": False, "rows": [{"seq": 1, "ts": 1795482000, "kind": HOSTILE,
                                                          "code": SCRIPT, "tool": HOSTILE}]},
    "web/open.html": {"ok": True, "windowId": HOSTILE},
    "web/navigate.html": {"ok": True, "applied": True, "url": HOSTILE},
    "web/click.html": {"ok": True, "value": json.dumps({"clicked": True, "tag": HOSTILE, "id": SCRIPT})},
    "web/eval.html": {"ok": True, "value": json.dumps({"user": HOSTILE})},
    "web/cookies.html": {"cookies": [{"name": HOSTILE, "domain": SCRIPT, "path": HOSTILE, "httpOnly": True,
                                      "value": SCRIPT}]},
    "web/storage.html": {"ok": True, "value": json.dumps({"local": {HOSTILE: SCRIPT}, "session": {}})},
    "web/events.html": {"events": [{"seq": 1, "kind": HOSTILE, "window_id": 1, "payload": {"k": SCRIPT}}]},
    "web/screenshot.html": {"windowId": HOSTILE, "format": SCRIPT, "bytes": 1},
    "../mcp_apps/linux/overview.html": {"status": {"label": HOSTILE, "state": "ready", "summary": SCRIPT,
                                                   "reasons": [SCRIPT], "actions": [{"label": HOSTILE}]}},
    "../mcp_apps/firewall/overview.html": {"dataSource": HOSTILE, "dataVersion": SCRIPT, "companies": 1,
                                           "firewalls": 2, "products": 3, "guides": [HOSTILE],
                                           "note": SCRIPT, "provenance": HOSTILE},
}


@pytest.mark.parametrize("widget", sorted(HOSTILE_VIEWS))
def test_f3_views_escape_hostile_tool_data(widget):
    html = render(widget, HOSTILE_VIEWS[widget])["html"]
    assert HOSTILE not in html and SCRIPT not in html
    assert "&lt;img src=x" in html or "&lt;script&gt;" in html


JOB_DETAIL = {"job": {"id": "ab12", "label": "Lab · Doctor", "lab": "windows", "action": "doctor",
                      "state": "failed", "startedAt": 1795482000, "finishedAt": 1795482060,
                      "exitCode": 2, "error": "no KVM", "logs": ["line one", "<b>not html</b>"]},
              "source": "local", "port": 5050}


@pytest.mark.parametrize("widget,tool", [("windows/jobs.html", "windows_jobs"),
                                         ("linux/jobs.html", "linux_jobs")])
def test_job_widgets_render_one_job_and_refresh_it(widget, tool):
    """windows_job / linux_job link the same widget; it must handle a single job as well as a list."""
    rendered = render(widget, JOB_DETAIL, click="refresh")
    html = rendered["html"]
    assert "Lab · Doctor" in html and "no KVM" in html and "Exit code" in html
    assert "&lt;b&gt;not html&lt;/b&gt;" in html
    assert rendered["calls"] == [{"name": tool, "args": {"jobId": "ab12"}}]
