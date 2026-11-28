# Web Sec Lab — domain portfolio, scheduled checks and the CVE Lab (plan)

Status: **plan only**. Nothing here is implemented. It builds on the Web Sec Lab
(`web-sec/`, the posture monitor, `console/mcp_websec.py`); land that first.
The tracking checklist is [TODO-websec-domain-portfolio.md](TODO-websec-domain-portfolio.md).

## Why

Today the Web Sec Lab scans a host you name and, with the monitor, re-scans up to ten
hosts on one shared schedule. An owner of several sites needs more than that:

- a **stored list of the domains they own**, with the stack each one runs (web
  server, framework, CMS, runtime, CDN, hosting, versions), detected and correctable;
- **scheduled checks per domain**, chosen per check, not one preset: certificate
  expiry and chain, domain registration expiry (WHOIS/RDAP), DNS and mail
  authentication, headers, exposed files, vulnerable libraries, takeover, lookalikes;
- **notifications** that reach them outside the app, with escalation, snooze and
  acknowledgement;
- later, a **CVE Lab** that collects advisories and tells them when their stack is
  affected, before anyone scans them.

## Principles (unchanged from the lab)

1. **Ownership first.** A portfolio domain must be covered by `scope.json`; a domain
   can additionally be *verified* (DNS TXT record or a file under
   `/.well-known/`), and intrusive checks are allowed only on verified domains with
   the per-domain "active checks authorized" switch on, which is never a default.
2. **Passive by default.** Scheduled checks are passive unless the domain is verified
   and authorized; the CVE Lab never probes a site, it matches inventories.
3. **One engine, every surface.** Each ability ships as engine code, a console
   endpoint, a dashboard view and an MCP tool with the same guards
   (`lat.md/ux-readiness.md`, one-click standard).
4. **Private, bounded storage.** Everything lives in the lab's 0700 storage folder,
   versioned and validated; secrets (SMTP passwords, webhook URLs) go in the OS
   keychain or an env-referenced file, never in the JSON store or the repository.
5. **Defensive only.** No exploit code, payloads or proof-of-concept downloads, in
   either lab.

## Phase 1 — Domain portfolio (WSD-01 … WSD-05)

A `portfolio.json` store in `web-sec/storage`:

```json
{
  "version": 1,
  "domains": [{
    "host": "shop.example.com",
    "label": "Shop",
    "environment": "production",
    "owner": "web team",
    "tags": ["ecommerce"],
    "verified": {"method": "dns-txt", "at": "2026-12-01T10:00:00Z"},
    "activeAuthorized": false,
    "stack": {
      "detected": [{"component": "nginx", "version": "1.24.0", "source": "web_technologies", "at": "…"}],
      "declared": [{"component": "wordpress", "version": "6.5.2", "cpe": "cpe:2.3:a:wordpress:wordpress:6.5.2", "purl": ""}]
    },
    "checks": {"tls": {"enabled": true, "every": "daily", "warnDays": [30, 14, 7]}}
  }]
}
```

- **WSD-01 store and schema**: `websec/portfolio.py` (validate, atomic 0600 write,
  read other versions, keep unknown keys), CLI `portfolio list|add|update|remove`,
  at most 200 domains.
- **WSD-02 ownership**: every domain must match `scope.json`; optional verification by
  a DNS TXT token (`_oslab-websec.<host>`) or `/.well-known/oslab-websec.txt`; the
  token is shown, checked on demand and re-checked monthly.
- **WSD-03 stack inventory**: fill `stack.detected` from `web_technologies`,
  `js_library_vulns`, headers and banners on every scan; the user adds `declared`
  components (with CPE or purl) for what the site does not reveal (database, runtime,
  plugins). Detected and declared stay separate, so a correction is never
  overwritten.
- **WSD-04 import**: from `scope.json` hosts, from a CSV (`host,label,environment,tags`),
  and from the monitor's target list; duplicates merge.
- **WSD-05 UI and agents**: a **Domains** row (later its own page) in the workbench: a
  table with grade, certificate and registration expiry, last check and stack
  chips; add/edit dialog; MCP `websec_portfolio_*` tools (read-only list/get,
  add/update with validation, remove with `confirm: true`).

## Phase 2 — Scheduled checks (WSD-06 … WSD-11)

Generalise the monitor from "preset per target" to **check sets per domain**, each with
its own interval and thresholds:

| Check | Engine source | Default schedule | Signals |
|---|---|---|---|
| Certificate expiry, chain, key size | `ssl_san` (one handshake) | daily | expires in 30/14/7/1 days, chain broken, key < 2048 bit |
| TLS protocol versions | `tls_health`* | weekly | TLS < 1.2 accepted, no TLS 1.3 |
| Domain registration expiry, registrar lock, status | `domain_info` (WHOIS) + new RDAP client | weekly; daily under 30 days | expires in 60/30/7 days, `clientTransferProhibited` missing, status change |
| DNS health, CAA, DNSSEC, email auth | `dns_health`, `email_security` | daily | record removed, DMARC weakened, SPF `+all` |
| Security headers and cookies | `security_analysis`, `cookies_cors` | daily | regression against the last run |
| Secrets, source maps, DOM sinks in served pages | `content_scan` | daily | any new exposure (critical when a secret is served) |
| Exposed standard files | `exposed_files`* | weekly | any new exposure (critical) |
| Vulnerable JS libraries | `js_library_vulns` | daily | new advisory for a loaded version |
| Subdomain takeover, origin exposure | `subdomain_takeover`, `origin_exposure` | weekly | new dangling CNAME |
| Lookalike domains | `lookalike_domains` | weekly | new registration |
| Open ports | `port_exposure`* | weekly | new open service |

\* intrusive: only on verified domains with `activeAuthorized: true`. `tls_health`
completes handshakes for every protocol version and `exposed_files` asks for ten
paths once; both are registered `active=True` in the engine, so a scheduled run
must hold them back exactly like a manual scan without `--active`.

- **WSD-06 RDAP client**: allowlisted like crt.sh/NVD (written reason in
  `knowledge/scope-and-authorization.md`), registry-bootstrap lookup, WHOIS fallback.
- **WSD-07 expiry checks**: certificate and registration expiry as first-class events
  with day thresholds, independent of the posture grade.
- **WSD-08 scheduler**: per-domain, per-check due times in the monitor state; jitter;
  at most one scan at a time; a backlog that never stampedes after sleep or restart.
- **WSD-09 run log**: every scheduled run stored like a workbench run (compare and
  history work unchanged), plus a compact per-check timeline per domain.
- **WSD-10 "test everything" button** per domain (the one-click action): runs every
  enabled check now and opens the result.
- **WSD-11 tests**: pure evaluation tests for each signal with injected clocks and
  fixtures; no network.

## Phase 3 — Notifications (WSD-12 … WSD-16)

- **WSD-12 channels**: native desktop (exists), email (SMTP with STARTTLS, password from
  the keychain), webhook (Slack, Teams, generic JSON; URL stored as a secret), and the
  in-app inbox. Each channel has a "send test" action.
- **WSD-13 routing**: per domain and per severity; immediate or daily digest; quiet hours
  that never hold back `critical`.
- **WSD-14 lifecycle**: acknowledge, snooze (1 d / 7 d / until resolved), escalate when a
  warning worsens, remind while unresolved, resolve automatically when the check
  recovers (extends the current monitor lifecycle).
- **WSD-15 inbox UI**: a notification list with filters, bulk acknowledge, and links to
  the domain, the finding, the guide and Compare runs.
- **WSD-16 agents**: MCP tools to list, acknowledge and snooze (acknowledge/snooze with
  `confirm: true`), and to configure channels without ever returning a secret.

## Phase 4 — CVE Lab (CVE-01 … CVE-09)

A separate lab (`cve-lab/`, its own readiness, engine and dashboard page), because it
crawls public advisory sources rather than a target:

- **CVE-01 sources**: NVD API 2.0 (with an API key from the keychain, rate-limited), OSV,
  GitHub Security Advisories, CISA KEV, EPSS; incremental sync with cursors, ETags and
  backoff; a bounded local store (SQLite or JSONL shards) with retention.
- **CVE-02 normalisation**: one record per CVE with affected products as CPE 2.3 ranges
  and package purls, CVSS v3/v4, EPSS, KEV flag, references, fixed versions.
- **CVE-03 matching**: the portfolio stack inventory (detected and declared, with CPE or
  purl) against affected ranges; version-range semantics per ecosystem; confidence
  levels (exact CPE, vendor+product, name only).
- **CVE-04 prioritisation**: CVSS × EPSS × KEV × exposure (internet-facing, verified
  domain, component seen in the response) → one ordered list per domain.
- **CVE-05 warnings**: "shop.example.com runs nginx 1.24.0, affected by CVE-…; fixed in
  …" through the Phase 3 notifications, with evidence of where the version was seen.
- **CVE-06 crawl hygiene**: only the advisory APIs above, allowlisted; no exploit
  databases, no proof-of-concept downloads, no probing of the user's sites.
- **CVE-07 UI**: per-domain vulnerability list, per-CVE detail, "mark not affected" with
  a reason (stored, auditable), and an export.
- **CVE-08 agents**: MCP read tools (sync status, matches per domain, CVE detail) and a
  triage tool (`not affected` / `accepted risk`, with `confirm: true`).
- **CVE-09 tests**: fixture feeds for each source, matching edge cases (CPE wildcards,
  semver vs. distro versions), no network in tests.

## Checked against the code (P0)

Read on 2026-11-28 at `1ac3121b1`. The module ids in Phase 2 all exist
(`catalog.py` loads 16 checks and 13 plugins), but four assumptions did not
survive the read and the table above now says what the code does.

| Assumption | What the code says | Where it landed |
|---|---|---|
| Certificate expiry, protocol and key size come from `tls_health` + `ssl_san` | `tls_health` is `active=True` (it completes a handshake per version); only `ssl_san` is passive. Splitting the row keeps the daily certificate check passive. | Phase 2 table; WSD-07 evaluates `ssl_san`'s `days_left`, `not_after` and `bits` |
| `exposed_files` and `content_scan` share one row | `exposed_files` is `active=True`; `content_scan` reads pages the crawl already fetched and is passive. They now have separate rows and schedules. | Phase 2 table |
| `domain_info` already reports 60/30/7 | It hardcodes 30 and 90 days and calls `datetime.now()`; the signal needs an injected clock and the lab's 60/30/7 ladder. Its WHOIS parsing is reused, not its thresholds. | WSD-07, `websec/signals.py` |
| A scan names component versions | `web_technologies` yields `{name, kind, evidence}` — a version appears only inside `server`, `powered_by` or an evidence string; `js_library_vulns` yields `{library, version, fixed, reference, severity}`. | The inventory schema parses banners and keeps `evidence` (CVE-05 quotes it) |

Further constraints the plan now carries:

- **Python floor is 3.9** (`web-sec/engine/pyproject.toml`), so engine code stays
  standard-library only and avoids 3.10+ syntax; CI runs 3.11.
- **`Context.infra()` allowlists exactly three hosts** and lives in `context.py`, an
  existing file owned by #422. The RDAP client therefore ships as a new transport
  with its own guard (P3) and is wired into `INFRA_HOSTS` after #422 (P4).
- **Storage** is `config.default_storage()` (`$WEBSEC_STORAGE` aware, 0700, with
  `history/`, `reports/`, `scans/`); `portfolio.json` belongs there beside
  `monitor.json` and `preferences.json`.
- **The monitor already has the state shape** the scheduler extends: `monitor.json`
  is `{version, config, state}`, `due_targets()` skips a target until its interval
  elapsed, and `tick()` writes only when the state changed. `MAX_TARGETS` is 10 there;
  the portfolio allows 200 domains, so per-check due times move to the portfolio
  store rather than widening `monitor.json`.
- **NVD is already reachable** through `Context.infra()` for
  `port_exposure --cve-lookup`. CVE-01 reuses the same host and takes the API key as
  an argument; the key never enters the store, a log line or an MCP result.
- **Native notifications exist** (`notify.send_all(events, enabled=…)`); Phase 3
  adds channels beside it rather than replacing it.

### The stack inventory schema

`websec/inventory.py` (new file, covered by `tests/test_inventory.py`) is the one
record WSD-03 writes and CVE-03 reads:

```json
{"product": "nginx", "name": "Nginx", "vendor": "nginx", "version": "1.24.0",
 "kind": "server", "source": "web_technologies", "evidence": "server: nginx/1.24.0",
 "at": "2026-12-01T10:00:00Z", "cpe": "", "purl": ""}
```

- `product` is the stable slug; `name` is what the source said. `kind` is one of
  server, framework, cms, language, runtime, cdn, hosting, database, library,
  analytics, monitoring, support, os, service.
- Detected components carry a scan-module `source` (`web_technologies`,
  `js_library_vulns`, `headers`, `banner`) and never a CPE or purl. Declared
  components carry `source: "declared"` and at least one of version, CPE 2.3 or
  purl; that is the owner's correction and the next scan cannot overwrite it.
- `evidence` is the bounded text the version was seen in, which CVE-05 quotes;
  `at` is the observation time. `from_report()` reads only `ok` module outcomes.
- `split_cpe()` and `split_purl()` turn a declared identity into the fields the
  matcher needs, so CVE-03 never re-parses strings.

## Out of scope

Active exploitation or verification of a CVE against a site, fetching exploit code,
scanning domains outside the scope, storing secrets in the repository, and any hosted
or multi-tenant service.

## Verification for each phase

Engine: `cd web-sec/engine && python3 -m pytest -q` (and `cve-lab/engine` later).
Console: `android-lab/lab/tests/test_websec_console.py`, `test_mcp_websec.py`.
Dashboard: `npm run check`, `npm run test:i18n`, the new e2e cases, `scripts/e2e.sh
--changed` in an owner-approved mode. Graph: `lat check` with a `lat.md/web-sec.md`
section per phase (and `lat.md/cve-lab.md` for Phase 4).

## Parallel implementation beside #422 and #423

Added 2026-11-28. The Web Sec Lab has landed, so work starts now, in this branch and
PR (batches below replace "one PR per item" for this run). #422 is changing the Web Sec
Lab and #423 the other labs at the same time.

| Batch | Items | When | % | Status |
|-------|-------|------|---|--------|
| P0 | Check this plan against current code; fix names and assumptions; define the stack inventory schema shared by WSD-03 and CVE-03 | now | 0 → 5 | done 2026-11-28 |
| P1 | CVE-01, 02, 06, 09: `cve-lab/engine`, sources, normalised records, bounded store, offline fixtures | now | 5 → 25 | done 2026-11-28 |
| P2 | CVE-03, 04: matching and priority as pure code over the inventory schema | now | 25 → 35 | done 2026-11-28 |
| P3 | New engine modules only: portfolio store (WSD-01), RDAP client (WSD-06), expiry and signal evaluation (WSD-07, 11), with injected transports and clocks | now | 35 → 45 | done 2026-11-28 |
| P4 | Merge #422, then wire portfolio, ownership, inventory and import: WSD-01 CLI, 02–05; RDAP allowlist | after #422 | 45 → 60 | partly 2026-11-28: CLI, verification, import and record done; console, MCP and workbench pending |
| P5 | Scheduler, timeline, "test everything": WSD-08–10 | after #422 | 60 → 70 | not started |
| P6 | Notifications: WSD-12–16 | after #422 | 70 → 82 | not started |
| P7 | CVE Lab console, readiness, bundle, dashboard, warnings and MCP: CVE-05, 07, 08 | after #422 | 82 → 95 | not started |
| P8 | `lat.md`, translations, scope entries, CI on all platforms | after #422 | 95 → 100 | not started |

Progress at the 2026-11-28 stop: **45%**. #422 (`fix/websec-installed-app`) is
merged into `master` (`f2ba61703`), so P4 is open: the portfolio CLI, ownership
and inventory wiring, the import path and the RDAP allowlist entry may now touch
existing files. What landed before that merge is the engine-only CVE Lab (P1,
P2), the portfolio store, the RDAP client and the expiry signals (P3). Per-item
notes, the two formerly parked test files, and what is verified and unverified
are in [the TODO](TODO-websec-domain-portfolio.md).

| Files | Rule while #422 is open |
|-------|-------------------------|
| `cve-lab/**`, `lat.md/cve-lab.md`, new files under `web-sec/engine/` | this PR |
| Existing files under `web-sec/**`, `console/websec_*`, `console/mcp_websec.py`, Web Sec widgets, apps, views and `lat.md/web-sec.md`, `console/scope_guard.py` | #422: do not edit |
| `app/scripts/stage-runtime.mjs` and test, `app/src-tauri/src/runtime.rs`, `.github/workflows/unit.yml` | #422: wait until merged |
| `console/oslab.py`, `console/mcp_ui.py`, `console/mcp_server.py`, `console/mcp_verification.json`, locale catalogs, dashboard shell, `lat.md/lat.md` | shared with #423: small own entries only, no reformatting |

- The plan's principles stay: scope and ownership first, passive by default, defensive
  only, secrets never in the repository or JSON stores.
- New sources are advisory APIs only. Tests use fixtures and no network.
- #422 is merged; the PR is marked ready once P4–P8 checks pass.
