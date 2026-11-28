"""The stack inventory: one component schema for the portfolio and the CVE Lab.

A portfolio domain keeps what a scan *detected* apart from what its owner
*declared* (a database, a runtime, a plugin the site never reveals). Both layers
use the record below, so the CVE Lab matches either one with the same code and a
correction is never overwritten by the next scan.

The record is deliberately small and flat::

    {"product": "nginx", "name": "Nginx", "vendor": "nginx", "version": "1.24.0",
     "kind": "server", "source": "web_technologies", "evidence": "server: nginx/1.24.0",
     "at": "2026-12-01T10:00:00Z", "cpe": "", "purl": ""}

``product`` is the stable identity (a lower-case slug); ``name`` is what the
source called it. ``cpe`` and ``purl`` are optional and belong to declared
components: they are how an owner states which upstream package a component is.
``source`` names the scan module for detected components and is always
``declared`` for declared ones.

Everything here is pure: :func:`from_report` reads a finished scan document and
never opens a socket.
"""
from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

#: Component kinds. ``analytics``, ``monitoring`` and ``support`` carry no CVE
#: weight of their own, but dropping them would make the inventory lie about
#: what a site loads.
KINDS = ("server", "framework", "cms", "language", "runtime", "cdn", "hosting",
         "database", "library", "analytics", "monitoring", "support", "os", "service")

#: Where a detected component came from. ``declared`` is the owner's layer.
SOURCES = ("web_technologies", "js_library_vulns", "headers", "banner", "declared")

DETECTED_SOURCES = tuple(source for source in SOURCES if source != "declared")

MAX_COMPONENTS = 100          # per domain and layer; a scan never yields more
MAX_VERSION = 64
MAX_EVIDENCE = 200
MAX_PRODUCT = 64

_SLUG = re.compile(r"^[a-z0-9][a-z0-9._+-]{0,63}$")
_VERSION = re.compile(r"^[0-9A-Za-z][0-9A-Za-z.+:~_-]{0,63}$")
_CPE23 = re.compile(r"^cpe:2\.3:[aho\*]:[^:\s]+:[^:\s]+(:[^:\s]*(?<!\\))*$")
_PURL = re.compile(r"^pkg:[a-z][a-z0-9.+-]{0,15}/[A-Za-z0-9._~%+-]+"
                   r"(/[A-Za-z0-9._~%+-]+)*(@[A-Za-z0-9._~%+:+-]+)?(\?[^#\s]+)?(#\S+)?$")
_BANNER = re.compile(r"([A-Za-z][A-Za-z0-9._+-]{0,40})/(\d+(?:\.\d+){0,3}(?:[-+~][0-9A-Za-z.]+)?)")

#: product slug -> (display name, vendor slug, kind). The vendor is what a CPE
#: usually names, so matching can try ``vendor:product`` first.
PRODUCTS: Dict[str, Tuple[str, str, str]] = {
    "nginx": ("Nginx", "nginx", "server"),
    "apache_httpd": ("Apache HTTP Server", "apache", "server"),
    "microsoft_iis": ("Microsoft IIS", "microsoft", "server"),
    "caddy": ("Caddy", "caddyserver", "server"),
    "php": ("PHP", "php", "language"),
    "asp.net": ("ASP.NET", "microsoft", "framework"),
    "express": ("Express", "expressjs", "framework"),
    "next.js": ("Next.js", "vercel", "framework"),
    "nuxt": ("Nuxt", "nuxt", "framework"),
    "react": ("React", "facebook", "framework"),
    "vue": ("Vue", "vuejs", "framework"),
    "svelte": ("Svelte", "svelte", "framework"),
    "angular": ("Angular", "google", "framework"),
    "angularjs": ("AngularJS", "angularjs", "framework"),
    "wordpress": ("WordPress", "wordpress", "cms"),
    "drupal": ("Drupal", "drupal", "cms"),
    "joomla": ("Joomla", "joomla", "cms"),
    "magento": ("Magento", "magento", "cms"),
    "shopify": ("Shopify", "shopify", "cms"),
    "ghost": ("Ghost", "ghost", "cms"),
    "wix": ("Wix", "wix", "cms"),
    "squarespace": ("Squarespace", "squarespace", "cms"),
    "hugo": ("Hugo", "gohugo", "cms"),
    "jekyll": ("Jekyll", "jekyll", "cms"),
    "gatsby": ("Gatsby", "gatsbyjs", "cms"),
    "jquery": ("jQuery", "jquery", "library"),
    "bootstrap": ("Bootstrap", "getbootstrap", "library"),
    "lodash": ("Lodash", "lodash", "library"),
    "moment": ("Moment.js", "momentjs", "library"),
    "axios": ("Axios", "axios", "library"),
    "cloudflare": ("Cloudflare", "cloudflare", "cdn"),
    "akamai": ("Akamai", "akamai", "cdn"),
    "fastly": ("Fastly", "fastly", "cdn"),
    "vercel": ("Vercel", "vercel", "cdn"),
    "aws_cloudfront": ("AWS CloudFront", "amazon", "cdn"),
    "aws_s3": ("Amazon S3", "amazon", "hosting"),
    "googletagmanager": ("Google Tag Manager", "google", "analytics"),
    "google_analytics": ("Google Analytics", "google", "analytics"),
    "segment": ("Segment", "twilio", "analytics"),
    "hotjar": ("Hotjar", "hotjar", "analytics"),
    "plausible": ("Plausible", "plausible", "analytics"),
    "sentry": ("Sentry", "sentry", "monitoring"),
    "intercom": ("Intercom", "intercom", "support"),
}

#: The names a scan uses. Keys are lower-cased display names.
_ALIASES: Dict[str, str] = {name.lower(): slug for slug, (name, _, _) in PRODUCTS.items()}
_ALIASES.update({
    "apache": "apache_httpd", "httpd": "apache_httpd",
    "microsoft-iis": "microsoft_iis", "iis": "microsoft_iis",
    "asp.net core": "asp.net",
    "nextjs": "next.js", "next": "next.js",
    "moment.js": "moment", "momentjs": "moment",
    "amazon s3": "aws_s3", "aws s3": "aws_s3", "s3": "aws_s3",
    "amazon cloudfront": "aws_cloudfront", "aws cloudfront": "aws_cloudfront",
    "google tag manager": "googletagmanager", "gtm": "googletagmanager",
    "google analytics": "google_analytics", "ga": "google_analytics",
    "angular.js": "angularjs",
})

#: A scan module's ``kind`` -> our kind. Anything unknown becomes ``service``.
_KIND_MAP = {
    "server": "server", "framework": "framework", "cms": "cms", "language": "language",
    "runtime": "runtime", "cdn": "cdn", "hosting": "hosting", "database": "database",
    "library": "library", "analytics": "analytics", "monitoring": "monitoring",
    "support": "support", "os": "os", "service": "service",
}


class InventoryError(ValueError):
    """A component the schema refused; the message says which field and why."""


def slugify(text: str) -> str:
    """A product slug from a display name: lower case, dots kept, everything else folded."""
    value = re.sub(r"[^a-z0-9._+-]+", "-", str(text or "").strip().lower()).strip("-._+")
    value = re.sub(r"-{2,}", "-", value)
    return value[:MAX_PRODUCT] or "unknown"


def product_for(name: str) -> Tuple[str, str, str]:
    """``(product, vendor, kind)`` for a display name, mapping known products to their slug."""
    text = " ".join(str(name or "").split())
    known = _ALIASES.get(text.lower())
    if known:
        display, vendor, kind = PRODUCTS[known]
        return known, vendor, kind
    return slugify(text), "", "service"


def clean_version(value: Any) -> str:
    """A bounded version string, or ``""``. Refuses spaces and comparison operators."""
    text = str(value or "").strip()
    if not text:
        return ""
    if len(text) > MAX_VERSION or not _VERSION.match(text):
        raise InventoryError(f"version {text[:40]!r} is not a plain version such as 1.24.0")
    return text


def clean_cpe(value: Any) -> str:
    """A CPE 2.3 name, or ``""``. A CPE 2.2 URI is refused with a pointer."""
    text = str(value or "").strip()
    if not text:
        return ""
    if text.lower().startswith("cpe:/"):
        raise InventoryError("use CPE 2.3 (cpe:2.3:a:vendor:product:version:...)")
    if len(text) > 300 or not _CPE23.match(text):
        raise InventoryError("a CPE must look like cpe:2.3:a:vendor:product:version:*:*:*:*:*:*:*")
    return text


def clean_purl(value: Any) -> str:
    """A package URL (``pkg:type/name@version``), or ``""``."""
    text = str(value or "").strip()
    if not text:
        return ""
    if len(text) > 300 or not _PURL.match(text):
        raise InventoryError("a purl must look like pkg:npm/lodash@4.17.20")
    return text


def split_cpe(cpe: str) -> Dict[str, str]:
    """The 2.3 attributes as a mapping (escaped ``\\:`` and ``\\-`` stay inside a value)."""
    text = str(cpe or "").strip()
    if not text.startswith("cpe:2.3:"):
        return {}
    body = text[len("cpe:2.3:"):]
    parts: List[str] = []
    current: List[str] = []
    escaped = False
    for character in body:
        if escaped:
            current.append(character)
            escaped = False
        elif character == "\\":
            escaped = True
        elif character == ":":
            parts.append("".join(current))
            current = []
        else:
            current.append(character)
    parts.append("".join(current))
    names = ("part", "vendor", "product", "version", "update", "edition", "language",
             "sw_edition", "target_sw", "target_hw", "other")
    return {name: (parts[index] if index < len(parts) else "") for index, name in enumerate(names)}


def split_purl(purl: str) -> Dict[str, str]:
    """``{"type", "namespace", "name", "version", "qualifiers"}`` from a purl, or ``{}``."""
    text = str(purl or "").strip()
    if not text.startswith("pkg:"):
        return {}
    body = text[4:].split("#", 1)[0]
    body, _, qualifiers = body.partition("?")
    path, _, version = body.partition("@")
    segments = [part for part in path.split("/") if part]
    if not segments:
        return {}
    return {
        "type": segments[0].lower(),
        "namespace": "/".join(segments[1:-1]),
        "name": segments[-1],
        "version": version,
        "qualifiers": qualifiers,
    }


def validate_component(raw: Mapping[str, Any], layer: str = "detected") -> Dict[str, str]:
    """One component record, normalised and bounded.

    ``layer`` is ``detected`` or ``declared``; a declared component is the only
    one that may carry a CPE or purl, and a detected one must name the scan
    module it came from.
    """
    if layer not in ("detected", "declared"):
        raise InventoryError("layer must be detected or declared")
    if not isinstance(raw, Mapping):
        raise InventoryError("a component must be an object")
    known = {"product", "name", "vendor", "version", "kind", "source", "evidence", "at", "cpe", "purl"}
    unknown = sorted(set(raw) - known)
    if unknown:
        raise InventoryError(f"unknown field(s): {', '.join(unknown)}")

    display = " ".join(str(raw.get("name") or "").split())[:MAX_PRODUCT]
    product = str(raw.get("product") or "").strip().lower()
    if not product and display:
        product, default_vendor, default_kind = product_for(display)
    else:
        default_vendor, default_kind = ("", "service")
    if not product:
        raise InventoryError("a component needs a product name")
    if not _SLUG.match(product):
        raise InventoryError(f"product {product[:40]!r} must be a lower-case slug")
    if product in PRODUCTS:
        known_name, known_vendor, known_kind = PRODUCTS[product]
        display = display or known_name
        default_vendor, default_kind = known_vendor, known_kind

    kind = str(raw.get("kind") or default_kind).strip().lower()
    if kind not in KINDS:
        raise InventoryError(f"kind must be one of {', '.join(KINDS)}")
    source = str(raw.get("source") or ("declared" if layer == "declared" else "headers")).strip().lower()
    if source not in SOURCES:
        raise InventoryError(f"source must be one of {', '.join(SOURCES)}")
    if layer == "declared" and source != "declared":
        raise InventoryError("a declared component has source declared")
    if layer == "detected" and source == "declared":
        raise InventoryError("a detected component cannot claim the declared source")

    version = clean_version(raw.get("version"))
    cpe = clean_cpe(raw.get("cpe"))
    purl = clean_purl(raw.get("purl"))
    if layer == "declared" and not version and not cpe and not purl:
        raise InventoryError("a declared component needs a version, a CPE or a purl")
    if layer == "detected" and (cpe or purl):
        raise InventoryError("CPE and purl belong to declared components")
    return {
        "product": product,
        "name": display or product,
        "vendor": str(raw.get("vendor") or default_vendor).strip().lower()[:64],
        "version": version,
        "kind": kind,
        "source": source,
        "evidence": " ".join(str(raw.get("evidence") or "").split())[:MAX_EVIDENCE],
        "at": str(raw.get("at") or "").strip()[:40],
        "cpe": cpe,
        "purl": purl,
    }


def component_key(entry: Mapping[str, Any]) -> Tuple[str, str, str]:
    """The identity used for de-duplication: product, version and kind."""
    return (str(entry.get("product") or ""), str(entry.get("version") or ""),
            str(entry.get("kind") or ""))


def merge(items: Iterable[Mapping[str, Any]], layer: str = "detected",
          limit: int = MAX_COMPONENTS) -> List[Dict[str, str]]:
    """Validated components, de-duplicated by :func:`component_key`, newest evidence wins.

    The first occurrence keeps its position; a later one with longer evidence
    replaces it, so a banner beats a bare name. The list stays bounded and
    ordered, which keeps the store diffable and the match output stable.
    """
    merged: Dict[Tuple[str, str, str], Dict[str, str]] = {}
    for raw in items:
        entry = validate_component(raw, layer)
        key = component_key(entry)
        current = merged.get(key)
        if current is None or len(entry["evidence"]) > len(current["evidence"]):
            merged[key] = entry
    return list(merged.values())[:limit]


# ── from a finished scan ─────────────────────────────────────────────────────

def _banner_components(text: str, source: str, at: str) -> List[Dict[str, str]]:
    """``nginx/1.24.0`` and ``PHP/8.2.1`` pairs from a banner or header value."""
    found: List[Dict[str, str]] = []
    for match in _BANNER.finditer(text or ""):
        name = match.group(1).strip("._+-")
        version = match.group(2)
        if name.lower() in ("http", "https", "tls", "ssl"):
            continue
        product, vendor, kind = product_for(name)
        found.append({"product": product, "name": name, "vendor": vendor, "version": version,
                      "kind": kind, "source": source, "evidence": text[:MAX_EVIDENCE], "at": at})
    return found


def _web_technologies(data: Mapping[str, Any], at: str) -> List[Dict[str, str]]:
    found: List[Dict[str, str]] = []
    for entry in data.get("entries") or []:
        if not isinstance(entry, Mapping):
            continue
        name = str(entry.get("name") or "").strip()
        if not name:
            continue
        product, vendor, kind = product_for(name)
        kind = _KIND_MAP.get(str(entry.get("kind") or "").lower(), kind)
        evidence = str(entry.get("evidence") or "")
        version = ""
        match = _BANNER.search(evidence)
        if match and match.group(1).lower().replace("-", " ") in name.lower().replace("-", " "):
            version = match.group(2)
        found.append({"product": product, "name": name, "vendor": vendor, "version": version,
                      "kind": kind, "source": "web_technologies", "evidence": evidence, "at": at})
    found += _banner_components(str(data.get("server") or ""), "headers", at)
    found += _banner_components(str(data.get("powered_by") or ""), "headers", at)
    generator = str(data.get("generator") or "")
    if generator:
        product, vendor, _ = product_for(generator.split("(")[0])
        found.append({"product": product, "name": generator.split("(")[0].strip(),
                      "vendor": vendor, "version": "", "kind": "cms",
                      "source": "web_technologies", "evidence": f"meta generator: {generator}", "at": at})
    # An entry already names the product; a banner that says the same thing adds
    # no provenance, so the module that listed it keeps the credit.
    named = {(entry["product"], entry["version"]) for entry in found
             if entry["source"] == "web_technologies"}
    return [entry for entry in found
            if entry["source"] != "headers" or (entry["product"], entry["version"]) not in named]


def from_report(document: Mapping[str, Any], at: str = "") -> List[Dict[str, str]]:
    """The detected components of one scan document.

    Reads only the two modules that describe the stack and only their ``ok``
    outcomes; a module that errored or was skipped says nothing about the site,
    so it must not enter the inventory. The result is de-duplicated and bounded.
    """
    stamp = at or str(document.get("generated_at") or "")
    found: List[Dict[str, str]] = []
    for outcome in document.get("modules") or []:
        if not isinstance(outcome, Mapping) or outcome.get("status") != "ok":
            continue
        data = outcome.get("data")
        if not isinstance(data, Mapping):
            continue
        module = str(outcome.get("id") or "")
        if module == "web_technologies":
            found += _web_technologies(data, stamp)
        elif module == "js_library_vulns":
            for entry in data.get("libraries") or []:
                if not isinstance(entry, Mapping) or not entry.get("library"):
                    continue
                name = str(entry["library"])
                product, vendor, kind = product_for(name)
                found.append({"product": product, "name": name, "vendor": vendor,
                              "version": str(entry.get("version") or ""), "kind": kind,
                              "source": "js_library_vulns",
                              "evidence": f"{name} {entry.get('version') or ''}".strip(), "at": stamp})
    return merge(found, "detected")


__all__ = ["DETECTED_SOURCES", "InventoryError", "KINDS", "MAX_COMPONENTS", "PRODUCTS", "SOURCES",
           "clean_cpe", "clean_purl", "clean_version", "component_key", "from_report", "merge",
           "product_for", "slugify", "split_cpe", "split_purl", "validate_component"]
