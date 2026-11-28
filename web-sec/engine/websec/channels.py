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
* **lifecycle** — every actionable event becomes one inbox item, whatever the
  routes say, that can be acknowledged, snoozed (a number of days or until the
  check recovers), reminded while unresolved and resolved. A worse event reopens
  an acknowledged or snoozed item. ``recovered`` from the monitor resolves the
  matching items, so a fixed certificate closes its own warning.

Secrets (SMTP password, webhook URL) are read through :mod:`websec.vault` at send
time and are never stored here. A config may only name a source inside this lab's
own namespace (:data:`SMTP_PREFIX`, :data:`WEBHOOK_PREFIX`), so it cannot send
another program's secret to a server it also names. :func:`public_view` is what
the UI and MCP see: whether a secret is configured, never its value or its source.

Everything that talks to the outside world goes through an injectable sender, so
tests pass fakes and no test opens a socket.
"""
from __future__ import annotations

import hashlib
import ipaddress
import json
import os
import re
import smtplib
import socket
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from email.message import EmailMessage
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence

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
SMTP_PREFIX = "OSLAB_WEBSEC_SMTP"
WEBHOOK_PREFIX = "OSLAB_WEBSEC_WEBHOOK"
MAX_REMINDER_HOURS = 168
#: Reported once: its disappearance on the next run is not a recovery.
ONE_SHOT = ("registration-status-change",)

_TIME = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
_MAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")
_HOST = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251})$")


class ChannelError(ValueError):
    """A channel config the schema refused; the message says what is wrong."""


def _now_stamp(now: float) -> int:
    return int(now)


def default_route() -> Dict[str, Any]:
    # "medium" keeps what the monitor always sent to the desktop: errors and reminders.
    return {"channels": ["inbox", "desktop"], "minimum": "medium"}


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
        "reminderHours": 24,
    }


def _source(value: Any, prefix: str, label: str) -> str:
    """A secret's source name, limited to this lab's own namespace."""
    name = str(value or prefix).strip()
    if not re.fullmatch(re.escape(prefix) + r"[A-Z0-9_]{0,64}", name):
        raise ChannelError(f"{label} must be a name starting with {prefix}")
    return name


def _clean_channels(raw: Any, check_secrets: bool = False) -> Dict[str, Dict[str, Any]]:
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
            item["passwordEnv"] = _source(item.get("passwordEnv") or vault.DEFAULT_SMTP, SMTP_PREFIX,
                                          "channels.email.passwordEnv")
            if item["enabled"] and not (item["to"] and item["host"]):
                raise ChannelError("enable e-mail only with a recipient and an SMTP host")
            if not item["starttls"]:
                raise ChannelError("e-mail needs STARTTLS; a plaintext SMTP login is refused")
        if name == "webhook":
            item["format"] = str(item.get("format") or "slack")
            if item["format"] not in WEBHOOK_FORMATS:
                raise ChannelError(f"channels.webhook.format must be one of {', '.join(WEBHOOK_FORMATS)}")
            item["urlEnv"] = _source(item.get("urlEnv") or vault.DEFAULT_WEBHOOK, WEBHOOK_PREFIX,
                                     "channels.webhook.urlEnv")
            if check_secrets and item["enabled"] and not vault.configured(item["urlEnv"]):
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


def validate_config(raw: Any, check_secrets: bool = False) -> Dict[str, Any]:
    if not isinstance(raw, Mapping):
        raise ChannelError("config must be an object")
    unknown = sorted(set(raw) - {"version", "enabled", "channels", "route", "routes", "quietHours", "digest",
                                 "reminderHours"})
    if unknown:
        raise ChannelError(f"unknown key(s): {', '.join(unknown)}")
    base = default_config()
    if "enabled" in raw and not isinstance(raw["enabled"], bool):
        raise ChannelError("enabled must be true or false")
    config = {"version": VERSION, "enabled": bool(raw.get("enabled", base["enabled"])),
              "channels": _clean_channels(raw.get("channels", base["channels"]), check_secrets),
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
    reminder = raw.get("reminderHours", base["reminderHours"])
    if isinstance(reminder, bool) or not isinstance(reminder, int) or not 0 <= reminder <= MAX_REMINDER_HOURS:
        raise ChannelError(f"reminderHours must be 0-{MAX_REMINDER_HOURS} (0 turns reminders off)")
    config["reminderHours"] = reminder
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
    """Validate and store a config. ``merge`` keeps every key the change leaves out."""
    if merge and isinstance(raw, Mapping):
        loaded = load_config(root)
        if loaded.get("configError"):
            raise ChannelError(f"{loaded['configError']} Fix {config_path(root)} or replace the whole config.")
        current = loaded["config"]
        channels = {name: dict(entry) for name, entry in (current.get("channels") or {}).items()}
        changed = raw.get("channels") or {}
        if not isinstance(changed, Mapping):
            raise ChannelError("channels must be an object")
        for name, entry in changed.items():
            if not isinstance(entry, Mapping):
                raise ChannelError(f"channels.{name} must be an object")
            # The public view adds ``secretConfigured``; saving it back is not a change.
            channels[str(name)] = {**channels.get(str(name), {}),
                                   **{key: value for key, value in entry.items() if key != "secretConfigured"}}
        raw = {**current, **raw, "channels": channels}
    config = validate_config(raw, check_secrets=True)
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
    _atomic(inbox_path(root), {"version": VERSION, "items": _trim(items),
                               "state": dict(payload.get("state") or {})})


def _trim(items: List[Any]) -> List[Any]:
    """At most :data:`MAX_ITEMS`, dropping the oldest resolved items first."""
    excess = len(items) - MAX_ITEMS
    if excess <= 0:
        return list(items)
    resolved = [index for index, item in enumerate(items) if item.get("status") == "resolved"][:excess]
    kept = [item for index, item in enumerate(items) if index not in set(resolved)]
    return kept[-MAX_ITEMS:]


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


def signal_key(event: Mapping[str, Any]) -> str:
    """What makes two events the same problem.

    Portfolio signals carry their own key. The monitor's events do not, so theirs
    is derived: one open warning and one scan error per target, one scope notice.
    """
    signal = str(event.get("signal") or "")
    if signal:
        return signal
    kind = str(event.get("kind") or "")
    if kind.startswith("scope-"):
        return "scope"
    prefix = "scan-error" if kind == "error" else "monitor"
    return f"{prefix}|{event.get('target') or ''}"


def _resolve_signal(inbox: Dict[str, Any], signal: str, now: float) -> int:
    """Close the unresolved items for one signal; returns how many were resolved."""
    closed = 0
    for item in inbox.get("items") or []:
        if not isinstance(item, dict) or item.get("signal") != signal:
            continue
        if str(item.get("status")) == "resolved":
            continue
        item["status"] = "resolved"
        item["resolvedAt"] = int(now)
        item.pop("pending", None)
        closed += 1
    return closed


def _lifecycle(inbox: Dict[str, Any], signal: str) -> Optional[Dict[str, Any]]:
    """The unresolved item an update belongs to (same signal), if any."""
    for item in reversed(inbox.get("items") or []):
        if isinstance(item, dict) and item.get("signal") == signal and str(item.get("status")) != "resolved":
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


def _check_webhook(url: str, resolve: Callable = socket.getaddrinfo) -> str:
    """The webhook URL is user-supplied: HTTPS on 443, to a public address only."""
    try:
        parts = urllib.parse.urlsplit(str(url or ""))
        port = parts.port
    except ValueError:
        return "the webhook URL is not valid"
    if parts.scheme != "https":
        return "the webhook URL must use https"
    if parts.username or parts.password:
        return "the webhook URL cannot carry credentials"
    host = (parts.hostname or "").lower().rstrip(".")
    labels = host.split(".")
    if len(labels) < 2 or not re.search(r"[a-z]", labels[-1]) or labels[-1] in ("local", "localhost", "internal"):
        return "the webhook URL must name a public host"
    if port not in (None, 443):
        return "the webhook URL must use port 443"
    try:
        addresses = [ipaddress.ip_address(str(entry[4][0]).split("%")[0])
                     for entry in resolve(host, 443, type=socket.SOCK_STREAM)]
    except (OSError, ValueError):
        return "the webhook host could not be resolved"
    if not addresses or not all(address.is_global for address in addresses):
        return "the webhook URL must name a public host"
    return ""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect would move the message to an address nobody checked."""

    def redirect_request(self, *args, **kwargs):
        return None


def _post(request: urllib.request.Request):
    return urllib.request.build_opener(_NoRedirect).open(request, timeout=10)


def send_webhook(events: Sequence[Mapping[str, Any]], channel: Mapping[str, Any],
                 now: float, resolve: Callable = socket.getaddrinfo, post: Callable = _post) -> Dict[str, str]:
    url = vault.read(str(channel.get("urlEnv") or vault.DEFAULT_WEBHOOK))
    if not url:
        return {"status": "failed", "reason": "the webhook URL is not configured"}
    problem = _check_webhook(url, resolve)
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
        with post(request) as response:
            response.read(2048)
            if response.status >= 300:
                return {"status": "failed", "reason": f"the webhook answered HTTP {response.status}"}
    except urllib.error.HTTPError as exc:
        return {"status": "failed", "reason": f"the webhook answered HTTP {exc.code}"}
    except (OSError, ValueError) as exc:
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

def _rank(severity: str) -> int:
    """Lower is worse; an unknown severity counts as the mildest."""
    return SEVERITIES.index(severity) if severity in SEVERITIES else len(SEVERITIES)


def _actionable(event: Mapping[str, Any]) -> bool:
    kind = str(event.get("kind") or "")
    # A signal at the mildest step is "info": it belongs in the inbox all the same.
    return kind in NOTIFIABLE or (kind == "info" and bool(event.get("signal")))


def _record(inbox: Dict[str, Any], event: Mapping[str, Any], now: float) -> tuple:
    """Merge one event into the inbox: ``(item, is_new, should_tell)``."""
    kind = str(event.get("kind") or "")
    key = signal_key(event)
    explicit = str(event.get("severity") or "").lower() in SEVERITIES
    severity = severity_of(event)
    item = _lifecycle(inbox, key)
    if item is None:
        item = {"id": _item_id(now, event, len(inbox["items"])), "at": _now_stamp(now), "lastAt": _now_stamp(now),
                "kind": kind, "severity": severity, "target": str(event.get("target") or ""),
                "message": str(event.get("message") or "")[:MAX_MESSAGE], "signal": key, "status": "open",
                "acknowledgedAt": 0, "snoozedUntil": 0, "resolvedAt": 0, "escalations": 0, "remindedAt": 0}
        inbox["items"].append(item)
        return item, True, True
    stored = str(item.get("severity") or "info")
    # The monitor's reminder and escalation carry no severity of their own, so they
    # never make an item milder than it already is.
    if not explicit and _rank(stored) < _rank(severity):
        severity = stored
    worse = _rank(severity) < _rank(stored) or kind == "escalated"
    item.update({"lastAt": _now_stamp(now), "severity": severity,
                 "message": str(event.get("message") or "")[:MAX_MESSAGE]})
    if kind != "reminder":
        item["kind"] = kind
    if worse:
        item["escalations"] = int(item.get("escalations") or 0) + 1
        item.update({"status": "open", "snoozedUntil": 0, "untilResolved": False, "acknowledgedAt": 0})
        return item, False, True
    if kind == "reminder":
        item["remindedAt"] = _now_stamp(now)
    return item, False, effective_status(item, now) == "open" and kind in ("reminder", "scope-expiring",
                                                                           "scope-expired", "error")


def _event_of(item: Mapping[str, Any], kind: str = "") -> Dict[str, Any]:
    return {"at": int(item.get("lastAt") or item.get("at") or 0),
            "kind": kind or str(item.get("kind") or "warning"), "target": str(item.get("target") or ""),
            "message": str(item.get("message") or ""), "signal": str(item.get("signal") or ""),
            "severity": str(item.get("severity") or "high")}


def _reminders(inbox: Mapping[str, Any], settings: Mapping[str, Any], now: float) -> List[Dict[str, Any]]:
    """Open items nobody has handled for a whole reminder period.

    The monitor reminds about its own warnings, so only portfolio signals and
    other keyed events are repeated here.
    """
    hours = int(settings.get("reminderHours") or 0)
    found: List[Dict[str, Any]] = []
    if not hours:
        return found
    for item in inbox.get("items") or []:
        key = str(item.get("signal") or "")
        if effective_status(item, now) != "open" or item.get("pending") or key == "scope":
            continue
        if key.startswith(("monitor|", "scan-error|")) or key.split("|")[0] in ONE_SHOT:
            continue
        route = route_for(settings, str(item.get("target") or ""))
        if not at_least(str(item.get("severity") or "info"), str(route.get("minimum") or "high")):
            continue
        told = max(float(item.get("at") or 0), float(item.get("lastAt") or 0), float(item.get("remindedAt") or 0))
        if now - told >= hours * 3600:
            found.append(item)
    return found


def deliver(events: Sequence[Mapping[str, Any]], config: Optional[Mapping[str, Any]] = None,
            root: Optional[str] = None, now: Optional[float] = None,
            senders: Optional[Mapping[str, Callable]] = None,
            local: Optional[Callable[[float], datetime]] = None) -> Dict[str, Any]:
    """Store every actionable event, then send what routing allows right now.

    Called with no events it releases held items and sends due reminders. Returns
    ``{"stored": n, "delivered": {channel: result}, "held": n, "resolved": n}``. A
    channel that fails reports why and the inbox copy stays. A damaged config or
    inbox raises :class:`ChannelError` and is left untouched.
    """
    moment = time.time() if now is None else float(now)
    loaded = load_config(root) if config is None else {"config": validate_config(config), "configError": None}
    settings = dict(loaded["config"])
    if loaded.get("configError"):
        raise ChannelError(f"{loaded['configError']} Fix {config_path(root)} before notifying.")
    inbox = load_inbox(root)
    if inbox.get("configError"):
        raise ChannelError(f"{inbox['configError']} Fix {inbox_path(root)} before notifying.")
    before = json.dumps(inbox, sort_keys=True)
    senders = {**DEFAULT_SENDERS, **dict(senders or {})}
    quiet_now = quiet(settings.get("quietHours") or {}, moment, local)
    daily = str((settings.get("digest") or {}).get("every")) == "daily"
    digesting = daily and digest_due(settings, moment, inbox.get("state") or {}, local)
    holding = quiet_now or daily
    stored = resolved = 0
    ready: Dict[str, Dict[str, Any]] = {}

    def queue(item: Dict[str, Any], event: Mapping[str, Any]) -> None:
        severity = str(item.get("severity") or "info")
        if holding and not _is_critical(severity):
            item["pending"] = True
            return
        item.pop("pending", None)
        ready[str(item["id"])] = {**dict(event), "severity": severity}

    for event in events or []:
        kind = str(event.get("kind") or "")
        if kind == "recovered":
            signal = str(event.get("signal") or "")
            keys = [signal] if signal else [f"monitor|{event.get('target') or ''}",
                                            f"scan-error|{event.get('target') or ''}"]
            if signal.split("|")[0] not in ONE_SHOT:
                resolved += sum(_resolve_signal(inbox, key, moment) for key in keys)
            continue
        if not _actionable(event):
            continue
        item, is_new, tell = _record(inbox, event, moment)
        stored += 1 if is_new else 0
        if tell:
            queue(item, event)
    for item in _reminders(inbox, settings, moment):
        item["remindedAt"] = int(moment)
        queue(item, _event_of(item, "reminder"))
    # Held items leave outside quiet hours; under a daily digest, only at its hour.
    if not quiet_now and (not daily or digesting):
        for item in inbox.get("items") or []:
            if item.get("pending") and effective_status(item, moment) == "open":
                item.pop("pending", None)
                ready[str(item["id"])] = _event_of(item)
        if digesting:
            inbox.setdefault("state", {}).update({"lastDigest": int(moment),
                                                  "lastDigestDay": _day(moment, local)})
    inbox["items"] = _trim(inbox["items"])
    held = sum(1 for item in inbox["items"] if item.get("pending"))
    # Saved before anything is sent: a slow server never overwrites a person's
    # acknowledgement made while it was answering.
    if json.dumps(inbox, sort_keys=True) != before:
        _save_inbox(inbox, root)
    results: Dict[str, Any] = {}
    if settings.get("enabled"):
        for name in CHANNELS:
            channel = (settings.get("channels") or {}).get(name) or {}
            if not channel.get("enabled"):
                continue
            batch = []
            for event in ready.values():
                route = route_for(settings, str(event.get("target") or ""))
                if name not in (route.get("channels") or []):
                    continue
                if not at_least(severity_of(event), str(route.get("minimum") or "high")):
                    continue
                if name in ("email", "webhook") and not at_least(severity_of(event),
                                                                 str(channel.get("minimum") or "high")):
                    continue
                batch.append(event)
            if not batch:
                continue
            try:
                results[name] = senders[name](batch, channel, moment)
            except Exception as exc:  # a channel can never break the tick
                results[name] = {"status": "failed", "reason": type(exc).__name__}
    return {"stored": stored, "delivered": results, "held": held, "resolved": resolved, "configError": ""}


def _is_critical(severity: str) -> bool:
    return severity == "critical"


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
        if item.get("status") == "resolved":
            raise ChannelError(f"{item_id} is already resolved")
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


__all__ = ["CHANNELS", "CONFIG_STORE", "ChannelError", "DEFAULT_SENDERS", "INBOX_STORE", "KIND_SEVERITY", "SMTP_PREFIX", "WEBHOOK_PREFIX", "signal_key",
           "MAX_ITEMS", "NOTIFIABLE", "SEVERITIES", "acknowledge", "at_least", "config_path",
           "default_config", "deliver", "digest_due", "effective_status", "inbox_path", "inbox_view",
           "load_config", "load_inbox", "open_items", "public_view", "quiet", "resolve", "route_for",
           "save_config", "send_desktop", "send_email", "send_webhook", "severity_of", "snooze",
           "test_channel", "validate_config"]
