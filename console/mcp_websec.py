"""Web Sec Lab tools for the os-lab MCP server.

Everything the workbench can do is a tool here, on the same console API, engine and
scope guard, so an agent and a person get identical behaviour (the pattern is
``mcp_cleanup.py``):

* read-only: status, catalogue, guides, preferences, history, reports, one report,
  compare, job;
* review: ``websec_review`` normalizes the target, asks the scope guard and lists
  the checks a scan would run. It never touches the target;
* ``websec_scan`` runs a scope-checked scan as a console job. Intrusive checks need
  ``active: true`` *and* ``confirm: true`` (the workbench's confirmation dialog);
  a passive scan, like the workbench's one-click Scan, needs neither;
* ``websec_bulk`` validates up to 20 targets, passive only; ``websec_scan_cancel``
  stops a job; ``websec_preferences_save`` stores the workbench choices;
* the monitor: ``websec_monitor`` (read-only), ``websec_monitor_config`` and
  ``websec_monitor_run`` (always passive, scope-checked).

There is no raw command, path or URL argument: targets are host names the console
validates, reports are names it validates, and every network call still goes
through the scope guard. Long work waits up to ``timeoutSeconds`` (default 60,
max 300) and otherwise returns the job id for ``websec_job``.
"""
from __future__ import annotations

import json
import time

import mcp_ui
import oslab
import websec_api

MAX_WAIT = 300
DEFAULT_WAIT = 60
TOP_FINDINGS = 25
MAX_REPORT_CHARS = 200_000


def _obj(properties=None, required=None):
    schema = {"type": "object", "properties": properties or {}, "additionalProperties": False}
    if required:
        schema["required"] = required
    return schema


WAIT = {"timeoutSeconds": {"type": "integer", "minimum": 1, "maximum": MAX_WAIT, "default": DEFAULT_WAIT,
                           "description": "How long to wait for the job before returning its id"}}
TARGET = {"type": "string", "description": "A host name or address listed in the declared scope (scope.json)"}
REPORT = {"type": "string", "description": "A stored report name from websec_reports, such as 20261124T000000Z-95.json"}
SCAN = {
    "target": TARGET,
    "preset": {"enum": ["quick", "standard", "full"], "default": "standard"},
    "scheme": {"enum": ["http", "https"], "default": "https"},
    "modules": {"type": "array", "items": {"type": "string"}, "maxItems": 40,
                "description": "Check ids from websec_catalogue; replaces the preset when given"},
    "active": {"type": "boolean", "default": False,
               "description": "Include the intrusive checks; needs written authorization and confirm: true"},
    "cveLookup": {"type": "boolean", "default": False,
                  "description": "Also look up the detected technologies in the CVE catalogue (NVD)"},
    "timeout": {"type": "number", "minimum": 1, "maximum": 30,
                "description": "Seconds per network request; the engine default is 6"},
    "deadline": {"type": "number", "minimum": 10, "maximum": 600,
                 "description": "Whole-scan budget in seconds; the engine default is 60"},
}
COVER = {"type": "object", "additionalProperties": False,
         "description": "Report cover: client, author and title, each one line of at most 120 characters",
         "properties": {"client": {"type": "string"}, "author": {"type": "string"},
                        "title": {"type": "string"}}}
GATE = {"enum": ["none", "info", "low", "medium", "high", "critical"], "default": "none",
        "description": "Report findings at or above this severity as a failed gate"}

W = mcp_ui.WEBSEC_WIDGET
A = mcp_ui.WEBSEC_APP

TOOLS = [
    {"name": "websec_status", "description": "Web Sec Lab readiness: ready / needs-setup / unavailable, requirements, reasons, notes, scope summary and storage. Read-only.", "inputSchema": _obj(),
     "_meta": mcp_ui.ui_meta(W["status"])},
    {"name": "websec_doctor", "description": "Required and optional checks: Python, the engine, storage writability, the declared scope, the catalogue, plugins and the resolvers in use. Read-only.", "inputSchema": _obj(),
     "_meta": mcp_ui.ui_meta(W["setup"])},
    {"name": "websec_setup", "description": "Create the private Web Sec Lab storage tree when it is missing. Downloads nothing, touches no target and changes no scope; idempotent.", "inputSchema": _obj(),
     "_meta": mcp_ui.ui_meta(W["setup"])},
    {"name": "websec_plugins", "description": "Loaded plugins and every plugin load error. Read-only.", "inputSchema": _obj(),
     "_meta": mcp_ui.ui_meta(W["setup"])},
    {"name": "websec_scope", "description": "The declared test scope: path, name, authorization statements, expiry and the listed hosts, apps, devices and folders. Read-only: no MCP tool can add to or edit the scope; a person does that in the dashboard.", "inputSchema": _obj(),
     "_meta": mcp_ui.ui_meta(W["setup"])},
    {"name": "websec_catalogue", "description": "Every registered check: id, label, group, weight, whether it is intrusive (active), its upstream module and its SecOps guide id. Read-only.", "inputSchema": _obj(),
     "_meta": mcp_ui.ui_meta(W["catalogue"])},
    {"name": "websec_guides", "description": "The SecOps guides: short defensive how-tos, the check ids each one explains, and the reference tables. Read-only.", "inputSchema": _obj(),
     "_meta": mcp_ui.ui_meta(W["guides"])},
    {"name": "websec_preferences", "description": "The saved workbench choices (last target, preset, protocol, check selection, pacing, bulk preset). Intrusive mode is never saved. Read-only.", "inputSchema": _obj(),
     "_meta": mcp_ui.ui_meta(W["preferences"])},
    {"name": "websec_review", "description": "The review step: normalizes the target, asks the scope guard and lists every check a scan would run (intrusive ones held back unless active). Sends nothing to the target. Show it to the user, then call websec_scan.", "inputSchema": _obj(dict(SCAN), ["target"]),
     "_meta": mcp_ui.ui_meta(W["review"])},
    {"name": "websec_scan", "description": "Run a scope-checked scan as a job and return its graded summary. A passive scan needs no confirmation; active: true runs the intrusive checks and requires confirm: true after the user approved them with written authorization. baseline compares the new run with a stored one and failOn reports a severity gate.", "inputSchema": _obj({**SCAN, "confirm": {"type": "boolean"}, "baseline": REPORT, "failOn": GATE, **WAIT}, ["target"]),
     "_meta": mcp_ui.ui_meta(W["job"])},
    {"name": "websec_job", "description": "Poll one scan or bulk job by id; a running scan reports per-check progress, a finished one its graded summary. Read-only.", "inputSchema": _obj({"jobId": {"type": "string"}}, ["jobId"]),
     "_meta": mcp_ui.ui_meta(W["job"])},
    {"name": "websec_scan_cancel", "description": "Stop a running scan or bulk job. Its process tree is stopped (taskkill on Windows, the process group elsewhere).", "inputSchema": _obj({"jobId": {"type": "string"}}, ["jobId"]),
     "_meta": mcp_ui.ui_meta(W["job"])},
    {"name": "websec_report", "description": "One stored report rendered as markdown (default), json, sarif, text, html, pdf or docx, with optional cover fields. The result also carries a bounded document (grade, modules, findings, guides) for the report view. Read-only.", "inputSchema": _obj({"target": TARGET, "name": REPORT, "format": {"enum": ["markdown", "json", "sarif", "text", "html", "pdf", "docx"], "default": "markdown"}, "cover": COVER}, ["target", "name"]),
     "_meta": mcp_ui.ui_meta(W["report"])},
    {"name": "websec_reports", "description": "Stored report names for one target, newest first. Read-only.", "inputSchema": _obj({"target": TARGET}, ["target"]),
     "_meta": mcp_ui.ui_meta(W["reports"])},
    {"name": "websec_compare", "description": "What changed between two stored runs of one target: grade and score delta, new and resolved findings, check status changes. Defaults to the latest two runs. Read-only.", "inputSchema": _obj({"target": TARGET, "old": REPORT, "new": REPORT}, ["target"]),
     "_meta": mcp_ui.ui_meta(W["compare"])},
    {"name": "websec_history", "description": "Recent scans, newest first: target, time, grade, score, finding counts, favourite flag and the stored report name. Read-only.", "inputSchema": _obj({"target": TARGET, "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 20}}),
     "_meta": mcp_ui.ui_meta(W["history"])},
    {"name": "websec_stats", "description": "Totals over every stored run: targets, runs, reports and bytes, favourites, the grade of each target's latest run and its finding counts. Read-only.", "inputSchema": _obj(),
     "_meta": mcp_ui.ui_meta(W["stats"])},
    {"name": "websec_favourite", "description": "Mark (on: true) or unmark a stored run as a favourite; favourites survive history pruning (at most 10 per target).", "inputSchema": _obj({"target": TARGET, "name": REPORT, "on": {"type": "boolean", "default": True}}, ["target", "name"]),
     "_meta": mcp_ui.ui_meta(W["history"])},
    {"name": "websec_delete_runs", "description": "Delete stored runs of one target by report name. Irreversible: requires confirm: true after the user approved the list.", "inputSchema": _obj({"target": TARGET, "names": {"type": "array", "items": REPORT, "minItems": 1, "maxItems": 50}, "confirm": {"type": "boolean"}}, ["target", "names", "confirm"]),
     "_meta": mcp_ui.ui_meta(W["history"])},
    {"name": "websec_clear_history", "description": "Delete every stored run of one target, or of all targets with all: true. Irreversible: requires confirm: true after the user approved it.", "inputSchema": _obj({"target": TARGET, "all": {"type": "boolean"}, "confirm": {"type": "boolean"}}, ["confirm"]),
     "_meta": mcp_ui.ui_meta(W["history"])},
    {"name": "websec_preferences_save", "description": "Save the workbench choices on this computer (kept across restarts and app updates). Takes scan {target, preset, scheme, modules, timeout, deadline} and bulk {preset}; there is no intrusive setting.", "inputSchema": _obj({"preferences": {"type": "object", "properties": {"scan": {"type": "object"}, "bulk": {"type": "object"}}, "additionalProperties": False}}, ["preferences"]),
     "_meta": mcp_ui.ui_meta(W["preferences"])},
    {"name": "websec_bulk", "description": "Validate up to 20 targets passively in one job; targets outside the scope come back as refusal rows. format: csv returns a CSV summary instead of JSON, concurrency sets how many run at once.", "inputSchema": _obj({"targets": {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 20}, "preset": {"enum": ["quick", "standard", "full"], "default": "quick"}, "format": {"enum": ["json", "csv"], "default": "json"}, "concurrency": {"type": "integer", "minimum": 1, "maximum": 8, "default": 4}, **WAIT}, ["targets"]),
     "_meta": mcp_ui.ui_meta(W["bulk"])},
    {"name": "websec_monitor", "description": "The opt-in passive monitor: config (targets, interval, preset, alert threshold, notifications, reminders, scope warning), per-target state, active warnings, recent events and whether a desktop notifier exists. Read-only.", "inputSchema": _obj(),
     "_meta": mcp_ui.ui_meta(W["monitor"])},
    {"name": "websec_monitor_config", "description": "Replace the monitor config: enabled, targets (host names in scope, at most 10), intervalMinutes (60, 360, 1440, 10080), preset (quick or standard), alertOn (critical, high, medium, low), notify, reminderHours (0-168), scopeWarnDays (1-60). Monitor scans are always passive.", "inputSchema": _obj({"config": {"type": "object"}}, ["config"]),
     "_meta": mcp_ui.ui_meta(W["monitor"])},
    {"name": "websec_monitor_run", "description": "Run one monitor check now over every configured target (passive, scope-checked). Refused while a scan is running.", "inputSchema": _obj(),
     "_meta": mcp_ui.ui_meta(W["monitor"])},
    {"name": "websec_portfolio", "description": "The domain portfolio: every domain the owner is responsible for, with its label, environment, verification, whether intrusive checks are authorized, its check settings and its detected/declared stack. One host returns just that domain. Read-only.", "inputSchema": _obj({"target": TARGET})},
    {"name": "websec_portfolio_edit", "description": "Add, update or remove a portfolio domain. The engine refuses a host the scope does not cover. Authorizing intrusive checks is not available over MCP; a person does that. Requires confirm: true after the user approved the change.", "inputSchema": _obj({"action": {"enum": ["add", "update", "remove"]}, "host": TARGET, "label": {"type": "string"}, "environment": {"enum": ["production", "staging", "development", "internal"]}, "owner": {"type": "string"}, "notes": {"type": "string"}, "tags": {"type": "array", "items": {"type": "string"}, "maxItems": 12}, "confirm": {"type": "boolean"}}, ["action", "host", "confirm"])},
    {"name": "websec_portfolio_verify", "description": "Prove domain ownership. Without check it returns the value and the exact place to publish it (a TXT record or a file under /.well-known/). With check: true and the published value it looks it up and records the proof, which needs confirm: true because it changes the domain record.", "inputSchema": _obj({"host": TARGET, "method": {"enum": ["dns-txt", "well-known"], "default": "dns-txt"}, "value": {"type": "string"}, "check": {"type": "boolean"}, "confirm": {"type": "boolean"}}, ["host"])},
    {"name": "websec_notify", "description": "Notification channels, routing and the in-app inbox. The channel config reports whether a secret is configured, never the secret; items can be filtered by status (open, acknowledged, resolved, all) and by target. Read-only.", "inputSchema": _obj({"status": {"enum": ["open", "acknowledged", "resolved", "all"], "default": "open"}, "target": TARGET})},
    {"name": "websec_notify_ack", "description": "Acknowledge open inbox items, so a reminder stops repeating. Takes ids or all: true. Requires confirm: true after the user approved it.", "inputSchema": _obj({"ids": {"type": "array", "items": {"type": "string"}, "maxItems": 100}, "all": {"type": "boolean"}, "confirm": {"type": "boolean"}}, ["confirm"])},
    {"name": "websec_notify_snooze", "description": "Snooze one inbox item for 1-30 days, or until its check recovers (untilResolved: true). Requires confirm: true after the user approved it.", "inputSchema": _obj({"id": {"type": "string"}, "days": {"type": "integer", "minimum": 1, "maximum": 30}, "untilResolved": {"type": "boolean"}, "confirm": {"type": "boolean"}}, ["id", "confirm"])},
    {"name": "websec_notify_config", "description": "Change the notification config, keeping what is left out: channels (desktop, email with STARTTLS, webhook, inbox), routing per domain and severity, quiet hours (critical is never held) and the digest. Secrets come from the OS keychain or an env-referenced file and are never sent here; the result never returns one. The SMTP server, account and secret names are set by a person, not through this tool. Requires confirm: true.", "inputSchema": _obj({"config": {"type": "object"}, "confirm": {"type": "boolean"}}, ["config", "confirm"])},
    {"name": "websec_cve_status", "description": "CVE Lab readiness: stored advisory count, per-source sync state, the allowlisted advisory APIs and their reasons, the scheduled-sync setting and triage totals. Read-only; it contacts nothing.", "inputSchema": _obj()},
    {"name": "websec_cve_matches", "description": "Advisories that match the recorded stack of the portfolio domains, most urgent first, each with confidence, whether the version was proven affected, fixed version, evidence and any triage decision. Give cve for one advisory with its stored record. Read-only; matches are leads to verify, not proof of exploitability.", "inputSchema": _obj({"target": TARGET, "cve": {"type": "string", "maxLength": 40}, "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 25}})},
    {"name": "websec_cve_triage", "description": "Record that one advisory does not affect a domain (not-affected) or is accepted (accepted-risk), with a reason of at least 10 characters, or reopen it (open). Requires confirm: true after the user approved the decision and its reason.", "inputSchema": _obj({"host": TARGET, "cve": {"type": "string", "maxLength": 40}, "status": {"enum": ["open", "not-affected", "accepted-risk"]}, "reason": {"type": "string", "maxLength": 500}, "confirm": {"type": "boolean"}}, ["host", "cve", "status", "confirm"])},
    {"name": "websec_app_workbench", "description": "Web Sec workbench MCP App: readiness, saved choices, recent history, monitor state and totals, with links into review, scan, reports and monitor.", "inputSchema": _obj(),
     "_meta": mcp_ui.ui_meta(A["workbench"])},
    {"name": "websec_app_scan", "description": "Scan MCP App: readiness, saved choices, the check catalogue and presets, with the review, scan and job actions a person needs to start and watch one scan.", "inputSchema": _obj(),
     "_meta": mcp_ui.ui_meta(A["scan"])},
    {"name": "websec_app_reports", "description": "Reports MCP App: stored runs of the current target, the latest graded summary and the exports to open, with deletion behind a confirmation.", "inputSchema": _obj({"target": TARGET}),
     "_meta": mcp_ui.ui_meta(A["reports"])},
    {"name": "websec_app_history", "description": "History MCP App: every stored run with its target, grade and totals, and the favourite, compare, open and confirmed-deletion actions.", "inputSchema": _obj(),
     "_meta": mcp_ui.ui_meta(A["history"])},
    {"name": "websec_app_monitor", "description": "Monitor MCP App: the monitor config, per-target state, active warnings and recent events, with save and check-now actions.", "inputSchema": _obj(),
     "_meta": mcp_ui.ui_meta(A["monitor"])},
    {"name": "websec_app_setup", "description": "Setup MCP App: readiness, doctor checks, plugins and the scope summary, with the storage setup action.", "inputSchema": _obj(),
     "_meta": mcp_ui.ui_meta(A["setup"])},
]
NAMES = {tool["name"] for tool in TOOLS}
_UI_FOR = {tool["name"]: tool["_meta"]["ui"]["resourceUri"] for tool in TOOLS if tool.get("_meta", {}).get("ui", {}).get("resourceUri")}

# Annotate every websec tool so hosts can gate write / destructive calls.
_RO = {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False}
_RW = {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False}
_DEST = {"readOnlyHint": False, "destructiveHint": True, "idempotentHint": False, "openWorldHint": False}
# G12: these send requests to the target, so a host must treat them as open world.
_OPEN_SET = {"websec_scan", "websec_bulk", "websec_monitor_run", "websec_portfolio_verify"}
_RO_SET = {
    "websec_status", "websec_catalogue", "websec_guides", "websec_preferences", "websec_history",
    "websec_reports", "websec_report", "websec_compare", "websec_job", "websec_review",
    "websec_monitor", "websec_stats", "websec_doctor", "websec_plugins", "websec_scope", "websec_portfolio",
    "websec_notify", "websec_cve_status", "websec_cve_matches",
    "websec_app_workbench", "websec_app_scan", "websec_app_reports", "websec_app_monitor",
    "websec_app_setup", "websec_app_history",
}
_DEST_SET = {"websec_delete_runs", "websec_clear_history", "websec_scan_cancel", "websec_portfolio_edit"}
_IDEMPOTENT_SET = {"websec_setup"}
for _tool in TOOLS:
    name = _tool["name"]
    if name in _RO_SET:
        _tool["annotations"] = dict(_RO)
    elif name in _DEST_SET:
        _tool["annotations"] = dict(_DEST)
    else:
        _tool["annotations"] = dict(_RW)
    if name in _OPEN_SET:
        _tool["annotations"]["openWorldHint"] = True
    if name in _IDEMPOTENT_SET:
        _tool["annotations"]["idempotentHint"] = True



def _text(value):
    return {"content": [{"type": "text", "text": json.dumps(value)}]}


def _check(args, allowed, required=()):
    unknown = set(args) - set(allowed)
    if unknown:
        raise oslab.PlanError("Unexpected argument(s): {0}".format(", ".join(sorted(unknown))), code="INVALID_ARGS")
    missing = [key for key in required if args.get(key) in (None, "")]
    if missing:
        raise oslab.PlanError("Missing argument(s): {0}".format(", ".join(missing)), code="INVALID_ARGS")


def _limit(args):
    limit = args.get("timeoutSeconds", DEFAULT_WAIT)
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= MAX_WAIT:
        raise oslab.PlanError("timeoutSeconds must be between 1 and {0}".format(MAX_WAIT), code="INVALID_ARGS")
    return limit


def _wait(api, view, limit):
    deadline = time.time() + limit
    while view["state"] == "running" and time.time() < deadline:
        time.sleep(0.25)
        view = api.job(view["id"])
    return view


def _brief(view):
    """A job view an agent can read: the report becomes its grade and top findings."""
    data = {key: view.get(key) for key in ("id", "kind", "state", "target", "preset", "active", "error") if key in view}
    if view.get("progress"):
        data["progress"] = view["progress"]
    report = view.get("report")
    if isinstance(report, dict):
        findings = report.get("findings") or []
        data["report"] = {
            "target": report.get("target"), "grade": report.get("grade"), "score": report.get("score"),
            "summary": report.get("summary"), "refused": report.get("refused"), "refusal": report.get("refusal"),
            "modules": [{"id": m.get("id"), "status": m.get("status"), "findings": m.get("findings")}
                        for m in report.get("modules") or []],
            "findings": [{key: f.get(key) for key in ("severity", "module", "title", "remediation", "cwe", "owasp")
                          if f.get(key) is not None}
                         for f in findings[:TOP_FINDINGS]],
            "omittedFindings": max(0, len(findings) - TOP_FINDINGS),
        }
        data["next"] = "Read the full report with websec_report, or compare runs with websec_compare."
    if view.get("results") is not None:
        data["results"] = view["results"]
    if view["state"] == "running":
        data["next"] = "Still running; poll websec_job with this id."
    return data


def _scan_payload(args):
    keys = ("target", "preset", "scheme", "modules", "active", "cveLookup", "timeout", "deadline")
    payload = {key: args[key] for key in keys if key in args}
    payload["active"] = bool(args.get("active"))
    return payload


MAX_BINARY = 2 * 1024 * 1024
MAX_FINDINGS = 100
MAX_TEXT = 800
SEVERITY_ORDER = ["critical", "high", "medium", "low", "info"]


def _clip(value):
    text = str(value or "")
    return text if len(text) <= MAX_TEXT else text[:MAX_TEXT] + "…"


def _document(text, by_check):
    """A bounded view of one stored report for the report widget (no raw file, no path)."""
    document = json.loads(text)
    if not isinstance(document, dict):
        raise ValueError("the stored report is not a JSON object")
    findings = document.get("findings") or []
    return {
        "target": document.get("target"), "grade": document.get("grade"),
        "score": document.get("score"), "summary": document.get("summary") or {},
        "preset": document.get("preset"), "active": document.get("active"),
        "started_at": document.get("started_at"), "refused": document.get("refused"),
        "refusal": document.get("refusal"), "cover": document.get("cover") or {},
        "modules": [{"id": module.get("id"), "label": module.get("label"),
                     "status": module.get("status"), "findings": module.get("findings"),
                     "duration_ms": module.get("duration_ms"),
                     "guide": by_check.get(module.get("id"), "")}
                    for module in document.get("modules") or []],
        "findings": [{"severity": finding.get("severity"), "module": finding.get("module"),
                      "title": finding.get("title"), "detail": _clip(finding.get("detail")),
                      "remediation": _clip(finding.get("remediation")), "cwe": finding.get("cwe"),
                      "owasp": finding.get("owasp")}
                     for finding in findings[:MAX_FINDINGS]],
        "omittedFindings": max(0, len(findings) - MAX_FINDINGS),
    }


def _current_target(api):
    saved = (api.preferences().get("preferences") or {}).get("scan", {}).get("target") or ""
    if saved:
        return saved
    entries = api.history(None, 1).get("entries") or []
    return str(entries[0].get("target") or "") if entries else ""


def _bulk_csv(results):
    """The engine's `bulk --csv` columns, from the finished job's results."""
    lines = ["target,grade,score,findings,error"]
    for item in results.get("targets") or []:
        graded = bool(item.get("grade"))
        cells = [str(item.get("target") or ""), str(item.get("grade") or ""),
                 str(item.get("score")) if graded else "",
                 str((item.get("summary") or {}).get("total", "")) if graded else "",
                 str(item.get("error") or "")]
        lines.append(",".join('"' + cell.replace('"', '""') + '"' for cell in cells))
    return "\n".join(lines) + "\n"


def _gate(report, threshold):
    """Findings at or above the threshold, so a caller can fail its own check.

    A refused scan checked nothing, so it never passes.
    """
    limit = SEVERITY_ORDER.index(threshold)
    exceeded = [finding for finding in report.get("findings") or []
                if str(finding.get("severity") or "").lower() in SEVERITY_ORDER
                and SEVERITY_ORDER.index(str(finding.get("severity")).lower()) <= limit]
    refused = bool(report.get("refused"))
    return {"failOn": threshold, "passed": not exceeded and not refused, "refused": refused,
            "count": len(exceeded),
            "findings": [{key: finding.get(key) for key in ("severity", "module", "title")}
                         for finding in exceeded[:TOP_FINDINGS]]}


def _require_stored(api, target, name):
    """Refuse an unknown baseline before any request reaches the target."""
    stored = [entry.get("name") for entry in api.reports(str(target).strip().lower()).get("reports", [])]
    if name not in stored:
        raise oslab.PlanError("The baseline is not a stored run of this target; list them with websec_reports",
                              code="WEBSEC_404", retry="reobserve")


def _diff_with_baseline(api, target, baseline):
    """Compare the just-stored run with a stored baseline; reports are listed newest first."""
    names = [entry.get("name") for entry in api.reports(target).get("reports", [])
             if isinstance(entry.get("name"), str)]
    if not names:
        return {"error": "the new run is not stored yet, so it cannot be compared"}
    newest = names[0]
    if newest == baseline and len(names) > 1:
        newest = names[1]
    return api.compare(target, baseline, newest)


def call(name, args, root):
    """Run one Web Sec Lab tool. Raises oslab.PlanError with a code on every refusal."""
    api = websec_api.api_for(root)
    try:
        value = _dispatch(api, name, args if isinstance(args, dict) else {})
        uri = _UI_FOR.get(name)
        if uri:
            return mcp_ui.result(value, resource_uri=uri)
        return _text(value)
    except websec_api.WebSecError as exc:
        raise oslab.PlanError(str(exc), code="WEBSEC_{0}".format(exc.status),
                              retry="reobserve" if exc.status in (404, 409) else None) from exc


#: Config keys that choose a secret or the server it travels to.
_NOTIFY_PERSON_ONLY = {"email": {"host", "port", "username", "starttls", "passwordEnv"},
                       "webhook": {"urlEnv"}}


def _dispatch(api, name, args):
    if name == "websec_status":
        _check(args, [])
        return api.status()
    if name == "websec_doctor":
        _check(args, [])
        return api.doctor()
    if name == "websec_setup":
        _check(args, [])
        return api.setup()
    if name == "websec_plugins":
        _check(args, [])
        return api.plugins()
    if name == "websec_scope":
        _check(args, [])
        return api.scope()
    if name == "websec_catalogue":
        _check(args, [])
        by_check = api.guides().get("byCheck", {})
        modules = api.modules().get("modules", [])
        return {"modules": [{**module, "guide": by_check.get(module.get("id"), "")} for module in modules]}
    if name == "websec_guides":
        _check(args, [])
        return api.guides()
    if name == "websec_preferences":
        _check(args, [])
        return api.preferences()
    if name == "websec_history":
        _check(args, ["target", "limit"])
        limit = args.get("limit", 20)
        if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 100:
            raise oslab.PlanError("limit must be between 1 and 100", code="INVALID_ARGS")
        return api.history(args.get("target") or None, limit)
    if name == "websec_reports":
        _check(args, ["target"], ["target"])
        return api.reports(args["target"])
    if name == "websec_report":
        _check(args, ["target", "name", "format", "cover"], ["target", "name"])
        fmt = args.get("format", "markdown")
        cover = args.get("cover") or None
        if fmt in websec_api.BINARY_FORMATS:
            content = api.binary_report(args["target"], args["name"], fmt, cover)
            size = len(content) * 3 // 4
            if size > MAX_BINARY:
                raise oslab.PlanError(
                    f"The {fmt} export is {size} bytes; the MCP surface returns at most {MAX_BINARY}. "
                    "Download it from the dashboard instead.", code="WEBSEC_413")
            return {"name": args["name"], "format": fmt, "encoding": "base64",
                    "bytes": size, "content": content}
        content = api.report(args["target"], args["name"], fmt, cover)
        result = {"name": args["name"], "format": fmt,
                  "content": content[:MAX_REPORT_CHARS], "truncated": len(content) > MAX_REPORT_CHARS}
        try:
            raw = content if fmt == "json" else api.report(args["target"], args["name"], "json")
            result["document"] = _document(raw, api.guides().get("byCheck", {}))
        except (websec_api.WebSecError, ValueError):
            result["document"] = {}
        if cover and isinstance(result.get("document"), dict):
            # the rendered report used the cover from this call; the stored document did not
            merged = dict(result["document"].get("cover") or {})
            merged.update({key: value for key, value in cover.items() if isinstance(value, str) and value.strip()})
            result["document"]["cover"] = merged
        return result
    if name == "websec_compare":
        _check(args, ["target", "old", "new"], ["target"])
        old, new = args.get("old"), args.get("new")
        if not (old and new):
            names = [entry["name"] for entry in api.reports(args["target"]).get("reports", [])]
            if len(names) < 2:
                raise oslab.PlanError("Compare needs two stored runs of this target", code="WEBSEC_404", retry="reobserve")
            # reports are listed newest first
            new, old = new or names[0], old or names[1]
        return api.compare(args["target"], old, new)
    if name == "websec_portfolio":
        _check(args, ["target"])
        target = str(args.get("target") or "").strip()
        return api.portfolio_domain(target) if target else api.portfolio()
    if name == "websec_portfolio_edit":
        _check(args, ["action", "host", "label", "environment", "owner", "notes", "tags",
                      "confirm"], ["action", "host", "confirm"])
        if args["action"] not in ("add", "update", "remove"):
            raise oslab.PlanError("action must be add, update or remove", code="INVALID_ARGS")
        if args.get("confirm") is not True:
            raise oslab.PlanError("Changing the portfolio needs confirm: true after the user approved it",
                                  code="CONFIRM_REQUIRED")
        payload = {key: args[key] for key in ("action", "host", "label", "environment", "owner",
                                              "notes", "tags") if key in args}
        return api.save_portfolio(payload)
    if name == "websec_portfolio_verify":
        _check(args, ["host", "method", "value", "check", "confirm"], ["host"])
        payload = {"action": "verify", "host": args["host"]}
        if args.get("method"):
            payload["method"] = args["method"]
        if args.get("check"):
            if args.get("confirm") is not True:
                raise oslab.PlanError("Checking the proof records it, so it needs confirm: true",
                                      code="CONFIRM_REQUIRED")
            payload.update({"check": True, "value": args.get("value")})
        return api.save_portfolio(payload)
    if name == "websec_notify":
        _check(args, ["status", "target"])
        status = str(args.get("status") or "open")
        target = str(args.get("target") or "").strip()
        return api.notifications({"status": [status], "target": [target] if target else []})
    if name == "websec_notify_ack":
        _check(args, ["ids", "all", "confirm"], ["confirm"])
        if args.get("confirm") is not True:
            raise oslab.PlanError("Acknowledging items needs confirm: true after the user approved it",
                                  code="CONFIRM_REQUIRED")
        ids = args.get("ids") or []
        if not isinstance(ids, list) or not ids and args.get("all") is not True:
            raise oslab.PlanError("send ids or all: true", code="INVALID_ARGS")
        return api.save_notifications({"action": "ack", "ids": ids, "all": args.get("all") is True})
    if name == "websec_notify_snooze":
        _check(args, ["id", "days", "untilResolved", "confirm"], ["id", "confirm"])
        if args.get("confirm") is not True:
            raise oslab.PlanError("Snoozing needs confirm: true after the user approved it",
                                  code="CONFIRM_REQUIRED")
        payload = {"action": "snooze", "id": args["id"]}
        if args.get("untilResolved") is True:
            payload["untilResolved"] = True
        else:
            payload["days"] = args.get("days")
        return api.save_notifications(payload)
    if name == "websec_notify_config":
        _check(args, ["config", "confirm"], ["config", "confirm"])
        if args.get("confirm") is not True:
            raise oslab.PlanError("Changing the notification config needs confirm: true", code="CONFIRM_REQUIRED")
        channels = args["config"].get("channels") if isinstance(args["config"], dict) else None
        for name, fields in _NOTIFY_PERSON_ONLY.items():
            entry = channels.get(name) if isinstance(channels, dict) else None
            blocked = sorted(set(entry) & fields) if isinstance(entry, dict) else []
            if blocked:
                raise oslab.PlanError(f"channels.{name}.{blocked[0]} decides where a stored secret is sent; "
                                      "a person changes it in the dashboard or the command line",
                                      code="PERSON_ONLY")
        return api.save_notifications({"action": "config", "config": args["config"]})
    if name == "websec_cve_status":
        _check(args, [])
        return api.get("/api/websec/cve/status", {})
    if name == "websec_cve_matches":
        _check(args, ["target", "cve", "limit"])
        limit = args.get("limit", 25)
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
            raise oslab.PlanError("limit must be 1-100", code="INVALID_ARGS")
        payload = api.get("/api/websec/cve/matches", {"domain": [str(args.get("target") or "")],
                                                      "cve": [str(args.get("cve") or "")]})
        payload["matches"] = (payload.get("matches") or [])[:limit]
        return payload
    if name == "websec_cve_triage":
        _check(args, ["host", "cve", "status", "reason", "confirm"], ["host", "cve", "status", "confirm"])
        if args.get("confirm") is not True:
            raise oslab.PlanError("A triage decision needs confirm: true after the user approved it",
                                  code="CONFIRM_REQUIRED")
        return api.post("/api/websec/cve/triage", {"host": args["host"], "cve": args["cve"],
                                                   "status": args["status"], "reason": args.get("reason", "")})
    if name == "websec_job":
        _check(args, ["jobId"], ["jobId"])
        return _brief(api.job(str(args["jobId"])))
    if name == "websec_review":
        _check(args, list(SCAN), ["target"])
        plan = api.plan(_scan_payload(args))
        plan["next"] = ("Show this plan to the user. Run it with websec_scan"
                        + (" (intrusive checks need confirm: true)." if plan.get("intrusive") else "."))
        return plan
    if name == "websec_scan":
        _check(args, [*SCAN, "confirm", "timeoutSeconds", "baseline", "failOn"], ["target"])
        limit = _limit(args)
        if args.get("active") and args.get("confirm") is not True:
            raise oslab.PlanError("An active scan needs confirm: true after the user approved the intrusive checks "
                                  "with written authorization; review it with websec_review first",
                                  code="CONFIRM_REQUIRED")
        threshold = args.get("failOn")
        if threshold not in (None, "none") and threshold not in SEVERITY_ORDER:
            raise oslab.PlanError("failOn must be one of none, info, low, medium, high or critical",
                                  code="INVALID_ARGS")
        if args.get("baseline"):
            _require_stored(api, args.get("target"), str(args["baseline"]))
        view = _wait(api, api.start_scan(_scan_payload(args)), limit)
        result = _brief(view)
        report = view.get("report") if isinstance(view.get("report"), dict) else None
        if report and args.get("baseline"):
            result["diff"] = _diff_with_baseline(api, args["target"], str(args["baseline"]))
        if report and threshold and threshold != "none":
            result["gate"] = _gate(report, str(threshold))
        if view["state"] == "running" and (args.get("baseline") or threshold not in (None, "none")):
            result["note"] = ("The scan outlasted timeoutSeconds, so no baseline comparison or gate was applied. "
                              "When websec_job reports it done, use websec_compare.")
        return result
    if name == "websec_scan_cancel":
        _check(args, ["jobId"], ["jobId"])
        return _brief(api.cancel(str(args["jobId"])))
    if name == "websec_bulk":
        _check(args, ["targets", "preset", "format", "concurrency", "timeoutSeconds"], ["targets"])
        limit = _limit(args)
        payload = {"targets": args["targets"], "preset": args.get("preset", "quick")}
        if "concurrency" in args:
            concurrency = args["concurrency"]
            if not isinstance(concurrency, int) or isinstance(concurrency, bool) or not 1 <= concurrency <= 8:
                raise oslab.PlanError("concurrency must be between 1 and 8", code="INVALID_ARGS")
            payload["concurrency"] = concurrency
        view = _wait(api, api.start_bulk(payload), limit)
        result = _brief(view)
        if args.get("format") == "csv" and isinstance(view.get("results"), dict):
            result["csv"] = _bulk_csv(view["results"])
            result.pop("results", None)
        return result
    if name == "websec_monitor":
        _check(args, [])
        return api.monitor_status()
    if name == "websec_monitor_config":
        _check(args, ["config"], ["config"])
        return api.save_monitor({"config": args["config"]})
    if name == "websec_monitor_run":
        _check(args, [])
        return api.run_monitor()
    if name == "websec_stats":
        _check(args, [])
        return api.run_stats()
    if name == "websec_favourite":
        _check(args, ["target", "name", "on"], ["target", "name"])
        return api.manage_runs("favourite", {"target": args["target"], "name": args["name"], "on": args.get("on", True) is not False})
    if name in ("websec_delete_runs", "websec_clear_history"):
        _check(args, ["target", "names", "confirm"] if name == "websec_delete_runs" else ["target", "all", "confirm"])
        if args.get("confirm") is not True:
            raise oslab.PlanError(f"{name} deletes stored reports; it needs confirm: true after the user approved it",
                                  code="CONFIRM_REQUIRED")
        body = {key: args[key] for key in ("target", "names", "all") if key in args}
        return api.manage_runs("delete" if name == "websec_delete_runs" else "clear", body)
    if name == "websec_preferences_save":
        _check(args, ["preferences"], ["preferences"])
        return api.save_preferences(args["preferences"])
    if name == "websec_app_workbench":
        _check(args, [])
        return {
            "status": api.status(),
            "preferences": api.preferences(),
            "history": api.history(None, 8),
            "monitor": api.monitor_status(),
            "stats": api.run_stats(),
        }
    if name == "websec_app_scan":
        _check(args, [])
        described = api.modules()
        return {"status": api.status(), "preferences": api.preferences(),
                "presets": described.get("presets") or {},
                "modules": [{key: module.get(key) for key in ("id", "label", "group", "active")}
                            for module in described.get("modules", [])]}
    if name == "websec_app_reports":
        _check(args, ["target"])
        target = args.get("target") or _current_target(api)
        if not target:
            raise oslab.PlanError("No target yet: pass one, or save one with websec_preferences_save",
                                  code="INVALID_ARGS")
        reports = api.reports(target).get("reports", [])
        payload = {"target": target, "reports": reports, "history": api.history(target, 5),
                   "latest": {}}
        if reports:
            try:
                payload["latest"] = _document(api.report(target, reports[0]["name"], "json"),
                                             api.guides().get("byCheck", {}))
            except (websec_api.WebSecError, ValueError, KeyError):
                payload["latest"] = {}
        return payload
    if name == "websec_app_history":
        _check(args, [])
        return {**api.history(None, 50), "stats": api.run_stats()}
    if name == "websec_app_monitor":
        _check(args, [])
        return {"monitor": api.monitor_status()}
    if name == "websec_app_setup":
        _check(args, [])
        return {"status": api.status(), "doctor": api.doctor(), "plugins": api.plugins(), "scope": api.scope()}
    raise oslab.PlanError("Unknown tool {0}".format(name), code="INVALID_ARGS")
