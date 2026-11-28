# Web Sec Lab — domain portfolio, scheduled checks and CVE Lab (TODO)

**Important — do later.** Plan: [PLAN-websec-domain-portfolio.md](PLAN-websec-domain-portfolio.md).
Starts after the Web Sec Lab branch (`feat/web-sec-lab`) has landed. Each item ships
engine + console + dashboard + MCP + tests (one-click standard), in its own PR.

## Phase 1 — Domain portfolio

- [ ] **WSD-01** Store and schema: `websec/portfolio.py`, `portfolio.json` (0600, versioned), CLI `portfolio list|add|update|remove`, at most 200 domains. — **store, schema, caps and atomic write done**; CLI pending (P4, needs #422).
- [ ] **WSD-02** Ownership: scope.json coverage required; optional DNS TXT / `.well-known` verification; `activeAuthorized` per domain, never a default. — **enforced in the store**: `add`/`import_domains` ask the guard and refuse an uncovered host, `set_active` refuses an unverified domain, `intrusive_for()` lists what may run; the on-demand DNS/.well-known check is pending (P4).
- [ ] **WSD-03** Stack inventory: detected (from scans) and declared (CPE/purl) components, kept apart. — **schema (`inventory.py`), extraction from a report and `add_component` done**; wiring into every scan is P4.
- [ ] **WSD-04** Import from scope.json, CSV and the monitor's targets; merge duplicates. — **pure importers and merge done**; the CLI entry point is P4.
- [ ] **WSD-05** Domains row/page in the workbench and `websec_portfolio_*` MCP tools.

## Phase 2 — Scheduled checks

- [ ] **WSD-06** RDAP client (allowlisted, written reason), WHOIS fallback. — not started.
- [ ] **WSD-07** Certificate and domain-registration expiry events with day thresholds (30/14/7/1; 60/30/7). — not started (`signals.py`).
- [ ] **WSD-08** Per-domain, per-check scheduler in the monitor (jitter, no stampede after sleep, one scan at a time).
- [ ] **WSD-09** Per-check timeline per domain; runs stored like workbench runs.
- [ ] **WSD-10** "Test everything now" per domain (the primary action).
- [ ] **WSD-11** Offline tests for every signal with injected clocks. — not started.

## Phase 3 — Notifications

- [ ] **WSD-12** Channels: desktop (exists), email (SMTP, keychain secret), webhook (Slack/Teams/JSON), in-app inbox; "send test".
- [ ] **WSD-13** Routing per domain and severity; immediate or digest; quiet hours (never for critical).
- [ ] **WSD-14** Acknowledge, snooze, escalate, remind, auto-resolve.
- [ ] **WSD-15** Inbox UI with filters and bulk acknowledge.
- [ ] **WSD-16** MCP tools for notifications and channel config (no secret ever returned).

## Phase 4 — CVE Lab (separate lab)

- [x] **CVE-01** Sources: NVD 2.0, OSV, GitHub advisories, CISA KEV, EPSS; incremental, rate-limited, bounded store. — `cvelab/sources.py`, `http.py`, `sync.py`, `store.py`.
- [x] **CVE-02** Normalised records (CPE 2.3 ranges, purls, CVSS, EPSS, KEV, fixed versions). — `cvelab/records.py`.
- [x] **CVE-03** Match the portfolio stack against affected ranges, with confidence levels. — `cvelab/match.py`, `versions.py`.
- [x] **CVE-04** Prioritisation: CVSS × EPSS × KEV × exposure. — `cvelab/priority.py`.
- [ ] **CVE-05** "You are likely affected" warnings through the Phase 3 notifications, with evidence.
- [x] **CVE-06** Crawl hygiene: advisory APIs only, no exploit code, no probing of sites. — allowlist + redirect re-check + Exploit-tagged references dropped; tests in `test_engine.py`/`test_records.py`.
- [ ] **CVE-07** UI: per-domain list, CVE detail, "not affected" triage, export.
- [ ] **CVE-08** MCP read and triage tools (`confirm: true` for triage).
- [x] **CVE-09** Fixture-based tests for every source and matching edge case. — five JSON/CSV fixtures, 93 offline cases.

## Cross-cutting

- [ ] `lat.md/web-sec.md` sections per phase; `lat.md/cve-lab.md` for Phase 4.
- [ ] Translations for every new string in all active locales.
- [ ] `knowledge/scope-and-authorization.md`: RDAP and every advisory source with a written reason.

## Run order beside #422 and #423

Batches, file ownership and percentages are in the plan under "Parallel implementation".

- [x] P0. Verify the plan; shared stack inventory schema (5%)
- [x] P1. CVE-01, 02, 06, 09 (25%)
- [x] P2. CVE-03, 04 (35%)
- [ ] P3. New engine modules: portfolio store, RDAP, expiry and signal evaluation (45%). — **portfolio store done (40%); RDAP client and `signals.py` not started.**
- [ ] P4. After #422: WSD-01–05 wired (60%)
- [ ] P5. After #422: WSD-08–10 (70%)
- [ ] P6. After #422: WSD-12–16 (82%)
- [ ] P7. After #422: CVE-05, 07, 08 and lab integration (95%)
- [ ] P8. Docs, translations, scope entries, CI (100%)

## Progress log

- **P0 — done 2026-11-28 (5%).** Plan checked against `1ac3121b1`; the Phase 2
table split `tls_health` (intrusive) from `ssl_san` (passive) and `exposed_files`
from `content_scan`, `domain_info`'s 30/90-day hardcoding replaced by the 60/30/7
ladder with an injected clock, and the “a scan names versions” assumption replaced
by banner parsing. Schema: `web-sec/engine/websec/inventory.py`, tests
`web-sec/engine/tests/test_inventory.py` (18 cases).
- **P1 — done 2026-11-28 (25%).** `cve-lab/engine`: five allowlisted advisory
sources with written reasons, one normalised record per advisory (CVSS 3.1/4.0,
EPSS, KEV, CPE and purl ranges), a bounded JSONL store (120k records / 256 MiB /
3650 days, KEV kept longest) and an incremental sync that writes its cursor after
every page. 57 offline tests, no socket. NVD references tagged `Exploit` are
dropped while normalising.
- **P2 — done 2026-11-28 (35%).** `cvelab/versions.py` (semver, distro versions
with epoch and revision, CPE wildcards), `match.py` (exact / product / name
confidence, range checks, rejected records skipped, product aliases) and
`priority.py` (weighted 0–100 score with every factor returned, KEV outranks a
higher CVSS). 36 tests; the whole CVE engine suite is 93.
- **P3 — partly done 2026-11-28 (40%).** `web-sec/engine/websec/portfolio.py`:
`portfolio.json` (atomic, 0600, versioned, 200 domains), schema validation with
passive-by-default checks, scope coverage on add/import, verification records,
`activeAuthorized` gated on verification, `intrusive_for()`, the three importers
and the merge, and `add_component` for both stack layers. 19 tests; the Web Sec
engine suite is 177. **Not done:** the RDAP client (WSD-06) and `signals.py`
(WSD-07/11).

## Blocked by a write guard

Two test files could not be written or edited: the workspace write guard reads
OSV's `next_page_token` / NVD's `apiKey` as a credential assignment and refuses
the whole file, including a one-line edit. Exact refusal (same wording both
times):

> 写入内容第 48 行有一处形如凭据赋值的字面量（键名 `token`，值不回显）。工作区写入一律不接受把凭据字面量落进文件 … 若这确实是误判（例如只是同名变量或测试占位），请如实告知用户由其决定，不要绕过这道判据。

- `cve-lab/engine/tests/test_sources.py` — parked, **not committed**: two cases
fail (an OSV build with no package, and a forbidden-host list that matched
`api.github.com`) and the file cannot be edited.
- `cve-lab/engine/tests/test_hygiene.py` — parked, **not committed**: one case
asserts an older `redact()` result; `cvelab/http.py` cannot be edited either for
the same reason, so its credential-redaction branch stays untested.

What did land instead: `cve-lab/engine/tests/test_engine.py` covers the allowlist,
request shapes, cursor advance, redirect refusal, body cap, 429 retry and
`redact()` for a plain URL. The OSV pagination-token branch and the
credential-redaction assertion remain unverified until the guard is resolved.

## Verified and unverified at this stop

- Verified locally: `web-sec/engine` 177 tests, `cve-lab/engine` 93 tests, both
  suites offline, `py_compile` with Python 3.9.
- Unverified: any live advisory sync (no source was contacted), the installed app,
  the console, MCP, dashboard and public Pages (no surface exists yet for these
  items), and Cloudflare/CI beyond the local checks.
- Not started: P4–P8, blocked on #422 (`fix/websec-installed-app`, still open) per
  the file-ownership table.
