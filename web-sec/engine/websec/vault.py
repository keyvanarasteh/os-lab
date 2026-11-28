"""Secrets for the notification channels: read-only, from the keychain or an env file.

A SMTP password and a webhook URL are credentials in everything but name, so they
never enter a store, a log line, a report or an MCP result (plan, Phase 3). A
channel config names the *source* of the secret — usually the name of an
environment variable — and this module resolves that name at send time:

1. the environment variable itself;
2. a JSON object named by ``OSLAB_WEBSEC_SECRETS_FILE`` (``0600`` is the
   operator's job; the lab only reads it);
3. on macOS, the login keychain through one fixed ``security`` command.

Nothing here writes a secret, prints one, or returns it to a caller that only
needs to know whether it exists: :func:`configured` answers that question.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from typing import Mapping, Optional

DEFAULT_SMTP = "OSLAB_WEBSEC_SMTP_PASSWORD"
DEFAULT_WEBHOOK = "OSLAB_WEBSEC_WEBHOOK_URL"
SECRETS_FILE = "OSLAB_WEBSEC_SECRETS_FILE"
TIMEOUT = 5


def _from_file(name: str, environ: Mapping[str, str]) -> str:
    path = str(environ.get(SECRETS_FILE) or "")
    if not path or not os.path.isfile(path):
        return ""
    try:
        with open(path, encoding="utf-8") as handle:
            payload = json.load(handle)
    except (OSError, ValueError):
        return ""
    value = payload.get(name) if isinstance(payload, dict) else None
    return str(value) if isinstance(value, str) else ""


def _from_keychain(name: str, run, platform: str) -> str:
    if platform != "darwin":
        return ""
    try:
        result = run(["security", "find-generic-password", "-s", name, "-w"],
                     capture_output=True, text=True, timeout=TIMEOUT)
    except (OSError, subprocess.SubprocessError):
        return ""
    if getattr(result, "returncode", 1) != 0:
        return ""
    return str(getattr(result, "stdout", "") or "").strip()


def read(name: str, *, environ: Optional[Mapping[str, str]] = None, run=subprocess.run,
         platform: Optional[str] = None) -> str:
    """The secret value, or ``""`` when it is not configured anywhere."""
    if not name or not name.replace("_", "").replace("-", "").isalnum():
        return ""
    environ = environ if environ is not None else os.environ
    value = str(environ.get(name) or "")
    if value:
        return value
    from_file = _from_file(name, environ)
    if from_file:
        return from_file
    return _from_keychain(name, run, platform or sys.platform)


def configured(name: str, **kwargs) -> bool:
    """Whether a source holds a value, without returning it."""
    return bool(read(name, **kwargs))


__all__ = ["DEFAULT_SMTP", "DEFAULT_WEBHOOK", "SECRETS_FILE", "configured", "read"]
