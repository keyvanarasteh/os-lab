"""Web Sec Lab console adapter: readiness and typed action plans.

The engine is a standard-library Python program, so readiness is a short
subprocess probe and any action is a plain command the operator confirms first.

A prerequisite is reported only when the engine actually checked it: with no
engine there is no readiness report, and saying "Python is missing" then sends
the operator after the wrong problem.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

MAX_STATUS_BYTES = 64 * 1024


def python() -> str:
    """The interpreter the app already runs the console with; no second setup path."""
    return os.environ.get("WEBSEC_PYTHON") or sys.executable


def _version_tuple(text: str):
    parts = str(text or "").split(".")
    if len(parts) < 2 or not all(part.isdigit() for part in parts[:2]):
        return None
    return tuple(int(part) for part in parts[:2])


def readiness(root: str) -> dict:
    """Run ``web-sec/run.py status --json`` in a child process."""
    runner = Path(root) / "web-sec/run.py"
    if not runner.is_file():
        return {"state": "unavailable", "reason": "web-sec/run.py is missing"}
    try:
        result = subprocess.run([python(), str(runner), "status", "--json"],
                                capture_output=True, text=True, timeout=10,
                                cwd=str(root), env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
        if len(result.stdout) > MAX_STATUS_BYTES:
            raise ValueError("status output is too large")
        payload = json.loads(result.stdout)
        if not isinstance(payload, dict) or "version" not in payload:
            raise ValueError("status output has an unexpected shape")
        return payload
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        detail = ""
        if "result" in locals():
            try:
                detail = (result.stderr or "").strip().splitlines()[-1][:200]
            except (IndexError, AttributeError):
                detail = ""
        reason = f"the engine did not report readiness ({exc})"
        return {"state": "unavailable", "reason": f"{reason}: {detail}" if detail else reason}


# Nothing was checked, so nothing is reported as missing: the engine's own answer is the reason.
UNCHECKED = (
    {"id": "python", "label": "Python 3.9+", "found": False, "checked": False, "required": True,
     "hint": ""},
    {"id": "storage", "label": "Writable Web Sec Lab storage", "found": False, "checked": False,
     "required": True, "hint": ""},
    {"id": "scope", "label": "Declared test scope", "found": False, "checked": False, "required": True,
     "hint": ""},
)


def lab_status(root: str, os_name: str) -> dict:
    """Availability of the lab on this host: what was checked, what is missing, and why."""
    supported = os_name in ("linux", "macos", "windows")
    installed = (Path(root) / "web-sec/run.py").is_file()
    report = readiness(root) if (installed and supported) else {}
    answered = bool(report.get("version"))
    scope = report.get("scope") or {}
    counts = scope.get("counts") or {}
    requirements = UNCHECKED
    writable = False
    scope_ok = False
    if answered:
        version = _version_tuple(report.get("python"))
        python_ok = version is not None and version >= (3, 9)
        writable = bool(report.get("storage_writable"))
        scope_ok = bool(scope.get("valid"))
        # The engine is running on this interpreter, so a version complaint can only be
        # about a different interpreter that was chosen for it.
        requirements = (
            {"id": "python", "label": "Python 3.9+", "found": python_ok, "checked": True,
             "required": True,
             "hint": "" if python_ok else "The app runs the lab with its own Python; "
                                         "set WEBSEC_PYTHON only to choose another interpreter."},
            {"id": "storage", "label": "Writable Web Sec Lab storage", "found": writable,
             "checked": True, "required": True,
             "hint": "" if writable else "Run Setup in Readiness & setup; it creates the "
                                         "private folders and downloads nothing."},
            {"id": "scope", "label": "Declared test scope", "found": scope_ok,
             "checked": True, "required": True,
             "hint": "" if scope_ok else "No test scope is declared. Add scope.json to the "
                                         "app data folder (see Environment), or point "
                                         "OSLAB_SCOPE_FILE at a manifest, and list only hosts "
                                         "you own."},
        )
    reasons = [item["hint"] for item in requirements if item["required"] and not item["found"]]
    if not installed:
        reasons = ["The Web Sec Lab folder is missing from this installation. "
                   "Reinstall os-lab, or point OSLAB_ROOT at a checkout."]
    elif not answered:
        reasons = [str(report.get("reason") or "The Web Sec Lab engine did not answer; "
                                               "open Readiness & setup for details.")]
    notes = [
        "Every network call is checked against the declared scope before it happens.",
        "The lab needs no VM, Docker, Node or third-party Python packages.",
    ]
    if answered and scope_ok:
        host_rules = int(counts.get("hosts", scope.get("hosts", 0)) or 0)
        notes.append(f"Scope “{scope.get('name') or 'unnamed'}” covers "
                     f"{host_rules} host rule(s) and expires {scope.get('expires') or 'never'}.")
    state = "unavailable"
    if installed and answered:
        state = "ready" if (writable and scope_ok) else "needs-setup"
    runnable = installed and answered
    return {
        "id": "websec", "label": "Web Sec Lab",
        "summary": "Scope-guarded web posture assessment: DNS, TLS, headers, exposure and reports.",
        "provider": "native-python" if runnable else None, "state": state,
        "requirements": list(requirements), "reasons": reasons[:4], "notes": notes,
        "installed": installed, "version": report.get("version", ""),
        "capabilities": [{"id": "scan", "label": "Scan a target",
                          "detail": "JSON, SARIF, Markdown or HTML report"}]
        if runnable else [],
        "actions": [{"id": action, "label": action.capitalize(), "privileged": False,
                     "description": description} for action, description in (
                        ("status", "Read readiness without touching the network."),
                        ("doctor", "Check Python, storage, scope and plugins."),
                        ("setup", "Create private storage directories; no downloads."))]
        if runnable else [],
    }


def build_plan(root: str, request: dict) -> dict:
    import oslab
    if not isinstance(request, dict) or set(request) - {"lab", "action", "options"}:
        raise oslab.PlanError("Invalid Web Sec Lab request")
    if request.get("lab") != "websec":
        raise oslab.PlanError("Invalid Web Sec Lab request")
    action = request.get("action")
    if action not in ("status", "doctor", "setup"):
        raise oslab.PlanError("Unsupported Web Sec Lab action")
    if request.get("options"):
        raise oslab.PlanError("Web Sec Lab actions take no options")
    args = [str(Path(root) / "web-sec/run.py"), action]
    effects = ["Reads readiness without changing state." if action != "setup"
               else "Creates private storage directories; downloads nothing."]
    return {
        "lab": "websec", "action": action, "provider": "native-python", "workspace": root,
        "program": python(), "args": args, "effects": effects, "timeoutSec": 30,
        "privileged": False, "runnable": True, "manualCommand": None, "setup": None,
        "display": " ".join(oslab._quote(part) for part in [python(), *args]),
    }


def plan(root: str, request: dict) -> dict:
    return build_plan(root, request)
