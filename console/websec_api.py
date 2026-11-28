"""Web Sec Lab HTTP contracts (``/api/websec/...``).

The console never re-implements the engine: it probes readiness, starts a scan as
a child process, and serves the JSON/SARIF/Markdown the engine produced. Every
request is typed; an unknown route, field or report name fails explicitly.
"""
from __future__ import annotations

import base64
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Dict, List, Optional

import cve_api
import scope_guard
import websec_control
from websec_control import lab_status

TARGET = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,252}$", re.ASCII)
MODULE_ID = re.compile(r"^[a-z][a-z0-9_]{0,47}$", re.ASCII)
REPORT_NAME = re.compile(r"^[0-9A-Za-z._-]{1,120}\.json$", re.ASCII)
FORMATS = {"json", "sarif", "markdown", "md", "text", "html"}
BINARY_FORMATS = {"pdf", "docx"}
COVER_KEYS = ("client", "author", "title")
MAX_CONCURRENCY = 8
PRESETS = {"quick", "standard", "full"}
PAYLOAD_KEYS = {"target", "preset", "modules", "active", "cveLookup", "scheme", "timeout", "deadline"}
MAX_MODULES = 40
MAX_BULK = 20
MAX_JOBS = 20
MAX_OUTPUT = 4 * 1024 * 1024
MAX_BODY = 64 * 1024
PORTFOLIO_ACTIONS = {"add", "update", "remove", "active", "verify", "unverify", "check", "import"}
PORTFOLIO_FIELDS = {"action", "host", "label", "environment", "owner", "notes", "tags",
                    "enable", "method", "value", "check", "source"}
PORTFOLIO_ENVIRONMENTS = {"production", "staging", "development", "internal"}
PORTFOLIO_METHODS = {"dns-txt", "well-known"}
PORTFOLIO_SOURCES = {"scope", "monitor"}
PORTFOLIO_TEXT = {"label": 200, "owner": 120, "notes": 500}
_ITEM_ID = re.compile(r"^ntf-[0-9a-f]{10}$")


def _host(value) -> str:
    text = str(value or "").strip()
    if not TARGET.match(text):
        raise WebSecError(400, "host must be a bare host name")
    return text


class WebSecError(ValueError):
    """A request the lab refused, with the HTTP status to answer."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


_INSTANCES: Dict[str, "WebSecAPI"] = {}
MONITOR_POLL = 60.0
MONITOR_TICK_TIMEOUT = 1800.0


class MonitorRunner:
    """The console's background thread for the opt-in posture monitor.

    Every minute it runs ``monitor tick`` in the engine, which scans only the
    targets that are due and returns at once while the monitor is off. It never
    overlaps a workbench scan or bulk job (they share ``WebSecAPI.lock``), a failed
    tick is recorded and retried on the next wake-up, and ``wake(force=True)`` runs
    a tick now. Only the console process starts one; the MCP server does not.
    """

    def __init__(self, api: "WebSecAPI"):
        self.api = api
        self.stop = threading.Event()
        self.woken = threading.Event()
        self.force = False
        self.domains: List[str] = []                # "test everything" requests, oldest first
        self.thread: Optional[threading.Thread] = None
        self.last = {"at": 0.0, "error": "", "events": 0, "scanned": 0, "domains": 0, "domain": ""}

    def ensure_started(self) -> None:
        if self.thread is not None and self.thread.is_alive():
            return
        self.thread = threading.Thread(target=self._loop, name="websec-monitor", daemon=True)
        self.thread.start()

    def alive(self) -> bool:
        return self.thread is not None and self.thread.is_alive()

    def wake(self, force: bool = False, domain: str = "") -> None:
        self.force = self.force or force
        if domain and domain not in self.domains:
            self.domains.append(domain)
        self.woken.set()

    def _loop(self) -> None:
        while not self.stop.is_set():
            self.tick_once()
            try:
                self.api.cve.tick()                 # the scheduled advisory sync, when turned on
            except Exception as exc:  # the runner must outlive it
                self.last = {**self.last, "error": str(exc)[:300]}
            self.woken.wait(MONITOR_POLL)
            self.woken.clear()

    def tick_once(self) -> bool:
        """One tick unless a scan is running; True when the engine ran."""
        api = self.api
        with api.lock:
            if api.monitor_running or any(job["state"] == "running" and job["process"].poll() is None
                                          for job in api.jobs.values()):
                return False
            api.monitor_running = True
            domain = self.domains.pop(0) if self.domains else ""
            force = False
            if not domain:                          # a forced tick waits behind a domain check
                force, self.force = self.force, False
        try:
            arguments = ["monitor", "tick", "--json"]
            if force:
                arguments.append("--force")
            if domain:
                arguments += ["--domain", domain]
            result = api._run(arguments, timeout=MONITOR_TICK_TIMEOUT)
            payload = json.loads(result.stdout or "{}") if result.returncode == 0 else {}
            self.last = {"at": time.time(), "error": "" if result.returncode == 0 else
                         (result.stderr or "the monitor tick failed").strip().splitlines()[-1][:300],
                         "events": len(payload.get("newEvents") or []), "scanned": len(payload.get("scanned") or []),
                         "domains": len(payload.get("portfolioScanned") or []), "domain": domain}
        except Exception as exc:  # the runner must outlive any failed tick
            self.last = {"at": time.time(), "error": str(exc)[:300], "events": 0, "scanned": 0,
                         "domains": 0, "domain": domain}
        finally:
            with api.lock:
                api.monitor_running = False
            if self.domains or self.force:
                self.woken.set()
        return True


def stop_process_tree(process, platform: Optional[str] = None) -> str:
    """Stop a job and everything it started; "" when it is gone, else the reason it is not.

    POSIX jobs run in their own process group (``start_new_session``), so the group is
    signalled and then killed. Windows has no ``os.killpg``: ``taskkill /T /F`` stops the
    tree, and its failure is reported instead of raised as an AttributeError.
    """
    platform = platform or os.name
    if platform == "nt":
        try:
            completed = subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)],
                                       capture_output=True, text=True, timeout=15)
        except (OSError, subprocess.SubprocessError) as exc:
            return f"taskkill could not run ({exc})"
        if completed.returncode != 0:
            detail = (completed.stderr or completed.stdout or "taskkill failed").strip()
            return detail.splitlines()[-1][:300] if detail else "taskkill failed"
    else:
        try:
            os.killpg(os.getpgid(process.pid), signal.SIGTERM)
        except (OSError, AttributeError) as exc:
            return f"the process group could not be stopped ({exc})"
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(os.getpgid(process.pid), signal.SIGKILL)
            except (OSError, AttributeError) as exc:
                return f"the process group could not be killed ({exc})"
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        return "the scan did not stop in time"
    return ""


def api_for(root: str) -> "WebSecAPI":
    """One API object per checkout, because scan jobs live in its memory.

    The console builds a request handler per request; a per-handler API object
    would forget every running scan between two polls.
    """
    key = os.path.realpath(root)
    if key not in _INSTANCES:
        _INSTANCES[key] = WebSecAPI(key)
    return _INSTANCES[key]


class WebSecAPI:
    def __init__(self, root: str, python: Optional[str] = None):
        self.root = str(root)
        self.lab = Path(root) / "web-sec"
        self.runner = self.lab / "run.py"
        self.python = python or os.environ.get("WEBSEC_PYTHON") or sys.executable
        self.storage = Path(os.environ.get("WEBSEC_STORAGE") or (self.lab / "storage"))
        self.jobs: Dict[str, dict] = {}
        self.lock = threading.Lock()
        self.monitor_running = False
        self.monitor = MonitorRunner(self)
        self._cve: Optional[cve_api.CveAPI] = None
        self._status_cache = (0.0, {})

    # ── process helpers ──────────────────────────────────────────────────────

    def _run(self, args: List[str], timeout: float = 20.0,
             stdin_text: Optional[str] = None) -> subprocess.CompletedProcess:
        if not self.runner.is_file():
            raise WebSecError(501, "The web-sec lab is not installed in this checkout")
        try:
            return subprocess.run([self.python, str(self.runner), *args],
                                  capture_output=True, text=True, timeout=timeout,
                                  cwd=self.root, check=False, input=stdin_text)
        except subprocess.TimeoutExpired:
            raise WebSecError(504, "The Web Sec Lab engine did not answer in time") from None
        except OSError as exc:
            raise WebSecError(500, f"The Web Sec Lab engine could not start: {exc}") from None

    def _json(self, args: List[str], timeout: float = 20.0) -> dict:
        result = self._run(args, timeout)
        if len(result.stdout) > MAX_OUTPUT:
            raise WebSecError(502, "The engine answered with more data than the console accepts")
        if result.returncode != 0 and not result.stdout.strip():
            message = (result.stderr or "the engine failed").strip().splitlines()[-1][:500]
            raise WebSecError(502, message)
        try:
            payload = json.loads(result.stdout)
        except ValueError:
            raise WebSecError(502, "The engine answered with something that is not JSON") from None
        if not isinstance(payload, dict):
            raise WebSecError(502, "The engine answered with an unexpected shape")
        return payload

    # ── readiness ────────────────────────────────────────────────────────────

    def status(self) -> dict:
        now = time.monotonic()
        stamp, cached = self._status_cache
        if cached and now - stamp < 3.0:
            return cached
        platform = "windows" if os.name == "nt" else "macos" if sys.platform == "darwin" else "linux"
        state = lab_status(self.root, platform)
        payload = {
            "state": state["state"],
            "provider": state["provider"],
            "requirements": state["requirements"],
            "reasons": state["reasons"],
            "notes": state["notes"],
            "version": state.get("version", ""),
            "python": self.python,
            "storage": str(self.storage),
        }
        self._status_cache = (now, payload)
        return payload

    # ── the declared scope: read by anyone local, changed only by a person ──
    # The editing routes serve the dashboard. No MCP tool calls them.

    def scope(self) -> dict:
        return websec_control.scope_view(self.root)

    def edit_scope(self, action: str, data: dict) -> dict:
        allowed = {"hosts", "statement"} if action == "add" else {"host"}
        if not isinstance(data, dict) or set(data) - allowed:
            raise WebSecError(400, "Unknown field(s) in the scope request")
        try:
            if action == "add":
                view = websec_control.add_scope_hosts(self.root, data.get("hosts"), data.get("statement"))
            else:
                view = websec_control.remove_scope_host(self.root, data.get("host"))
        except scope_guard.ScopeManifestError as exc:
            raise WebSecError(400, str(exc)) from None
        except (OSError, ValueError) as exc:
            raise WebSecError(500, f"The scope could not be saved: {exc}") from None
        self._status_cache = (0.0, {})
        return view

    def modules(self) -> dict:
        return self._json(["modules", "--json"], timeout=20)

    def plugins(self) -> dict:
        return self._json(["plugins", "--json"], timeout=20)

    def doctor(self) -> dict:
        """Required and optional checks; the engine exits 1 when a required one fails, which is an answer."""
        return self._engine(["doctor", "--json"], ok=(0, 1))

    def setup(self) -> dict:
        """Create the private storage tree. No downloads, no target, idempotent."""
        return self._json(["setup", "--json"], timeout=60)

    # ── scans ────────────────────────────────────────────────────────────────

    def _validate(self, payload: dict) -> dict:
        unknown = set(payload) - PAYLOAD_KEYS
        if unknown:
            raise WebSecError(400, "Unknown field(s): " + ", ".join(sorted(unknown)))
        target = payload.get("target")
        if not isinstance(target, str) or not TARGET.match(target.strip()):
            raise WebSecError(400, "A target host name or address is required")
        target = target.strip().lower()
        preset = payload.get("preset", "standard")
        if preset not in PRESETS:
            raise WebSecError(400, "preset must be quick, standard or full")
        modules = payload.get("modules") or []
        if not isinstance(modules, list) or len(modules) > MAX_MODULES:
            raise WebSecError(400, "modules must be a list of at most 40 ids")
        for module in modules:
            if not isinstance(module, str) or not MODULE_ID.match(module):
                raise WebSecError(400, "each module id must look like dns_records")
        scheme = payload.get("scheme", "https")
        if scheme not in ("http", "https"):
            raise WebSecError(400, "scheme must be http or https")
        timeout = payload.get("timeout")
        if timeout is not None:
            try:
                timeout = float(timeout)
            except (TypeError, ValueError):
                raise WebSecError(400, "timeout must be a number") from None
            if not 1 <= timeout <= 30:
                raise WebSecError(400, "timeout must be between 1 and 30 seconds")
        deadline = payload.get("deadline")
        if deadline is not None:
            try:
                deadline = float(deadline)
            except (TypeError, ValueError):
                raise WebSecError(400, "deadline must be a number") from None
            if not 10 <= deadline <= 600:
                raise WebSecError(400, "deadline must be between 10 and 600 seconds")
        return {"target": target, "preset": preset, "modules": modules, "scheme": scheme,
                "active": bool(payload.get("active")), "cveLookup": bool(payload.get("cveLookup")),
                "timeout": timeout, "deadline": deadline}

    def start_scan(self, payload: dict) -> dict:
        if len(json.dumps(payload, allow_nan=False).encode("utf-8")) > MAX_BODY:
            raise WebSecError(413, "The request body is too large")
        options = self._validate(payload)
        refusal = self._scope_refusal(options["target"])
        if refusal:
            raise WebSecError(403, refusal)
        with self.lock:
            if any(job["state"] == "running" for job in self.jobs.values()):
                raise WebSecError(409, "A scan is already running; wait for it or cancel it")
            if self.monitor_running:
                raise WebSecError(409, "The monitor is scanning; try again in a minute")
            if not self.runner.is_file():
                raise WebSecError(501, "The web-sec lab is not installed in this checkout")
            job_id = uuid.uuid4().hex[:12]
            directory = self.storage / "jobs" / job_id
            directory.mkdir(parents=True, exist_ok=True, mode=0o700)
            stdout_path = directory / "report.json"
            stderr_path = directory / "engine.log"
            args = [self.python, str(self.runner), "scan", options["target"],
                    "--preset", options["preset"], "--scheme", options["scheme"],
                    "--format", "json"]
            if options["modules"]:
                args += ["--modules", ",".join(options["modules"])]
            if options["active"]:
                args.append("--active")
            if options["cveLookup"]:
                args.append("--cve-lookup")
            if options["timeout"] is not None:
                args += ["--timeout", str(options["timeout"])]
            if options["deadline"] is not None:
                args += ["--deadline", str(options["deadline"])]
            progress_path = directory / "progress.jsonl"
            args += ["--progress", str(progress_path)]
            with open(stdout_path, "wb") as stdout, open(stderr_path, "wb") as stderr:
                try:
                    process = subprocess.Popen(args, cwd=self.root, stdout=stdout, stderr=stderr,
                                               stdin=subprocess.DEVNULL, start_new_session=True)
                except OSError as exc:
                    raise WebSecError(500, f"The scan could not start: {exc}") from None
            job = {"id": job_id, "state": "running", "target": options["target"],
                   "preset": options["preset"], "active": options["active"],
                   "started": time.time(), "pid": process.pid, "process": process,
                   "stdout": str(stdout_path), "stderr": str(stderr_path),
                   "progress_path": str(progress_path)}
            self.jobs[job_id] = job
            self._prune_jobs()
            return self._job_view(job)

    def _scope_refusal(self, target: str) -> str:
        """Ask the repository guard before spawning a child; empty when allowed."""
        guard = Path(self.root) / "console/scope_guard.py"
        if not guard.is_file():
            return ""
        try:
            result = subprocess.run([self.python, str(guard), "check", "--json", "host", target],
                                    capture_output=True, text=True, timeout=10, cwd=self.root)
            decision = json.loads(result.stdout or "{}")
        except (OSError, ValueError, subprocess.SubprocessError):
            return ""
        if decision.get("allowed") is False:
            return str(decision.get("reason") or "the target is outside the declared scope")
        return ""

    def _prune_jobs(self) -> None:
        finished = sorted((job for job in self.jobs.values() if job["state"] != "running"),
                          key=lambda job: job["started"])
        while len(self.jobs) > MAX_JOBS and finished:
            stale = finished.pop(0)
            self.jobs.pop(stale["id"], None)

    def _job_view(self, job: dict) -> dict:
        view = {"id": job["id"], "state": job["state"], "kind": job.get("kind", "scan"),
                "target": job.get("target", ""), "preset": job["preset"],
                "active": job.get("active", False), "started": job["started"]}
        if job["state"] == "done":
            if job.get("kind") == "bulk":
                view["results"] = job.get("results")
            else:
                view["report"] = job.get("report")
        if job["state"] == "error":
            view["error"] = job.get("error", "the scan failed")
        return view

    def job(self, job_id: str) -> dict:
        job = self.jobs.get(job_id)
        if job is None:
            raise WebSecError(404, "Unknown scan id")
        if job["state"] == "running":
            process = job["process"]
            if process.poll() is None:
                view = self._job_view(job)
                view["progress"] = self._progress(job)
                return view
            job["state"] = "error" if process.returncode else "done"
            job["finished"] = time.time()
            if process.returncode:
                job["error"] = self._tail(job["stderr"]) or f"the engine exited with {process.returncode}"
            else:
                try:
                    payload = self._read_json(job["stdout"])
                except WebSecError as exc:
                    job["state"] = "error"
                    job["error"] = str(exc)
                else:
                    if job.get("kind") == "bulk":
                        job["results"] = payload
                    else:
                        job["report"] = payload
                        self._record_stack(payload)
        return self._job_view(job)

    def _progress(self, job: dict) -> dict:
        """Parse the engine's JSONL progress file into module order plus statuses."""
        path = job.get("progress_path")
        if not path:
            return {}
        try:
            if os.path.getsize(path) > 65536:
                return {}
            data = Path(path).read_text(encoding="utf-8", errors="replace")
        except OSError:
            return {}
        order: List[str] = []
        statuses: Dict[str, str] = {}
        for line in data.splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if not isinstance(event, dict):
                continue
            if isinstance(event.get("modules"), list):
                order = [str(module_id) for module_id in event["modules"]]
            module_id = event.get("id")
            if isinstance(module_id, str) and event.get("status"):
                statuses[module_id] = str(event["status"])
        if not order:
            return {}
        return {"modules": [{"id": module_id, "status": statuses.get(module_id)} for module_id in order]}

    def _tail(self, path: str) -> str:
        try:
            if os.path.getsize(path) > MAX_OUTPUT:
                return "the engine log is larger than the console accepts"
            data = Path(path).read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""
        lines = [line for line in data.strip().splitlines() if line.strip()]
        return lines[-1][:500] if lines else ""

    def _read_json(self, path: str) -> dict:
        try:
            if os.path.getsize(path) > MAX_OUTPUT:
                raise WebSecError(502, "The report is larger than the console accepts")
            payload = json.loads(Path(path).read_text(encoding="utf-8", errors="replace"))
        except OSError as exc:
            raise WebSecError(502, f"The report could not be read: {exc}") from None
        except ValueError:
            raise WebSecError(502, "The engine produced a report that is not JSON") from None
        if not isinstance(payload, dict):
            raise WebSecError(502, "The report has an unexpected shape")
        return payload

    def cancel(self, job_id: str) -> dict:
        job = self.jobs.get(job_id)
        if job is None:
            raise WebSecError(404, "Unknown scan id")
        if job["state"] == "running" and job["process"].poll() is None:
            failure = stop_process_tree(job["process"])
            if failure:
                raise WebSecError(500, f"The scan could not be stopped: {failure}")
            job["state"] = "cancelled"
            job["finished"] = time.time()
        return self._job_view(job)

    # ── bulk validation ──

    def _validate_bulk(self, payload: dict) -> dict:
        """A bulk run is a bounded list of the same typed targets, passive only."""
        unknown = set(payload) - {"targets", "preset", "concurrency"}
        if unknown:
            raise WebSecError(400, "Unknown field(s): " + ", ".join(sorted(unknown)))
        targets = payload.get("targets")
        if not isinstance(targets, list) or not targets:
            raise WebSecError(400, "targets must be a non-empty list")
        if len(targets) > MAX_BULK:
            raise WebSecError(400, f"at most {MAX_BULK} targets per bulk run")
        concurrency = payload.get("concurrency", 4)
        if not isinstance(concurrency, int) or isinstance(concurrency, bool) or not 1 <= concurrency <= MAX_CONCURRENCY:
            raise WebSecError(400, f"concurrency must be between 1 and {MAX_CONCURRENCY}")
        cleaned: List[str] = []
        for target in targets:
            if not isinstance(target, str) or not TARGET.match(target.strip()):
                raise WebSecError(400, "each target must look like example.test")
            candidate = target.strip().lower()
            if candidate not in cleaned:
                cleaned.append(candidate)
        preset = payload.get("preset", "quick")
        if preset not in PRESETS:
            raise WebSecError(400, "preset must be quick, standard or full")
        return {"targets": cleaned, "preset": preset, "concurrency": concurrency}

    def start_bulk(self, payload: dict) -> dict:
        """Run the engine ``bulk`` command as one child; per-target refusals stay per-target.

        The engine consults the scope guard for every target, so a target outside
        the declared scope comes back as an error row instead of failing the run.
        """
        if len(json.dumps(payload, allow_nan=False).encode("utf-8")) > MAX_BODY:
            raise WebSecError(413, "The request body is too large")
        options = self._validate_bulk(payload)
        with self.lock:
            if any(job["state"] == "running" for job in self.jobs.values()):
                raise WebSecError(409, "A scan is already running; wait for it or cancel it")
            if self.monitor_running:
                raise WebSecError(409, "The monitor is scanning; try again in a minute")
            if not self.runner.is_file():
                raise WebSecError(501, "The web-sec lab is not installed in this checkout")
            job_id = uuid.uuid4().hex[:12]
            directory = self.storage / "jobs" / job_id
            directory.mkdir(parents=True, exist_ok=True, mode=0o700)
            targets_path = directory / "targets.txt"
            stdout_path = directory / "bulk.json"
            stderr_path = directory / "engine.log"
            targets_path.write_text("\n".join(options["targets"]) + "\n", encoding="utf-8")
            os.chmod(targets_path, 0o600)
            args = [self.python, str(self.runner), "bulk", str(targets_path),
                    "--preset", options["preset"], "--concurrency", str(options["concurrency"]),
                    "--json"]
            with open(stdout_path, "wb") as stdout, open(stderr_path, "wb") as stderr:
                try:
                    process = subprocess.Popen(args, cwd=self.root, stdout=stdout, stderr=stderr,
                                               stdin=subprocess.DEVNULL, start_new_session=True)
                except OSError as exc:
                    raise WebSecError(500, f"The bulk run could not start: {exc}") from None
            job = {"id": job_id, "state": "running", "kind": "bulk",
                   "target": "", "preset": options["preset"], "active": False,
                   "started": time.time(), "pid": process.pid, "process": process,
                   "targets": options["targets"],
                   "stdout": str(stdout_path), "stderr": str(stderr_path)}
            self.jobs[job_id] = job
            self._prune_jobs()
            return self._job_view(job)

    # ── stored reports ───────────────────────────────────────────────────────

    def history(self, target: Optional[str] = None, limit: int = 20) -> dict:
        if target is not None and (not isinstance(target, str) or not TARGET.match(target)):
            raise WebSecError(400, "Invalid target")
        limit = max(1, min(int(limit or 20), 100))
        args = ["history", "--json", "--limit", str(limit)]
        if target:
            args += ["--target", target]
        return self._json(args, timeout=20)

    def reports(self, target: str) -> dict:
        if not isinstance(target, str) or not TARGET.match(target):
            raise WebSecError(400, "Invalid target")
        return self._json(["report", "--target", target, "--list", "--json"], timeout=20)

    def report(self, target: str, name: str, fmt: str = "json", cover: Optional[dict] = None) -> str:
        if not isinstance(target, str) or not TARGET.match(target):
            raise WebSecError(400, "Invalid target")
        if not isinstance(name, str) or not REPORT_NAME.match(name):
            raise WebSecError(400, "Invalid report name")
        if fmt not in FORMATS:
            raise WebSecError(400, "format must be json, sarif, markdown, text or html")
        args = ["report", "--target", target, "--name", name, "--format", fmt, *self._cover_args(cover)]
        result = self._run(args, timeout=20)
        if result.returncode != 0:
            message = (result.stderr or result.stdout or "the report could not be rendered").strip()
            raise WebSecError(404, message.splitlines()[-1][:500])
        if len(result.stdout) > MAX_OUTPUT:
            raise WebSecError(502, "The rendered report is larger than the console accepts")
        return result.stdout

    # ── workbench: saved choices, review plan, compare, guides ───────────────

    def _engine(self, args: List[str], ok=(0,), stdin_text: Optional[str] = None) -> dict:
        """Run an engine command whose usage errors (exit 2) are the caller's fault."""
        result = self._run(args, timeout=20, stdin_text=stdin_text)
        if result.returncode == 2:
            message = (result.stderr or "the request was refused").strip().splitlines()[-1][:500]
            raise WebSecError(400, message.split(": ", 1)[-1] if message.startswith("invalid ") else message)
        if result.returncode not in ok:
            message = (result.stderr or "the engine failed").strip().splitlines()[-1][:500]
            raise WebSecError(502, message)
        if len(result.stdout) > MAX_OUTPUT:
            raise WebSecError(502, "The engine answered with more data than the console accepts")
        try:
            payload = json.loads(result.stdout)
        except ValueError:
            raise WebSecError(502, "The engine answered with something that is not JSON") from None
        if not isinstance(payload, dict):
            raise WebSecError(502, "The engine answered with an unexpected shape")
        return payload

    def preferences(self) -> dict:
        return self._engine(["prefs", "--json"])

    def save_preferences(self, payload: dict) -> dict:
        if not isinstance(payload, dict) or set(payload) - {"scan", "bulk"}:
            raise WebSecError(400, "preferences take only scan and bulk")
        body = json.dumps(payload, allow_nan=False)
        if len(body.encode("utf-8")) > MAX_BODY:
            raise WebSecError(413, "The request body is too large")
        return self._engine(["prefs", "--save", body, "--json"])

    def plan(self, payload: dict) -> dict:
        """The no-network review: target, scope decision and the checks that would run."""
        options = self._validate(payload)
        args = ["plan", options["target"], "--preset", options["preset"],
                "--scheme", options["scheme"], "--json"]
        if options["modules"]:
            args += ["--modules", ",".join(options["modules"])]
        if options["active"]:
            args.append("--active")
        return self._engine(args, ok=(0, 1))

    def compare(self, target: str, old: str, new: str) -> dict:
        if not isinstance(target, str) or not TARGET.match(target):
            raise WebSecError(400, "Invalid target")
        for name in (old, new):
            if not isinstance(name, str) or not REPORT_NAME.match(name):
                raise WebSecError(400, "Invalid report name")
        if old == new:
            raise WebSecError(400, "Pick two different runs to compare")
        return self._engine(["compare", "--target", target, "--old", old, "--new", new, "--json"])

    def guides(self) -> dict:
        return self._engine(["guides", "--json"])

    # ── stored-run management ────────────────────────────────────────────────

    def run_stats(self) -> dict:
        return self._engine(["runs", "stats", "--json"])

    def manage_runs(self, action: str, payload: dict) -> dict:
        """favourite | delete | clear stored runs; names and targets are validated here and in the engine."""
        allowed = {"favourite": {"target", "name", "on"}, "delete": {"target", "names"}, "clear": {"target", "all"}}[action]
        if not isinstance(payload, dict) or set(payload) - allowed:
            raise WebSecError(400, "Unknown field(s): " + ", ".join(sorted(set(payload or {}) - allowed)))
        target = payload.get("target")
        if target is not None and (not isinstance(target, str) or not TARGET.match(target)):
            raise WebSecError(400, "Invalid target")
        args = ["runs", action, "--json"]
        if target:
            args += ["--target", target]
        if action == "favourite":
            name = payload.get("name")
            if not isinstance(name, str) or not REPORT_NAME.match(name):
                raise WebSecError(400, "Invalid report name")
            args += ["--name", name] + ([] if payload.get("on", True) else ["--off"])
        elif action == "delete":
            names = payload.get("names")
            if not isinstance(names, list) or not names or len(names) > 50 or \
                    any(not isinstance(name, str) or not REPORT_NAME.match(name) for name in names):
                raise WebSecError(400, "names must be a list of 1 to 50 stored report names")
            for name in names:
                args += ["--name", name]
        else:
            if not target and payload.get("all") is not True:
                raise WebSecError(400, "name a target, or send all: true to clear every target")
            if not target:
                args.append("--all")
        with self.lock:
            if self.monitor_running:
                raise WebSecError(409, "The monitor is scanning; try again in a minute")
        return self._engine(args)

    # ── monitor ──────────────────────────────────────────────────────────────

    # ── CVE Lab (CVE-05, 07) ────────────────────────────────────────────────

    @property
    def cve(self) -> "cve_api.CveAPI":
        if self._cve is None:
            self._cve = cve_api.CveAPI(self.root, self.python, self.deliver_events)
        return self._cve

    def deliver_events(self, events: List[dict]) -> dict:
        """Hand another lab's events to the inbox and channels."""
        return self._engine(["notify", "deliver", "--stdin", "--json"], stdin_text=json.dumps(events))

    def _cve_call(self, action) -> dict:
        try:
            return action()
        except cve_api.CveError as exc:
            raise WebSecError(exc.status, str(exc)) from None

    def cve_get(self, path: str, query: dict) -> dict:
        first = lambda key, default="": (query.get(key) or [default])[0]  # noqa: E731
        if path == "/api/websec/cve/status":
            return self._cve_call(self.cve.status)
        if path == "/api/websec/cve/matches":
            return self._cve_call(lambda: self.cve.matches(first("domain"), first("cve")))
        if path == "/api/websec/cve/export":
            return self._cve_call(lambda: self.cve.export(first("format", "json"), first("domain")))
        raise WebSecError(404, f"Unknown CVE Lab route: {path}")

    def cve_post(self, path: str, data: dict) -> dict:
        allowed = {"/api/websec/cve/sync": {"sources"},
                   "/api/websec/cve/triage": {"host", "cve", "status", "reason"},
                   "/api/websec/cve/schedule": {"enabled", "hours"}}
        if path not in allowed:
            raise WebSecError(404, f"Unknown CVE Lab route: {path}")
        if not isinstance(data, dict) or set(data) - allowed[path]:
            raise WebSecError(400, f"send only: {', '.join(sorted(allowed[path]))}")
        if path.endswith("/sync"):
            sources = data.get("sources")
            if sources is not None and not isinstance(sources, list):
                raise WebSecError(400, "sources must be a list")
            return self._cve_call(lambda: self.cve.start_sync(sources))
        if path.endswith("/triage"):
            return self._cve_call(lambda: self.cve.triage(data.get("host"), data.get("cve"),
                                                          data.get("status"), data.get("reason", "")))
        return self._cve_call(lambda: self.cve.save_schedule(data.get("enabled"), data.get("hours", 24)))

    def start_monitor(self) -> None:
        """Start the background runner (console only; idempotent)."""
        self.monitor.ensure_started()

    # ── portfolio (WSD-01…05) ───────────────────────────────────────────────

    def portfolio(self) -> dict:
        """The domains this owner is responsible for, with their stack and schedule."""
        return self._engine(["portfolio", "status", "--json"])

    def portfolio_domain(self, host: str) -> dict:
        return self._engine(["portfolio", "show", _host(host), "--json"])

    def save_portfolio(self, payload: dict) -> dict:
        """Add, update, remove, authorize, verify or import — the engine enforces the rules."""
        if not isinstance(payload, dict):
            raise WebSecError(400, "send a JSON object")
        extra = set(payload) - PORTFOLIO_FIELDS
        if extra:
            raise WebSecError(400, f"unknown field(s): {', '.join(sorted(extra))}")
        action = str(payload.get("action") or "")
        if action not in PORTFOLIO_ACTIONS:
            raise WebSecError(400, "action must be add, update, remove, active, verify, unverify, check or import")
        if action == "check":
            host = _host(payload.get("host"))
            self.portfolio_domain(host)                # a host outside the portfolio is refused here
            self.start_monitor()
            self.monitor.wake(domain=host)
            return {"action": "check", "queued": True, "host": host}
        args = ["portfolio", action]
        if action in ("add", "update", "remove", "active", "verify", "unverify"):
            args.append(_host(payload.get("host")))
        if action in ("add", "update"):
            for key, limit in PORTFOLIO_TEXT.items():
                if key in payload:
                    value = payload[key]
                    if not isinstance(value, str) or len(value) > limit:
                        raise WebSecError(400, f"{key} must be text up to {limit} characters")
                    args.append(f"--{key}={value}")
            if "environment" in payload:
                if payload["environment"] not in PORTFOLIO_ENVIRONMENTS:
                    raise WebSecError(400, "environment must be production, staging, development or internal")
                args += ["--environment", payload["environment"]]
            if "tags" in payload:
                tags = payload["tags"]
                if not isinstance(tags, list) or len(tags) > 12 or any(
                        not isinstance(tag, str) or len(tag) > 40 for tag in tags):
                    raise WebSecError(400, "tags must be up to 12 short strings")
                args.append("--tags=" + ",".join(tags))
        elif action == "active":
            if not isinstance(payload.get("enable"), bool):
                raise WebSecError(400, "active needs enable: true or false")
            args.append("--on" if payload["enable"] else "--off")
        elif action == "verify":
            method = payload.get("method") or "dns-txt"
            if method not in PORTFOLIO_METHODS:
                raise WebSecError(400, "method must be dns-txt or well-known")
            args += ["--method", method]
            if payload.get("check"):
                value = payload.get("value")
                if not isinstance(value, str) or not 8 <= len(value) <= 128:
                    raise WebSecError(400, "check needs value: the proof string you published")
                args += ["--check", f"--value={value}"]
        else:
            source = payload.get("source") or "scope"
            if source not in PORTFOLIO_SOURCES:
                raise WebSecError(400, "import reads scope or monitor; a CSV file is a CLI action")
            args += ["--from", source]
        args.append("--json")
        return self._engine(args)

    def _record_stack(self, report: dict) -> None:
        """A scan of a portfolio domain fills its detected stack (WSD-03); best effort."""
        host = str((report or {}).get("target") or "")
        if not host or not TARGET.match(host):
            return
        try:
            self._engine(["portfolio", "show", host, "--json"], ok=(0, 2))
        except WebSecError:
            return                                  # not in the portfolio, or no engine
        try:
            self._engine(["portfolio", "record", host, "--report", "-", "--json"],
                         stdin_text=json.dumps(report, allow_nan=False))
        except (WebSecError, ValueError):
            return                                  # a stack write never fails a finished scan

    # ── notifications (WSD-12…15) ────────────────────────────────────────────

    def notifications(self, query: dict) -> dict:
        """Channels, routing and the inbox: the config view never holds a secret."""
        status = (query.get("status") or ["open"])[0]
        if status not in ("open", "acknowledged", "resolved", "all"):
            raise WebSecError(400, "status must be open, acknowledged, resolved or all")
        target = (query.get("target") or [""])[0]
        if target and not TARGET.match(target):
            raise WebSecError(400, "Invalid target")
        payload = self._engine(["notify", "status", "--json"])
        args = ["notify", "inbox", "--status", status, "--json"]
        if target:
            args += ["--target", target]
        payload["inbox"] = self._engine(args)
        return payload

    def save_notifications(self, data: dict) -> dict:
        """Configure a channel, send a test, or move one inbox item along its lifecycle."""
        if not isinstance(data, dict):
            raise WebSecError(400, "send a JSON object")
        action = str(data.get("action") or "")
        extra = set(data) - {"action", "config", "channel", "id", "ids", "all", "days", "untilResolved"}
        if extra:
            raise WebSecError(400, f"unknown field(s): {', '.join(sorted(extra))}")
        if action == "config":
            config = data.get("config")
            if not isinstance(config, dict):
                raise WebSecError(400, "config must be an object")
            body = json.dumps(config, allow_nan=False)
            if len(body.encode("utf-8")) > MAX_BODY:
                raise WebSecError(413, "The request body is too large")
            return self._engine(["notify", "config", "--save", body, "--merge", "--json"])
        if action == "test":
            channel = str(data.get("channel") or "")
            if channel not in ("desktop", "email", "webhook"):
                raise WebSecError(400, "channel must be desktop, email or webhook")
            return self._engine(["notify", "test", "--channel", channel, "--json"])
        if action == "ack":
            ids = data.get("ids") or []
            if not isinstance(ids, list) or len(ids) > 100 or any(
                    not isinstance(value, str) or not _ITEM_ID.match(value) for value in ids):
                raise WebSecError(400, "ids must be a list of inbox item ids")
            args = ["notify", "ack", "--json"]
            if data.get("all") is True:
                args.append("--all")
            elif ids:
                args += ["--ids", ",".join(ids)]
            else:
                raise WebSecError(400, "ack needs ids or all: true")
            return self._engine(args)
        if action in ("snooze", "resolve"):
            item_id = str(data.get("id") or "")
            if not _ITEM_ID.match(item_id):
                raise WebSecError(400, "id must be an inbox item id")
            args = ["notify", action, "--id", item_id, "--json"]
            if action == "snooze":
                days = data.get("days")
                until = data.get("untilResolved") is True
                if until:
                    args.append("--until-resolved")
                elif isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= 30:
                    raise WebSecError(400, "snooze needs days (1-30) or untilResolved: true")
                else:
                    args += ["--days", str(days)]
            return self._engine(args)
        raise WebSecError(400, "action must be config, test, ack, snooze or resolve")

    def monitor_status(self) -> dict:
        payload = self._engine(["monitor", "status", "--json"])
        payload["runner"] = {"alive": self.monitor.alive(), "running": self.monitor_running,
                             "lastTick": self.monitor.last}
        return payload

    def save_monitor(self, payload: dict) -> dict:
        if not isinstance(payload, dict) or set(payload) - {"config"} or not isinstance(payload.get("config"), dict):
            raise WebSecError(400, "send {\"config\": {...}}")
        body = json.dumps(payload["config"], allow_nan=False)
        if len(body.encode("utf-8")) > MAX_BODY:
            raise WebSecError(413, "The request body is too large")
        self._engine(["monitor", "config", "--save", body, "--json"])
        self.monitor.wake()  # a newly enabled target is scanned on the next tick, not a day later
        return self.monitor_status()

    def run_monitor(self) -> dict:
        """Ask for a tick now: in the runner when it is alive, else here and synchronously."""
        with self.lock:
            busy = self.monitor_running or any(job["state"] == "running" for job in self.jobs.values())
        if busy:
            raise WebSecError(409, "A scan is running; the monitor checks again when it finishes")
        if self.monitor.alive():
            self.monitor.wake(force=True)
            return {"queued": True}
        self.monitor.force = True
        self.monitor.tick_once()
        return {"queued": False, "lastTick": self.monitor.last}

    @staticmethod
    def _cover_args(cover: Optional[dict]) -> List[str]:
        if cover is not None and not isinstance(cover, dict):
            raise WebSecError(400, "cover takes client, author and title as strings")
        args: List[str] = []
        for key, value in (cover or {}).items():
            if key not in COVER_KEYS or not isinstance(value, str):
                raise WebSecError(400, "cover takes client, author and title as strings")
            text = " ".join(value.split())
            if len(text) > 120 or any(ord(character) < 32 for character in text):
                raise WebSecError(400, "each cover field is one line of at most 120 characters")
            if text:
                args.append(f"--{key}={text}")  # one argument, so a leading dash stays text
        return args

    def binary_report(self, target: str, name: str, fmt: str, cover: Optional[dict] = None) -> str:
        """A stored report as PDF or DOCX, base64 for the JSON response; the temp file is removed."""
        if not isinstance(target, str) or not TARGET.match(target):
            raise WebSecError(400, "Invalid target")
        if not isinstance(name, str) or not REPORT_NAME.match(name):
            raise WebSecError(400, "Invalid report name")
        if fmt not in BINARY_FORMATS:
            raise WebSecError(400, "format must be pdf or docx")
        folder = self.storage / "exports"
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        out = folder / f"{uuid.uuid4().hex}.{fmt}"
        try:
            result = self._run(["report", "--target", target, "--name", name, "--format", fmt, "--out", str(out),
                                *self._cover_args(cover)], timeout=30)
            if result.returncode != 0 or not out.is_file():
                message = (result.stderr or result.stdout or "the export failed").strip()
                raise WebSecError(404, message.splitlines()[-1][:500])
            if out.stat().st_size > MAX_OUTPUT:
                raise WebSecError(502, "The export is larger than the console accepts")
            return base64.b64encode(out.read_bytes()).decode("ascii")
        finally:
            try:
                out.unlink()
            except OSError:
                pass

    # ── routing ──────────────────────────────────────────────────────────────

    def get(self, path: str, query: dict) -> dict:
        if path.startswith("/api/websec/cve/"):
            return self.cve_get(path, query)
        if path == "/api/websec/status":
            return self.status()
        if path == "/api/websec/preferences":
            return self.preferences()
        if path == "/api/websec/guides":
            return self.guides()
        if path == "/api/websec/monitor":
            return self.monitor_status()
        if path == "/api/websec/notifications":
            return self.notifications(query)
        if path == "/api/websec/portfolio":
            return self.portfolio()
        if path == "/api/websec/portfolio/domain":
            return self.portfolio_domain((query.get("host") or [""])[0])
        if path == "/api/websec/runs/stats":
            return self.run_stats()
        if path == "/api/websec/compare":
            first = lambda key: (query.get(key) or [""])[0]  # noqa: E731
            return self.compare(first("target"), first("old"), first("new"))
        if path == "/api/websec/modules":
            return self.modules()
        if path == "/api/websec/scope":
            return self.scope()
        if path == "/api/websec/plugins":
            return self.plugins()
        if path.startswith("/api/websec/scans/"):
            return self.job(path.rsplit("/", 1)[-1])
        if path.startswith("/api/websec/bulk/"):
            return self.job(path.rsplit("/", 1)[-1])
        if path == "/api/websec/history":
            target = (query.get("target") or [""])[0] or None
            limit = (query.get("limit") or ["20"])[0]
            try:
                limit_value = int(limit)
            except ValueError:
                raise WebSecError(400, "limit must be a number") from None
            return self.history(target, limit_value)
        if path == "/api/websec/reports":
            target = (query.get("target") or [""])[0]
            return self.reports(target)
        if path == "/api/websec/report":
            target = (query.get("target") or [""])[0]
            name = (query.get("name") or [""])[0]
            fmt = (query.get("format") or ["json"])[0]
            if fmt in BINARY_FORMATS:
                return {"content": self.binary_report(target, name, fmt), "encoding": "base64",
                        "format": fmt, "name": name}
            return {"content": self.report(target, name, fmt), "format": fmt, "name": name}
        raise WebSecError(404, f"Unknown Web Sec Lab route: {path}")

    def post(self, path: str, data: dict) -> dict:
        if path == "/api/websec/scope/hosts":
            return self.edit_scope("add", data)
        if path == "/api/websec/scope/hosts/remove":
            return self.edit_scope("remove", data)
        if path == "/api/websec/scans":
            return self.start_scan(data)
        if path == "/api/websec/bulk":
            return self.start_bulk(data)
        if path == "/api/websec/preferences":
            return self.save_preferences(data)
        if path == "/api/websec/portfolio":
            return self.save_portfolio(data)
        if path == "/api/websec/plan":
            return self.plan(data)
        if path == "/api/websec/monitor/config":
            return self.save_monitor(data)
        if path == "/api/websec/monitor/run":
            return self.run_monitor()
        if path == "/api/websec/notifications":
            return self.save_notifications(data)
        if path.startswith("/api/websec/cve/"):
            return self.cve_post(path, data)
        if path in ("/api/websec/runs/favourite", "/api/websec/runs/delete", "/api/websec/runs/clear"):
            return self.manage_runs(path.rsplit("/", 1)[-1], data)
        raise WebSecError(404, f"Unknown Web Sec Lab route: {path}")

    def delete(self, path: str) -> dict:
        if path.startswith("/api/websec/scans/"):
            return self.cancel(path.rsplit("/", 1)[-1])
        if path.startswith("/api/websec/bulk/"):
            return self.cancel(path.rsplit("/", 1)[-1])
        raise WebSecError(404, f"Unknown Web Sec Lab route: {path}")
