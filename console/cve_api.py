"""CVE Lab console adapter: status, matches, triage, export and the sync job.

The engine (``cve-lab/run.py``) reads public advisory APIs and the stack the Web
Sec Lab recorded; it never touches a site. A sync runs in a thread, one at a
time. When it ends, and after every triage decision, new and closed
"likely affected" warnings go to the Web Sec Lab notifications.

The scheduled sync is off until a person turns it on, and only the console
process runs it.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import threading
import time
from pathlib import Path
from typing import Callable, Dict, List, Optional

MAX_OUTPUT = 8 * 1024 * 1024
SYNC_TIMEOUT = 900.0
SOURCES = ("kev", "epss", "nvd", "ghsa", "osv")
STATUSES = ("open", "not-affected", "accepted-risk")
HOURS = (6, 168)
SETTINGS = "autosync.json"
_HOST = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9.:-]{0,251}[A-Za-z0-9])?$")
_ADVISORY = re.compile(r"^(?:CVE-\d{4}-\d{4,}|GHSA(?:-[0-9a-z]{4}){3}|[A-Z]{2,10}-\d{4}-\d+)$", re.IGNORECASE)


class CveError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


class CveAPI:
    def __init__(self, root: str, python: str, notify: Callable[[List[dict]], dict]):
        self.root = str(root)
        self.python = python
        self.runner = Path(root) / "cve-lab/run.py"
        self.notify = notify                       # delivers events through the Web Sec Lab
        self.lock = threading.Lock()
        self.thread: Optional[threading.Thread] = None
        self.job: Dict[str, object] = {"state": "idle"}

    # ── engine ──────────────────────────────────────────────────────────────

    def _run(self, args: List[str], timeout: float = 60.0) -> subprocess.CompletedProcess:
        if not self.runner.is_file():
            raise CveError(501, "The CVE Lab is not installed in this checkout")
        try:
            return subprocess.run([self.python, str(self.runner), *args], capture_output=True, text=True,
                                  timeout=timeout, cwd=self.root, check=False,
                                  env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
        except subprocess.TimeoutExpired:
            raise CveError(504, "The CVE Lab engine did not answer in time") from None
        except OSError as exc:
            raise CveError(500, f"The CVE Lab engine could not start: {exc}") from None

    def _text(self, args: List[str], timeout: float = 60.0) -> str:
        result = self._run(args, timeout)
        if result.returncode != 0:
            message = (result.stderr or "the engine failed").strip().splitlines()[-1][:500]
            raise CveError(400 if result.returncode == 2 else 502, message.split("error: ", 1)[-1])
        if len(result.stdout) > MAX_OUTPUT:
            raise CveError(502, "The engine answered with more data than the console accepts")
        return result.stdout

    def _json(self, args: List[str], timeout: float = 60.0) -> dict:
        try:
            payload = json.loads(self._text(args, timeout))
        except ValueError:
            raise CveError(502, "The engine answered with something that is not JSON") from None
        if not isinstance(payload, dict):
            raise CveError(502, "The engine answered with an unexpected shape")
        return payload

    @staticmethod
    def _host(value) -> str:
        text = str(value or "").strip().lower()
        if not _HOST.match(text):
            raise CveError(400, "Invalid host")
        return text

    # ── reading ─────────────────────────────────────────────────────────────

    def status(self) -> dict:
        payload = self._json(["status", "--json"])
        payload["job"] = dict(self.job)
        payload["schedule"] = self.settings()
        return payload

    def matches(self, domain: str = "", advisory: str = "") -> dict:
        args = ["matches", "--include-triage", "--json"]
        if domain:
            args += ["--domain", self._host(domain)]
        if advisory:
            if not _ADVISORY.match(advisory):
                raise CveError(400, "Invalid advisory id")
            args += ["--cve", advisory]
        return self._json(args)

    def export(self, fmt: str = "json", domain: str = "") -> dict:
        if fmt not in ("json", "csv"):
            raise CveError(400, "format must be json or csv")
        args = ["export", "--format", fmt]
        if domain:
            args += ["--domain", self._host(domain)]
        return {"format": fmt, "filename": f"cve-matches.{fmt}", "body": self._text(args)}

    # ── changing ────────────────────────────────────────────────────────────

    def triage(self, host: str, advisory: str, status: str, reason: str = "") -> dict:
        if not _ADVISORY.match(str(advisory or "")):
            raise CveError(400, "Invalid advisory id")
        if status not in STATUSES:
            raise CveError(400, f"status must be one of {', '.join(STATUSES)}")
        if not isinstance(reason, str) or len(reason) > 500:
            raise CveError(400, "reason is text up to 500 characters")
        payload = self._json(["triage", self._host(host), advisory, "--status", status,
                              f"--reason={reason}", "--json"])
        payload["warnings"] = self.warn()
        return payload

    def warn(self) -> dict:
        """Announce what is new; it is recorded only after the inbox accepted it."""
        try:
            pending = self._json(["warnings", "--json"], timeout=120)
            events = pending.get("events") or []
            if events:
                self.notify(events)
            self._json(["warnings", "--commit", "--json"], timeout=120)
            return {"sent": len(events), "error": ""}
        except Exception as exc:  # the sync or decision itself already succeeded
            return {"sent": 0, "error": str(exc)[:300]}

    def start_sync(self, sources: Optional[List[str]] = None) -> dict:
        chosen = list(sources or [])
        if not all(isinstance(value, str) and value in SOURCES for value in chosen):
            raise CveError(400, f"sources must be among {', '.join(SOURCES)}")
        with self.lock:
            if self.thread is not None and self.thread.is_alive():
                raise CveError(409, "A sync is already running")
            self.job = {"state": "running", "startedAt": int(time.time()), "sources": chosen}
            self.thread = threading.Thread(target=self._sync, args=(chosen,), name="cve-sync", daemon=True)
            self.thread.start()
            return {"queued": True, "job": dict(self.job)}

    def _sync(self, chosen: List[str]) -> None:
        started = self.job.get("startedAt")
        try:
            args = ["sync", "--json"] + (["--sources", ",".join(chosen)] if chosen else [])
            report = self._json(args, timeout=SYNC_TIMEOUT)
            failed = {name: row.get("error", "") for name, row in (report.get("sources") or {}).items()
                      if row.get("status") == "error"}
            self.job = {"state": "error" if failed else "done", "startedAt": started,
                        "finishedAt": int(time.time()), "stored": report.get("stored", 0),
                        "errors": failed, "warnings": self.warn()}
        except Exception as exc:  # the thread reports every failure
            self.job = {"state": "error", "startedAt": started, "finishedAt": int(time.time()),
                        "errors": {"sync": str(exc)[:300]}}

    # ── schedule ────────────────────────────────────────────────────────────

    def _settings_path(self) -> Path:
        configured = os.environ.get("OSLAB_CVE_STORE")
        folder = Path(os.path.expanduser(configured)) if configured else Path(self.root) / "cve-lab/storage"
        return folder / SETTINGS

    def settings(self) -> dict:
        value = {"enabled": False, "hours": 24, "lastRun": 0}
        try:
            raw = json.loads(self._settings_path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return value
        if isinstance(raw, dict):
            value["enabled"] = raw.get("enabled") is True
            for key in ("hours", "lastRun"):
                if isinstance(raw.get(key), int) and not isinstance(raw.get(key), bool):
                    value[key] = raw[key]
        value["hours"] = min(HOURS[1], max(HOURS[0], value["hours"]))
        return value

    def _write_settings(self, value: dict) -> None:
        path = self._settings_path()
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        temporary = path.with_name(f"{path.name}.tmp-{os.getpid()}")
        temporary.write_text(json.dumps(value), encoding="utf-8")
        os.chmod(temporary, 0o600)
        os.replace(temporary, path)

    def save_schedule(self, enabled, hours=24) -> dict:
        if not isinstance(enabled, bool):
            raise CveError(400, "enabled must be true or false")
        if isinstance(hours, bool) or not isinstance(hours, int) or not HOURS[0] <= hours <= HOURS[1]:
            raise CveError(400, f"hours must be {HOURS[0]}-{HOURS[1]}")
        value = {**self.settings(), "enabled": enabled, "hours": hours}
        self._write_settings(value)
        return value

    def tick(self, now: Optional[float] = None) -> bool:
        """Start the scheduled sync when it is due; True when one started."""
        value = self.settings()
        moment = time.time() if now is None else now
        if not value["enabled"] or moment - value["lastRun"] < value["hours"] * 3600:
            return False
        try:
            self.start_sync()
        except CveError:
            return False
        self._write_settings({**value, "lastRun": int(moment)})
        return True
