"""Empty the Trash: the step that actually frees the space a clean moved there.

Cleaning is Trash-first, so on a full disk the free space does not move until the Trash
is emptied. This is permanent, so it is a separate preview and confirmation, never part
of a clean, a hook or an alert.

macOS asks Finder with fixed argv: Finder empties every volume's Trash and needs no Full
Disk Access (the first use asks for permission to control Finder). Linux removes what is
inside the freedesktop Trash. Windows has no supported action here.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import time
from dataclasses import dataclass

from .clean import _rmtree
from .paths import home_dir, platform_id, trash_dir

ACTION_ID = "trash.empty"
COUNT_ARGV = ("osascript", "-e", 'tell application "Finder" to return (count of items of trash)')
EMPTY_ARGV = ("osascript", "-e", 'tell application "Finder" to empty trash')
COUNT_TIMEOUT = 30
EMPTY_TIMEOUT = 600
NOT_ALLOWED = ("os-lab may not control Finder. Allow it under System Settings → Privacy & Security → "
               "Automation, or empty the Trash in Finder.")


class TrashError(RuntimeError):
    """The Trash could not be read or emptied."""


@dataclass(frozen=True)
class Preview:
    action_id: str
    count: int
    argv: tuple
    created_at: float
    platform: str


def _finder(argv, timeout, run):
    try:
        result = run(list(argv), capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL,
                     check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        raise TrashError("Finder did not answer: {0}".format(exc)) from exc
    if result.returncode != 0:
        error = (result.stderr or "").strip()
        raise TrashError(NOT_ALLOWED if "-1743" in error else error or "Finder refused the request.")
    return (result.stdout or "").strip()


def _linux_children(env):
    folder = trash_dir(env, "linux")
    found = []
    for name in ("files", "info"):
        try:
            with os.scandir(os.path.join(folder, name)) as listing:
                found.append((name, sorted(item.path for item in listing)))
        except FileNotFoundError:
            found.append((name, []))
        except OSError as exc:
            raise TrashError("The Trash cannot be read: {0}".format(exc.strerror or exc)) from exc
    return found


def preview(*, env=None, platform=None, run=subprocess.run, clock=time.time):
    """How many items an empty would permanently delete. Deletes nothing."""
    env = os.environ if env is None else env
    target = platform or platform_id()
    if target == "macos":
        answer = _finder(COUNT_ARGV, COUNT_TIMEOUT, run)
        if not answer.isdigit():
            raise TrashError("Finder gave no item count.")
        return Preview(ACTION_ID, int(answer), EMPTY_ARGV, clock(), target)
    if target == "linux":
        count = len(dict(_linux_children(env))["files"])
        return Preview(ACTION_ID, count, ("empty", trash_dir(env, target)), clock(), target)
    raise TrashError("Empty the Recycle Bin in Explorer; os-lab does not do that on Windows.")


def _free(env, usage):
    try:
        return usage(home_dir(env)).free
    except OSError:
        return None


def execute(plan, *, env=None, run=subprocess.run, usage=shutil.disk_usage, clock=time.time):
    """Run one confirmed preview. Returns an audit record; never raises for a Finder refusal."""
    env = os.environ if env is None else env
    before = _free(env, usage)
    error = ""
    try:
        if plan.platform == "macos":
            _finder(plan.argv, EMPTY_TIMEOUT, run)
        else:
            failures = []
            for _name, paths in _linux_children(env):
                for path in paths:
                    if os.path.isdir(path) and not os.path.islink(path):
                        failures.extend(_rmtree(path))
                    else:
                        try:
                            os.unlink(path)
                        except OSError as exc:
                            failures.append((path, exc))
            if failures:
                raise TrashError("{0} item(s) could not be removed.".format(len(failures)))
    except TrashError as exc:
        error = str(exc)
    after = _free(env, usage)
    freed = max(0, after - before) if before is not None and after is not None else 0
    record = {"kind": "trash", "actionId": plan.action_id, "status": "failed" if error else "completed",
              "candidateCount": plan.count, "devices": [], "command": list(plan.argv), "output": "",
              "bytesFreed": freed, "finishedAt": clock()}
    if error:
        record["error"] = error
    return record


__all__ = ["ACTION_ID", "Preview", "TrashError", "execute", "preview"]
