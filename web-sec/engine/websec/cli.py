"""Command line for the Web Sec Lab: status, doctor, scan, bulk, reports."""
from __future__ import annotations

import argparse
import csv
import json
import os
import shutil
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Dict, List, Optional

from . import report as report_module
from .config import Options, default_storage, ensure_storage
from .history import History, slug
from .registry import catalogue, plugin_report
from .runner import run_scan
from .scope import Guard, ScopeRefused, describe
from .version import VERSION

MAX_BULK = 50
MAX_CONCURRENCY = 8
MAX_DOCUMENT = 4 * 1024 * 1024
EXIT_GATE = 4  # findings at or above --fail-on / --fail-on-new
_GRADE_EXIT = {"A": 0, "B": 0, "C": 1, "D": 2, "F": 3}


def _load_baseline(value: str, target: str) -> Dict[str, object]:
    """A baseline is a JSON report file, or the name of a stored report of the same target."""
    if os.path.isfile(value):
        if os.path.getsize(value) > MAX_DOCUMENT:
            raise ValueError("the baseline is larger than 4 MiB")
        with open(value, encoding="utf-8") as handle:
            document = json.load(handle)
    else:
        document = History().load(target, value)
    if not isinstance(document, dict) or not isinstance(document.get("findings"), list):
        raise ValueError("the baseline is not a Web Sec Lab JSON report")
    if str(document.get("target") or "") != target:
        raise ValueError("the baseline is a report of another target")
    return document


def _emit_binary(data: bytes, out: str) -> int:
    """PDF/DOCX go to --out, or to a binary stdout; never through the text writer."""
    if out:
        with open(out, "wb") as handle:
            handle.write(data)
        _error(f"wrote {out}")
        return 0
    buffer = getattr(sys.stdout, "buffer", None)
    if buffer is None:
        _error("pdf and docx need --out FILE here")
        return 2
    buffer.write(data)
    buffer.flush()
    return 0


def _append_summary(path: str, text: str) -> None:
    # append: $GITHUB_STEP_SUMMARY is shared by every step of the job
    with open(path, "a", encoding="utf-8", newline="\n") as handle:
        handle.write(text + "\n")


def _grade_exit(grade: str) -> int:
    """Worst-grade exit code: 0 through B passes, 1 C, 2 D, 3 F; errors stay 3."""
    return _GRADE_EXIT.get(str(grade or "")[:1].upper(), 3)


def diff_reports(current: Dict[str, object], previous: Dict[str, object]) -> Dict[str, object]:
    """What changed between two reports of the same target.

    Findings match on module and kind (falling back to the title), so a wording
    change does not turn a standing finding into a new one.
    """
    def index(findings) -> Dict[str, Dict[str, object]]:
        return {f"{f.get('module')}|{f.get('kind') or f.get('title')}": f for f in (findings or [])}

    now, before = index(current.get("findings")), index(previous.get("findings"))
    current_summary = current.get("summary") or {}
    previous_summary = previous.get("summary") or {}
    previous_modules = {m.get("id"): m.get("status") for m in (previous.get("modules") or [])}
    module_changes = [
        {"id": m.get("id"), "previous": previous_modules.get(m.get("id")), "current": m.get("status")}
        for m in (current.get("modules") or [])
        if previous_modules.get(m.get("id")) not in (None, m.get("status"))
    ]

    def brief(finding: Dict[str, object]) -> Dict[str, object]:
        return {"module": finding.get("module"), "severity": finding.get("severity"),
                "title": finding.get("title")}

    score_now = int(current.get("score") or 0)
    score_before = int(previous.get("score") or 0)
    return {
        "target": current.get("target"),
        "score": {"current": score_now, "previous": score_before, "delta": score_now - score_before},
        "grade": {"current": current.get("grade"), "previous": previous.get("grade")},
        "summary": {
            str(severity): {"current": int(current_summary.get(severity, 0) or 0),
                            "previous": int(previous_summary.get(severity, 0) or 0)}
            for severity in ("critical", "high", "medium", "low", "info", "total")
        },
        "new": sorted((brief(f) for key, f in now.items() if key not in before),
                      key=lambda item: (str(item["module"]), str(item["title"]))),
        "resolved": sorted((brief(f) for key, f in before.items() if key not in now),
                           key=lambda item: (str(item["module"]), str(item["title"]))),
        "modules": module_changes,
    }


def _render_diff(diff: Dict[str, object]) -> str:
    lines = [
        f"{diff['target']}: grade {diff['grade']['previous']} → {diff['grade']['current']} "
        f"({diff['score']['previous']} → {diff['score']['current']}, {diff['score']['delta']:+d})",
    ]
    for key, label in (("new", "new findings"), ("resolved", "resolved findings")):
        entries = diff[key]
        lines.append(f"{label}: {len(entries)}")
        for item in entries:
            lines.append(f"  [{item['severity']}] {item['module']}: {item['title']}")
    for change in diff["modules"]:
        lines.append(f"module {change['id']}: {change['previous']} → {change['current']}")
    return "\n".join(lines) + "\n"


def _load_catalogue() -> List[Dict[str, object]]:
    from .catalog import ensure_loaded
    ensure_loaded()
    return catalogue()


def _print(value: str) -> None:
    sys.stdout.write(value if value.endswith("\n") else value + "\n")


def _error(message: str) -> None:
    sys.stderr.write(message if message.endswith("\n") else message + "\n")


def _scope_guard():
    """The repository guard. A test replaces this; nothing in the CLI can disable it."""
    return Guard()


def status(as_json: bool = False) -> int:
    modules = _load_catalogue()
    storage = default_storage()
    guard_status = Guard().status()
    payload = {
        "version": VERSION,
        "python": sys.version.split()[0],
        "storage": storage,
        "storage_writable": os.access(storage if os.path.isdir(storage) else os.path.dirname(storage), os.W_OK),
        "scope": guard_status,
        "modules": len(modules),
        "plugins": len([entry for entry in plugin_report()["loaded"]]),
        "ready": bool(guard_status.get("valid")),
    }
    if as_json:
        _print(json.dumps(payload, indent=2))
        return 0
    _print(f"Web Sec Lab {VERSION} on Python {payload['python']}")
    _print(f"modules   {payload['modules']} ({payload['plugins']} from plugins)")
    _print(f"storage   {payload['storage']}")
    if guard_status.get("valid"):
        _print(f"scope     {guard_status.get('name', '(unnamed)')} · "
               f"{guard_status.get('hosts', 0)} host rule(s) · expires {guard_status.get('expires') or 'never'}")
        _print("state     ready")
    else:
        _print(f"scope     not usable: {guard_status.get('reason', 'no scope declared')}")
        _print("state     needs-setup — declare a scope with console/scope.example.json")
    return 0


def doctor(as_json: bool = False) -> int:
    checks: List[Dict[str, object]] = []

    def check(name: str, ok: bool, detail: str, required: bool = True) -> None:
        checks.append({"check": name, "ok": ok, "detail": detail, "required": required})

    check("python", sys.version_info >= (3, 9), f"{sys.version.split()[0]} (needs 3.9+)")
    check("engine", True, f"Web Sec Lab {VERSION}")
    storage = default_storage()
    try:
        ensure_storage(storage)
        probe = os.path.join(storage, ".doctor")
        with open(probe, "w", encoding="utf-8") as handle:
            handle.write("ok")
        os.remove(probe)
        check("storage", True, f"{storage} is writable")
    except OSError as exc:
        check("storage", False, f"{storage}: {exc}")
    guard_info = describe()
    guard_status = Guard().status()
    check("scope", bool(guard_status.get("valid")),
          "the declared scope is valid" if guard_status.get("valid")
          else str(guard_status.get("reason", "no scope declared")))
    modules = _load_catalogue()
    check("catalogue", len(modules) >= 28, f"{len(modules)} check(s) registered")
    errors = plugin_report()["errors"]
    check("plugins", not errors, f"{len(errors)} plugin error(s)" if errors else "plugins load cleanly")
    from .net.dns import system_servers
    servers, source = system_servers()
    listed = ", ".join(servers[:4])
    check("dns", source != "fallback",
          f"{listed} ({source})" if source != "fallback"
          else f"no system resolver could be read; target names go to public {listed}",
          False)
    for tool in ("dig", "subfinder"):
        check(tool, shutil.which(tool) is not None,
              "optional: used when present" if shutil.which(tool) else "optional: not installed", False)
    failed = [entry for entry in checks if entry["required"] and not entry["ok"]]
    if as_json:
        _print(json.dumps({"checks": checks, "guard": guard_info, "ok": not failed}, indent=2))
    else:
        for entry in checks:
            mark = "ok  " if entry["ok"] else ("FAIL" if entry["required"] else "warn")
            _print(f"[{mark}] {entry['check']:<10} {entry['detail']}")
    return 0 if not failed else 1


def setup(as_json: bool = False) -> int:
    try:
        storage = ensure_storage()
    except OSError as exc:
        _print(f"setup failed: {exc}")
        return 1
    payload = {"storage": storage, "scope": describe(),
               "next": "scan a host that the declared scope lists"}
    if as_json:
        _print(json.dumps(payload, indent=2))
        return 0
    _print(f"storage ready: {storage}")
    if not Guard().status().get("valid"):
        _print("scope: none declared — copy console/scope.example.json to scope.json and list the hosts you own")
    _print(payload["next"])
    return 0


class _ProgressFile:
    """Best-effort JSONL progress sink; the console tails this file while a scan runs."""

    def __init__(self, path: str) -> None:
        self._handle = None
        try:
            self._handle = open(path, "a", encoding="utf-8")
        except OSError:
            self._handle = None

    def __call__(self, event: Dict[str, object]) -> None:
        if self._handle is None:
            return
        try:
            self._handle.write(json.dumps(event, ensure_ascii=False) + "\n")
            self._handle.flush()
        except OSError:
            pass

    def close(self) -> None:
        if self._handle is not None:
            self._handle.close()
            self._handle = None


def scan(args) -> int:
    try:
        options = Options.build(
            args.target, preset=args.preset, modules=args.modules, active=args.active,
            cve_lookup=args.cve_lookup, scheme=args.scheme, timeout=args.timeout,
            deadline=args.deadline, scope_path=args.scope, keep_history=not args.no_history,
        )
    except ValueError as exc:
        _error(f"invalid options: {exc}")
        return 2
    baseline = None
    if args.baseline:
        try:
            baseline = _load_baseline(args.baseline, options.target)
        except (OSError, ValueError) as exc:
            _error(f"cannot use the baseline: {exc}")
            return 2
    sink = _ProgressFile(args.progress) if args.progress else None
    try:
        result = run_scan(options, progress=sink)
    except ScopeRefused as exc:
        _error(f"refused: {exc.reason}")
        return 1
    except ValueError as exc:
        _error(f"invalid scan: {exc}")
        return 2
    finally:
        if sink is not None:
            sink.close()
    document = report_module.build(result, cover={"client": args.client, "author": args.author,
                                                   "title": args.title})
    new = diff_reports(document, baseline)["new"] if baseline is not None else None
    gated = report_module.exceeds(new if new is not None else document["findings"], args.fail_on)
    if args.summary:
        try:
            _append_summary(args.summary, report_module.ci_summary(document, new, args.fail_on))
        except OSError as exc:
            _error(f"cannot write the summary: {exc}")
    if new is not None:
        _error(f"{len(new)} new finding(s) since the baseline")
    if gated:
        _error(f"gate: {len(gated)} finding(s) at or above {args.fail_on}")
    outcome = 1 if result.refused else EXIT_GATE if gated else 0
    fmt = "json" if args.json else args.format
    if fmt in ("pdf", "docx"):
        from .export import BINARY_FORMATS
        paths = History().append(document) if options.keep_history else {}
        target = args.out
        if target and os.path.isdir(target):
            target = os.path.join(target, f"{slug(options.target)}.{fmt}")
        code = _emit_binary(BINARY_FORMATS[fmt](document), target)
        if paths:
            _error(f"history: {paths['history']}")
        return code or outcome
    rendered = report_module.render(document, fmt)
    if options.keep_history:
        paths = History().append(document)
    else:
        paths = {}
    if args.diff:
        try:
            previous = History().load(options.target, str(args.diff))
        except (OSError, ValueError) as exc:
            _error(f"cannot read the previous report: {exc}")
            return 2
        if str(previous.get("target") or "") != options.target:
            _error("the previous report is for a different target")
            return 2
        diff = diff_reports(document, previous)
        _print(json.dumps(diff, indent=2, ensure_ascii=False) if fmt == "json" else _render_diff(diff))
        if paths:
            _error(f"history: {paths['history']}")
        return outcome
    if args.out:
        target = args.out
        if os.path.isdir(target):
            target = os.path.join(target, f"{slug(options.target)}.{'md' if fmt == 'markdown' else fmt}")
        with open(target, "w", encoding="utf-8") as handle:
            handle.write(rendered)
        _error(f"wrote {target}")
    else:
        _print(rendered)
    if paths:
        _error(f"history: {paths['history']}")
    return outcome


def bulk(args) -> int:
    path = args.file
    if not 1 <= args.concurrency <= MAX_CONCURRENCY:
        _print(f"--concurrency must be between 1 and {MAX_CONCURRENCY}")
        return 2
    try:
        if path == "-":
            lines = [line.strip() for line in sys.stdin.read(200_000).splitlines()]
        else:
            with open(path, encoding="utf-8", errors="replace") as handle:
                lines = [line.strip() for line in handle.read(200_000).splitlines()]
    except OSError as exc:
        _print(f"cannot read {path}: {exc}")
        return 2
    targets = []
    for line in lines:
        if not line or line.startswith("#"):
            continue
        candidate = line.split(",")[0].strip()
        if candidate and candidate not in targets:
            targets.append(candidate)
        if len(targets) >= MAX_BULK:
            break
    if not targets:
        _print("no targets in the file")
        return 2
    results: List[Dict[str, object]] = []

    def one(target: str) -> Dict[str, object]:
        try:
            options = Options.build(target, preset=args.preset, active=args.active,
                                    keep_history=False, timeout=args.timeout)
            scan_result = run_scan(options)
            return {"target": target, "score": scan_result.score, "grade": scan_result.grade,
                    "summary": scan_result.summary, "error": ""}
        except (ScopeRefused, ValueError) as exc:
            return {"target": target, "error": str(getattr(exc, "reason", exc))}

    workers = max(1, min(args.concurrency, len(targets)))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for entry in pool.map(one, targets):
            results.append(entry)
    worst = 0
    for entry in results:
        code = 3 if entry.get("error") else _grade_exit(str(entry.get("grade", "")))
        worst = max(worst, code)
    if args.out:
        os.makedirs(args.out, mode=0o700, exist_ok=True)
        for entry in results:
            name = os.path.join(args.out, f"{slug(str(entry['target']))}.json")
            with open(name, "w", encoding="utf-8") as handle:
                json.dump(entry, handle, indent=2)
    if args.csv:
        writer = csv.writer(sys.stdout)
        writer.writerow(["target", "grade", "score", "critical", "high", "medium", "low", "info", "total", "error"])
        for entry in results:
            summary = entry.get("summary") or {}
            writer.writerow([
                entry.get("target"), entry.get("grade") or "", entry.get("score", "") if entry.get("grade") else "",
                summary.get("critical", 0), summary.get("high", 0), summary.get("medium", 0),
                summary.get("low", 0), summary.get("info", 0), summary.get("total", 0),
                entry.get("error", ""),
            ])
        return worst
    if args.json:
        _print(json.dumps({"targets": results, "count": len(results)}, indent=2))
        return 0
    _print(f"{'target':<40} {'grade':<6} {'score':<6} findings")
    for entry in results:
        if entry.get("error"):
            _print(f"{entry['target']:<40} {'-':<6} {'-':<6} {entry['error']}")
        else:
            _print(f"{entry['target']:<40} {entry['grade']:<6} {entry['score']:<6} "
                   f"{(entry.get('summary') or {}).get('total', 0)}")
    return worst


def report(args) -> int:
    history = History()
    if args.list or not args.name:
        reports = history.reports(args.target)
        if args.json:
            _print(json.dumps({"target": args.target, "reports": reports}, indent=2))
        else:
            for entry in reports:
                _print(f"{entry['name']}  {entry['bytes']} bytes")
        return 0
    try:
        document = report_module.with_taxonomy(history.load(args.target, args.name))
    except (OSError, ValueError) as exc:
        _print(f"cannot read the report: {exc}")
        return 2
    cover = report_module.clean_cover({"client": args.client, "author": args.author, "title": args.title})
    if cover:
        document = {**document, "cover": {**(document.get("cover") or {}), **cover}}
    fmt = "json" if args.json else args.format
    if fmt in ("pdf", "docx"):
        from .export import BINARY_FORMATS
        return _emit_binary(BINARY_FORMATS[fmt](document), args.out)
    rendered = report_module.render(document, fmt)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as handle:
            handle.write(rendered)
        _error(f"wrote {args.out}")
        return 0
    _print(rendered)
    return 0


def history_command(args) -> int:
    entries = History().list(args.target, limit=args.limit)
    if args.json:
        _print(json.dumps({"entries": entries}, indent=2))
        return 0
    for entry in entries:
        _print(f"{entry.get('scanned_at')}  {entry.get('target'):<36} "
               f"{entry.get('grade')} ({entry.get('score')})  {(entry.get('summary') or {}).get('total', 0)} findings")
    return 0


def plan_command(args) -> int:
    """What a scan would do, without touching the network: the review step for agents.

    Normalizes the target, asks the scope guard, and lists every selected check
    with whether it would run, so an operator (or an MCP client) can show the
    plan before any packet leaves. Intrusive checks are listed separately; they
    only run with ``--active``.
    """
    try:
        options = Options.build(args.target, preset=args.preset, modules=args.modules,
                                active=args.active, scheme=args.scheme, scope_path=args.scope)
        _load_catalogue()
        from .registry import select
        specs = select(options.modules or None, options.preset)
    except ValueError as exc:
        _error(f"invalid plan: {exc}")
        return 2
    try:
        decision = Guard(options.scope_path).check("host", options.target)
    except Exception as exc:  # no manifest, unreadable manifest: a refusal, never a crash
        decision = {"allowed": False, "reason": str(exc) or "no usable scope is declared", "rule": ""}
    checks = []
    for spec in specs:
        runs = bool(decision.get("allowed")) and (options.active or not spec.active)
        note = ""
        if not decision.get("allowed"):
            note = "the target is outside the declared scope"
        elif spec.active and not options.active:
            note = "intrusive; runs only with an active, confirmed scan"
        checks.append({"id": spec.id, "label": spec.label, "active": spec.active,
                       "weight": spec.weight, "runs": runs, "note": note})
    payload = {
        "target": options.target, "url": options.url, "preset": options.preset,
        "scheme": options.scheme, "active": options.active,
        "scope": {"allowed": bool(decision.get("allowed")), "reason": str(decision.get("reason") or ""),
                  "rule": str(decision.get("rule") or "")},
        "checks": checks,
        "intrusive": [entry["id"] for entry in checks if entry["active"] and entry["runs"]],
        "available_intrusive": [entry["id"] for entry in checks if entry["active"]],
        "runs": sum(1 for entry in checks if entry["runs"]),
    }
    if args.json:
        _print(json.dumps(payload, indent=2))
    else:
        verdict = "allowed" if payload["scope"]["allowed"] else f"refused: {payload['scope']['reason']}"
        _print(f"{payload['url']} · {options.preset} · scope {verdict}")
        for entry in checks:
            _print(f"  {'run ' if entry['runs'] else 'skip'} {entry['id']:<22} {entry['note']}")
    return 0 if payload["scope"]["allowed"] else 1


def compare_command(args) -> int:
    """Diff two stored reports of one target (older first), as ``scan --diff`` does."""
    history = History()
    try:
        before = history.load(args.target, args.old)
        after = history.load(args.target, args.new)
    except (OSError, ValueError) as exc:
        _error(f"cannot read the reports: {exc}")
        return 2
    for document in (before, after):
        if str(document.get("target") or "") != args.target.strip().lower():
            _error("both reports must belong to the requested target")
            return 2
    diff = diff_reports(after, before)
    gated = report_module.exceeds(diff["new"], args.fail_on_new)
    diff["gate"] = {"threshold": args.fail_on_new, "failed": len(gated)}
    diff["from"] = {"name": args.old, "started_at": before.get("started_at"), "preset": before.get("preset")}
    diff["to"] = {"name": args.new, "started_at": after.get("started_at"), "preset": after.get("preset")}
    _print(json.dumps(diff, indent=2, ensure_ascii=False) if args.json else _render_diff(diff))
    if gated:
        _error(f"gate: {len(gated)} new finding(s) at or above {args.fail_on_new}")
    return EXIT_GATE if gated else 0


def prefs_command(args) -> int:
    from . import preferences
    if args.save is None:
        payload = preferences.load()
    else:
        try:
            payload = preferences.save(json.loads(args.save))
        except ValueError as exc:  # PreferencesError and invalid JSON
            _error(f"invalid preferences: {exc}")
            return 2
        except OSError as exc:
            _error(f"cannot save the preferences: {exc}")
            return 1
    if args.json:
        _print(json.dumps(payload, indent=2))
    else:
        scan_prefs = payload["preferences"]["scan"]
        _print(f"target {scan_prefs['target'] or '-'} · {scan_prefs['preset']} · {scan_prefs['scheme']} · "
               f"{len(scan_prefs['modules']) or 'preset'} checks")
        if payload.get("configError"):
            _print(f"note: {payload['configError']}")
    return 0


def runs_command(args) -> int:
    """Manage stored runs: stats | favourite | delete | clear."""
    history = History()
    target = (args.target or "").strip().lower()
    try:
        if args.action == "stats":
            payload = history.stats()
        elif args.action == "favourite":
            if not target or len(args.name) != 1:
                raise ValueError("favourite needs --target and one --name")
            payload = history.set_favourite(target, args.name[0], not args.off)
        elif args.action == "delete":
            if not target or not args.name:
                raise ValueError("delete needs --target and at least one --name")
            payload = history.delete(target, args.name)
        else:
            if not target and not args.all:
                raise ValueError("clear needs --target, or --all for every target")
            payload = history.clear(target or None)
    except (OSError, ValueError) as exc:
        _error(f"cannot {args.action}: {exc}")
        return 2
    if args.json:
        _print(json.dumps(payload, indent=2, ensure_ascii=False))
    elif args.action == "stats":
        _print(f"{payload['targets']} target(s) · {payload['runs']} run(s) · {payload['reports']} report(s), "
               f"{payload['bytes']} bytes · {payload['favourites']} favourite(s)")
        for entry in payload["latest"]:
            _print(f"  {entry['target']:<36} {entry['grade']} ({entry['score']})  {entry['findings']} findings")
    else:
        _print(json.dumps(payload))
    return 0


def monitor_command(args) -> int:
    """status | config --save JSON | tick [--force]: the opt-in passive posture monitor."""
    from . import monitor
    if args.action == "status":
        payload = monitor.status()
    elif args.action == "config":
        if args.save is None:
            payload = monitor.status()
        else:
            try:
                payload = monitor.save_config(json.loads(args.save))
                payload = {**monitor.status(), "saved": True}
            except ValueError as exc:  # MonitorConfigError and invalid JSON
                _error(f"invalid monitor config: {exc}")
                return 2
            except OSError as exc:
                _error(f"cannot save the monitor config: {exc}")
                return 1
    else:
        payload = monitor.tick(force=args.force, force_domain=args.domain)
    if args.json:
        _print(json.dumps(payload, indent=2, ensure_ascii=False))
        return 0
    if args.action == "tick":
        _print(f"scanned {len(payload['scanned'])} target(s); "
               f"{len(payload.get('portfolioScanned') or [])} portfolio domain(s); "
               f"{len(payload['newEvents'])} new event(s)")
        for event in payload["newEvents"]:
            _print(f"  [{event['kind']}] {event['target'] or 'scope'}: {event['message']}")
        return 0
    config = payload["config"]
    _print(f"monitor {'on' if config['enabled'] else 'off'} · {len(config['targets'])} target(s) · every "
           f"{config['intervalMinutes']} min · alert on {config['alertOn']} · notifications "
           f"{'on' if config['notify'] else 'off'}")
    for warning in payload["activeWarnings"]:
        _print(f"  [{warning['level']}] {warning['target'] or 'scope'}: {warning.get('message', '')}")
    return 0


def _portfolio_lines(payload) -> str:
    """The human view of a portfolio payload: one line per domain, flags in words."""
    if payload.get("action") == "check":
        domain = payload.get("domain") or {}
        summary = domain.get("summary") or {}
        lines = [f"checked {domain.get('host')}: {len(payload.get('checks') or [])} check(s); "
                 f"grade {summary.get('grade') or '—'}"]
        for event in payload.get("events") or []:
            lines.append(f"  [{event.get('kind')}] {event.get('message')}")
        return "\n".join(lines)
    domains = payload.get("domains")
    if isinstance(domains, list) and "action" in payload:
        if not domains:
            return "the portfolio is empty; add a domain with `portfolio add HOST`"
        lines = [f"{len(domains)} domain(s) in {payload.get('path') or 'the portfolio'}"]
        for entry in domains:
            flags = []
            if entry.get("verified"):
                flags.append("verified")
            if entry.get("activeAuthorized"):
                flags.append("active")
            enabled = [name for name, check in (entry.get("checks") or {}).items()
                       if isinstance(check, dict) and check.get("enabled")]
            label = entry.get("label") or entry.get("host")
            summary = entry.get("summary") or {}
            if isinstance(summary, dict) and summary:
                facts = [f"grade {summary['grade']}"] if summary.get("grade") else []
                for key, word in (("certificate", "certificate"), ("registration", "registration")):
                    days = (summary.get(key) or {}).get("daysLeft")
                    if days is not None:
                        facts.append(f"{word} {days}d left")
                if summary.get("lastRun"):
                    facts.append("checked")
                if facts:
                    flags.append(" · ".join(str(fact) for fact in facts))
            lines.append(f"  {entry.get('host')}  {label} · {entry.get('environment')} · "
                         f"{len(enabled)} check(s) · {' '.join(flags) or 'unverified'}")
        return "\n".join(lines)
    domain = payload.get("domain")
    if isinstance(domain, dict):
        state = "verified" if domain.get("verified") else "unverified"
        active = "intrusive on" if domain.get("activeAuthorized") else "passive only"
        return (f"{domain.get('host')} · {domain.get('label')} · {domain.get('environment')} · "
                f"{state} · {active} · stack {len((domain.get('stack') or {}).get('detected') or [])}"
                f"+{len((domain.get('stack') or {}).get('declared') or [])}")
    if "removed" in payload:
        return f"removed {payload['removed']} from the portfolio"
    if "proof" in payload:
        proof = payload["proof"]
        return (f"publish this proof at {proof['location']}:\n  {proof['value']}\n"
                f"{proof['instruction']}")
    if "verified" in payload:
        if payload["verified"]:
            return f"{payload['host']} is verified through {payload['method']} ({payload['location']})"
        return (f"{payload['host']} is not verified yet: {payload.get('reason') or 'no reason given'}"
                f" ({payload['location']})")
    if "added" in payload and "refused" in payload:
        lines = [f"imported: {payload['added']} added, {payload['merged']} merged, "
                 f"{len(payload['refused'])} refused"]
        for refusal in payload["refused"][:10]:
            lines.append(f"  refused {refusal.get('host')}: {refusal.get('reason')}")
        return "\n".join(lines)
    if "components" in payload:
        return f"{payload['host']}: {payload['components']} component(s) recorded as detected"
    return json.dumps(payload, indent=2, ensure_ascii=False)


def portfolio_command(args) -> int:
    """list | status | add | update | remove | show | import | verify | unverify | record | active."""
    from . import inventory, portfolio, schedule, verify
    action = args.action
    try:
        if action == "list":
            domains = portfolio.list_domains()
            payload = {"action": "list", "path": portfolio.default_path(), "domains": domains,
                       "count": len(domains)}
        elif action == "status":
            # The Domains row: every domain plus what the scheduler knows about it.
            stored = schedule.load()
            moment = time.time()
            domains = [{**domain, "summary": schedule.overview(stored, domain["host"], domain, moment)}
                       for domain in portfolio.list_domains()]
            payload = {"action": "status", "path": portfolio.default_path(), "domains": domains,
                       "count": len(domains), "scheduleError": stored.get("configError") or ""}
        elif action == "show":
            if not args.host:
                _error("portfolio show needs a host")
                return 2
            domain = portfolio.get(args.host)
            if domain is None:
                _error(f"{args.host} is not in the portfolio")
                return 2
            payload = {"action": "show", "domain": domain}
        elif action in ("add", "update"):
            if not args.host:
                _error(f"portfolio {action} needs a host")
                return 2
            patch = {key: value for key, value in (
                ("label", args.label), ("environment", args.environment),
                ("owner", args.owner), ("notes", args.notes)) if value is not None}
            if args.tags is not None:
                patch["tags"] = args.tags
            if action == "add":
                domain = portfolio.add({"host": args.host, **patch}, guard=_scope_guard())
            else:
                domain = portfolio.update(args.host, patch)
            payload = {"action": action, "domain": domain}
        elif action == "remove":
            if not args.host:
                _error("portfolio remove needs a host")
                return 2
            portfolio.remove(args.host)
            payload = {"action": "remove", "removed": portfolio.normalize_target(args.host)}
        elif action == "import":
            if args.source == "csv":
                if not args.file:
                    _error("portfolio import --from csv needs --file")
                    return 2
                domains = portfolio.from_csv(_read_text(args.file))
            elif args.source == "monitor":
                from . import monitor
                targets = (monitor.status().get("config") or {}).get("targets") or []
                domains = portfolio.from_monitor(str(target) for target in targets)
            else:
                from . import scope as scope_module
                manifest = scope_module.load_guard_module().load_scope()
                hosts = [rule for rule, name in getattr(manifest, "hostnames", ()) or ()
                         if not str(name).startswith(".")]
                domains = portfolio.from_scope(hosts)
            report = portfolio.import_domains(domains, guard=_scope_guard())
            payload = {"action": "import", **report}
        elif action == "active":
            if not args.host:
                _error("portfolio active needs a host")
                return 2
            if args.enable is None:
                _error("portfolio active needs --on or --off")
                return 2
            payload = {"action": "active", "domain": portfolio.set_active(args.host, args.enable)}
        elif action == "verify":
            if not args.host:
                _error("portfolio verify needs a host")
                return 2
            if not args.check:
                payload = {"action": "verify", "proof": verify.proof(args.host, args.method)}
            else:
                if not args.value:
                    _error("portfolio verify --check needs --value (the string you published)")
                    return 2
                result = verify.verify(args.host, args.value, args.method)
                payload = {"action": "verify", **result}
        elif action == "check":
            if not args.host:
                _error("portfolio check needs a host")
                return 2
            domain = portfolio.get(args.host)
            if domain is None:
                _error(f"{args.host} is not in the portfolio")
                return 2
            from . import monitor
            result = monitor.tick(force_domain=domain["host"])
            stored = schedule.load()
            produced = next((item for item in result.get("portfolioScanned") or []
                             if item.get("host") == domain["host"]), {})
            payload = {"action": "check", "host": domain["host"],
                       "checks": produced.get("checks") or [],
                       "events": result.get("newEvents") or [],
                       "domain": {**domain, "summary": schedule.overview(
                           stored, domain["host"], domain, time.time())}}
        elif action == "unverify":
            # A person withdraws the proof; a failed check never does (verify.py).
            if not args.host:
                _error("portfolio unverify needs a host")
                return 2
            payload = {"action": "unverify", "domain": portfolio.clear_verification(args.host)}
        else:
            if not args.host or not args.report:
                _error("portfolio record needs a host and --report FILE")
                return 2
            if args.report == "-":
                document = json.load(sys.stdin)
            elif not os.path.isfile(args.report) or os.path.getsize(args.report) > MAX_DOCUMENT:
                _error(f"{args.report} is not a readable Web Sec Lab JSON report")
                return 2
            else:
                with open(args.report, encoding="utf-8") as handle:
                    document = json.load(handle)
            components = 0
            for component in inventory.from_report(document):
                portfolio.add_component(args.host, component, "detected")
                components += 1
            payload = {"action": "record", "host": portfolio.normalize_target(args.host),
                       "components": components}
    except portfolio.PortfolioError as exc:
        _error(str(exc))
        return 2
    except ScopeRefused as exc:
        _error(f"refused: {exc.reason}")
        return 2
    except (OSError, ValueError) as exc:
        _error(f"the portfolio could not be read or written: {exc}")
        return 1
    if args.json:
        _print(json.dumps(payload, indent=2, ensure_ascii=False))
        return 0
    _print(_portfolio_lines(payload))
    return 0


def _read_text(path: str) -> str:
    if not os.path.isfile(path):
        raise ValueError(f"{path} is not a file")
    if os.path.getsize(path) > MAX_DOCUMENT:
        raise ValueError(f"{path} is larger than 4 MiB")
    with open(path, encoding="utf-8") as handle:
        return handle.read()


MAX_EVENT_BYTES = 512 * 1024


def notify_command(args) -> int:
    """status | config | inbox | ack | snooze | resolve | test | deliver: the notification surface."""
    from . import channels
    action = args.action
    try:
        if action == "config":
            if args.save is None:
                payload = channels.public_view()
            else:
                payload = channels.save_config(json.loads(args.save), merge=bool(args.merge))
                payload = {**channels.public_view(), "saved": True}
        elif action == "inbox":
            payload = channels.inbox_view(None, status=args.status, target=args.target)
        elif action == "ack":
            ids = [part.strip() for part in (args.ids or args.id).split(",") if part.strip()]
            if not ids and not args.all:
                _error("notify ack needs --id, --ids or --all")
                return 2
            payload = channels.acknowledge(None, ids, all_open=bool(args.all))
        elif action == "snooze":
            if not args.id:
                _error("notify snooze needs --id")
                return 2
            payload = channels.snooze(None, args.id, args.days, bool(args.until_resolved))
        elif action == "resolve":
            if not args.id:
                _error("notify resolve needs --id")
                return 2
            payload = channels.resolve(None, args.id)
        elif action == "test":
            if not args.channel:
                _error("notify test needs --channel desktop, email or webhook")
                return 2
            payload = channels.test_channel(args.channel)
        elif action == "deliver":
            events = []
            if args.stdin:
                events = json.loads(sys.stdin.read(MAX_EVENT_BYTES + 1) or "[]")
                if not isinstance(events, list) or len(events) > 600 or \
                        not all(isinstance(event, dict) for event in events):
                    _error("notify deliver --stdin takes a JSON list of at most 600 events")
                    return 2
            payload = channels.deliver(events, now=time.time())
        else:
            payload = {**channels.public_view(), "inbox": channels.inbox_view(None)}
    except channels.ChannelError as exc:
        _error(str(exc))
        return 2
    except (OSError, ValueError) as exc:
        _error(f"the notification store could not be read or written: {exc}")
        return 1
    if args.json:
        _print(json.dumps(payload, indent=2, ensure_ascii=False))
        return 0
    if action == "status":
        config = payload["config"]
        channels_on = [name for name, channel in config["channels"].items() if channel.get("enabled")]
        counts = payload["inbox"].get("counts") or {}
        _print(f"notifications {'on' if config.get('enabled') else 'off'} · "
               f"{', '.join(channels_on) or 'no channel'} · route {config['route']['minimum']} · "
               f"{counts.get('open', 0)} open item(s)")
        if payload.get("configError"):
            _print(f"  {payload['configError']}")
        return 0
    if action == "inbox":
        for item in payload["items"][:20]:
            _print(f"  {item['id']} [{item.get('severity')}] {item.get('target') or 'scope'}: "
                   f"{item.get('message', '')[:160]} ({item.get('state')})")
        if not payload["items"]:
            _print("the inbox holds no matching item")
        return 0
    if "delivered" in payload:
        delivered = payload["delivered"] or {}
        _print(f"stored {payload.get('stored', 0)}, resolved {payload.get('resolved', 0)}, "
               "channels: " + (", ".join(f"{name} {result.get('status')}"
                                          for name, result in delivered.items()) or "none"))
        return 0
    _print(_notify_line(payload))
    return 0


def _notify_line(payload) -> str:
    if "acknowledged" in payload:
        return f"acknowledged {payload['acknowledged']} item(s)"
    if "snoozed" in payload:
        return (f"snoozed {payload['snoozed']} "
                f"({'until resolved' if payload.get('untilResolved') else str(payload.get('days')) + ' day(s)'})")
    if "resolved" in payload:
        return f"resolved {payload['resolved']}"
    if "channel" in payload:
        return (f"test {payload['channel']}: {payload.get('status')}" +
                (f" ({payload['reason']})" if payload.get("reason") else ""))
    return json.dumps(payload, indent=2, ensure_ascii=False)


def guides_command(args) -> int:
    from .guides import guides
    payload = guides()
    if args.json:
        _print(json.dumps(payload, indent=2))
        return 0
    for guide in payload["guides"]:
        _print(f"## {guide['title']}")
        for point in guide["points"]:
            _print(f"- {point}")
        _print("")
    return 0


def modules(args) -> int:
    entries = _load_catalogue()
    if args.json:
        from .registry import select
        presets = {name: [spec.id for spec in select(None, name)] for name in ("quick", "standard", "full")}
        _print(json.dumps({"modules": entries, "presets": presets, "plugins": plugin_report()}, indent=2))
        return 0
    for entry in entries:
        flag = "active" if entry["active"] else entry["group"]
        _print(f"{entry['id']:<22} {flag:<10} {entry['label']}")
    return 0


def plugins(args) -> int:
    _load_catalogue()
    info = plugin_report()
    if args.json:
        _print(json.dumps(info, indent=2))
        return 0
    for name in info["loaded"]:
        _print(f"loaded  {name}")
    for error in info["errors"]:
        _print(f"error   {error['plugin']}: {error['error']}")
    return 0


def _cover_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--client", default="", help="client name on the report cover")
    parser.add_argument("--author", default="", help="who prepared the report")
    parser.add_argument("--title", default="", help="report title (default: the target)")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="websec", description="Web Sec Lab — scope-guarded web posture assessment")
    parser.add_argument("--version", action="version", version=f"Web Sec Lab {VERSION}")
    sub = parser.add_subparsers(dest="command")

    p_status = sub.add_parser("status", help="readiness without touching the network")
    p_status.add_argument("--json", action="store_true")
    p_status.set_defaults(func=lambda a: status(a.json))

    p_doctor = sub.add_parser("doctor", help="check Python, storage, scope and plugins")
    p_doctor.add_argument("--json", action="store_true")
    p_doctor.set_defaults(func=lambda a: doctor(a.json))

    p_setup = sub.add_parser("setup", help="create the private storage tree")
    p_setup.add_argument("--json", action="store_true")
    p_setup.set_defaults(func=lambda a: setup(a.json))

    p_scan = sub.add_parser("scan", help="scan one target")
    p_scan.add_argument("target")
    p_scan.add_argument("--preset", default="standard", choices=("quick", "standard", "full"))
    p_scan.add_argument("--modules", default="", help="comma-separated module ids")
    p_scan.add_argument("--active", action="store_true", help="allow intrusive checks")
    p_scan.add_argument("--cve-lookup", action="store_true", help="query NVD for banners")
    p_scan.add_argument("--scheme", default="https", choices=("http", "https"))
    p_scan.add_argument("--format", default="markdown", choices=("json", "sarif", "markdown", "text", "html", "pdf", "docx"))
    p_scan.add_argument("--json", action="store_true", help="shortcut for --format json")
    p_scan.add_argument("--diff", default="",
                        help="compare against a stored report name of the same target")
    p_scan.add_argument("--progress", default="",
                        help="append JSONL progress events to a file while the scan runs")
    p_scan.add_argument("--out", default="")
    p_scan.add_argument("--no-history", action="store_true")
    p_scan.add_argument("--timeout", type=float, default=6.0)
    p_scan.add_argument("--deadline", type=float, default=60.0)
    p_scan.add_argument("--scope", default="", help="scope manifest path")
    p_scan.add_argument("--fail-on", default="none", choices=report_module.THRESHOLDS,
                        help=f"exit {EXIT_GATE} when a finding (a new one with --baseline) is at least this severe")
    p_scan.add_argument("--baseline", default="", metavar="REPORT",
                        help="a JSON report file or stored report name; --fail-on then counts only new findings")
    p_scan.add_argument("--summary", default="", metavar="FILE",
                        help="append a Markdown summary to FILE, such as $GITHUB_STEP_SUMMARY")
    _cover_arguments(p_scan)
    p_scan.set_defaults(func=scan)

    p_bulk = sub.add_parser("bulk", help="scan a file of targets, four at a time")
    p_bulk.add_argument("file", help="one target per line; '-' reads standard input")
    p_bulk.add_argument("--preset", default="quick", choices=("quick", "standard", "full"))
    p_bulk.add_argument("--active", action="store_true")
    p_bulk.add_argument("--json", action="store_true")
    p_bulk.add_argument("--csv", action="store_true",
                        help="write a CSV summary and exit with the worst grade "
                             "(0 through B, 1 C, 2 D, 3 F or refused)")
    p_bulk.add_argument("--out", default="")
    p_bulk.add_argument("--timeout", type=float, default=6.0)
    p_bulk.add_argument("--concurrency", type=int, default=4,
                        help=f"targets scanned at once (1-{MAX_CONCURRENCY}, default 4)")
    p_bulk.set_defaults(func=bulk)

    p_report = sub.add_parser("report", help="list or render a stored report")
    p_report.add_argument("--target", required=True)
    p_report.add_argument("--name", default="")
    p_report.add_argument("--list", action="store_true")
    p_report.add_argument("--format", default="markdown", choices=("json", "sarif", "markdown", "text", "html", "pdf", "docx"))
    p_report.add_argument("--json", action="store_true")
    p_report.add_argument("--out", default="", help="write to FILE (needed for pdf and docx without a binary stdout)")
    _cover_arguments(p_report)
    p_report.set_defaults(func=report)

    p_history = sub.add_parser("history", help="recent scans")
    p_history.add_argument("--target", default="")
    p_history.add_argument("--limit", type=int, default=20)
    p_history.add_argument("--json", action="store_true")
    p_history.set_defaults(func=history_command)

    p_plan = sub.add_parser("plan", help="what a scan would run, without touching the network")
    p_plan.add_argument("target")
    p_plan.add_argument("--preset", default="standard", choices=("quick", "standard", "full"))
    p_plan.add_argument("--modules", default="", help="comma-separated module ids")
    p_plan.add_argument("--active", action="store_true", help="plan the intrusive checks too")
    p_plan.add_argument("--scheme", default="https", choices=("http", "https"))
    p_plan.add_argument("--scope", default="", help="scope manifest path")
    p_plan.add_argument("--json", action="store_true")
    p_plan.set_defaults(func=plan_command)

    p_compare = sub.add_parser("compare", help="what changed between two stored reports of one target")
    p_compare.add_argument("--target", required=True)
    p_compare.add_argument("--old", required=True, help="the earlier report name")
    p_compare.add_argument("--new", required=True, help="the later report name")
    p_compare.add_argument("--json", action="store_true")
    p_compare.add_argument("--fail-on-new", default="none", choices=report_module.THRESHOLDS,
                           help=f"exit {EXIT_GATE} when a new finding is at least this severe")
    p_compare.set_defaults(func=compare_command)

    p_prefs = sub.add_parser("prefs", help="read or save the workbench choices")
    p_prefs.add_argument("--save", default=None, metavar="JSON", help="validate and store a preferences object")
    p_prefs.add_argument("--json", action="store_true")
    p_prefs.set_defaults(func=prefs_command)

    p_runs = sub.add_parser("runs", help="stored runs: stats, favourite, delete, clear")
    p_runs.add_argument("action", choices=("stats", "favourite", "delete", "clear"))
    p_runs.add_argument("--target", default="")
    p_runs.add_argument("--name", action="append", default=[], help="a stored report name (repeat to delete several)")
    p_runs.add_argument("--off", action="store_true", help="with favourite: remove the mark")
    p_runs.add_argument("--all", action="store_true", help="with clear: every target")
    p_runs.add_argument("--json", action="store_true")
    p_runs.set_defaults(func=runs_command)

    p_monitor = sub.add_parser("monitor", help="the opt-in passive monitor: status, config, tick")
    p_monitor.add_argument("action", choices=("status", "config", "tick"))
    p_monitor.add_argument("--save", default=None, metavar="JSON", help="with config: validate and store a config")
    p_monitor.add_argument("--force", action="store_true", help="with tick: scan every target now")
    p_monitor.add_argument("--domain", default="",
                           help="with tick: run every enabled check of one portfolio domain now")
    p_monitor.add_argument("--json", action="store_true")
    p_monitor.set_defaults(func=monitor_command)

    p_portfolio = sub.add_parser("portfolio", help="the domains an owner is responsible for")
    p_portfolio.add_argument("action",
                             choices=("list", "status", "show", "add", "update", "remove", "import",
                                      "verify", "unverify", "check", "record", "active"))
    p_portfolio.add_argument("host", nargs="?", help="a bare host name")
    p_portfolio.add_argument("--label", default=None)
    p_portfolio.add_argument("--environment", default=None,
                             choices=("production", "staging", "development", "internal"))
    p_portfolio.add_argument("--owner", default=None)
    p_portfolio.add_argument("--tags", default=None, help="comma-separated tags")
    p_portfolio.add_argument("--notes", default=None)
    p_portfolio.add_argument("--from", dest="source", default="scope",
                             choices=("scope", "csv", "monitor"), help="with import")
    p_portfolio.add_argument("--file", default=None, help="with import --from csv")
    p_portfolio.add_argument("--method", default="dns-txt", choices=("dns-txt", "well-known"),
                             help="with verify")
    p_portfolio.add_argument("--value", default=None,
                             help="with verify --check: the value you published")
    p_portfolio.add_argument("--check", action="store_true", help="with verify: look it up now")
    p_portfolio.add_argument("--report", default=None,
                             help="with record: a stored Web Sec Lab JSON report, or - for stdin")
    p_portfolio.add_argument("--on", dest="enable", action="store_true", default=None,
                             help="with active: allow intrusive checks (the domain must be verified)")
    p_portfolio.add_argument("--off", dest="enable", action="store_false",
                             help="with active: back to passive only")
    p_portfolio.add_argument("--json", action="store_true")
    p_portfolio.set_defaults(func=portfolio_command)

    p_notify = sub.add_parser("notify", help="notification channels, routing and the inbox")
    p_notify.add_argument("action",
                          choices=("status", "config", "inbox", "ack", "snooze", "resolve", "test", "deliver"))
    p_notify.add_argument("--save", default=None, metavar="JSON", help="with config: validate and store it")
    p_notify.add_argument("--merge", action="store_true", help="with config: merge channels over the stored config")
    p_notify.add_argument("--id", default="", help="one inbox item id")
    p_notify.add_argument("--ids", default="", help="comma-separated inbox item ids")
    p_notify.add_argument("--all", action="store_true", help="with ack: every open item")
    p_notify.add_argument("--days", type=int, default=0, help="with snooze: 1-30 days")
    p_notify.add_argument("--until-resolved", action="store_true", help="with snooze")
    p_notify.add_argument("--channel", default="", choices=("desktop", "email", "webhook", ""))
    p_notify.add_argument("--status", default="open", choices=("open", "acknowledged", "resolved", "all"))
    p_notify.add_argument("--target", default="")
    p_notify.add_argument("--stdin", action="store_true", help="with deliver: read events as JSON from stdin")
    p_notify.add_argument("--json", action="store_true")
    p_notify.set_defaults(func=notify_command)

    p_guides = sub.add_parser("guides", help="the SecOps guides behind each check")
    p_guides.add_argument("--json", action="store_true")
    p_guides.set_defaults(func=guides_command)

    p_modules = sub.add_parser("modules", help="the registered check catalogue")
    p_modules.add_argument("--json", action="store_true")
    p_modules.set_defaults(func=modules)

    p_plugins = sub.add_parser("plugins", help="plugin folders and load errors")
    p_plugins.add_argument("--json", action="store_true")
    p_plugins.set_defaults(func=plugins)
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return 2
    try:
        return int(args.func(args) or 0)
    except KeyboardInterrupt:
        _print("interrupted")
        return 130
