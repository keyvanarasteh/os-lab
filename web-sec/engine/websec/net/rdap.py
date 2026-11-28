"""RDAP for registration facts: bootstrap-driven, allowlisted, WHOIS fallback.

Registration expiry is the one signal the lab cannot read from the target: it
lives at the registry. RDAP (RFC 7483, queries per RFC 9082) is the
machine-readable way to ask and needs no credentials or account. This module
stays deliberately narrow:

* on its own it talks to exactly one host, ``data.iana.org``, which publishes the
  bootstrap (RFC 7484) that maps a TLD to its registry's base URL, and the reason
  is written here and in ``knowledge/scope-and-authorization.md``;
* a base URL taken from that bootstrap is accepted only over https on port 443,
  without embedded credentials and without an IP literal, and the URL that
  answered is re-checked, so a redirect cannot leave the registry it names;
* one request per domain, a bounded body, a bounded number of attempts and a
  pause between requests to the same registry;
* a registry that has no RDAP service, or answers with nothing usable, falls back
  to WHOIS on TCP/43 through :mod:`websec.net.whois`;
* the answer is parsed into :class:`Registration`; no raw JSON is stored.

The transport is injected, so tests pass a fake and no test opens a socket. This
guard is separate from the target scope guard on purpose: the registry endpoint
is not the domain being assessed, so the scope guard has no rule about it, and
the allowlist here is what keeps the client to the published services.
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple
from urllib.parse import urlsplit

from ..config import USER_AGENT
from .whois import WhoisResult
from .whois import query as whois_query

BOOTSTRAP_URL = "https://data.iana.org/rdap/dns.json"
#: The only host this transport may reach on its own, and why it is trusted for
#: that: IANA publishes the authoritative RDAP bootstrap there under RFC 7484.
BOOTSTRAP_HOSTS: Dict[str, str] = {
    "data.iana.org": "IANA publishes the RDAP bootstrap (RFC 7484) that names each "
                     "registry's RDAP base URL; read-only, no credentials, no query data",
}
MAX_BYTES = 512 * 1024
MAX_ATTEMPTS = 3
BACKOFF = (1.0, 2.0, 4.0)
RETRY_STATUS = (429, 500, 502, 503, 504)
#: Seconds between two requests to the same registry. Registries publish no
#: explicit limit; one request per domain per week is far below any of them.
SPACING = 1.0
#: Registry status values that mean the domain cannot be transferred or is on its
#: way out; the first two are the lock the plan asks about.
TRANSFER_LOCK = ("clienttransferprohibited", "servertransferprohibited")
BAD_STATUS = ("clienthold", "pendingdelete", "redemptionperiod", "serverhold")
_DATE_FORMATS = ("%Y-%m-%d", "%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%dT%H:%M:%S%z",
                 "%Y-%m-%dT%H:%M:%S.%fZ", "%d.%m.%Y", "%Y.%m.%d", "%d-%b-%Y", "%Y/%m/%d")


class RdapError(RuntimeError):
    """A lookup the client refused or could not complete; the message says why."""

    def __init__(self, reason: str, status: int = 0):
        super().__init__(reason)
        self.reason = reason
        self.status = status


@dataclass
class Response:
    """What a transport returns: the status, the URL that answered and the body."""

    status: int
    url: str = ""
    headers: Dict[str, str] = field(default_factory=dict)
    body: bytes = b""

    @property
    def text(self) -> str:
        return self.body.decode("utf-8", "replace")

    def json(self) -> Any:
        if not self.body:
            return None
        return json.loads(self.body.decode("utf-8", "replace"))

    def header(self, name: str) -> str:
        lowered = {str(key).lower(): str(value) for key, value in self.headers.items()}
        return lowered.get(name.lower(), "")


@dataclass
class Registration:
    """One domain's registration, from RDAP or WHOIS, in one shape."""

    host: str
    source: str = "rdap"                  # "rdap", "whois" or "" when neither answered
    base: str = ""                        # the registry endpoint that answered
    registrar: str = ""
    expires_at: str = ""                  # ISO date, UTC
    registered_at: str = ""
    updated_at: str = ""
    status: Tuple[str, ...] = ()
    nameservers: Tuple[str, ...] = ()
    dnssec: Optional[bool] = None
    error: str = ""

    @property
    def ok(self) -> bool:
        return not self.error and bool(self.expires_at or self.registrar or self.status)

    @property
    def transfer_locked(self) -> bool:
        return any(flag in TRANSFER_LOCK for flag in self.status)

    @property
    def bad_status(self) -> Tuple[str, ...]:
        return tuple(flag for flag in self.status if flag in BAD_STATUS)

    def days_left(self, now: Optional[float] = None) -> Optional[int]:
        """Whole days until the registration expires, or None without a date."""
        if not self.expires_at:
            return None
        try:
            expires = datetime.strptime(self.expires_at, "%Y-%m-%d").replace(tzinfo=timezone.utc)
        except ValueError:
            return None
        moment = datetime.fromtimestamp(now, timezone.utc) if now is not None else datetime.now(timezone.utc)
        return int((expires - moment).total_seconds() // 86400)

    def as_dict(self) -> Dict[str, object]:
        """What the workbench and the signal store keep: facts, never raw JSON."""
        return {"host": self.host, "source": self.source, "base": self.base,
                "registrar": self.registrar, "expires": self.expires_at,
                "registered": self.registered_at, "updated": self.updated_at,
                "status": list(self.status), "nameservers": list(self.nameservers),
                "dnssec": self.dnssec, "transferLocked": self.transfer_locked,
                "error": self.error}


def check_url(url: str, allowed: Mapping[str, str]) -> str:
    """The lower-case host of an allowed https URL, or :class:`RdapError`."""
    parts = urlsplit(str(url or ""))
    if parts.scheme != "https":
        raise RdapError("only https is allowed for a registry endpoint")
    if parts.username or parts.password:
        raise RdapError("a registry URL carrying credentials is refused")
    host = (parts.hostname or "").lower()
    if not host:
        raise RdapError("the registry URL has no host")
    if parts.port not in (None, 443):
        raise RdapError("a registry endpoint answers on 443 only")
    if _is_address(host):
        raise RdapError("an IP literal is not a registry endpoint")
    if host not in allowed:
        raise RdapError(f"{host} is not a registry endpoint from the IANA bootstrap")
    return host


def _is_address(host: str) -> bool:
    if ":" in host:
        return True
    pieces = host.split(".")
    return len(pieces) == 4 and all(piece.isdigit() for piece in pieces)


def registry_hosts(services: Mapping[str, str]) -> Dict[str, str]:
    """The allowlist for the RDAP step: IANA plus every registry the bootstrap named."""
    allowed = dict(BOOTSTRAP_HOSTS)
    for base in services.values():
        host = (urlsplit(base).hostname or "").lower()
        if host and host not in allowed:
            allowed[host] = "registry RDAP base URL published in the IANA bootstrap (RFC 7484)"
    return allowed


def bootstrap(document: Any) -> Dict[str, str]:
    """``{"com": "https://rdap.verisign.com/com/v1/", ...}`` from the RFC 7484 file."""
    if isinstance(document, (str, bytes)):
        try:
            document = json.loads(document.decode("utf-8", "replace") if isinstance(document, bytes) else document)
        except ValueError:
            raise RdapError("the IANA bootstrap is not JSON") from None
    if not isinstance(document, Mapping):
        raise RdapError("the IANA bootstrap is not an object")
    services = document.get("services")
    if not isinstance(services, list):
        raise RdapError("the IANA bootstrap carries no services list")
    mapping: Dict[str, str] = {}
    for entry in services:
        if not isinstance(entry, (list, tuple)) or len(entry) != 2:
            continue
        tlds, urls = entry[0], entry[1]
        if not isinstance(tlds, (list, tuple)) or not isinstance(urls, (list, tuple)):
            continue
        base = ""
        for candidate in urls:
            text = str(candidate or "").strip()
            parts = urlsplit(text)
            if parts.scheme == "https" and not (parts.username or parts.password) and parts.hostname:
                base = text if text.endswith("/") else text + "/"
                break
        if not base:
            continue
        for tld in tlds:
            name = str(tld or "").strip().lower().lstrip(".")
            if name and name not in mapping:
                mapping[name] = base
    return mapping


def _date(value: Any) -> str:
    """An ISO date from a registry timestamp, or an empty string."""
    text = str(value or "").strip()
    if not text:
        return ""
    text = text.replace("Z", "").split(".")[0].split("+")[0]
    for pattern in _DATE_FORMATS:
        try:
            return datetime.strptime(text, pattern).date().isoformat()
        except ValueError:
            continue
    try:                                    # RFC 3339 with an offset still parses here
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).date().isoformat()
    except ValueError:
        return ""


def _vcard_name(entity: Mapping[str, Any]) -> str:
    vcard = entity.get("vcardArray")
    if not isinstance(vcard, (list, tuple)) or len(vcard) < 2 or not isinstance(vcard[1], list):
        return ""
    for item in vcard[1]:
        if isinstance(item, (list, tuple)) and len(item) >= 4 and str(item[0]).lower() == "fn":
            return str(item[3])[:120]
    return ""


def parse_registration(document: Any, host: str, base: str = "") -> Registration:
    """One RDAP domain object into :class:`Registration`; refuses a non-object."""
    if not isinstance(document, Mapping):
        raise RdapError("the registry answered with something other than a domain object")
    events: Dict[str, str] = {}
    for event in document.get("events") or []:
        if not isinstance(event, Mapping):
            continue
        action = str(event.get("eventAction") or "").strip().lower()
        if action and action not in events:
            events[action] = str(event.get("eventDate") or "")
    registrar = ""
    for entity in document.get("entities") or []:
        if not isinstance(entity, Mapping):
            continue
        roles = [str(role).lower() for role in entity.get("roles") or []]
        if "registrar" in roles:
            registrar = _vcard_name(entity)[:120]
            if registrar:
                break
    nameservers = []
    for server in document.get("nameservers") or []:
        if isinstance(server, Mapping):
            name = str(server.get("ldhName") or "").strip().lower()
            if name and name not in nameservers:
                nameservers.append(name)
    dnssec = None
    secure = document.get("secureDNS")
    if isinstance(secure, Mapping) and "delegationSigned" in secure:
        dnssec = bool(secure.get("delegationSigned"))
    status = tuple(sorted({str(flag).strip().lower() for flag in document.get("status") or []
                           if str(flag).strip()}))[:24]
    record = Registration(
        host=host, source="rdap", base=base, registrar=registrar,
        expires_at=_date(events.get("expiration")),
        registered_at=_date(events.get("registration")),
        updated_at=_date(events.get("last changed")),
        status=status, nameservers=tuple(nameservers[:12]), dnssec=dnssec,
    )
    if not (record.expires_at or record.registrar or record.status):
        record.error = "the registry object carried no registration facts"
    return record


def parse_whois(result: WhoisResult, host: str) -> Registration:
    """The WHOIS fallback: the same shape from the registry's text answer."""
    if getattr(result, "error", ""):
        return Registration(host=host, source="whois", error=result.error)
    fields = result.fields or {}
    registrar = ""
    for key in ("registrar", "sponsoring registrar", "registrar name"):
        values = fields.get(key) or []
        if values:
            registrar = str(values[0])[:120]
            break
    expires = ""
    for key in ("registry expiry date", "expiry date", "expiration date", "paid-till",
                "expires", "renewal date"):
        for value in fields.get(key) or []:
            expires = _date(str(value).split(" ")[0])
            if expires:
                break
        if expires:
            break
    status = tuple(sorted({str(value).strip().lower().split(" ")[0]
                           for key in ("status", "domain status")
                           for value in fields.get(key) or [] if str(value).strip()}))[:24]
    nameservers = tuple(sorted({str(value).split(" ")[0].strip().lower()
                                for key in ("name server", "nserver")
                                for value in fields.get(key) or [] if str(value).strip()})[:12])
    record = Registration(
        host=host, source="whois", base=getattr(result, "server", ""), registrar=registrar,
        expires_at=expires, status=status, nameservers=nameservers,
    )
    if not (record.expires_at or record.registrar or record.status):
        record.error = "WHOIS returned no registration facts"
    return record


class HttpTransport:
    """The default transport: verified TLS, no proxy, no redirects, a size cap."""

    def __init__(self, timeout: float = 8.0, max_bytes: int = MAX_BYTES,
                 user_agent: str = USER_AGENT):
        self.timeout = timeout
        self.max_bytes = max(1024, int(max_bytes))
        self.user_agent = user_agent
        self._opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}), _NoRedirect())

    def __call__(self, method: str, url: str, headers: Mapping[str, str]) -> Response:
        request = urllib.request.Request(url, method=method.upper())
        request.add_header("User-Agent", self.user_agent)
        request.add_header("Accept", "application/rdap+json, application/json;q=0.9")
        for key, value in (headers or {}).items():
            request.add_header(str(key), str(value))
        try:
            with self._opener.open(request, timeout=self.timeout) as reply:
                body = reply.read(self.max_bytes + 1)
                return Response(status=int(reply.status), url=reply.geturl(),
                                headers={str(k).lower(): str(v) for k, v in reply.headers.items()},
                                body=body[: self.max_bytes])
        except urllib.error.HTTPError as exc:
            body = b""
            try:
                body = exc.read(self.max_bytes)
            except OSError:
                pass
            return Response(status=int(exc.code), url=url,
                            headers={str(k).lower(): str(v) for k, v in (exc.headers or {}).items()},
                            body=body[: self.max_bytes])
        except (urllib.error.URLError, OSError, ValueError) as exc:
            raise RdapError(f"the request failed: {getattr(exc, 'reason', exc)}") from None


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect is a refusal here: the registry is asked once, at its own URL."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


Transport = Callable[[str, str, Mapping[str, str]], Response]


class RdapClient:
    """Bounded RDAP lookups behind the IANA bootstrap's own allowlist."""

    def __init__(self, transport: Optional[Transport] = None,
                 clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep,
                 max_bytes: int = MAX_BYTES, max_attempts: int = MAX_ATTEMPTS,
                 services: Optional[Mapping[str, str]] = None):
        self.transport: Transport = transport or HttpTransport(max_bytes=max_bytes)
        self.clock = clock
        self.sleep = sleep
        self.max_bytes = max(1024, int(max_bytes))
        self.max_attempts = max(1, int(max_attempts))
        self._services: Optional[Dict[str, str]] = dict(services) if services else None
        self._last = 0.0
        self.requests: List[Dict[str, str]] = []      # hosts and paths only, no query

    # ── the bootstrap ────────────────────────────────────────────────────────

    def services(self) -> Dict[str, str]:
        """The TLD → base URL map, fetched once and kept in memory."""
        if self._services is not None:
            return self._services
        response = self._once(BOOTSTRAP_URL, dict(BOOTSTRAP_HOSTS))
        if response.status >= 400:
            raise RdapError(f"the IANA bootstrap answered HTTP {response.status}", response.status)
        if len(response.body) > self.max_bytes:
            raise RdapError("the IANA bootstrap is larger than the cap")
        services = bootstrap(response.json())
        if not services:
            raise RdapError("the IANA bootstrap named no https RDAP service")
        self._services = services
        return self._services

    def base_for(self, host: str) -> Tuple[str, str]:
        """``(tld, base url)`` for a host, or :class:`RdapError`."""
        name = str(host or "").strip().strip(".").lower()
        if not name or _is_address(name):
            raise RdapError(f"{host or 'the domain'} is not a registrable name")
        services = self.services()
        labels = name.split(".")
        if len(labels) < 2:
            raise RdapError(f"{name} has no registrable name under a public suffix")
        for index in range(len(labels)):
            candidate = ".".join(labels[index:])
            if candidate in services:
                return candidate, services[candidate]
        raise RdapError(f"the IANA bootstrap names no RDAP service for {labels[-1]}")

    # ── the lookup ───────────────────────────────────────────────────────────

    def lookup(self, host: str) -> Registration:
        """Ask the registry named for the domain; raises :class:`RdapError`."""
        name = str(host or "").strip().strip(".").lower()
        tld, base = self.base_for(name)
        url = f"{base}domain/{name}"
        allowed = registry_hosts(self.services())
        registry_host = check_url(url, allowed)
        response = self._once(url, allowed)
        if response.status == 404:
            return Registration(host=name, source="rdap", base=base,
                                error=f"the {tld} registry has no record for {name}")
        if response.status >= 400:
            raise RdapError(f"{registry_host} answered HTTP {response.status}", response.status)
        if len(response.body) > self.max_bytes:
            raise RdapError(f"{registry_host} returned more than {self.max_bytes} bytes")
        return parse_registration(response.json(), name, base)

    def _once(self, url: str, allowed: Mapping[str, str]) -> Response:
        host = check_url(url, allowed)
        self.requests.append({"host": host, "path": urlsplit(url).path})
        last_error = ""
        for attempt in range(self.max_attempts):
            self._pace()
            try:
                response = self.transport("GET", url, {"Accept": "application/rdap+json"})
            except RdapError:
                raise
            except OSError as exc:
                last_error = f"{type(exc).__name__}: {exc}"
                if attempt + 1 >= self.max_attempts:
                    raise RdapError(f"the request to {host} failed: {last_error}") from None
                self.sleep(BACKOFF[min(attempt, len(BACKOFF) - 1)])
                continue
            if not isinstance(response, Response):
                raise RdapError("the transport returned something other than a response")
            check_url(response.url or url, allowed)       # a redirect cannot leave the registry
            if response.status in RETRY_STATUS and attempt + 1 < self.max_attempts:
                self.sleep(BACKOFF[min(attempt, len(BACKOFF) - 1)])
                last_error = f"HTTP {response.status}"
                continue
            return response
        raise RdapError(f"{host} did not answer after {self.max_attempts} attempts"
                        + (f" ({last_error})" if last_error else ""))

    def _pace(self) -> None:
        last, self._last = self._last, self.clock()
        if last and SPACING - (self._last - last) > 0:
            self.sleep(SPACING - (self._last - last))
            self._last = self.clock()


def registration(host: str, client: Optional[RdapClient] = None,
                 whois: Optional[Callable[..., WhoisResult]] = None,
                 timeout: float = 8.0) -> Registration:
    """RDAP first, WHOIS second, and an honest error when neither answers."""
    name = str(host or "").strip().strip(".").lower()
    rdap = client or RdapClient()
    problem = ""
    try:
        record = rdap.lookup(name)
        if record.ok:
            return record
        problem = record.error or "the registry returned no facts"
    except RdapError as exc:
        problem = exc.reason
    ask = whois or whois_query
    try:
        result = ask(name, timeout=timeout) if _accepts_timeout(ask) else ask(name)
    except OSError as exc:
        return Registration(host=name, source="", error=f"{problem}; WHOIS also failed: {exc}")
    fallback = parse_whois(result, name)
    if fallback.ok:
        return fallback
    return Registration(host=name, source="", error=problem or fallback.error)


def _accepts_timeout(callable_object: Any) -> bool:
    try:
        import inspect
        return "timeout" in inspect.signature(callable_object).parameters
    except (TypeError, ValueError):
        return False


__all__ = ["BOOTSTRAP_HOSTS", "BOOTSTRAP_URL", "HttpTransport", "RdapClient", "RdapError",
           "Registration", "Response", "bootstrap", "check_url", "parse_registration",
           "parse_whois", "registration", "registry_hosts"]
