"""Expiry signals as first-class events, independent of the posture grade.

The monitor compares whole reports and reacts to regressions. Two things a
domain owner must know are not regressions at all: a certificate or a
registration is about to lapse. No scan gets worse when a certificate has eight
days left, so :mod:`websec.monitor` would never say a word (WSD-07).

This module evaluates stored check results into signals:

* a certificate's remaining days on the ``30/14/7/1`` ladder, a key below 2048
  bits and a chain the client cannot verify, from ``ssl_san``;
* a registration's remaining days on the ``60/30/7`` ladder, a missing transfer
  lock and a registry status that suspends the domain, from
  :func:`websec.net.rdap.registration`;
* the ladder itself is data: the portfolio stores ``warnDays`` per check, and
  :func:`ladder` turns any descending list of day thresholds into severities
  (largest step ``low``, smallest ``critical``, the rest ``medium``/``high``).

Everything here is pure: the clock is a parameter, the results are mappings, and
no function opens a socket. :func:`events` returns the same event shape the
monitor writes, so Phase 3 routing and the Phase 5 scheduler can consume signals
without a second vocabulary.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

#: The lab's default ladders (plan, Phase 2 table).
CERTIFICATE_LADDER: Tuple[int, ...] = (30, 14, 7, 1)
REGISTRATION_LADDER: Tuple[int, ...] = (60, 30, 7)
#: Severity order as the engine reports findings, most urgent first.
SEVERITIES = ("critical", "high", "medium", "low", "info")
_MIN_KEY_BITS = 2048
_MONITOR_KIND = {"critical": "critical", "high": "warning", "medium": "warning", "low": "info",
                 "info": "info"}


def ladder(steps: Optional[Iterable[Any]] = None) -> List[Tuple[int, str]]:
    """``[30, 14, 7, 1]`` → ``[(30, "low"), (14, "medium"), (7, "high"), (1, "critical")]``.

    Accepts any descending list of day thresholds; a single threshold is
    ``critical`` because it is the only warning the owner asked for.
    """
    values = sorted({int(step) for step in (steps or ()) if _is_days(step)}, reverse=True)
    if not values:
        return []
    if len(values) == 1:
        return [(values[0], "critical")]
    severities = _severities(len(values))
    return list(zip(values, severities))


def _is_days(value: Any) -> bool:
    try:
        return 0 <= int(value) <= 3650
    except (TypeError, ValueError):
        return False


def _severities(count: int) -> List[str]:
    """The severity for each step, largest threshold first."""
    if count == 1:
        return ["critical"]
    if count == 2:
        return ["low", "critical"]
    if count == 3:
        return ["low", "medium", "high"]
    # Beyond four steps the middle grows in halves; the first stays low, the last critical.
    middle = count - 2
    half = max(1, middle // 2)
    return ["low"] + ["medium"] * half + ["high"] * (middle - half) + ["critical"]


def step(days_left: Optional[int], steps: Sequence[Tuple[int, str]]) -> Optional[Tuple[int, str]]:
    """The tightest ladder step this many days falls into, or None."""
    if days_left is None or not steps:
        return None
    for threshold, severity in reversed(list(steps)):
        if days_left <= threshold:
            return threshold, severity
    return None


def _at(now: float) -> int:
    return int(now)


def _date(now: float) -> str:
    return datetime.fromtimestamp(now, timezone.utc).date().isoformat()


def _signal(signal_id: str, check: str, kind: str, severity: str, title: str, detail: str,
            now: float, subject: str = "", evidence: str = "", **extra: Any) -> Dict[str, Any]:
    record = {"id": signal_id, "check": check, "kind": kind, "severity": severity,
              "subject": subject, "title": title[:200], "detail": detail[:400],
              "evidence": evidence[:300], "at": _at(now), "day": _date(now)}
    record.update(extra)
    return record


def _number(value: Any) -> Optional[int]:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


# ── certificate ─────────────────────────────────────────────────────────────

def certificate(result: Mapping[str, Any], now: float, host: str = "",
                steps: Optional[Sequence[int]] = None) -> List[Dict[str, Any]]:
    """Signals from one ``ssl_san`` result (``days_left``, ``bits``, ``verified``)."""
    data = dict(result or {})
    subject = str(data.get("host") or host or "")
    if data.get("available") is False or data.get("error"):
        return []                              # an unreachable target is the monitor's event
    signals: List[Dict[str, Any]] = []
    days = _number(data.get("days_left"))
    expiry = str(data.get("not_after") or "")
    on_ladder = step(days, ladder(steps if steps is not None else CERTIFICATE_LADDER))
    if days is not None and days < 0:
        signals.append(_signal("certificate-expired", "tls", "expiry", "critical",
                               "The certificate has expired",
                               f"The certificate expired {abs(days)} day(s) ago.",
                               now, subject, expiry, daysLeft=days))
    elif on_ladder is not None:
        threshold, severity = on_ladder
        signals.append(_signal("certificate-expiry", "tls", "expiry", severity,
                               f"The certificate expires in {days} day(s)",
                               f"Renew within {threshold} day(s); the ladder is "
                               f"{'/'.join(str(value) for value in (steps or CERTIFICATE_LADDER))}.",
                               now, subject, expiry, daysLeft=days, threshold=threshold))
    bits = _number(data.get("bits"))
    if bits is not None and 0 < bits < _MIN_KEY_BITS:
        signals.append(_signal("certificate-weak-key", "tls", "key-size", "high",
                               f"The certificate key is {bits} bits",
                               f"Reissue with at least {_MIN_KEY_BITS} bits; the current key is below it.",
                               now, subject, f"bits={bits}", bits=bits))
    if data.get("verified") is False:
        signals.append(_signal("certificate-untrusted", "tls", "chain", "high",
                               "The certificate chain does not verify",
                               "A client cannot build a trusted chain to the certificate.",
                               now, subject, str(data.get("issuer") or "")[:120]))
    return signals


# ── registration ────────────────────────────────────────────────────────────

def registration(record: Mapping[str, Any], now: float, host: str = "",
                 steps: Optional[Sequence[int]] = None,
                 previous: Optional[Mapping[str, Any]] = None) -> List[Dict[str, Any]]:
    """Signals from one registration record (RDAP or WHOIS, see ``net.rdap``)."""
    data = dict(record or {})
    subject = str(data.get("host") or host or "")
    if data.get("error"):
        return []                              # "could not ask" is an error event, not a signal
    signals: List[Dict[str, Any]] = []
    days = _number(data.get("days_left"))
    if days is None and data.get("expires"):
        days = _days_until(str(data.get("expires")), now)
    on_ladder = step(days, ladder(steps if steps is not None else REGISTRATION_LADDER))
    if days is not None and days < 0:
        signals.append(_signal("registration-expired", "registration", "expiry", "critical",
                               "The domain registration has expired",
                               f"The registration expired {abs(days)} day(s) ago.",
                               now, subject, str(data.get("expires") or ""), daysLeft=days))
    elif on_ladder is not None:
        threshold, severity = on_ladder
        signals.append(_signal("registration-expiry", "registration", "expiry", severity,
                               f"The domain registration expires in {days} day(s)",
                               f"Renew within {threshold} day(s); the ladder is "
                               f"{'/'.join(str(value) for value in (steps or REGISTRATION_LADDER))}.",
                               now, subject, str(data.get("expires") or ""),
                               daysLeft=days, threshold=threshold))
    status = [str(flag).lower() for flag in data.get("status") or []]
    locked = bool(data.get("transferLocked")) or any(
        flag in ("clienttransferprohibited", "servertransferprohibited") for flag in status)
    if status and not locked:
        signals.append(_signal("registration-unlocked", "registration", "lock", "medium",
                               "The domain has no transfer lock",
                               "Neither clientTransferProhibited nor serverTransferProhibited is set, "
                               "so a stolen registrar session can move the domain.",
                               now, subject, ", ".join(status[:6])))
    bad = [flag for flag in status if flag in ("clienthold", "pendingdelete", "redemptionperiod",
                                               "serverhold")]
    if bad:
        signals.append(_signal("registration-status", "registration", "status", "high",
                               f"The registry status contains {bad[0]}",
                               "The domain is suspended or slated for deletion.",
                               now, subject, ", ".join(status[:6])))
    stored = previous or {}
    if isinstance(stored.get("registration"), Mapping):     # the last evaluate() result
        stored = stored["registration"] or {}
    before = [str(flag) for flag in stored.get("status") or []]
    if before and status:
        appeared = sorted(set(status) - set(before))
        if appeared:
            signals.append(_signal("registration-status-change", "registration", "status-change",
                                   "medium", "The registry status changed",
                                   f"New status: {', '.join(appeared[:4])}.",
                                   now, subject, ", ".join(status[:6]),
                                   appeared=appeared[:8]))
    return signals


def _days_until(expiry: str, now: float) -> Optional[int]:
    try:
        moment = datetime.strptime(str(expiry), "%Y-%m-%d").replace(tzinfo=timezone.utc)
    except ValueError:
        return None
    return int((moment - datetime.fromtimestamp(now, timezone.utc)).total_seconds() // 86400)


# ── the whole domain ────────────────────────────────────────────────────────

def _warn_days(checks: Mapping[str, Any], check_id: str) -> Optional[List[int]]:
    """The portfolio's own ``warnDays`` for one check, when it is a list of days."""
    entry = checks.get(check_id)
    if not isinstance(entry, Mapping):
        return None
    values = entry.get("warnDays")
    return [int(value) for value in values] if isinstance(values, (list, tuple)) else None


def evaluate(domain: Mapping[str, Any], results: Mapping[str, Any], now: float,
             previous: Optional[Mapping[str, Any]] = None,
             ladders: Optional[Mapping[str, Sequence[int]]] = None) -> List[Dict[str, Any]]:
    """Every expiry signal for one domain from its stored check results.

    ``results`` is keyed by check id (``ssl_san``, ``registration``); a missing
    result produces no signal. ``previous`` holds the last registration record so
    a status change can be reported, and ``ladders`` overrides the defaults with
    the portfolio's own ``warnDays`` for that domain.
    """
    host = str((domain or {}).get("host") or "")
    checks = dict((domain or {}).get("checks") or {})
    overrides = dict(ladders or {})
    certificate_ladder = overrides.get("certificate") or _warn_days(checks, "tls")
    registration_ladder = overrides.get("registration") or _warn_days(checks, "registration")
    signals: List[Dict[str, Any]] = []
    tls = (results or {}).get("ssl_san")
    if isinstance(tls, Mapping):
        signals.extend(certificate(tls, now, host, certificate_ladder))
    record = (results or {}).get("registration")
    if isinstance(record, Mapping):
        signals.extend(registration(record, now, host, registration_ladder,
                                    (previous or {}).get("registration")))
    return sorted(signals, key=lambda item: (SEVERITIES.index(str(item.get("severity"))),
                                             str(item.get("id"))))


# ── events, dedupe and recovery ─────────────────────────────────────────────

def signature(signal: Mapping[str, Any]) -> str:
    """The stable key that makes one signal the same signal across runs."""
    return f"{signal.get('id')}|{signal.get('subject')}"


def _rank(severity: Any) -> int:
    value = str(severity or "info")
    return SEVERITIES.index(value) if value in SEVERITIES else len(SEVERITIES)


def events(signals: Sequence[Mapping[str, Any]], now: float, target: str = "") -> List[Dict[str, Any]]:
    """Monitor-shaped events for the signals that deserve one."""
    produced: List[Dict[str, Any]] = []
    for signal in signals:
        severity = str(signal.get("severity") or "info")
        kind = _MONITOR_KIND.get(severity, "info")
        produced.append({"at": _at(now), "kind": kind, "target": target or str(signal.get("subject") or ""),
                         "message": f"{signal.get('title')}. {signal.get('detail')}"[:400],
                         "signal": signature(signal), "severity": severity,
                         "title": str(signal.get("title") or "")[:200]})
    return produced


def recovered(previous: Sequence[Mapping[str, Any]], current: Sequence[Mapping[str, Any]],
              now: float, target: str = "") -> List[Dict[str, Any]]:
    """Events for signals that were reported last time and are gone now."""
    still = {signature(signal) for signal in current}
    return [{"at": _at(now), "kind": "recovered",
             "target": target or str(signal.get("subject") or ""),
             "message": f"{signal.get('title')} is resolved."[:400],
             "signal": signature(signal), "severity": str(signal.get("severity") or "info")}
            for signal in previous if signature(signal) not in still]


def changes(previous: Sequence[Mapping[str, Any]], current: Sequence[Mapping[str, Any]],
            now: float, target: str = "") -> List[Dict[str, Any]]:
    """Only what changed between two evaluations: new, worse and resolved signals.

    ``events()`` speaks for every open signal, which would repeat an expiry warning
    on every run. A scheduler stores the last evaluation and calls this instead:
    a new signal and a signal that got worse produce an event, a disappeared signal
    produces ``recovered``, and an unchanged one stays quiet.
    """
    before = {signature(signal): signal for signal in previous or []}
    after = {signature(signal): signal for signal in current or []}
    fresh = [signal for key, signal in after.items() if key not in before]
    produced = events(fresh, now, target)
    for key, signal in after.items():
        was = before.get(key)
        if was is None:
            continue
        before_rank = _rank(was.get("severity"))
        now_rank = _rank(signal.get("severity"))
        if now_rank < before_rank:
            produced.append({"at": _at(now), "kind": "escalated", "target": target or str(signal.get("subject") or ""),
                             "message": f"{signal.get('title')}. Worse than before: {was.get('title')}."[:400],
                             "signal": key, "severity": str(signal.get("severity") or "info")})
    # A status change is news once; its absence on the next run resolves nothing.
    gone = [signal for key, signal in before.items()
            if key not in after and signal.get("id") != "registration-status-change"]
    produced.extend(recovered(gone, current, now, target))
    return produced


__all__ = ["CERTIFICATE_LADDER", "REGISTRATION_LADDER", "SEVERITIES", "certificate", "changes",
           "evaluate", "events", "ladder", "recovered", "registration", "signature", "step"]
