"""MCP Apps / widget helpers for the os-lab stdio MCP server.

Hosts that speak the MCP Apps extension (SEP-1865 / ChatGPT Apps) render a
``ui://`` HTML resource next to a tool result. This module keeps that surface
stdlib-only: annotations, resource discovery, structured tool payloads, and a
tiny HTML bridge so widgets stay useful when the host has no UI.
"""
from __future__ import annotations

import json
import os
from typing import Any

# MCP Apps resource profile (text/html+mcp) and the ChatGPT Apps alias.
RESOURCE_MIME = "text/html;profile=mcp-app"
RESOURCE_MIME_ALIASES = (RESOURCE_MIME, "text/html+mcp", "text/html")

WIDGET_ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "mcp_widgets")
APP_ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "mcp_apps")
BRIDGE_PATH = os.path.join(WIDGET_ROOT, "_bridge.js")
MCP_KIT_PATH = os.path.join(WIDGET_ROOT, "_kit.js")


def annotations(*, read_only: bool = False, destructive: bool = False,
                idempotent: bool = False, open_world: bool = False) -> dict:
    """Tool annotations hosts use to gate write / destructive calls."""
    return {
        "readOnlyHint": bool(read_only),
        "destructiveHint": bool(destructive),
        "idempotentHint": bool(idempotent),
        "openWorldHint": bool(open_world),
    }


def ui_meta(resource_uri: str) -> dict:
    """Link a tool to a predeclared UI resource (MCP Apps + ChatGPT alias)."""
    return {
        "ui": {"resourceUri": resource_uri},
        "ui/resourceUri": resource_uri,
        "openai/outputTemplate": resource_uri,
    }


def tool(name: str, description: str, input_schema: dict, *,
         read_only: bool = False, destructive: bool = False,
         idempotent: bool = False, open_world: bool = False,
         resource_uri: str | None = None) -> dict:
    """One tools/list entry with annotations and optional UI resource link."""
    entry = {
        "name": name,
        "description": description,
        "inputSchema": input_schema,
        "annotations": annotations(
            read_only=read_only, destructive=destructive,
            idempotent=idempotent, open_world=open_world,
        ),
    }
    if resource_uri:
        entry["_meta"] = ui_meta(resource_uri)
    return entry


def result(value: Any, *, resource_uri: str | None = None, extra_content: list | None = None) -> dict:
    """Text fallback for every client plus structuredContent for UI hosts."""
    content = [{"type": "text", "text": json.dumps(value)}]
    if extra_content:
        content.extend(extra_content)
    payload = {
        "content": content,
        "structuredContent": value if isinstance(value, dict) else {"value": value},
    }
    if resource_uri:
        payload["_meta"] = ui_meta(resource_uri)
    return payload


def _inject_bridge(html: str) -> str:
    """Replace the ``<!-- MCP_BRIDGE -->`` marker with the shared host bridge."""
    if "<!-- MCP_BRIDGE -->" not in html:
        return html
    try:
        with open(BRIDGE_PATH, encoding="utf-8") as handle:
            bridge = handle.read()
    except OSError:
        bridge = "/* mcp bridge missing */"
    return html.replace("<!-- MCP_BRIDGE -->", "<script>\n{0}\n</script>".format(bridge), 1)


def _inject_kit(html: str) -> str:
    """Replace the kit marker with the shared widget helpers (any lab).

    The Web Sec widgets ask with the older ``<!-- WEBSEC_KIT -->`` marker; every
    other widget uses ``<!-- MCP_KIT -->``. Both inject the same shared file.
    """
    markers = [marker for marker in ("<!-- WEBSEC_KIT -->", "<!-- MCP_KIT -->") if marker in html]
    if not markers:
        return html
    try:
        with open(MCP_KIT_PATH, encoding="utf-8") as handle:
            kit = handle.read()
    except OSError:
        kit = "/* widget kit missing */"
    for marker in markers:
        html = html.replace(marker, "<script>\n{0}\n</script>".format(kit), 1)
    return html


def _walk_html(root: str, uri_prefix: str) -> list[dict]:
    resources = []
    if not os.path.isdir(root):
        return resources
    for dirpath, _dirnames, filenames in os.walk(root):
        for name in sorted(filenames):
            if not name.endswith(".html"):
                continue
            rel = os.path.relpath(os.path.join(dirpath, name), root).replace(os.sep, "/")
            uri = "{0}/{1}".format(uri_prefix.rstrip("/"), rel)
            title = name[:-5].replace("-", " ").replace("_", " ").title()
            resources.append({
                "uri": uri,
                "name": title,
                "description": "os-lab MCP UI: {0}".format(rel),
                "mimeType": RESOURCE_MIME,
            })
    return resources


_UI_SECTIONS = (
    ("cleanup", "widgets", WIDGET_ROOT),
    ("cleanup", "apps", APP_ROOT),
    ("websec", "widgets", WIDGET_ROOT),
    ("websec", "apps", APP_ROOT),
    ("macos", "widgets", WIDGET_ROOT),
    ("macos", "apps", APP_ROOT),
    ("android", "widgets", WIDGET_ROOT),
    ("android", "apps", APP_ROOT),
    ("ios", "widgets", WIDGET_ROOT),
    ("ios", "apps", APP_ROOT),
    ("web", "widgets", WIDGET_ROOT),
    ("web", "apps", APP_ROOT),
    ("source", "widgets", WIDGET_ROOT),
    ("source", "apps", APP_ROOT),
    ("linux", "widgets", WIDGET_ROOT),
    ("linux", "apps", APP_ROOT),
    ("windows", "widgets", WIDGET_ROOT),
    ("firewall", "widgets", WIDGET_ROOT),
    ("firewall", "apps", APP_ROOT),
    ("winapps", "widgets", WIDGET_ROOT),
    ("plugin", "widgets", WIDGET_ROOT),
    ("codex-plugin", "widgets", WIDGET_ROOT),
    ("cursor-plugin", "widgets", WIDGET_ROOT),
    ("zcode-plugin", "widgets", WIDGET_ROOT),
    ("grok-plugin", "widgets", WIDGET_ROOT),
)


def list_resources() -> list[dict]:
    """Every predeclared widget and app HTML resource."""
    resources = []
    for section, kind, base in _UI_SECTIONS:
        resources.extend(_walk_html(os.path.join(base, section),
                                    "ui://os-lab/{0}/{1}".format(section, kind)))
    return resources


def _path_for_uri(uri: str) -> str | None:
    prefixes = []
    for section, kind, base in _UI_SECTIONS:
        prefixes.append(("ui://os-lab/{0}/{1}/".format(section, kind), os.path.join(base, section)))
    for prefix, root in prefixes:
        if not uri.startswith(prefix):
            continue
        rel = uri[len(prefix):]
        if not rel or ".." in rel.split("/") or rel.startswith("/"):
            return None
        path = os.path.realpath(os.path.join(root, *rel.split("/")))
        root_real = os.path.realpath(root)
        if path == root_real or path.startswith(root_real + os.sep):
            return path if os.path.isfile(path) else None
    return None


def read_resource(uri: str) -> dict:
    """Return one UI resource contents block, or raise KeyError."""
    path = _path_for_uri(uri)
    if path is None:
        raise KeyError(uri)
    with open(path, encoding="utf-8") as handle:
        text = _inject_kit(_inject_bridge(handle.read()))
    return {
        "contents": [{
            "uri": uri,
            "mimeType": RESOURCE_MIME,
            "text": text,
            "_meta": {"ui": {"csp": {"resourceDomains": [], "connectDomains": [], "frameDomains": []}}},
        }]
    }


# Cleanup Lab resource URIs used by tools and apps.
CLEANUP_WIDGET = {
    "status": "ui://os-lab/cleanup/widgets/status.html",
    "volumes": "ui://os-lab/cleanup/widgets/volumes.html",
    "catalog": "ui://os-lab/cleanup/widgets/catalog.html",
    "monitor": "ui://os-lab/cleanup/widgets/monitor.html",
    "permissions": "ui://os-lab/cleanup/widgets/permissions.html",
    "bookmarks": "ui://os-lab/cleanup/widgets/bookmarks.html",
    "history": "ui://os-lab/cleanup/widgets/history.html",
    "widget": "ui://os-lab/cleanup/widgets/widget.html",
    "preferences": "ui://os-lab/cleanup/widgets/preferences.html",
    "suggest": "ui://os-lab/cleanup/widgets/suggest.html",
    "review": "ui://os-lab/cleanup/widgets/review.html",
    "job": "ui://os-lab/cleanup/widgets/job.html",
}
CLEANUP_APP = {
    "overview": "ui://os-lab/cleanup/apps/overview.html",
    "review": "ui://os-lab/cleanup/apps/review.html",
    "settings": "ui://os-lab/cleanup/apps/settings.html",
}
WEBSEC_WIDGET = {
    "status": "ui://os-lab/websec/widgets/status.html",
    "setup": "ui://os-lab/websec/widgets/setup.html",
    "catalogue": "ui://os-lab/websec/widgets/catalogue.html",
    "guides": "ui://os-lab/websec/widgets/guides.html",
    "preferences": "ui://os-lab/websec/widgets/preferences.html",
    "review": "ui://os-lab/websec/widgets/review.html",
    "job": "ui://os-lab/websec/widgets/job.html",
    "report": "ui://os-lab/websec/widgets/report.html",
    "reports": "ui://os-lab/websec/widgets/reports.html",
    "compare": "ui://os-lab/websec/widgets/compare.html",
    "history": "ui://os-lab/websec/widgets/history.html",
    "stats": "ui://os-lab/websec/widgets/stats.html",
    "bulk": "ui://os-lab/websec/widgets/bulk.html",
    "monitor": "ui://os-lab/websec/widgets/monitor.html",
}
WEBSEC_APP = {
    "workbench": "ui://os-lab/websec/apps/workbench.html",
    "scan": "ui://os-lab/websec/apps/scan.html",
    "reports": "ui://os-lab/websec/apps/reports.html",
    "history": "ui://os-lab/websec/apps/history.html",
    "monitor": "ui://os-lab/websec/apps/monitor.html",
    "setup": "ui://os-lab/websec/apps/setup.html",
}
MACOS_WIDGET = {
    "apps": "ui://os-lab/macos/widgets/apps.html",
    "control": "ui://os-lab/macos/widgets/control.html",
}
MACOS_APP = {
    "overview": "ui://os-lab/macos/apps/overview.html",
}
ANDROID_WIDGET = {
    "status": "ui://os-lab/android/widgets/status.html",
    "frida": "ui://os-lab/android/widgets/frida.html",
    "plan": "ui://os-lab/android/widgets/plan.html",
    "jobs": "ui://os-lab/android/widgets/jobs.html",
}
IOS_WIDGET = {
    "status": "ui://os-lab/ios/widgets/status.html",
    "devices": "ui://os-lab/ios/widgets/devices.html",
    "simulator": "ui://os-lab/ios/widgets/simulator.html",
    "resources": "ui://os-lab/ios/widgets/resources.html",
    "screenshot": "ui://os-lab/ios/widgets/screenshot.html",
}
WEB_WIDGET = {
    "status": "ui://os-lab/web/widgets/status.html",
    "windows": "ui://os-lab/web/widgets/windows.html",
    "engine": "ui://os-lab/web/widgets/engine.html",
    "injections": "ui://os-lab/web/widgets/injections.html",
    "profiles": "ui://os-lab/web/widgets/profiles.html",
    "open": "ui://os-lab/web/widgets/open.html",
    "close": "ui://os-lab/web/widgets/close.html",
    "navigate": "ui://os-lab/web/widgets/navigate.html",
    "click": "ui://os-lab/web/widgets/click.html",
    "eval": "ui://os-lab/web/widgets/eval.html",
    "cookies": "ui://os-lab/web/widgets/cookies.html",
    "storage": "ui://os-lab/web/widgets/storage.html",
    "events": "ui://os-lab/web/widgets/events.html",
    "shot": "ui://os-lab/web/widgets/screenshot.html",
}
SOURCE_WIDGET = {
    "status": "ui://os-lab/source/widgets/status.html",
    "candidates": "ui://os-lab/source/widgets/candidates.html",
    "plan": "ui://os-lab/source/widgets/plan.html",
    "analyzer": "ui://os-lab/source/widgets/analyzer.html",
}
LINUX_WIDGET = {
    "status": "ui://os-lab/linux/widgets/status.html",
    "doctor": "ui://os-lab/linux/widgets/doctor.html",
    "jobs": "ui://os-lab/linux/widgets/jobs.html",
}
WINDOWS_WIDGET = {
    "status": "ui://os-lab/windows/widgets/status.html",
    "doctor": "ui://os-lab/windows/widgets/doctor.html",
    "plan": "ui://os-lab/windows/widgets/plan.html",
    "jobs": "ui://os-lab/windows/widgets/jobs.html",
}
FIREWALL_WIDGET = {
    "status": "ui://os-lab/firewall/widgets/status.html",
    "catalog": "ui://os-lab/firewall/widgets/catalog.html",
    "company": "ui://os-lab/firewall/widgets/company.html",
    "guides": "ui://os-lab/firewall/widgets/guides.html",
    "devices": "ui://os-lab/firewall/widgets/devices.html",
    "device": "ui://os-lab/firewall/widgets/device.html",
    "products": "ui://os-lab/firewall/widgets/products.html",
    "compare": "ui://os-lab/firewall/widgets/compare.html",
    "recommend": "ui://os-lab/firewall/widgets/recommend.html",
}
WINAPPS_WIDGET = {
    "apps": "ui://os-lab/winapps/widgets/apps.html",
    "screenshot": "ui://os-lab/winapps/widgets/screenshot.html",
    "doctor": "ui://os-lab/winapps/widgets/doctor.html",
    "capabilities": "ui://os-lab/winapps/widgets/capabilities.html",
    "audit": "ui://os-lab/winapps/widgets/audit.html",
}
PLUGIN_WIDGET = {
    "status": "ui://os-lab/plugin/widgets/status.html",
}
CODEX_PLUGIN_WIDGET = {
    "status": "ui://os-lab/codex-plugin/widgets/status.html",
}
HOST_PLUGIN_WIDGET = {
    "cursor": {"status": "ui://os-lab/cursor-plugin/widgets/status.html"},
    "zcode": {"status": "ui://os-lab/zcode-plugin/widgets/status.html"},
    "grok": {"status": "ui://os-lab/grok-plugin/widgets/status.html"},
}
LAB_APP = {
    "android": "ui://os-lab/android/apps/overview.html",
    "ios": "ui://os-lab/ios/apps/overview.html",
    "web": "ui://os-lab/web/apps/overview.html",
    "source": "ui://os-lab/source/apps/overview.html",
    "linux": "ui://os-lab/linux/apps/overview.html",
    "firewall": "ui://os-lab/firewall/apps/overview.html",
}
