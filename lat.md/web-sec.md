# Web Sec Lab

Web Sec Lab assesses one authorized host and grades its posture. It is engine-only: standard-library Python, no VM, no Docker and no third-party package.

Operators start at [[web-sec/README.md]]; the boundary is recorded in
[[web-sec/knowledge/scope-and-authorization.md]]. The port from
`frkndncr/WebAnalyzer` and `keyvanarasteh/WebQ` is mapped, with its exclusions, in
[[web-sec/knowledge/upstream.md]].

## Engine

[[web-sec/engine/websec/registry.py#module]] registers a check: a function of the scan context that returns JSON, optionally with findings.

[[web-sec/engine/websec/catalog.py#ensure_loaded]] imports the 16 built-in checks
from [[web-sec/engine/websec/checks]] and then discovers the 13 plugins in
[[web-sec/engine/websec/plugins]] plus `$WEBSEC_PLUGIN_DIRS`. A broken plugin is
recorded and never stops a scan. [[web-sec/engine/websec/runner.py#run_scan]]
selects a preset, enforces the deadline and records `ok`, `empty`, `error`,
`skipped` or `refused` per module. Each check's upstream counterpart and traffic
class is in [[web-sec/knowledge/modules.md]].

## Scope first

[[web-sec/engine/websec/scope.py#Guard]] asks the repository guard about every host before a socket is opened.

It loads `console/scope_guard.py` instead of re-implementing the rule, and the
transports check again on every HTTP redirect hop:
[[web-sec/engine/websec/net/http.py#HttpClient]],
[[web-sec/engine/websec/net/dns.py#Resolver]],
[[web-sec/engine/websec/net/tls.py#probe]],
[[web-sec/engine/websec/net/whois.py#query]] and
[[web-sec/engine/websec/net/ports.py#connect_test]]. Three read-only public
registries are allowlisted for checks that need public data — crt.sh, the Wayback
CDX API and NVD — and `Context.infra()` is the only client that may reach them.
No exploitation payloads, brute force or RCE probes were ported.

## Reports

[[web-sec/engine/websec/report.py#to_sarif]] emits SARIF 2.1.0 with `WEBSEC/<module>/<kind>` rule ids (the stable kind each check declares, title slug as fallback) and the usual severity mapping.

[[web-sec/engine/websec/report.py#to_markdown]] and `to_html` are pure functions of
the same document. [[web-sec/engine/websec/export.py]] adds PDF (standard fonts,
Latin-1, marked when glyphs are lost) and DOCX from the same outline, standard
library only. [[web-sec/engine/websec/grade.py]] turns findings into the
`A+ … F` grade, capped per module so one noisy check cannot dominate.
[[web-sec/knowledge/report-schema.md]] documents every field.
[[web-sec/engine/websec/history.py#History]] keeps a bounded JSONL summary (each entry
names its stored report) and the last 20 reports per target under `web-sec/storage`,
mode 0700/0600. Up to 10 runs per target can be favourites (`favourites.json`), which
pruning keeps; `runs stats|favourite|delete|clear` manages stored runs, and the
console (`/api/websec/runs/…`), the workbench History row (multi-select delete and
clear behind the confirmation dialog) and MCP (`websec_stats`, `websec_favourite`,
`websec_delete_runs` and `websec_clear_history`, the last two with `confirm: true`)
use it.

## Installed app

The app ships `web-sec` with the console, so an installed build runs the lab from its data folder without a checkout.

[[app/scripts/stage-runtime.mjs]] lists it with the other labs, and
[[app/src-tauri/src/runtime.rs]] requires its entry points, so a release that loses
the engine fails to stage or installs an incomplete bundle. Two tests keep the lists
honest. One reads `LABS` from [[console/oslab.py]] and fails when a lab folder the
console knows is not bundled; the other stages the tracked files into a temporary
folder and runs `web-sec/run.py status --json` there, which covers what a file list
cannot: the engine's imports and its load of `console/scope_guard.py`
([[app/scripts/stage-runtime.test.mjs]]).

## Console and CLI

`./labctl websec <command>` runs [[web-sec/run.py]]. The console answers `/api/websec/…` behind the localhost guard.

`scan --diff <report.json>` compares a run with a stored report of the same target
(findings match on module and kind), `compare --target --old --new` does the same for
two stored runs, `bulk --csv` writes one row per target and exits with the worst
grade, and `scan --progress <file>` streams JSONL per-module events for the console.
`plan <target>` is the no-network review: it normalizes the target, asks the scope
guard and lists which checks would run, holding intrusive ones back without
`--active`. `modules --json` also lists each preset's checks, and `guides --json`
prints the SecOps guides.

[[web-sec/engine/websec/preferences.py]] stores the workbench choices (target,
preset, protocol, check selection, pacing, bulk preset) as `preferences.json` in the
private storage folder; `prefs --json` reads and `prefs --save` validates and writes
them. A store from another version is read, unknown check ids are kept, corruption
falls back to defaults with a `configError`. Intrusive mode is deliberately not a
preference. [[web-sec/engine/websec/guides.py]] holds the guides as data, each naming
the checks it explains; a test keeps every catalogue check in exactly one guide.

[[console/websec_control.py#ensure_ready]] runs once when the console starts: it
creates missing storage and, when no manifest exists, a starter scope limited to this
computer ([[console/websec_control.py#ensure_scope]]). It never overwrites a file and
leaves a manifest named by `OSLAB_SCOPE_FILE` to the operator. The workbench Scope row
([[dashboard/src/views/web-sec/scope.tsx]]) lists the allowed hosts and is the only
editor: [[console/websec_control.py#add_scope_hosts]] requires a statement of who
authorized testing, validates the whole manifest with the scope guard and replaces it
atomically with mode 0600. MCP can only read it (`websec_scope`). Tests:
[[android-lab/lab/tests/test_websec_scope.py]].

[[console/websec_control.py#lab_status]] reports Python, storage and scope
separately, so the dashboard can say what is missing, and
[[console/websec_control.py#build_plan]] produces the typed `status|doctor|setup`
command the operator confirms. A prerequisite is reported only when the engine
actually answered: with no engine the status names that failure instead of
guessing at Python or storage, and every hint points at an in-app action rather
than a terminal command. The engine runs on the interpreter the console already
uses ([[console/websec_control.py#python]]), so the app's own Python 3.11 is
enough and `WEBSEC_PYTHON` only overrides it. [[console/websec_api.py#WebSecAPI]] starts one scan
child process at a time, tails the engine's JSONL progress file so a running job
reports per-check state, runs bounded passive bulk validation through the engine,
reads the report back with a size cap, and validates every stored report name
before opening it. It also serves `/api/websec/preferences` (GET, POST),
`/api/websec/plan` (POST), `/api/websec/compare` and `/api/websec/guides` through
the engine; an engine usage error answers 400.

## Name resolution

[[web-sec/engine/websec/net/dns.py#system_servers]] reads the resolvers the host has configured: `/etc/resolv.conf` on macOS and Linux, and one fixed `Get-DnsClientServerAddress` command on Windows.

When neither can be read the client keeps working through the public
`1.1.1.1`/`9.9.9.9`, and the report says so: `resolver.servers`, `resolver.source`
and `resolver.fallback` record which servers answered ([[web-sec/knowledge/report-schema.md]]).
`doctor` prints the same line, so sending target names to a third party is never
silent. Detection runs once per process.

## Monitor

[[web-sec/engine/websec/monitor.py]] is the opt-in passive posture monitor; the console runs `monitor tick` every minute on a background thread.

Config and state live in `web-sec/storage/monitor.json` (atomic, 0600): up to 10
in-scope targets, an interval (hourly, 6 h, daily, weekly), a quick or standard
preset, an alert threshold, notifications, reminder hours and scope-warning days.
A tick scans only the due targets, never actively, stores the reports and compares
each run with the previous one: `warning` (a new finding at or above the threshold,
or a grade drop), `critical` (a new critical, or a fall to D/F), `escalated`,
`reminder` while unresolved, `recovered`, `scope-expiring`/`scope-expired`, and one
`error` per distinct failure. [[web-sec/engine/websec/notify.py]] sends a native
notification per actionable event with fixed argv. The text is an argument on
macOS (osascript) and Linux (notify-send) and goes through the environment to a
fixed PowerShell toast script on Windows, so no host name or finding title can
become code or markup. [[web-sec/engine/websec/notify.py#availability]] reports
whether a notifier exists at all, and the workbench Monitor row says when alerts
stay in the dashboard. An idle tick writes nothing,
and [[console/websec_api.py#MonitorRunner]] never overlaps a workbench scan. The
workbench shows a banner (linked to Compare runs) and a Monitor row; MCP has
`websec_monitor`, `websec_monitor_config` and `websec_monitor_run`.

## Portfolio, RDAP and signals

[[web-sec/engine/websec/portfolio.py]] is the list of domains an owner is responsible for, in `web-sec/storage/portfolio.json` (atomic, 0600, versioned, at most 200).

A domain is added only when the repository scope guard covers its host, and
`activeAuthorized` can be set only after a DNS TXT or `/.well-known/` proof is
recorded by [[web-sec/engine/websec/verify.py]]; every default is passive, and
`intrusive_for()` is the one place that says which checks may run actively. The
same rules are reachable from the CLI (`portfolio list|status|show|add|update|remove|
import|verify|unverify|record|active`), the console (`/api/websec/portfolio`,
[[console/websec_api.py]]) and MCP (`websec_portfolio`,
`websec_portfolio_edit` and `websec_portfolio_verify`, the last two behind
`confirm: true`), and none of them re-implements them. `portfolio status` joins
the store with [[web-sec/engine/websec/schedule.py]] so each domain carries its
last run, grade and open signals; `portfolio unverify` withdraws a proof and
turns intrusive checks off together, because authorization without a proof must
not survive. The workbench row is [[dashboard/src/views/web-sec/domains.tsx]].
The stack inventory is
[[web-sec/engine/websec/inventory.py]]: detected (from a scan) and declared
(CPE/purl) components are kept apart, in the record that CVE matching reads.

[[web-sec/engine/websec/net/rdap.py]] answers "when does the registration
expire". It reaches exactly one host on its own — `data.iana.org`, which
publishes the RFC 7484 bootstrap — and then only the registry base URLs that
file names, over https on 443, without credentials or an IP literal, re-checking
the URL that answered so a redirect cannot leave the registry. One request per
domain, a bounded body and attempt count, and a WHOIS fallback through
[[web-sec/engine/websec/net/whois.py#query]]. Its guard is separate from the
target scope guard because a registry endpoint is not the domain under
assessment; the allowlist is what keeps it honest.

[[web-sec/engine/websec/signals.py]] turns a stored result into a signal the
grade does not express: certificate expiry on the 30/14/7/1 ladder, registration
expiry on 60/30/7, a key below 2048 bits, an unverifiable chain, a missing
transfer lock, a suspended registry status and a status change. The ladders are
data (a domain's own `warnDays` wins) and the clock is a parameter, so
[[web-sec/engine/tests/test_signals.py]] runs offline. `events()`, `recovered()`
and `changes()` return the monitor's event shape; the scheduler uses
[[web-sec/engine/websec/signals.py#changes]] so only new, worse and resolved
signals speak.

Two gates stay with a person. No MCP tool can turn on intrusive checks for a
domain, and [[web-sec/engine/websec/verify.py#verify]] accepts only a value the lab
issued (prefix `oslab-websec-`), so text a catch-all page or wildcard record already
serves proves nothing. A portfolio file that did not load cleanly is never rewritten.

## Scheduled checks

[[web-sec/engine/websec/schedule.py]] answers when each check of each domain is due: interval + a jitter derived from host and check.

The store is `schedule.json` beside the portfolio (atomic, 0600, versioned); it
holds runtime state only, and a file that failed to load is never rewritten. A
check that never ran gets a short first slot, a check that missed a whole cycle is
due now, and the caller takes at most `MAX_SCANS_PER_TICK` domains per tick, oldest
first, so a restart after a night's sleep cannot stampede. Each domain's due checks
are grouped into one scan, and [[web-sec/engine/websec/schedule.py#active_checks]]
holds the three intrusive checks back unless the domain is verified and
authorized. [[dashboard/src/views/web-sec/domains.tsx]] reads the overview that
`portfolio status` builds from the same store.

[[web-sec/engine/websec/monitor.py#tick]] runs what is due, records the timeline
and produces the events; a failed lookup keeps the last good result, so it never
reports a false recovery. "Test everything" queues one domain in
[[console/websec_api.py#MonitorRunner]] (`portfolio check` on the command line).
Scheduled checks run even while the legacy monitor is off.

## Notifications

[[web-sec/engine/websec/channels.py#deliver]] keeps every actionable event in a local inbox and sends what the routes allow: desktop, e-mail or webhook.

One unresolved item exists per signal. A worse event reopens an acknowledged or
snoozed item, open portfolio signals are reminded after `reminderHours`, and a
`recovered` event resolves only its own item. Quiet hours and the daily digest
hold everything that is not critical. The inbox is saved before anything is sent.

[[web-sec/engine/websec/vault.py#read]] resolves a secret from the environment, a
named JSON file or the macOS keychain, and nothing writes one. A config may only
name a source starting `OSLAB_WEBSEC_SMTP` or `OSLAB_WEBSEC_WEBHOOK`, e-mail
requires STARTTLS, and a webhook goes only to a public address on 443 without
redirects. MCP (`websec_notify`, `websec_notify_ack`, `websec_notify_snooze`,
`websec_notify_config`) cannot change the SMTP server, account or secret names:
those decide where a stored secret is sent. The view is
[[dashboard/src/views/web-sec/notifications.tsx]]. No real SMTP server or webhook
has been tried.

## MCP tools

[[console/mcp_websec.py]] adds the Web Sec Lab to the os-lab MCP server on the same console API, engine and scope guard as the workbench.

Read-only tools cover status, doctor, plugins, the scope, the catalogue (with each check's guide),
guides, preferences, history, reports, one rendered report, compare and job state.
`websec_review` is the plan and sends nothing to the target. `websec_scan` runs a
scope-checked scan as a job; `active: true` also needs `confirm: true`, the
workbench's confirmation dialog. `websec_bulk` is passive only. Tools take host
names and report names, never paths, URLs or commands, and are refused inside
`macos_task`. Tests: [[android-lab/lab/tests/test_mcp_websec.py]].

The CVE Lab tools are described in [[cve-lab#Console, MCP and dashboard]].

Results a person has to act on link a UI resource: widgets for status, setup,
catalogue, guides, preferences, review, job, report, reports, compare, history,
stats, bulk and monitor, and apps for the workbench, scan, reports, history,
monitor and setup. They share one kit that escapes everything a scan reports
([[console/mcp_widgets/websec/_kit.js]]), and [[console/mcp_ui.py]] injects it and
the host bridge. [[android-lab/lab/tests/test_mcp_websec_ui.py]] proves each
resource reads, every action names a real tool, and each widget reads the fields
its tool sends; [[docs/WEB_SEC_MCP_MATRIX.md]] maps every ability to its tool, UI
and test. No UI host has been tried yet.

## Dashboard

`/web-sec/` is the workbench (sidebar: Workbench, Monitor, Compare runs, History, Bulk validation, Guides, Readiness & setup; each row link opens its row by hash), implemented in [[dashboard/src/views/web-sec/pages.tsx]] on the one-click standard of [[lat.md/ux-readiness.md#One-click standard]].

Both Web Sec pages use the shared content container
(`mx-auto flex w-full max-w-5xl flex-col gap-5 p-4 sm:p-6`), and a lab that cannot
run shows one explanation with a retry and a link to Readiness & setup instead of a
disabled form followed by empty rows. The workbench asks `/api/host` again when
readiness changes, so the sidebar badge follows a setup without a reload.

One primary action, **Scan** (shortcut `S` when no field has focus), goes from a
target to a graded report; a one-line summary names the preset, protocol and check
count. The intrusive opt-in sits beside it, is asked again in the confirmation
dialog for the checks the selection would actually run, and is never saved.
Findings, severity filters, per-module drill-down panels and a Guide button per
finding and check follow the report.

A monitor banner sits above the scan while a monitored target is worse than before.

The **Domains** row ([[dashboard/src/views/web-sec/domains.tsx]]) lists the
portfolio with each domain's grade, certificate and registration days, last check
and detected/declared stack chips; add and edit, issue a proof and check it,
unverify behind a confirmation, the per-domain intrusive switch (enabled only after
a proof) and the imports from the scope and the monitor live there. It reads
`/api/websec/portfolio`, which is `portfolio status`, and shows a refusal next to
the action that caused it.

Everything else is a collapsed row of one list with a live summary: Scan options
(preset, protocol, pacing, check selection; saved on this computer through the
engine store), Reports (Markdown preview and JSON/SARIF/HTML/Markdown downloads),
Compare runs ([[dashboard/src/views/web-sec/compare.tsx]], latest two runs by
default, an attention dot when a run adds a critical or high finding), Monitor
([[dashboard/src/views/web-sec/monitor.tsx]]), Bulk
validation, History (open a run, or compare it with the one before), Catalogue,
Guides and Environment. A row opens when a link or button targets its id.
[[dashboard/src/views/web-sec/guides.tsx]] shows the SecOps guides as a modal,
straight on the guide for the check it was opened from. The default target is the
saved one, else the most recently scanned host. The public `/labs/websec/` page has
its own read-only readiness and boundaries view. Module names come from the engine
catalogue, so the dashboard translates only its own chrome and the guide text.

## Tests

The engine suite runs offline: [[web-sec/engine/tests/conftest.py]] replaces DNS, HTTP, TLS, WHOIS and port transports with fakes.

`cd web-sec/engine && python3 -m pytest -q` also exercises the DNS codec, the TLS
DER parser and every report format; [[web-sec/engine/tests/test_workbench.py]]
covers preferences, plan, compare and guide coverage. Console contracts live in
[[android-lab/lab/tests/test_websec_console.py]], the MCP tools in
[[android-lab/lab/tests/test_mcp_websec.py]], and the workbench in
[[dashboard/e2e/web-sec.spec.ts]], including a case that every row is still listed
and opens.
