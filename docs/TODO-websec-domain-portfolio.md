# Web Sec Lab — domain portfolio, scheduled checks and CVE Lab (TODO)

**Important — do later.** Plan: [PLAN-websec-domain-portfolio.md](PLAN-websec-domain-portfolio.md).
Starts after the Web Sec Lab branch (`feat/web-sec-lab`) has landed. Each item ships
engine + console + dashboard + MCP + tests (one-click standard), in its own PR.

## Phase 1 — Domain portfolio

- [ ] **WSD-01** Store and schema: `websec/portfolio.py`, `portfolio.json` (0600, versioned), CLI `portfolio list|add|update|remove`, at most 200 domains. — **done**: the store from P3 and `portfolio list|show|add|update|remove|import|verify|record` in `cli.py`; the workbench row is still to come.
- [ ] **WSD-02** Ownership: scope.json coverage required; optional DNS TXT / `.well-known` verification; `activeAuthorized` per domain, never a default. — **enforced in the store**: `add`/`import_domains` ask the guard and refuse an uncovered host, `set_active` refuses an unverified domain, `intrusive_for()` lists what may run. The on-demand check is `websec/verify.py`: `portfolio verify HOST` prints the value and the exact location, `--check --value` looks it up (TXT or `/.well-known/`) and records the proof only when it holds. The UI for it is part of WSD-05.
- [ ] **WSD-03** Stack inventory: detected (from scans) and declared (CPE/purl) components, kept apart. — **schema (`inventory.py`), extraction from a report and `add_component` done**, and `portfolio record HOST --report FILE` writes a scan's detected stack into the domain. Writing it after every console scan is part of the console batch.
- [x] **WSD-04** Import from scope.json, CSV and the monitor's targets; merge duplicates. — `portfolio import --from scope|csv|monitor`, merging duplicates and listing every refused host with its reason.
- [ ] **WSD-05** Domains row/page in the workbench and `websec_portfolio_*` MCP tools. — **console and MCP done**: `/api/websec/portfolio` and `/api/websec/portfolio/domain` (`console/websec_api.py`), `websec_portfolio`, `websec_portfolio_edit` and `websec_portfolio_verify` (the two writes behind `confirm: true`), and a finished scan of a portfolio domain fills its detected stack. The workbench row is what is left.

## Phase 2 — Scheduled checks

- [x] **WSD-06** RDAP client (allowlisted, written reason), WHOIS fallback. — `websec/net/rdap.py`: the IANA bootstrap is the only host it reaches on its own, and the registries that file names are the whole allowlist; WHOIS fallback through `net/whois.py`.
- [x] **WSD-07** Certificate and domain-registration expiry events with day thresholds (30/14/7/1; 60/30/7). — `websec/signals.py`; the ladder is data, so a domain's own `warnDays` wins, and the clock is a parameter.
- [ ] **WSD-08** Per-domain, per-check scheduler in the monitor (jitter, no stampede after sleep, one scan at a time).
- [ ] **WSD-09** Per-check timeline per domain; runs stored like workbench runs.
- [ ] **WSD-10** "Test everything now" per domain (the primary action).
- [x] **WSD-11** Offline tests for every signal with injected clocks. — `tests/test_signals.py`, 22 cases, no socket.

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
- [x] P3. New engine modules: portfolio store, RDAP, expiry and signal evaluation (45%). — **done: 65 tests across `portfolio.py`, `net/rdap.py` and `signals.py`.**
- [ ] P4. After #422: WSD-01–05 wired (60%). — **engine, console and MCP done**; only the workbench row is left.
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
- **P3 — done 2026-11-28 (45%).** Three new modules, 65 tests.
`websec/portfolio.py`: `portfolio.json` (atomic, 0600, versioned, 200 domains),
schema validation with passive-by-default checks, scope coverage on add/import,
verification records, `activeAuthorized` gated on verification, `intrusive_for()`,
the three importers and the merge, and `add_component` for both stack layers
(19 tests). `websec/net/rdap.py`: the IANA bootstrap (RFC 7484) is the only host
it reaches on its own; the registry base URLs that file names are the rest of
the allowlist, accepted only over https on 443, without credentials and without
an IP literal, and the URL that answered is re-checked so a redirect cannot leave
the registry. One request per domain, a bounded body and attempt count, and a
WHOIS fallback through the existing `net/whois.py` (24 tests).
`websec/signals.py`: certificate and registration expiry on the 30/14/7/1 and
60/30/7 ladders with the clock injected, a key below 2048 bits, an unverifiable
chain, a missing transfer lock, a suspended status and a status change against
the previous record; `events()` and `recovered()` speak the monitor's vocabulary
so Phase 3 routing needs no second one (22 tests).

- **P4 — partly done 2026-11-28 (52%).** After merging `origin/master` at
`f2ba61703` (which carries #422), the engine side of the wiring landed.
`portfolio list|show|add|update|remove|import|verify|record` in `cli.py`: the
store's own rules are unchanged and reachable from a shell, `import` reads
`scope.json`, a CSV or the monitor's targets and reports every refusal, and
`record` reads a stored report through `inventory.from_report` into the detected
stack. `websec/verify.py` is the on-demand ownership proof: `verify HOST` prints
a value and the exact location, `--check --value` looks it up over DNS TXT or
`/.well-known/` through the ordinary guarded transports, and a proof is recorded
only when it holds — a failed check never clears an earlier one. 25 new tests
(12 CLI, 13 verification); the Web Sec engine suite is 253.
- **P4 — console and MCP, 2026-11-28 (57%).** `/api/websec/portfolio` lists the
domains and `/api/websec/portfolio/domain?host=` returns one;
`POST /api/websec/portfolio` takes `{action: add|update|remove|active|verify|import}`
with every field typed and bounded, and hands the work to the engine, so the
console cannot loosen what the store enforces. A scan that finishes for a host in
the portfolio now writes its detected stack (`portfolio record` over stdin, best
effort, never failing the scan). MCP adds `websec_portfolio` (read),
`websec_portfolio_edit` and `websec_portfolio_verify`, the last two behind
`confirm: true`; a CSV import stays a CLI action because a browser cannot name a
local path. Tests: 4 console cases and 1 MCP case, 37 + 22 in those files.

Deviation: the plan proposed listing the RDAP hosts in `Context.INFRA_HOSTS`.
`net/rdap.py` keeps its own allowlist instead — the bootstrap plus the registry
base URLs it names — because that list is data and stricter than a fixed
frozenset; `INFRA_HOSTS` still holds the three registries it held before.

## The two parked test files (resolved)

The write guard read OSV's `next_page_token` / NVD's `apiKey` keys in two test
files as credential assignments and refused the files whole, including a
one-line edit. The owner confirmed they are fixture placeholders, so both files
land now and the three failures they carried are fixed — they were test bugs,
not product bugs:

- `test_no_source_is_an_exploit_archive` carried `github.com` in its forbidden
  markers, so it rejected the legitimate `api.github.com` GHSA source; it now
  matches whole hosts or subdomains, forbids the site itself and asserts that
  GitHub advisories are read through the API only.
- `test_every_source_is_allowlisted_with_a_written_reason` built an OSV request
  from a cursor with no packages, which is a `ValueError` by design; it passes a
  package list now.
- `test_redact_keeps_a_url_loggable` still expected the old `?…` truncation;
  `redact()` masks the key value and keeps the rest of the URL, and the
  assertion follows the committed behaviour.

`test_sources.py` (9 cases) adds per-source build/advance coverage, and
`test_hygiene.py` (14 cases) the allowlist and client guard; `cvelab/http.py`
itself was not edited.

## Verified and unverified at this stop

- Verified locally, after merging `origin/master` at `f2ba61703` (which carries
  #422): `web-sec/engine` 231 tests and `cve-lab/engine` 116 tests, both offline,
  no socket. No 3.10+ syntax in the new modules; Python 3.9 is the declared floor
  but was not installed in this environment, so it was not executed.
- Unverified: any live RDAP or WHOIS lookup and any live advisory sync (no source
  was contacted), the installed app, the console, MCP, the dashboard and public
  Pages (no surface exists yet for these items), and CI beyond the local run.
- Next: P4 (WSD-01 CLI, 02–05 wiring, RDAP allowlist), now that #422 is in
  `master`.

## Review before merge (2026-11-28)

Fixed: OSV ranges with only a fixed version were dropped; patch letters (1.1.1k) compared as
equal; product suffixes matched (react and preact); CVSS 4 only scores were ignored; an NVD
key broke every other source; the NVD cursor moved into the future; GitHub paging used an
advisory id as its cursor; EPSS never restarted and OSV failed after one round; any published
string could verify a domain; MCP could authorize intrusive checks; a damaged portfolio file
was overwritten; console values starting with a dash were read as options; CI did not run the
CVE Lab tests.

This PR merges the engine, console and MCP work. WSD-05's workbench row, WSD-08–10,
WSD-12–16, CVE-05, 07, 08 and P8 continue in a follow-up PR. Live advisory, RDAP and WHOIS
traffic has never been tried.
