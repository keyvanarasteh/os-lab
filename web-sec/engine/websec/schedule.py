"""Per-domain, per-check due times: when each scheduled check runs next (WSD-08).

The legacy monitor re-scans up to ten targets on one shared interval. A portfolio
owner needs the opposite: every domain carries its own checks, each with its own
interval from the portfolio's ``checks`` record, and nothing fires in a burst when
the console starts after a night's sleep.

This module is the bookkeeping half of that scheduler and stays pure:

* :func:`next_due` answers when one check of one domain runs next. The interval is
  the portfolio's ``every``; a small deterministic *jitter* — derived from the host
  and the check id, never from the wall clock — moves two domains added together
  apart, so a restart cannot produce a hundred scans in the same minute;
* :func:`due` lists the domains with work now, oldest due first, so the caller can
  take one and leave the rest for the next tick instead of stampeding;
* :func:`record_run` stores what ran, the grade, the report name and the signals
  the run produced, and appends one compact timeline entry per domain;
* :func:`overview` is what the Domains row shows: the last run, the grade, the
  certificate and registration expiry left, and the open signals.

The store is ``schedule.json`` in the private storage folder (atomic, 0600). It
holds runtime state, not the owner's decisions: the portfolio keeps the checks and
their intervals, and a schedule file that failed to load is never rewritten.

Worst case after a long sleep is bounded twice: each domain contributes one scan
(its due checks are grouped), and the caller scans at most ``MAX_SCANS_PER_TICK``
domains per tick, oldest due first.
"""
from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence

from .config import default_storage

STORE = "schedule.json"
VERSION = 1
MAX_DOMAINS = 200
MAX_TIMELINE = 120
MAX_SIGNALS = 60
MAX_SCANS_PER_TICK = 2

#: Check id -> the engine modules one run of that check executes. ``registration``
#: is not a scan module: the scheduler asks the registry through ``net.rdap``.
CHECK_MODULES: Dict[str, Sequence[str]] = {
    "tls": ("ssl_san",),
    "registration": (),
    "dns": ("dns_health",),
    "email": ("email_security",),
    "headers": ("security_analysis", "cookies_cors"),
    "content": ("content_scan",),
    "libraries": ("js_library_vulns",),
    "takeover": ("subdomain_takeover",),
    "lookalike": ("lookalike_domains",),
    "protocols": ("tls_health",),
    "exposed": ("exposed_files",),
    "ports": ("port_exposure",),
}

INTERVAL_SECONDS = {"hourly": 3600, "daily": 86400, "weekly": 604800}
#: A share of the interval, bounded, so jitter spreads a day's checks over hours
#: without ever delaying a check past its own cycle.
JITTER_SHARE = 0.05
JITTER_MIN = 60.0
JITTER_MAX = 6 * 3600.0
#: A check that never ran waits at most this long for its first slot.
FIRST_WAIT_MAX = 1800.0


class ScheduleError(ValueError):
    """A schedule the schema refused; the message says what is wrong."""


def default_path(root: Optional[str] = None) -> str:
    return os.path.join(root or default_storage(), STORE)


def _empty() -> Dict[str, Any]:
    return {"version": VERSION, "domains": {}, "configError": None}


def load(root: Optional[str] = None) -> Dict[str, Any]:
    """``{"version", "domains", "configError"}``; never raises."""
    payload = _empty()
    try:
        with open(default_path(root), encoding="utf-8") as handle:
            raw = json.load(handle)
    except FileNotFoundError:
        return payload
    except (OSError, ValueError) as exc:
        payload["configError"] = f"The schedule file is unreadable: {exc}"
        return payload
    if not isinstance(raw, dict) or not isinstance(raw.get("domains"), dict):
        payload["configError"] = "The schedule file has an unknown shape; it is treated as empty."
        return payload
    domains: Dict[str, Dict[str, Any]] = {}
    for host, entry in list(raw["domains"].items())[:MAX_DOMAINS]:
        if isinstance(host, str) and isinstance(entry, dict):
            domains[host] = entry
    payload["domains"] = domains
    if isinstance(raw.get("version"), int):
        payload["version"] = raw["version"]
    return payload


def save(payload: Mapping[str, Any], root: Optional[str] = None) -> Dict[str, Any]:
    """Atomic 0600 write; the private folder is created 0700."""
    path = default_path(root)
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    body = {"version": VERSION, "domains": dict(payload.get("domains") or {}),
            "savedAt": _now()}
    temporary = f"{path}.tmp-{os.getpid()}"
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        json.dump(body, handle, ensure_ascii=False, indent=2)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, path)
    os.chmod(path, 0o600)
    return {"version": VERSION, "domains": len(body["domains"]), "path": path}


def load_for_write(root: Optional[str] = None) -> Dict[str, Any]:
    """The store for a change. Saving after a partial load would drop what was skipped."""
    payload = load(root)
    if payload.get("configError"):
        raise ScheduleError(f"{payload['configError']} Fix {default_path(root)} before changing the schedule.")
    return payload


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def interval_seconds(every: Any) -> int:
    value = str(every or "daily").strip().lower()
    if value not in INTERVAL_SECONDS:
        raise ScheduleError(f"interval must be one of {', '.join(INTERVAL_SECONDS)}")
    return INTERVAL_SECONDS[value]


def jitter(host: str, check_id: str, interval: int) -> float:
    """A stable offset for this host and check: same input, same offset, every run.

    The digest never includes the clock, so a restart recomputes the same slot; two
    domains added in the same minute land in different minutes of the interval.
    """
    digest = hashlib.sha256(f"{host}|{check_id}".encode("utf-8")).hexdigest()
    fraction = int(digest[:8], 16) / float(0xFFFFFFFF)
    window = max(JITTER_MIN, min(JITTER_MAX, interval * JITTER_SHARE))
    return round(fraction * window, 1)


def domain_state(state: Mapping[str, Any], host: str) -> Dict[str, Any]:
    entry = (state.get("domains") or {}).get(host)
    return dict(entry) if isinstance(entry, Mapping) else {}


def check_state(state: Mapping[str, Any], host: str, check_id: str) -> Dict[str, Any]:
    entry = (domain_state(state, host).get("checks") or {}).get(check_id)
    return dict(entry) if isinstance(entry, Mapping) else {}


def next_due(host: str, check_id: str, settings: Mapping[str, Any],
             record: Mapping[str, Any], now: float) -> Optional[float]:
    """When this check runs next, or None when it is off.

    ``lastRun + interval + jitter``. A check that never ran waits for its jittered
    first slot (at most :data:`FIRST_WAIT_MAX`), and a check whose slot is more than
    one whole interval in the past is due now: the caller still takes one domain per
    tick, which is what keeps a backlog from stampeding.
    """
    if not (settings or {}).get("enabled"):
        return None
    interval = interval_seconds(settings.get("every"))
    offset = jitter(host, check_id, interval)
    last = record.get("lastRun")
    try:
        last_at = float(last) if last not in (None, "") else None
    except (TypeError, ValueError):
        last_at = None
    if last_at is None:
        return float(now) + min(offset, FIRST_WAIT_MAX)
    due_at = last_at + interval + offset
    if float(now) - due_at > interval:            # missed at least a whole cycle
        return float(now)
    return due_at


def due(domains: Iterable[Mapping[str, Any]], state: Mapping[str, Any], now: float,
        force_host: str = "") -> List[Dict[str, Any]]:
    """Domains with work now, oldest slot first; ``force_host`` ignores due times.

    Each item is ``{host, checks: [{id, due, lastRun}], due}``. One item means one
    scan, so a domain with nine due checks still costs one run.
    """
    found: List[Dict[str, Any]] = []
    for domain in domains or []:
        host = str((domain or {}).get("host") or "")
        if not host or (force_host and host != force_host):
            continue
        checks: List[Dict[str, Any]] = []
        for check_id, settings in ((domain or {}).get("checks") or {}).items():
            if not isinstance(settings, Mapping):
                continue
            record = check_state(state, host, str(check_id))
            try:
                slot = next_due(host, str(check_id), settings, record, now)
            except ScheduleError:
                continue
            if slot is None:
                continue
            if force_host or slot <= float(now):
                checks.append({"id": str(check_id), "due": slot, "lastRun": record.get("lastRun")})
        if not checks:
            continue
        checks.sort(key=lambda item: item["due"])
        found.append({"host": host, "checks": checks, "due": min(item["due"] for item in checks)})
    found.sort(key=lambda item: (item["due"], item["host"]))
    return found


def active_checks(checks: Iterable[Mapping[str, Any]], authorized: bool) -> Dict[str, List[str]]:
    """Split due checks into what may run passively and what needs authorization.

    ``authorized`` is the portfolio's answer (verified domain with the per-domain
    switch on); without it the three intrusive checks are simply not run, never run
    anyway. Returned as ``{"passive": [ids], "active": [ids]}``.
    """
    intrusive = ("protocols", "exposed", "ports")
    passive: List[str] = []
    active: List[str] = []
    for item in checks or []:
        check_id = str((item or {}).get("id") or "")
        if not check_id:
            continue
        (active if check_id in intrusive else passive).append(check_id)
    return {"passive": passive, "active": active if authorized else []}


def modules_for(check_ids: Iterable[str]) -> List[str]:
    """The engine modules the given checks run, in a stable order, without repeats."""
    found: List[str] = []
    for check_id in check_ids or []:
        for module_id in CHECK_MODULES.get(str(check_id), ()):
            if module_id not in found:
                found.append(module_id)
    return found


def _signals_of(state: Mapping[str, Any], host: str) -> Dict[str, Dict[str, Any]]:
    entry = domain_state(state, host)
    stored = entry.get("signals")
    return {key: dict(value) for key, value in stored.items() if isinstance(value, Mapping)} \
        if isinstance(stored, Mapping) else {}


def _certificate(signals: Mapping[str, Mapping[str, Any]]) -> Dict[str, Any]:
    for signal in signals.values():
        if str(signal.get("id") or "").startswith("certificate-") and signal.get("kind") == "expiry":
            return {"daysLeft": signal.get("daysLeft"), "expires": signal.get("evidence", ""),
                    "severity": signal.get("severity", ""), "title": signal.get("title", "")}
    return {}


def _registration(signals: Mapping[str, Mapping[str, Any]]) -> Dict[str, Any]:
    for signal in signals.values():
        if str(signal.get("id") or "").startswith("registration-") and signal.get("kind") == "expiry":
            return {"daysLeft": signal.get("daysLeft"), "expires": signal.get("evidence", ""),
                    "severity": signal.get("severity", ""), "title": signal.get("title", "")}
    return {}


def overview(state: Mapping[str, Any], host: str, domain: Optional[Mapping[str, Any]] = None,
             now: Optional[float] = None) -> Dict[str, Any]:
    """What the Domains row shows for one domain, from what the scheduler stored.

    With ``domain`` and ``now`` it also answers when each check runs next, which is
    what the row's per-check list shows; without them the stored facts stand alone.
    """
    entry = domain_state(state, host)
    checks = entry.get("checks") if isinstance(entry.get("checks"), Mapping) else {}
    timeline = entry.get("timeline") if isinstance(entry.get("timeline"), list) else []
    signals = _signals_of(state, host)
    last_run: Optional[float] = None
    for record in checks.values() if isinstance(checks, Mapping) else []:
        try:
            stamp = float((record or {}).get("lastRun") or 0)
        except (TypeError, ValueError, AttributeError):
            continue
        last_run = stamp if last_run is None else max(last_run, stamp)
    listed: Dict[str, Dict[str, Any]] = {}
    for key, value in (checks.items() if isinstance(checks, Mapping) else []):
        item = dict(value) if isinstance(value, Mapping) else {}
        settings = (domain or {}).get("checks") if domain is not None else None
        if isinstance(settings, Mapping) and isinstance(settings.get(key), Mapping):
            item["enabled"] = bool(settings[key].get("enabled"))
            item["every"] = str(settings[key].get("every") or "")
            if now is not None:
                try:
                    item["due"] = next_due(host, str(key), settings[key], item, now)
                except ScheduleError:
                    item["due"] = None
        listed[str(key)] = item
    return {"lastRun": last_run, "grade": entry.get("grade", ""), "status": entry.get("status", ""),
            "error": entry.get("error", ""), "report": entry.get("report", ""),
            "certificate": _certificate(signals), "registration": _registration(signals),
            "signals": sorted(signals.values(), key=lambda item: str(item.get("id"))),
            "checks": listed,
            "timeline": list(reversed(timeline))[:20]}


def record_run(state: Mapping[str, Any], host: str, check_ids: Sequence[str], now: float,
               status: str = "ok", error: str = "", grade: str = "", report: str = "",
               signals: Optional[Sequence[Mapping[str, Any]]] = None,
               registration: Optional[Mapping[str, Any]] = None,
               ran_modules: Sequence[str] = (),
               results: Optional[Mapping[str, Any]] = None,
               skipped: Sequence[str] = ()) -> Dict[str, Any]:
    """Merge one finished run into the state and return the new state (pure).

    ``check_ids`` are the checks this run covered, ``signals`` the *open* signals
    after it (not just the new ones), so a later run knows what recovered.
    """
    domains = {key: dict(value) for key, value in (state.get("domains") or {}).items()
               if isinstance(value, Mapping)}
    entry = dict(domains.get(host) or {})
    checks = {key: dict(value) for key, value in (entry.get("checks") or {}).items()
              if isinstance(value, Mapping)}
    stamp = int(now)
    held = {str(check_id) for check_id in skipped}
    for check_id in check_ids:
        own_status = "skipped" if str(check_id) in held else status
        checks[str(check_id)] = {**checks.get(str(check_id), {}), "lastRun": stamp,
                                 "status": own_status, "error": error[:300]}
    entry["checks"] = checks
    entry["status"] = status
    entry["error"] = error[:300]
    if grade:
        entry["grade"] = grade
    if report:
        entry["report"] = report
    entry["lastRun"] = stamp
    if registration is not None:
        entry["registration"] = dict(registration)
    if results is not None:
        entry["results"] = {str(key): value for key, value in results.items()
                            if key in ("ssl_san", "registration")}
    if signals is not None:
        stored = {str(signal.get("id")) + "|" + str(signal.get("subject") or ""): dict(signal)
                  for signal in signals if isinstance(signal, Mapping)}
        entry["signals"] = dict(list(stored.items())[:MAX_SIGNALS])
    timeline = [item for item in (entry.get("timeline") or []) if isinstance(item, Mapping)]
    timeline.append({"at": stamp, "status": status, "grade": grade,
                     "checks": list(check_ids)[:12], "modules": list(ran_modules)[:24],
                     "signals": [str(signal.get("id")) for signal in signals or []
                                 if isinstance(signal, Mapping)][:12],
                     "report": report, "error": error[:200]})
    entry["timeline"] = timeline[-MAX_TIMELINE:]
    domains[host] = entry
    return {**state, "domains": domains}


__all__ = ["CHECK_MODULES", "FIRST_WAIT_MAX", "INTERVAL_SECONDS", "JITTER_MAX", "JITTER_MIN",
           "JITTER_SHARE", "MAX_SCANS_PER_TICK", "MAX_SIGNALS", "MAX_TIMELINE", "ScheduleError",
           "STORE", "VERSION", "active_checks", "check_state", "default_path", "domain_state",
           "due", "interval_seconds", "jitter", "load", "load_for_write", "modules_for",
           "next_due", "overview", "record_run", "save"]
