"""Notification channels, routing, quiet hours and the in-app inbox (WSD-12…15).

The monitor already knows *what* happened; this module decides *who hears it and
how*, and keeps the in-app copy that never leaves the machine:

* **channels** — desktop (the existing notifier), email (SMTP with STARTTLS),
  webhook (Slack, Teams or a generic JSON body) and the inbox. A channel is off
  until a person turns it on, and a "send test" action proves a configuration
  without waiting for an incident;
* **routing** — a default route plus one route per domain, each naming the
  channels and the lowest severity it wants. A critical finding ignores quiet
  hours and a digest; everything else may wait;
* **quiet hours** — a local wall-clock window. Non-critical events are stored in
  the inbox immediately and their outside delivery waits, then flushes when the
  window closes; critical events are never held;
* **digest** — ``immediate`` or one message a day at a chosen hour;
* **lifecycle** — every actionable event becomes one inbox item that can be
  acknowledged, snoozed (a number of days or until the check recovers), reminded
  while unresolved and resolved. ``recovered`` from the monitor resolves the
  matching items by signal, so a fixed certificate closes its own warning.

Secrets (SMTP password, webhook URL) are read through :mod:`websec.vault` at send
time and are never stored here. :func:`public_view` is what the UI and MCP see:
whether a secret is configured, never its value or its source.

Everything that talks to the outside world goes through an injectable sender, so
tests pass fakes and no test opens a socket.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import smtplib
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from email.message import EmailMessage
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence

from . import notify, vault
from .config import default_storage

CONFIG_STORE = "notifications.json"
INBOX_STORE = "inbox.json"
VERSION = 1
MAX_ITEMS = 200
MAX_MESSAGE = 400
SEVERITIES = ("critical", "high", "medium", "low", "info")
CHANNELS = ("desktop", "email", "webhook")
KIND_SEVERITY = {"critical": "critical", "warning": "high", "escalated": "high",
                 "reminder": "medium", "error": "medium", "scope-expiring": "high",
                 "scope-expired": "critical", "info": "info"}
NOTIFIABLE = ("warning", "critical", "escalated", "reminder", "scope-expiring", "scope-expired", "error")
DIGESTS = ("immediate", "daily")
WEBHOOK_FORMATS = ("slack", "teams", "json")

_TIME = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
_MAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")
_HOST = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251})$")


class ChannelError(ValueError):
    """A channel config the schema refused; the message says what is wrong."""


def _now_stamp(now: float) -> int:
    return int(now)


def default_route() -> Dict[str, Any]:
    return {"channels": ["inbox", "desktop"], "minimum": "high"}


def default_config() -> Dict[str, Any]:
    return {
        "version": VERSION,
        "enabled": True,
        "channels": {
            "desktop": {"enabled": True},
            "inbox": {"enabled": True},
            "email": {"enabled": False, "to": "", "host": "", "port": 587, "username": "",
                      "starttls": True, "minimum": "high",
                      "passwordEnv": vault.DEFAULT_SMTP},
            "webhook": {"enabled": False, "format": "slack", "minimum": "high",
                        "urlEnv": vault.DEFAULT_WEBHOOK},
        },
        "route": default_route(),
        "routes": {},
        "quietHours": {"from": "", "to": ""},
        "digest": {"every": "immediate", "hour": 8},
    }


def _clean_channels(raw: Any) -> Dict[str, Dict[str, Any]]:
    if not isinstance(raw, Mapping):
        raise ChannelError("channels must be an object")
    unknown = sorted(set(raw) - {"desktop", "inbox", "email", "webhook"})
    if unknown:
        raise ChannelError(f"unknown channel(s): {', '.join(unknown)}")
    base = default_config()["channels"]
    cleaned: Dict[str, Dict[str, Any]] = {}
    for name in ("desktop", "inbox", "email", "webhook"):
        entry = raw.get(name, base[name])
        if not isinstance(entry, Mapping):
            raise ChannelError(f"channels.{name} must be an object")
        item = {**base[name], **dict(entry)}
        if not isinstance(item.get("enabled"), bool):
            raise ChannelError(f"channels.{name}.enabled must be true or false")
        if name in ("email", "webhook") and item.get("minimum") not in SEVERITIES:
            raise ChannelError(f"channels.{name}.minimum must be one of {', '.join(SEVERITIES)}")
        if name == "email":
            item["to"] = str(item.get("to") or "").strip()
            if item["to"] and not _MAIL.match(item["to"]):
                raise ChannelError("channels.email.to must be one e-mail address")
            item["host"] = str(item.get("host") or "").strip()
            if item["host"] and not _HOST.match(item["host"]):
                raise ChannelError("channels.email.host must be a host name")
            port = item.get("port", 587)
            if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
                raise ChannelError("channels.email.port must be 1-65535")
            if not isinstance(item.get("starttls"), bool):
                raise ChannelError("channels.email.starttls must be true or false")
            item["username"] = str(item.get("username") or "").strip()
            item["passwordEnv"] = str(item.get("passwordEnv") or vault.DEFAULT_SMTP).strip()
            if item["enabled"] and not (item["to"] and item["host"]):
                raise ChannelError("enable e-mail only with a recipient and an SMTP host")
            if item["enabled"] and not item["starttls"]:
                raise ChannelError("e-mail needs STARTTLS; a plaintext SMTP login is refused")
        if name == "webhook":
            item["format"] = str(item.get("format") or "slack")
            if item["format"] not in WEBHOOK_FORMATS:
                raise ChannelError(f"channels.webhook.format must be one of {', '.join(WEBHOOK_FORMATS)}")
            item["urlEnv"] = str(item.get("urlEnv") or vault.DEFAULT_WEBHOOK).strip()
            if item["enabled"] and not vault.configured(item["urlEnv"]):
                raise ChannelError("the webhook URL is not configured; put it in the named secret")
        cleaned[name] = item
    return cleaned


def _clean_route(raw: Any, label: str) -> Dict[str, Any]:
    if raw is None:
        return default_route()
    if not isinstance(raw, Mapping):
        raise ChannelError(f"{label} must be an object")
    unknown = sorted(set(raw) - {"channels", "minimum"})
    if unknown:
        raise ChannelError(f"{label} has unknown field(s): {', '.join(unknown)}")
    channels = raw.get("channels")
    if not isinstance(channels, list) or not channels or len(channels) > 4:
        raise ChannelError(f"{label}.channels must be a list of 1-4 channels")
    cleaned: List[str] = []
    for name in channels:
        if name not in ("desktop", "inbox", "email", "webhook"):
            raise ChannelError(f"{label}.channels names an unknown channel: {name}")
        if name not in cleaned:
            cleaned.append(name)
    minimum = str(raw.get("minimum") or "high")
    if minimum not in SEVERITIES:
        raise ChannelError(f"{label}.minimum must be one of {', '.join(SEVERITIES)}")
    return {"channels": cleaned, "minimum": minimum}


def validate_config(raw: Any) -> Dict[str, Any]:
    if not isinstance(raw, Mapping):
        raise ChannelError("config must be an object")
    unknown = sorted(set(raw) - {"version", "enabled", "channels", "route", "routes", "quietHours", "digest"})
    if unknown:
        raise ChannelError(f"unknown key(s): {', '.join(unknown)}")
    base = default_config()
    if "enabled" in raw and not isinstance(raw["enabled"], bool):
        raise ChannelError("enabled must be true or false")
    config = {"version": VERSION, "enabled": bool(raw.get("enabled", base["enabled"])),
              "channels": _clean_channels(raw.get("channels", base["channels"])),
              "route": _clean_route(raw.get("route", base["route"]), "route")}
    routes = raw.get("routes") or {}
    if not isinstance(routes, Mapping) or len(routes) > 200:
        raise ChannelError("routes must be an object of at most 200 domains")
    config["routes"] = {str(host).strip().lower(): _clean_route(route, f"routes.{host}")
                        for host, route in routes.items() if str(host).strip()}
    quiet = raw.get("quietHours") or {"from": "", "to": ""}
    if not isinstance(quiet, Mapping):
        raise ChannelError("quietHours must be an object")
    start, end = str(quiet.get("from") or ""), str(quiet.get("to") or "")
    if bool(start) != bool(end):
        raise ChannelError("quiet hours need both a start and an end, or neither")
    for value in (start, end):
        if value and not _TIME.match(value):
            raise ChannelError("quiet hours are HH:MM in local time")
    config["quietHours"] = {"from": start, "to": end}
    digest = raw.get("digest") or base["digest"]
    if not isinstance(digest, Mapping):
        raise ChannelError("digest must be an object")
    every = str(digest.get("every") or "immediate")
    if every not in DIGESTS:
        raise ChannelError("digest.every must be immediate or daily")
    hour = digest.get("hour", 8)
    if isinstance(hour, bool) or not isinstance(hour, int) or not 0 <= hour <= 23:
        raise ChannelError("digest.hour must be 0-23")
    config["digest"] = {"every": every, "hour": hour}
    return config


def config_path(root: Optional[str] = None) -> str:
    return os.path.join(root or default_storage(), CONFIG_STORE)


def inbox_path(root: Optional[str] = None) -> str:
    return os.path.join(root or default_storage(), INBOX_STORE)


def _atomic(path: str, payload: Mapping[str, Any]) -> None:
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    temporary = f"{path}.tmp-{os.getpid()}"
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, path)
    os.chmod(path, 0o600)


def load_config(root: Optional[str] = None) -> Dict[str, Any]:
    """``{"config", "configError"}``; never raises and never rewrites a bad file."""
    fallback = {"config": default_config(), "configError": None}
    try:
        with open(config_path(root), encoding="utf-8") as handle:
            raw = json.load(handle)
    except FileNotFoundError:
        return fallback
    except (OSError, ValueError) as exc:
        return {"config": default_config(), "configError": f"The notification config is unreadable: {exc}"}
    if not isinstance(raw, dict) or not isinstance(raw.get("channels"), dict):
        return {"config": default_config(),
                "configError": "The notification config has an unknown shape; defaults apply."}
    try:
        return {"config": validate_config(raw), "configError": None}
    except ChannelError as exc:
        return {"config": default_config(),
                "configError": f"The saved notification config is invalid ({exc}); defaults apply."}


def save_config(raw: Any, root: Optional[str] = None, merge: bool = False) -> Dict[str, Any]:
    if merge and isinstance(raw, Mapping):
        current = load_config(root)["config"]
        channels = {name: dict(entry) for name, entry in (current.get("channels") or {}).items()}
        for name, entry in (raw.get("channels") or {}).items():
            if isinstance(entry, Mapping):
                channels[str(name)] = {**channels.get(str(name), {}), **dict(entry)}
        raw = {**raw, "channels": channels}
    config = validate_config(raw)
    _atomic(config_path(root), config)
    return {"config": config, "configError": None}


def _fresh_inbox() -> Dict[str, Any]:
    return {"version": VERSION, "items": [], "state": {"lastDigest": 0, "lastDigestDay": ""}}


def load_inbox(root: Optional[str] = None) -> Dict[str, Any]:
    payload = _fresh_inbox()
    try:
        with open(inbox_path(root), encoding="utf-8") as handle:
            raw = json.load(handle)
    except FileNotFoundError:
        return payload
    except (OSError, ValueError) as exc:
        payload["configError"] = f"The inbox is unreadable: {exc}"
        return payload
    if not isinstance(raw, dict) or not isinstance(raw.get("items"), list):
        payload["configError"] = "The inbox has an unknown shape; it is treated as empty."
        return payload
    payload["items"] = [item for item in raw["items"] if isinstance(item, Mapping)][:MAX_ITEMS]
    state = raw.get("state")
    if isinstance(state, Mapping):
        payload["state"] = {**payload["state"], **dict(state)}
    return payload


def _save_inbox(payload: Mapping[str, Any], root: Optional[str] = None) -> None:
    items = list(payload.get("items") or [])
    _atomic(inbox_path(root), {"version": VERSION, "items": items[-MAX_ITEMS:],
                               "state": dict(payload.get("state") or {})})


# ── routing, quiet hours and digests (pure) ─────────────────────────────────

def severity_of(event: Mapping[str, Any]) -> str:
    value = str(event.get("severity") or "").lower()
    if value in SEVERITIES:
        return value
    return KIND_SEVERITY.get(str(event.get("kind") or ""), "info")


def at_least(severity: str, minimum: str) -> bool:
    return severity in SEVERITIES and minimum in SEVERITIES and \
        SEVERITIES.index(severity) <= SEVERITIES.index(minimum)


def route_for(config: Mapping[str, Any], host: str) -> Dict[str, Any]:
    routes = config.get("routes") or {}
    chosen = routes.get(host) if isinstance(routes, Mapping) else None
    return dict(chosen or config.get("route") or default_route())


def quiet(quiet_hours: Mapping[str, Any], now: float,
          local: Optional[Callable[[float], datetime]] = None) -> bool:
    """Whether this local moment falls in the configured quiet window."""
    start = str((quiet_hours or {}).get("from") or "")
    end = str((quiet_hours or {}).get("to") or "")
    if not start or not end or start == end:
        return False
    try:
        moment = (local or (lambda stamp: datetime.fromtimestamp(stamp)))(now).strftime("%H:%M")
    except (OverflowError, OSError, ValueError):
        return False
    if start < end:
        return start <= moment < end
    return moment >= start or moment < end


def _day(now: float, local: Optional[Callable[[float], datetime]] = None) -> str:
    moment = (local or (lambda stamp: datetime.fromtimestamp(stamp)))(now)
    return moment.strftime("%Y-%m-%d")


def digest_due(config: Mapping[str, Any], now: float, state: Mapping[str, Any],
               local: Optional[Callable[[float], datetime]] = None) -> bool:
    digest = config.get("digest") or {}
    if str(digest.get("every")) != "daily":
        return False
    moment = (local or (lambda stamp: datetime.fromtimestamp(stamp)))(now)
    return moment.hour >= int(digest.get("hour", 8)) and str(state.get("lastDigestDay") or "") != _day(now, local)


# ── inbox items ─────────────────────────────────────────────────────────────

def _item_id(now: float, event: Mapping[str, Any], index: int) -> str:
    seed = f"{int(now)}|{event.get('kind')}|{event.get('target')}|{event.get('message')}|{index}"
    return "ntf-" + hashlib.sha256(seed.encode("utf-8")).hexdigest()[:10]


def effective_status(item: Mapping[str, Any], now: float) -> str:
    status = str(item.get("status") or "open")
    if status == "snoozed":
        until = float(item.get("snoozedUntil") or 0)
        if item.get("untilResolved"):
            return "snoozed"
        if until and now >= until:
            return "open"
    return status


def open_items(inbox: Mapping[str, Any], now: float) -> List[Dict[str, Any]]:
    return [dict(item) for item in inbox.get("items") or []
            if isinstance(item, Mapping) and effective_status(item, now) in ("open", "snoozed")]


def _append(inbox: Dict[str, Any], item: Dict[str, Any]) -> None:
    items = [entry for entry in inbox.get("items") or [] if isinstance(entry, Mapping)]
    items.append(item)
    inbox["items"] = items[-MAX_ITEMS:]


def _resolve_signal(inbox: Dict[str, Any], signal: str, now: float) -> int:
    """Close the open items for one signal; returns how many were resolved."""
    closed = 0
    for item in inbox.get("items") or []:
        if not isinstance(item, dict) or item.get("signal") != signal:
            continue
        if str(item.get("status")) in ("resolved",):
            continue
        item["status"] = "resolved"
        item["resolvedAt"] = int(now)
        closed += 1
    return closed


def _lifecycle(inbox: Dict[str, Any], event: Mapping[str, Any], now: float) -> Optional[Dict[str, Any]]:
    """The open item an update belongs to (same signal), if any."""
    signal = str(event.get("signal") or "")
    if not signal:
        return None
    for item in reversed(inbox.get("items") or []):
        if isinstance(item, dict) and item.get("signal") == signal and \
                effective_status(item, now) in ("open", "snoozed"):
            return item
    return None


# ── senders ─────────────────────────────────────────────────────────────────

def _summary(events: Sequence[Mapping[str, Any]]) -> str:
    lines = []
    for event in events[:20]:
        target = str(event.get("target") or "the scope")
        lines.append(f"- {target}: [{event.get('kind')}] {str(event.get('message') or '')[:200]}")
    if len(events) > 20:
        lines.append(f"- … and {len(events) - 20} more")
    return "\n".join(lines)


def send_email(events: Sequence[Mapping[str, Any]], channel: Mapping[str, Any],
               now: float) -> Dict[str, str]:
    password = vault.read(str(channel.get("passwordEnv") or vault.DEFAULT_SMTP))
    if not password:
        return {"status": "failed", "reason": "the SMTP password is not configured"}
    message = EmailMessage()
    message["Subject"] = f"Web Sec Lab: {len(events)} notification(s)"
    message["From"] = str(channel.get("username") or channel.get("to") or "")
    message["To"] = str(channel.get("to") or "")
    message.set_content("Web Sec Lab notifications:\n\n" + _summary(events) + "\n")
    try:
        with smtplib.SMTP(str(channel.get("host")), int(channel.get("port") or 587), timeout=10) as client:
            client.ehlo()
            if channel.get("starttls", True):
                client.starttls(context=ssl.create_default_context())
                client.ehlo()
            if channel.get("username"):
                client.login(str(channel["username"]), password)
            client.send_message(message)
    except (OSError, smtplib.SMTPException) as exc:
        return {"status": "failed", "reason": f"SMTP failed: {type(exc).__name__}"}
    return {"status": "sent", "reason": ""}


def _check_webhook(url: str) -> str:
    """The webhook URL is user-supplied, so it gets the same care as a target."""
    parts = urllib.parse.urlsplit(str(url or ""))
    if parts.scheme != "https":
        return "the webhook URL must use https"
    if parts.username or parts.password:
        return "the webhook URL cannot carry credentials"
    host = (parts.hostname or "").lower()
    if not host or part_is_ip(host) or host in ("localhost",) or host.endswith(".local"):
        return "the webhook URL must name a public host"
    if parts.port not in (None, 443):
        return "the webhook URL must use port 443"
    return ""


def part_is_ip(host: str) -> bool:
    parts = host.split(".")
    if len(parts) == 4 and all(part.isdigit() and 0 <= int(part) <= 255 for part in parts):
        return True
    return ":" in host


def send_webhook(events: Sequence[Mapping[str, Any]], channel: Mapping[str, Any],
                 now: float) -> Dict[str, str]:
    url = vault.read(str(channel.get("urlEnv") or vault.DEFAULT_WEBHOOK))
    if not url:
        return {"status": "failed", "reason": "the webhook URL is not configured"}
    problem = _check_webhook(url)
    if problem:
        return {"status": "failed", "reason": problem}
    text = _summary(events)
    kind = str(channel.get("format") or "slack")
    if kind == "slack":
        body = {"text": "Web Sec Lab notifications:\n" + text}
    elif kind == "teams":
        body = {"@type": "MessageCard", "@context": "http://schema.org/extensions",
                "summary": "Web Sec Lab", "text": "Web Sec Lab notifications:\n" + text}
    else:
        body = {"source": "os-lab/web-sec", "events": [dict(event) for event in events[:20]]}
    request = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"),
                                     headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            response.read(2048)
            if response.status >= 400:
                return {"status": "failed", "reason": f"the webhook answered HTTP {response.status}"}
    except (OSError, urllib.error.URLError) as exc:
        return {"status": "failed", "reason": f"the webhook failed: {type(exc).__name__}"}
    return {"status": "sent", "reason": ""}


def send_desktop(events: Sequence[Mapping[str, Any]], channel: Mapping[str, Any],
                 now: float, sender: Optional[Callable] = None) -> Dict[str, str]:
    send = sender or notify.send
    results = [send(event) for event in events if event.get("kind") in notify.NOTIFIABLE]
    if not results:
        return {"status": "skipped", "reason": "no notifiable event"}
    sent = [result for result in results if result.get("status") == "sent"]
    if sent:
        return {"status": "sent", "reason": f"{len(sent)} of {len(results)}"}
    return {"status": results[-1].get("status", "failed"), "reason": results[-1].get("reason", "")}


DEFAULT_SENDERS: Dict[str, Callable] = {"desktop": send_desktop, "email": send_email,
                                        "webhook": send_webhook}


# ── delivery ────────────────────────────────────────────────────────────────

def deliver(events: Sequence[Mapping[str, Any]], config: Optional[Mapping[str, Any]] = None,
            root: Optional[str] = None, now: Optional[float] = None,
            senders: Optional[Mapping[str, Callable]] = None,
            local: Optional[Callable[[float], datetime]] = None) -> Dict[str, Any]:
    """Store every actionable event, then send what routing allows right now.

    Returns ``{"stored": n, "delivered": {channel: result}, "held": n, "resolved": n}``
    and never raises: a channel that fails reports why and the inbox copy stays.
    """
    moment = time.time() if now is None else float(now)
    loaded = load_config(root) if config is None else {"config": validate_config(config), "configError": None}
    settings = dict(loaded["config"])
    if loaded.get("configError"):
        raise ChannelError(f"{loaded['configError']} Fix {config_path(root)} before notifying.")
    inbox = load_inbox(root)
    if inbox.get("configError"):
        raise ChannelError(f"{inbox['configError']} Fix {inbox_path(root)} before notifying.")
    senders = {**DEFAULT_SENDERS, **dict(senders or {})}
    stored = 0
    resolved = 0
    results: Dict[str, Any] = {}
    ready: List[Dict[str, Any]] = []
    for event in events or []:
        kind = str(event.get("kind") or "")
        if kind == "recovered":
            resolved += _resolve_signal(inbox, str(event.get("signal") or ""), moment)
            continue
        if kind not in NOTIFIABLE:
            continue
        severity = severity_of(event)
        host = str(event.get("target") or "")
        route = route_for(settings, host)
        if not at_least(severity, str(route.get("minimum") or "high")):
            continue
        item = _lifecycle(inbox, event, moment)
        if item is not None and kind in ("warning", "critical", "escalated", "reminder"):
            item["escalations"] = int(item.get("escalations") or 0) + (1 if kind in ("escalated", "critical") else 0)
            item["lastAt"] = _now_stamp(moment)
            item["severity"] = severity
            item["message"] = str(event.get("message") or "")[:MAX_MESSAGE]
            if kind == "reminder":
                item["remindedAt"] = _now_stamp(moment)
            ready.append(event)
            continue
        record = {"id": _item_id(moment, event, len(inbox["items"])), "at": _now_stamp(moment),
                  "kind": kind, "severity": severity, "target": host,
                  "message": str(event.get("message") or "")[:MAX_MESSAGE],
                  "signal": str(event.get("signal") or ""), "status": "open",
                  "acknowledgedAt": 0, "snoozedUntil": 0, "resolvedAt": 0,
                  "escalations": 0, "remindedAt": 0,
                  "channels": list(route.get("channels") or [])}
        _append(inbox, record)
        stored += 1
        if not _is_critical(severity) and (quiet(settings.get("quietHours") or {}, moment, local)
                                           or str((settings.get("digest") or {}).get("every")) == "daily"):
            record["pending"] = True
            continue
        ready.append(event)
    # A pending item is released outside quiet hours, and a digest is one message.
    pending = [item for item in inbox.get("items") or []
               if isinstance(item, dict) and item.get("pending") and effective_status(item, moment) in ("open", "snoozed")]
    digesting = digest_due(settings, moment, inbox.get("state") or {}, local)
    daily = str((settings.get("digest") or {}).get("every")) == "daily"
    if pending and not quiet(settings.get("quietHours") or {}, moment, local) and (not daily or digesting):
        for event in _pending_events(pending):
            if event.get("kind") in NOTIFIABLE:
                ready.append(event)
        for item in pending:
            item.pop("pending", None)
    if not settings.get("enabled") or not ready:
        _save_inbox(inbox, root)
        return {"stored": stored, "delivered": results, "held": len(pending), "resolved": resolved,
                "configError": loaded.get("configError") or ""}
    forced: Dict[str, Any] = {}
    for name in CHANNELS:
        channel = (settings.get("channels") or {}).get(name) or {}
        if not channel.get("enabled"):
            continue
        chosen = [event for event in ready if name in (route_for(settings, str(event.get("target") or ""))
                                                       .get("channels") or [])]
        if name in ("email", "webhook"):
            chosen = [event for event in chosen if at_least(severity_of(event), str(channel.get("minimum") or "high"))]
        critical = [event for event in chosen if _is_critical(severity_of(event))]
        ordinary = [event for event in chosen if not _is_critical(severity_of(event))]
        if not critical:
            if quiet(settings.get("quietHours") or {}, moment, local):
                continue
            if str((settings.get("digest") or {}).get("every")) == "daily" and not digesting:
                continue
        batch = critical + (ordinary if digesting or not critical else [])
        if not batch:
            continue
        try:
            results[name] = senders[name](batch, channel, moment)
        except Exception as exc:  # a channel can never break the tick
            results[name] = {"status": "failed", "reason": type(exc).__name__}
        forced[name] = results[name]
    state = inbox.setdefault("state", {})
    if digesting and any(name in ("desktop", "email", "webhook") for name in results):
        state["lastDigest"] = int(moment)
        state["lastDigestDay"] = _day(moment, local)
    _save_inbox(inbox, root)
    return {"stored": stored, "delivered": results, "held": 0, "resolved": resolved,
            "configError": loaded.get("configError") or ""}


def _is_critical(severity: str) -> bool:
    return severity == "critical"


def _pending_events(items: Iterable[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    events = []
    for item in items:
        events.append({"at": int(item.get("at") or 0), "kind": str(item.get("kind") or "warning"),
                       "target": str(item.get("target") or ""),
                       "message": str(item.get("message") or ""),
                       "signal": str(item.get("signal") or ""),
                       "severity": str(item.get("severity") or "high")})
    return events


# ── lifecycle ───────────────────────────────────────────────────────────────

def acknowledge(root: Optional[str], ids: Sequence[str], now: Optional[float] = None,
                all_open: bool = False) -> Dict[str, Any]:
    moment = time.time() if now is None else float(now)
    inbox = load_inbox(root)
    wanted = {str(value) for value in ids or []}
    changed = 0
    for item in inbox.get("items") or []:
        if not isinstance(item, dict):
            continue
        if not (item.get("id") in wanted or (all_open and effective_status(item, moment) == "open")):
            continue
        if str(item.get("status")) == "resolved":
            continue
        item["status"] = "acknowledged"
        item["acknowledgedAt"] = int(moment)
        changed += 1
    _save_inbox(inbox, root)
    return {"acknowledged": changed}


def snooze(root: Optional[str], item_id: str, days: int = 0, until_resolved: bool = False,
           now: Optional[float] = None) -> Dict[str, Any]:
    moment = time.time() if now is None else float(now)
    if not until_resolved and (isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= 30):
        raise ChannelError("snooze needs 1-30 days, or until resolved")
    inbox = load_inbox(root)
    for item in inbox.get("items") or []:
        if not isinstance(item, dict) or item.get("id") != item_id:
            continue
        item["status"] = "snoozed"
        item["untilResolved"] = bool(until_resolved)
        item["snoozedUntil"] = 0 if until_resolved else int(moment + days * 86400)
        _save_inbox(inbox, root)
        return {"snoozed": item_id, "untilResolved": bool(until_resolved), "days": days}
    raise ChannelError(f"{item_id} is not in the inbox")


def resolve(root: Optional[str], item_id: str, now: Optional[float] = None) -> Dict[str, Any]:
    moment = time.time() if now is None else float(now)
    inbox = load_inbox(root)
    for item in inbox.get("items") or []:
        if not isinstance(item, dict) or item.get("id") != item_id:
            continue
        item["status"] = "resolved"
        item["resolvedAt"] = int(moment)
        _save_inbox(inbox, root)
        return {"resolved": item_id}
    raise ChannelError(f"{item_id} is not in the inbox")


def inbox_view(root: Optional[str], now: Optional[float] = None, status: str = "open",
               target: str = "", limit: int = 100) -> Dict[str, Any]:
    moment = time.time() if now is None else float(now)
    loaded = load_inbox(root)
    items = []
    for item in loaded.get("items") or []:
        if not isinstance(item, Mapping):
            continue
        state = effective_status(item, moment)
        if status == "open" and state not in ("open", "snoozed"):
            continue
        if status == "acknowledged" and state != "acknowledged":
            continue
        if status == "resolved" and state != "resolved":
            continue
        if target and item.get("target") != target:
            continue
        items.append({**dict(item), "state": state})
    items.reverse()
    counts: Dict[str, int] = {}
    for item in loaded.get("items") or []:
        state = effective_status(item, moment)
        counts[state] = counts.get(state, 0) + 1
    return {"items": items[:max(1, min(int(limit or 100), MAX_ITEMS))], "counts": counts,
            "configError": loaded.get("configError") or ""}


# ── public view and test ────────────────────────────────────────────────────

def public_view(root: Optional[str] = None) -> Dict[str, Any]:
    """Config + inbox state for the UI and MCP: never a secret, never its value."""
    loaded = load_config(root)
    config = loaded["config"]
    channels = {}
    for name, channel in (config.get("channels") or {}).items():
        visible = {key: value for key, value in channel.items() if key not in ("passwordEnv", "urlEnv")}
        if name == "email":
            visible["secretConfigured"] = vault.configured(str(channel.get("passwordEnv") or vault.DEFAULT_SMTP))
        if name == "webhook":
            visible["secretConfigured"] = vault.configured(str(channel.get("urlEnv") or vault.DEFAULT_WEBHOOK))
        channels[name] = visible
    return {"config": {**config, "channels": channels}, "configError": loaded.get("configError") or "",
            "notifier": notify.availability()}


def test_channel(name: str, root: Optional[str] = None, now: Optional[float] = None,
                 senders: Optional[Mapping[str, Callable]] = None) -> Dict[str, Any]:
    """One fixed test message through one channel; no store is touched."""
    if name not in ("desktop", "email", "webhook"):
        raise ChannelError("test one of desktop, email or webhook")
    loaded = load_config(root)
    config = loaded["config"]
    channel = dict((config.get("channels") or {}).get(name) or {})
    if name in ("email", "webhook") and not channel.get("enabled"):
        # A test is how a person proves the settings before turning the channel on.
        channel = {**channel, "enabled": True}
    senders = {**DEFAULT_SENDERS, **dict(senders or {})}
    event = {"at": int(time.time() if now is None else now), "kind": "warning", "target": "",
             "message": "This is a test notification from the Web Sec Lab.", "severity": "high"}
    try:
        result = senders[name]([event], channel, time.time() if now is None else float(now))
    except Exception as exc:
        result = {"status": "failed", "reason": type(exc).__name__}
    return {"channel": name, **result}


__all__ = ["CHANNELS", "CONFIG_STORE", "ChannelError", "DEFAULT_SENDERS", "INBOX_STORE", "KIND_SEVERITY",
           "MAX_ITEMS", "NOTIFIABLE", "SEVERITIES", "acknowledge", "at_least", "config_path",
           "default_config", "deliver", "digest_due", "effective_status", "inbox_path", "inbox_view",
           "load_config", "load_inbox", "open_items", "public_view", "quiet", "resolve", "route_for",
           "save_config", "send_desktop", "send_email", "send_webhook", "severity_of", "snooze",
           "test_channel", "validate_config"]
