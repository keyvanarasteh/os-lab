"""Opt-in macOS LaunchAgent: open os-lab when a disk is low and the app is not running.

The desktop disk guard only works while the app runs. This agent covers the rest: once a
minute it takes the same cheap reading and, if a watched disk is low and the app is
closed, sends a notification and opens the app, whose own guard takes over. It cleans
nothing. Installing it is a person's choice, previewed first::

    python3 -m cleanup_lab.guard_agent install        # shows what would change
    python3 -m cleanup_lab.guard_agent install --yes
    python3 -m cleanup_lab.guard_agent status | uninstall --yes
"""
from __future__ import annotations

import json
import os
import plistlib
import subprocess
import sys
import time

from . import monitor, notify
from .paths import home_dir, platform_id, state_dir

LABEL = "com.keyvanarasteh.oslab.diskguard"
BUNDLE_ID = "com.keyvanarasteh.oslab"
EXECUTABLE = "os-lab-app"
INTERVAL = 60
#: How long after opening the app before the agent opens it again.
REOPEN_SECONDS = 1800
MARKER = "diskguard-agent.json"


def plist_path(env=None):
    return os.path.join(home_dir(os.environ if env is None else env), "Library", "LaunchAgents", LABEL + ".plist")


def payload(python, engine_dir):
    return {"Label": LABEL, "ProgramArguments": [python, "-m", "cleanup_lab.guard_agent", "check"],
            "EnvironmentVariables": {"PYTHONPATH": engine_dir, "PYTHONDONTWRITEBYTECODE": "1"},
            "StartInterval": INTERVAL, "RunAtLoad": True, "ProcessType": "Background"}


def check(*, env=None, platform=None, run=subprocess.run, alert_fn=None, clock=time.time):
    """One tick: ``skipped``, ``healthy``, ``app-running``, ``cooldown`` or ``opened``."""
    env = os.environ if env is None else env
    if (platform or platform_id()) != "macos":
        return "skipped"
    reading = (alert_fn or (lambda: monitor.disk_alert(env=env, platform="macos")))()
    if not reading.get("alert") or not reading.get("showApp"):
        return "healthy"
    if run(["pgrep", "-x", EXECUTABLE], capture_output=True, timeout=10, check=False).returncode == 0:
        return "app-running"
    marker = os.path.join(state_dir(env, "macos"), MARKER)
    try:
        with open(marker, encoding="utf-8") as handle:
            last = float(json.load(handle)["openedAt"])
    except (OSError, ValueError, KeyError, TypeError):
        last = 0.0
    if clock() - last < REOPEN_SECONDS:
        return "cooldown"
    alert = reading["alert"]
    described = notify.describe({"kind": "critical" if alert["level"] == "critical" else "warning",
                                 "volume": alert["volume"], "freeBytes": alert["freeBytes"]})
    if described:
        notify.send_message(*described, platform="darwin")
    run(["open", "-b", BUNDLE_ID], capture_output=True, timeout=30, check=False)
    try:  # a full disk may refuse this; the app is open by then, so nothing repeats
        os.makedirs(os.path.dirname(marker), mode=0o700, exist_ok=True)
        with open(marker, "w", encoding="utf-8") as handle:
            json.dump({"openedAt": clock()}, handle)
    except OSError:
        pass
    return "opened"


def main(argv=None, *, env=None, run=subprocess.run):
    argv = sys.argv[1:] if argv is None else argv
    env = os.environ if env is None else env
    command = argv[0] if argv else ""
    if command not in ("check", "status", "install", "uninstall"):
        print("usage: python3 -m cleanup_lab.guard_agent check|status|install|uninstall [--yes]")
        return 2
    if command == "check":
        check(env=env, run=run)
        return 0
    if platform_id() != "macos":
        print("The disk guard agent is for macOS.")
        return 1
    path = plist_path(env)
    if command == "status":
        print("installed: {0}".format(path) if os.path.isfile(path) else "not installed")
        return 0
    engine = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    domain = "gui/{0}".format(os.getuid())
    if "--yes" not in argv:
        print("Would {0} {1}\n  checks the disk every {2} s with {3}\n  from {4}\nRun again with --yes.".format(
            command, path, INTERVAL, sys.executable, engine))
        return 0
    run(["launchctl", "bootout", domain, path], capture_output=True, timeout=30, check=False)
    if command == "uninstall":
        if os.path.isfile(path):
            os.unlink(path)
        print("removed")
        return 0
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as handle:
        plistlib.dump(payload(sys.executable, engine), handle)
    result = run(["launchctl", "bootstrap", domain, path], capture_output=True, text=True, timeout=30, check=False)
    if result.returncode != 0:
        print("launchctl could not load the agent: {0}".format((result.stderr or "").strip()))
        return 1
    print("installed: {0}".format(path))
    return 0


if __name__ == "__main__":
    sys.exit(main())
