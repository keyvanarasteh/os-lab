"""Ownership proof on demand: a DNS TXT record or a ``/.well-known/`` file.

A portfolio entry only needs the repository scope to cover the host. Turning
intrusive checks on is a second, stronger gate: the owner publishes a value we
hand them, so possession of the domain is demonstrated instead of asserted
(WSD-02). Neither proof needs a credential:

* ``dns-txt`` — a TXT record at ``_oslab-websec.<host>`` equal to the value;
* ``well-known`` — ``https://<host>/.well-known/oslab-websec.txt`` equal to it.

The lookup runs only when the operator asks for it, goes through the ordinary
guarded transports, and records what answered. A missing record is a result, not
an exception, and a failed check never clears an existing verification: only the
operator can do that.
"""
from __future__ import annotations

from typing import Any, Dict, Optional

from . import portfolio
from .net.dns import Resolver
from .net.http import HttpClient
from .scope import Guard

MAX_BODY = 4096


def proof(host: str, method: str = "dns-txt") -> Dict[str, str]:
    """Where the proof goes and what the operator must publish.

    The value is generated here and not stored, because it is a public proof
    rather than a secret: whoever holds the zone decides what answers.
    """
    if method not in portfolio.VERIFICATION_METHODS:
        raise portfolio.PortfolioError("verification method must be dns-txt or well-known")
    name = portfolio.normalize_target(host)
    location = portfolio.verification_location(name, method)
    return {"host": name, "method": method, "location": location,
            "value": portfolio.verification_value(),
            "instruction": _instruction(name, method, location)}


def _instruction(host: str, method: str, location: str) -> str:
    if method == "dns-txt":
        return (f"Publish a TXT record at {location} with the value shown here, then run "
                f"`portfolio verify {host} --check --value <value>`.")
    return (f"Publish the value in {location} (plain text), then run "
            f"`portfolio verify {host} --method well-known --check --value <value>`.")


def _text(value: Any) -> str:
    """A record value without its surrounding quotes or padding."""
    return str(value or "").strip().strip('"').strip()


def dns(host: str, value: str, resolver=None) -> Dict[str, Any]:
    """Look for the TXT record that proves the domain."""
    name = portfolio.normalize_target(host)
    location = portfolio.verification_location(name, "dns-txt")
    wanted = _text(value)
    if not wanted:
        return {"method": "dns-txt", "location": location, "verified": False, "found": "",
                "reason": "no value was given to look for"}
    resolver = resolver or Resolver()
    try:
        answer = resolver.query(f"{portfolio.TXT_PREFIX}.{name}", "TXT")
    except Exception as exc:                      # DnsError, OSError or a bad answer
        return {"method": "dns-txt", "location": location, "verified": False, "found": "",
                "reason": f"the TXT lookup failed: {exc}"}
    if int(answer.get("rcode") or 0) != 0:
        return {"method": "dns-txt", "location": location, "verified": False, "found": "",
                "reason": f"the resolver answered rcode {answer.get('rcode')}"}
    found = [_text(record.get("value")) for record in answer.get("answers") or []
             if str(record.get("type")) == "TXT"]
    if any(candidate == wanted for candidate in found):
        return {"method": "dns-txt", "location": location, "verified": True,
                "found": wanted, "reason": ""}
    return {"method": "dns-txt", "location": location, "verified": False,
            "found": ", ".join(found[:3]),
            "reason": "no TXT record at that name carries the value"}


def well_known(host: str, value: str, http=None) -> Dict[str, Any]:
    """Look for the file under ``/.well-known/`` that proves the domain."""
    name = portfolio.normalize_target(host)
    location = portfolio.verification_location(name, "well-known")
    wanted = _text(value)
    if not wanted:
        return {"method": "well-known", "location": location, "verified": False, "found": "",
                "reason": "no value was given to look for"}
    client = http or HttpClient(Guard(), timeout=10.0, pacing=0.0, verify=True)
    response = client.get(f"https://{name}{portfolio.WELL_KNOWN_PATH}")
    if getattr(response, "error", ""):
        return {"method": "well-known", "location": location, "verified": False, "found": "",
                "reason": f"the request failed: {response.error}"}
    if int(getattr(response, "status", 0)) != 200:
        return {"method": "well-known", "location": location, "verified": False, "found": "",
                "reason": f"the file answered HTTP {response.status}"}
    body = _text(response.text[:MAX_BODY])
    if body == wanted:
        return {"method": "well-known", "location": location, "verified": True,
                "found": wanted, "reason": ""}
    return {"method": "well-known", "location": location, "verified": False,
            "found": body[:80], "reason": "the file does not carry the value"}


def check(host: str, value: str, method: str = "dns-txt", resolver=None,
          http=None) -> Dict[str, Any]:
    """Run one proof without storing anything."""
    if method == "dns-txt":
        return dns(host, value, resolver)
    if method == "well-known":
        return well_known(host, value, http)
    raise portfolio.PortfolioError("verification method must be dns-txt or well-known")


def verify(host: str, value: str, method: str = "dns-txt", root: Optional[str] = None,
           resolver=None, http=None, store: bool = True) -> Dict[str, Any]:
    """Check the proof and, when it holds, record the verification on the domain."""
    name = portfolio.normalize_target(host)
    if not _text(value).startswith(portfolio.VALUE_PREFIX):
        # otherwise any string a catch-all page or wildcard record already serves would "prove" it
        raise portfolio.PortfolioError(
            f"use the value the lab issued (it starts with {portfolio.VALUE_PREFIX}); run verify without --check")
    result = check(name, value, method, resolver, http)
    result["host"] = name
    if not result.get("verified") or not store:
        return result
    result["domain"] = portfolio.mark_verified(name, method, _text(value), root)
    return result


__all__ = ["MAX_BODY", "check", "dns", "proof", "verify", "well_known"]
