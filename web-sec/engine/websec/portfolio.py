"""The domain portfolio: the list of domains an owner is responsible for.

One private store, ``portfolio.json`` in the lab's storage folder (versioned,
atomic, 0600, at most 200 domains). Each domain records what it is, who owns it,
whether it is verified and authorized for intrusive checks, the stack inventory
(detected and declared, kept apart) and which scheduled checks are on::

    {"host": "shop.example.com", "label": "Shop", "environment": "production",
     "owner": "web team", "tags": ["ecommerce"],
     "verified": {"method": "dns-txt", "value": "k7…", "at": "2026-12-01T10:00:00Z"},
     "activeAuthorized": false,
     "stack": {"detected": [...], "declared": [...]},
     "checks": {"tls": {"enabled": true, "every": "daily", "warnDays": [30, 14, 7, 1]}},
     "addedAt": "…", "updatedAt": "…", "notes": ""}

Two rules are enforced here, not in the UI:

* **ownership first** — :func:`add` and :func:`import_domains` ask the repository
  scope guard about every host and refuse one it does not cover;
* **active never by default** — :func:`set_active` refuses to turn intrusive
  checks on for a domain that is not verified, and every default is passive.

The verification value is a public proof, not a credential: it is published in a
DNS TXT record or a ``/.well-known/`` file, so it is recorded in clear text and
shown to the operator. Nothing else in this store is secret.
"""
from __future__ import annotations

import json
import os
import re
import secrets
from datetime import datetime, timezone
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from . import inventory
from .config import default_storage, normalize_target

STORE = "portfolio.json"
VERSION = 1
MAX_DOMAINS = 200
MAX_TAGS = 12
MAX_TEXT = 80
MAX_NOTES = 500
ENVIRONMENTS = ("production", "staging", "development", "internal")
VERIFICATION_METHODS = ("dns-txt", "well-known")
TXT_PREFIX = "_oslab-websec"
VALUE_PREFIX = "oslab-websec-"
WELL_KNOWN_PATH = "/.well-known/oslab-websec.txt"
INTERVALS = ("hourly", "daily", "weekly")

#: Check id -> default. ``enabled`` is passive-by-default: the three intrusive
#: checks are off until the owner turns them on for a verified domain.
CHECK_DEFAULTS: Dict[str, Dict[str, Any]] = {
    "tls": {"enabled": True, "every": "daily", "warnDays": [30, 14, 7, 1]},
    "registration": {"enabled": True, "every": "weekly", "warnDays": [60, 30, 7]},
    "dns": {"enabled": True, "every": "daily", "warnDays": []},
    "email": {"enabled": True, "every": "daily", "warnDays": []},
    "headers": {"enabled": True, "every": "daily", "warnDays": []},
    "content": {"enabled": True, "every": "daily", "warnDays": []},
    "libraries": {"enabled": True, "every": "daily", "warnDays": []},
    "takeover": {"enabled": True, "every": "weekly", "warnDays": []},
    "lookalike": {"enabled": True, "every": "weekly", "warnDays": []},
    "protocols": {"enabled": False, "every": "weekly", "warnDays": []},
    "exposed": {"enabled": False, "every": "weekly", "warnDays": []},
    "ports": {"enabled": False, "every": "weekly", "warnDays": []},
}
INTRUSIVE_CHECKS = ("protocols", "exposed", "ports")
WARN_DAY_MAX = 365

_SLUG = re.compile(r"^[a-z0-9][a-z0-9._+-]{0,31}$")
_PROOF = re.compile(r"^[A-Za-z0-9._~-]{8,128}$")
_CHECK_ID = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
_WELL_KNOWN = re.compile(r"^https?://[A-Za-z0-9.-]+(:\d+)?/.+$")


class PortfolioError(ValueError):
    """A domain the schema or the scope guard refused; the message says why."""


def _now(clock: Optional[Callable[[], float]] = None) -> str:
    moment = (clock or (lambda: datetime.now(timezone.utc).timestamp()))()
    return datetime.fromtimestamp(moment, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _text(value: Any, limit: int = MAX_TEXT) -> str:
    return " ".join(str(value or "").split())[:limit]


def _clean_tags(values: Any) -> List[str]:
    if isinstance(values, str):
        values = [part for part in re.split(r"[,;|]", values)]
    tags: List[str] = []
    for value in values or []:
        tag = _text(value, 32).lower().replace(" ", "-")
        if tag and tag not in tags:
            tags.append(tag)
    return tags[:MAX_TAGS]


def _clean_verification(raw: Any) -> Optional[Dict[str, str]]:
    if raw in (None, "", {}):
        return None
    if not isinstance(raw, Mapping):
        raise PortfolioError("verified must be an object or null")
    method = str(raw.get("method") or "dns-txt").strip().lower()
    if method not in VERIFICATION_METHODS:
        raise PortfolioError("verified.method must be dns-txt or well-known")
    value = str(raw.get("value") or "").strip()
    if value and not _PROOF.match(value):
        raise PortfolioError("verified.value must be 8-128 characters of A-Z, 0-9, . _ ~ -")
    if not value:
        raise PortfolioError("verified.value is required; generate one first")
    at = _text(raw.get("at"), 40)
    return {"method": method, "value": value, "at": at}


def _clean_check(check_id: str, raw: Any) -> Dict[str, Any]:
    defaults = CHECK_DEFAULTS.get(check_id, {"enabled": False, "every": "daily", "warnDays": []})
    if raw is None:
        return {**defaults, "warnDays": list(defaults["warnDays"])}
    if not isinstance(raw, Mapping):
        raise PortfolioError(f"checks.{check_id} must be an object")
    enabled = raw.get("enabled", defaults["enabled"])
    if not isinstance(enabled, bool):
        raise PortfolioError(f"checks.{check_id}.enabled must be true or false")
    every = str(raw.get("every") or defaults["every"]).strip().lower()
    if every not in INTERVALS:
        raise PortfolioError(f"checks.{check_id}.every must be one of {', '.join(INTERVALS)}")
    days = raw.get("warnDays", defaults["warnDays"])
    if not isinstance(days, list) or len(days) > 6:
        raise PortfolioError(f"checks.{check_id}.warnDays must be a list of at most 6 whole days")
    cleaned_days: List[int] = []
    for day in days:
        if isinstance(day, bool) or not isinstance(day, int) or not 1 <= day <= WARN_DAY_MAX:
            raise PortfolioError(f"checks.{check_id}.warnDays holds 1-{WARN_DAY_MAX} only")
        if day not in cleaned_days:
            cleaned_days.append(day)
    cleaned = {"enabled": enabled, "every": every, "warnDays": sorted(cleaned_days, reverse=True)}
    for key, value in raw.items():
        if key not in cleaned:
            cleaned[key] = value
    return cleaned


def _clean_stack(raw: Any) -> Dict[str, List[Dict[str, str]]]:
    if raw in (None, ""):
        return {"detected": [], "declared": []}
    if not isinstance(raw, Mapping):
        raise PortfolioError("stack must be an object with detected and declared")
    unknown = sorted(set(raw) - {"detected", "declared"})
    if unknown:
        raise PortfolioError(f"stack has unknown field(s): {', '.join(unknown)}")
    cleaned: Dict[str, List[Dict[str, str]]] = {}
    for layer in ("detected", "declared"):
        entries = raw.get(layer) or []
        if not isinstance(entries, list):
            raise PortfolioError(f"stack.{layer} must be a list")
        try:
            cleaned[layer] = inventory.merge(entries, layer)
        except inventory.InventoryError as exc:
            raise PortfolioError(f"stack.{layer}: {exc}") from None
    return cleaned


def validate_domain(raw: Mapping[str, Any], now: Optional[str] = None) -> Dict[str, Any]:
    """One domain record, normalised. Unknown keys are kept for forward compatibility."""
    if not isinstance(raw, Mapping):
        raise PortfolioError("a domain must be an object")
    host = normalize_target(str(raw.get("host") or ""))
    record: Dict[str, Any] = {key: value for key, value in raw.items()
                              if key not in ("host", "label", "environment", "owner", "tags",
                                             "verified", "activeAuthorized", "stack", "checks",
                                             "addedAt", "updatedAt", "notes")}
    record["host"] = host
    record["label"] = _text(raw.get("label") or host, MAX_TEXT)
    environment = str(raw.get("environment") or "production").strip().lower()
    if environment not in ENVIRONMENTS:
        raise PortfolioError(f"environment must be one of {', '.join(ENVIRONMENTS)}")
    record["environment"] = environment
    record["owner"] = _text(raw.get("owner"), MAX_TEXT)
    record["tags"] = _clean_tags(raw.get("tags"))
    record["verified"] = _clean_verification(raw.get("verified"))
    active = raw.get("activeAuthorized", False)
    if not isinstance(active, bool):
        raise PortfolioError("activeAuthorized must be true or false")
    if active and not record["verified"]:
        raise PortfolioError("intrusive checks need a verified domain")
    record["activeAuthorized"] = active
    record["stack"] = _clean_stack(raw.get("stack"))
    checks = raw.get("checks") or {}
    if not isinstance(checks, Mapping):
        raise PortfolioError("checks must be an object of check id -> settings")
    merged_checks: Dict[str, Dict[str, Any]] = {check_id: _clean_check(check_id, settings)
                                                for check_id, settings in checks.items()
                                                if _CHECK_ID.match(str(check_id))}
    for check_id, settings in CHECK_DEFAULTS.items():
        merged_checks.setdefault(check_id, _clean_check(check_id, None))
    record["checks"] = merged_checks
    stamp = _now()
    record["addedAt"] = _text(raw.get("addedAt"), 40) or (now or stamp)
    record["updatedAt"] = _text(raw.get("updatedAt"), 40) or (now or stamp)
    record["notes"] = _text(raw.get("notes"), MAX_NOTES)
    return record


# ── store ────────────────────────────────────────────────────────────────────

def default_path(root: Optional[str] = None) -> str:
    return os.path.join(root or default_storage(), STORE)


def _empty() -> Dict[str, Any]:
    return {"version": VERSION, "domains": [], "configError": None}


def load(root: Optional[str] = None) -> Dict[str, Any]:
    """``{"version", "domains", "configError"}``; never raises."""
    payload = _empty()
    try:
        with open(default_path(root), encoding="utf-8") as handle:
            raw = json.load(handle)
    except FileNotFoundError:
        return payload
    except (OSError, ValueError) as exc:
        payload["configError"] = f"The portfolio file is unreadable: {exc}"
        return payload
    if not isinstance(raw, dict) or not isinstance(raw.get("domains"), list):
        payload["configError"] = "The portfolio file has an unknown shape; it is treated as empty."
        return payload
    domains: List[Dict[str, Any]] = []
    refused = 0
    for entry in raw["domains"]:
        try:
            domains.append(validate_domain(entry))
        except (PortfolioError, ValueError):
            refused += 1
    payload["domains"] = domains[:MAX_DOMAINS]
    payload["version"] = int(raw.get("version") or VERSION)
    for key, value in raw.items():
        if key not in payload:
            payload[key] = value
    if refused:
        payload["configError"] = f"{refused} domain(s) in the file did not validate and were skipped."
    return payload


def save(payload: Mapping[str, Any], root: Optional[str] = None) -> Dict[str, Any]:
    """Atomic 0600 write; the private folder is created 0700."""
    path = default_path(root)
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    body = {"version": VERSION, "domains": list(payload.get("domains") or []),
            "savedAt": _now()}
    for key, value in payload.items():
        if key not in body and key != "configError":
            body[key] = value
    temporary = f"{path}.tmp-{os.getpid()}"
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        json.dump(body, handle, ensure_ascii=False, indent=2)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, path)
    os.chmod(path, 0o600)
    return {"version": VERSION, "domains": len(body["domains"]), "path": path}


def _load_for_write(root: Optional[str] = None) -> Dict[str, Any]:
    """The store for a change. Saving after a partial load would delete what was skipped."""
    payload = load(root)
    if payload.get("configError"):
        raise PortfolioError(f"{payload['configError']} Fix {default_path(root)} before changing the portfolio.")
    return payload


def list_domains(root: Optional[str] = None) -> List[Dict[str, Any]]:
    return sorted(load(root)["domains"], key=lambda entry: str(entry.get("host")))


def get(host: str, root: Optional[str] = None) -> Optional[Dict[str, Any]]:
    wanted = normalize_target(host)
    for entry in load(root)["domains"]:
        if entry.get("host") == wanted:
            return entry
    return None


def _require_covered(host: str, guard) -> None:
    if guard is None:
        from .scope import Guard
        guard = Guard()
    decision = guard.check("host", host)
    if not decision.get("allowed"):
        reason = str(decision.get("reason") or "not covered by scope.json")
        raise PortfolioError(f"{host} is not covered by scope.json: {reason}")


def add(raw: Mapping[str, Any], root: Optional[str] = None, guard=None,
        clock=None) -> Dict[str, Any]:
    """Add one domain; refused when scope.json does not cover it or the list is full."""
    record = validate_domain({**dict(raw), "addedAt": _now(clock), "updatedAt": _now(clock)})
    _require_covered(record["host"], guard)
    payload = _load_for_write(root)
    if any(entry.get("host") == record["host"] for entry in payload["domains"]):
        raise PortfolioError(f"{record['host']} is already in the portfolio")
    if len(payload["domains"]) >= MAX_DOMAINS:
        raise PortfolioError(f"the portfolio holds at most {MAX_DOMAINS} domains")
    payload["domains"] = payload["domains"] + [record]
    save(payload, root)
    return record


def update(host: str, patch: Mapping[str, Any], root: Optional[str] = None,
           clock=None) -> Dict[str, Any]:
    """Merge a patch into one domain; the host itself cannot change."""
    wanted = normalize_target(host)
    payload = _load_for_write(root)
    current = next((entry for entry in payload["domains"] if entry.get("host") == wanted), None)
    if current is None:
        raise PortfolioError(f"{wanted} is not in the portfolio")
    if "host" in patch and normalize_target(str(patch["host"])) != wanted:
        raise PortfolioError("a domain cannot be renamed; remove it and add the new name")
    merged = {**current, **{key: value for key, value in patch.items() if key != "host"},
              "addedAt": current.get("addedAt"), "updatedAt": _now(clock)}
    record = validate_domain(merged)
    if record["activeAuthorized"] and not record["verified"]:
        raise PortfolioError("intrusive checks need a verified domain")
    payload["domains"] = [record if entry.get("host") == wanted else entry
                          for entry in payload["domains"]]
    save(payload, root)
    return record


def remove(host: str, root: Optional[str] = None) -> Dict[str, Any]:
    wanted = normalize_target(host)
    payload = _load_for_write(root)
    kept = [entry for entry in payload["domains"] if entry.get("host") != wanted]
    if len(kept) == len(payload["domains"]):
        raise PortfolioError(f"{wanted} is not in the portfolio")
    payload["domains"] = kept
    save(payload, root)
    return {"host": wanted, "removed": True}


# ── verification and authorization ───────────────────────────────────────────

def verification_value() -> str:
    """A fresh public proof value (published in DNS or under /.well-known/)."""
    return VALUE_PREFIX + secrets.token_urlsafe(14)        # 32 characters in all


def verification_record(host: str, value: str, method: str = "dns-txt",
                        clock=None) -> Dict[str, str]:
    if method not in VERIFICATION_METHODS:
        raise PortfolioError("verification method must be dns-txt or well-known")
    if not _PROOF.match(value or ""):
        raise PortfolioError("the verification value must be 8-128 safe characters")
    return {"method": method, "value": value, "at": _now(clock)}


def verification_location(host: str, method: str = "dns-txt") -> str:
    """Where the proof must be published, for the UI to show."""
    if method == "dns-txt":
        return f"TXT {TXT_PREFIX}.{normalize_target(host)}"
    return f"https://{normalize_target(host)}{WELL_KNOWN_PATH}"


def mark_verified(host: str, method: str, value: str, root: Optional[str] = None,
                  clock=None) -> Dict[str, Any]:
    record = verification_record(host, value, method, clock)
    return update(host, {"verified": record}, root, clock)


def clear_verification(host: str, root: Optional[str] = None, clock=None) -> Dict[str, Any]:
    return update(host, {"verified": None, "activeAuthorized": False}, root, clock)


def set_active(host: str, on: bool, root: Optional[str] = None, clock=None) -> Dict[str, Any]:
    """Turn intrusive checks on or off; on requires a verified domain."""
    current = get(host, root)
    if current is None:
        raise PortfolioError(f"{normalize_target(host)} is not in the portfolio")
    if on and not current.get("verified"):
        raise PortfolioError("verify the domain before authorizing intrusive checks")
    return update(host, {"activeAuthorized": bool(on)}, root, clock)


def intrusive_for(record: Mapping[str, Any]) -> Tuple[str, ...]:
    """The intrusive checks this domain may actually run right now."""
    if not (record.get("verified") and record.get("activeAuthorized")):
        return ()
    return tuple(check for check in INTRUSIVE_CHECKS
                 if (record.get("checks") or {}).get(check, {}).get("enabled"))


# ── import (WSD-04) ──────────────────────────────────────────────────────────

def from_scope(hosts: Iterable[str]) -> List[Dict[str, Any]]:
    return [{"host": normalize_target(host), "label": host, "environment": "production",
             "tags": [], "checks": {}} for host in hosts if str(host or "").strip()]


def from_monitor(targets: Iterable[str]) -> List[Dict[str, Any]]:
    return from_scope(targets)


def from_csv(text: str) -> List[Dict[str, Any]]:
    """``host,label,environment,tags`` with a header row; tags split on ``|`` or ``;``."""
    lines = [line for line in str(text or "").splitlines() if line.strip()]
    if not lines:
        return []
    header = [cell.strip().lower() for cell in lines[0].split(",")]
    if "host" not in header:
        raise PortfolioError("the CSV needs a header row that names the host column")
    found: List[Dict[str, Any]] = []
    for line in lines[1:]:
        cells = [cell.strip() for cell in line.split(",")]
        row = {header[index]: cells[index] for index in range(min(len(header), len(cells)))}
        if not row.get("host"):
            continue
        found.append({"host": row["host"], "label": row.get("label") or row["host"],
                      "environment": row.get("environment") or "production",
                      "tags": _clean_tags(row.get("tags")), "checks": {}})
    return found


def _merge(existing: Mapping[str, Any], incoming: Mapping[str, Any]) -> Dict[str, Any]:
    merged = dict(existing)
    if (not merged.get("label") or merged.get("label") == merged.get("host")) and incoming.get("label"):
        merged["label"] = incoming["label"]
    merged["tags"] = _clean_tags(list(merged.get("tags") or []) + list(incoming.get("tags") or []))
    if incoming.get("environment") and merged.get("environment") in (None, "", "production"):
        merged["environment"] = incoming["environment"]
    stack = dict(merged.get("stack") or {})
    for layer in ("detected", "declared"):
        stack[layer] = inventory.merge(list(stack.get(layer) or []) + list(
            (incoming.get("stack") or {}).get(layer) or []), layer)
    merged["stack"] = stack
    return merged


def import_domains(domains: Sequence[Mapping[str, Any]], root: Optional[str] = None,
                   guard=None, clock=None) -> Dict[str, Any]:
    """Add or merge imported domains; collect the refused ones with their reason."""
    payload = _load_for_write(root)
    by_host = {entry["host"]: entry for entry in payload["domains"]}
    report: Dict[str, Any] = {"added": 0, "merged": 0, "refused": []}
    for raw in domains:
        try:
            record = validate_domain({**dict(raw), "updatedAt": _now(clock)})
        except (PortfolioError, ValueError) as exc:
            report["refused"].append({"host": str(raw.get("host") or ""), "reason": str(exc)})
            continue
        if record["host"] in by_host:
            by_host[record["host"]] = _merge(by_host[record["host"]], record)
            report["merged"] += 1
            continue
        try:
            _require_covered(record["host"], guard)
        except PortfolioError as exc:
            report["refused"].append({"host": record["host"], "reason": str(exc)})
            continue
        if len(by_host) >= MAX_DOMAINS:
            report["refused"].append({"host": record["host"],
                                      "reason": f"at most {MAX_DOMAINS} domains"})
            continue
        by_host[record["host"]] = record
        report["added"] += 1
    payload["domains"] = list(by_host.values())
    save(payload, root)
    return report


def add_component(host: str, component: Mapping[str, Any], layer: str = "detected",
                  root: Optional[str] = None, clock=None) -> Dict[str, Any]:
    """Record one inventory component (WSD-03): a scan fills ``detected``, an owner ``declared``."""
    if layer not in ("detected", "declared"):
        raise PortfolioError("layer must be detected or declared")
    entry = inventory.validate_component(component, layer)
    current = get(host, root)
    if current is None:
        raise PortfolioError(f"{normalize_target(host)} is not in the portfolio")
    stack = {key: list(value) for key, value in (current.get("stack") or {}).items()}
    stack[layer] = inventory.merge(list(stack.get(layer) or []) + [entry], layer)
    return update(host, {"stack": stack}, root, clock)


__all__ = ["CHECK_DEFAULTS", "ENVIRONMENTS", "INTERVALS", "INTRUSIVE_CHECKS", "MAX_DOMAINS",
           "PortfolioError", "STORE", "TXT_PREFIX", "VERSION", "WELL_KNOWN_PATH", "add",
           "add_component", "clear_verification", "default_path", "from_csv", "from_monitor",
           "from_scope", "get", "import_domains", "intrusive_for", "list_domains", "load",
           "mark_verified", "remove", "save", "set_active", "update", "validate_domain",
           "verification_location", "verification_record", "verification_value"]
