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
