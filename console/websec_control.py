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
import tempfile
import threading
from datetime import date
from pathlib import Path

import scope_guard

MAX_STATUS_BYTES = 64 * 1024

# The starter manifest grants this computer and nothing else. It is shared with the other
# labs, so it names no private range, app, device or folder.
STARTER_NAME = "This computer only (created by os-lab)"
STARTER_AUTHORIZATION = ("Created by os-lab: it covers this computer only (loopback), which its "
                         "operator may test.")
STARTER_HOSTS = ("127.0.0.0/8", "::1", "localhost")
RULE_LISTS = ("hosts", "packages", "devices", "paths")
MAX_ADD_HOSTS = 32
MIN_STATEMENT = 10
_SCOPE_LOCK = threading.Lock()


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
    result = None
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
        if result is not None:
            detail = (result.stderr or "").strip().splitlines()[-1][:200] if (result.stderr or "").strip() else ""
        reason = f"the engine did not report readiness ({exc})"
        return {"state": "unavailable", "reason": f"{reason}: {detail}" if detail else reason}


# With no engine answer no prerequisite was checked, so none is reported: the reason says why.
UNCHECKED: tuple = ()


# ── first run ────────────────────────────────────────────────────────────────

def storage_path(root: str) -> Path:
    """Where the engine keeps its private files (the same rule as its config module)."""
    configured = os.environ.get("WEBSEC_STORAGE")
    if configured:
        return Path(os.path.abspath(os.path.expanduser(configured)))
    return Path(root) / "web-sec/storage"


def ensure_ready(root: str) -> dict:
    """Create what a fresh installation lacks: the storage tree and a starter scope.

    Called once when the console starts. It is idempotent, downloads nothing, never
    raises and never overwrites anything.
    """
    result = {"storage": str(storage_path(root)), "storageCreated": False,
              "scope": "", "scopeCreated": False, "error": ""}
    runner = Path(root) / "web-sec/run.py"
    if not runner.is_file():
        result["error"] = "the Web Sec Lab is not installed"
        return result
    problems = []
    if not storage_path(root).is_dir():
        try:
            completed = subprocess.run([python(), str(runner), "setup", "--json"], capture_output=True,
                                       text=True, timeout=30, cwd=str(root),
                                       env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
            result["storageCreated"] = completed.returncode == 0 and storage_path(root).is_dir()
            if not result["storageCreated"]:
                lines = (completed.stderr or completed.stdout or "").strip().splitlines()
                problems.append(lines[-1][:200] if lines else "setup failed")
        except (OSError, subprocess.SubprocessError) as exc:
            problems.append(f"setup could not run ({exc})")
    try:
        scope = ensure_scope(root)
        result["scope"], result["scopeCreated"] = scope["path"], scope["created"]
    except OSError as exc:
        problems.append(f"the starter scope could not be written ({exc})")
    result["error"] = "; ".join(problems)
    return result


def ensure_scope(root: str) -> dict:
    """Write the loopback-only starter manifest when none exists.

    An existing file, valid or not, is left alone, and a manifest named through
    ``OSLAB_SCOPE_FILE`` is the operator's to create.
    """
    path = scope_guard.manifest_path(root=root)
    if os.environ.get(scope_guard.SCOPE_ENV) or os.path.lexists(path):
        return {"path": path, "created": False}
    document = _new_document(STARTER_NAME, STARTER_AUTHORIZATION, list(STARTER_HOSTS))
    scope_guard.parse_scope(document, source=path)
    try:
        # exclusive create: a manifest that appears meanwhile wins
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return {"path": path, "created": False}
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        handle.write(_encode(document))
    return {"path": path, "created": True}


def _new_document(name: str, statement: str, hosts: list) -> dict:
    document = {"version": scope_guard.MANIFEST_VERSION, "name": name, "hosts": hosts,
                "packages": [], "devices": [], "paths": []}
    document["authorization"] = statement
    return document


def _encode(document: dict) -> str:
    return json.dumps(document, indent=2, ensure_ascii=False) + "\n"


# ── the declared scope as data ───────────────────────────────────────────────

def scope_view(root: str) -> dict:
    """The manifest for the dashboard and read-only agents."""
    status = scope_guard.scope_status(root=root)
    path = status["source"]
    rules = status.get("rules") or {}
    lists = {key: list(rules.get(key) or []) for key in RULE_LISTS}
    read_only = ""
    if os.path.islink(path):
        read_only = "the manifest is a link; edit the file it points to"
    elif status["declared"] and not status["valid"]:
        read_only = "the manifest is not valid; fix the file before editing it here"
    created = status.get("authorization", "").startswith(STARTER_AUTHORIZATION)
    return {
        "path": path, "declared": status["declared"], "valid": status["valid"],
        "name": status.get("name", ""), "authorization": status.get("authorization", ""),
        "expires": status.get("expires"), "expired": bool(status.get("expired")),
        "error": status.get("error") or "", **lists,
        "counts": {key: len(value) for key, value in lists.items()},
        "createdByOsLab": created,
        "starter": (created and status.get("authorization") == STARTER_AUTHORIZATION
                    and tuple(lists["hosts"]) == STARTER_HOSTS
                    and not any(lists[key] for key in RULE_LISTS[1:])),
        "editable": not read_only, "readOnlyReason": read_only,
    }


def _editable_document(root: str):
    """The manifest as written, or None when there is none. Refuses what must not be rewritten."""
    view = scope_view(root)
    if not view["editable"]:
        raise scope_guard.ScopeManifestError(f"The scope cannot be edited here: {view['readOnlyReason']}")
    if not view["declared"]:
        return view["path"], None
    with open(view["path"], "rb") as handle:
        return view["path"], json.loads(handle.read(scope_guard.MAX_MANIFEST_BYTES).decode("utf-8-sig"))


def _write_manifest(path: str, document: dict) -> None:
    """Validate the whole candidate, then replace the file atomically with mode 0600."""
    scope_guard.parse_scope(document, source=path)
    text = _encode(document)
    if len(text.encode("utf-8")) > scope_guard.MAX_MANIFEST_BYTES:
        raise scope_guard.ScopeManifestError("The scope manifest would be too large")
    descriptor, temporary = tempfile.mkstemp(prefix=".scope-", suffix=".tmp", dir=os.path.dirname(path))
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.chmod(temporary, 0o600)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.remove(temporary)


def add_scope_hosts(root: str, hosts, statement) -> dict:
    """Add host rules a person has authorized. Every addition needs its own statement."""
    if not isinstance(hosts, list) or not 1 <= len(hosts) <= MAX_ADD_HOSTS or \
            not all(isinstance(host, str) and host.strip() for host in hosts):
        raise scope_guard.ScopeManifestError(f"Name 1 to {MAX_ADD_HOSTS} hosts to add")
    if not isinstance(statement, str) or len(" ".join(statement.split())) < MIN_STATEMENT:
        raise scope_guard.ScopeManifestError(
            "Say who authorized testing these hosts (you own them, or who gave written permission)")
    statement = " ".join(statement.split())
    wanted = list(dict.fromkeys(host.strip().lower() for host in hosts))
    with _SCOPE_LOCK:
        path, document = _editable_document(root)
        if document is None:
            document = _new_document("os-lab scope", "", [])
        existing = [str(rule).strip() for rule in document.get("hosts", [])]
        added = [host for host in wanted if host not in {rule.lower() for rule in existing}]
        if not added:
            raise scope_guard.ScopeManifestError("Every one of these hosts is already listed")
        entry = f"{date.today().isoformat()} {', '.join(added)}: {statement}"
        previous = str(document.get("authorization") or "").strip()
        document["authorization"] = f"{previous} | {entry}" if previous else entry
        if len(document["authorization"]) > 2000:
            raise scope_guard.ScopeManifestError(
                "The recorded statements are full (2000 characters); shorten them in the manifest file")
        if document.get("name") == STARTER_NAME:
            document["name"] = "os-lab scope"
        document["hosts"] = existing + added
        _write_manifest(path, document)
    return scope_view(root)


def remove_scope_host(root: str, host) -> dict:
    """Remove one listed host rule."""
    if not isinstance(host, str) or not host.strip():
        raise scope_guard.ScopeManifestError("Name the listed host to remove")
    wanted = host.strip().lower()
    with _SCOPE_LOCK:
        path, document = _editable_document(root)
        rules = [str(rule).strip() for rule in (document or {}).get("hosts", [])]
        kept = [rule for rule in rules if rule.lower() != wanted]
        if len(kept) == len(rules):
            raise scope_guard.ScopeManifestError(f"{host.strip()} is not listed in the scope")
        document["hosts"] = kept
        _write_manifest(path, document)
    return scope_view(root)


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
             "hint": "" if scope_ok else "No usable test scope is declared. Add the hosts you own "
                                         "in the Scope row, or fix the scope.json shown there."},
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
    if answered and scope_ok and scope_view(root)["starter"]:
        notes.append("The scope covers only this computer. Add the hosts you own in the Scope row.")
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
