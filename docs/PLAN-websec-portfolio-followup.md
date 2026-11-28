# Plan: finish the domain portfolio, scheduled checks, notifications and the CVE Lab

Follow-up to #336, which merged the engine, console and MCP part (P0–P3 and most of
P4). The designs, principles and out-of-scope list in
[PLAN-websec-domain-portfolio.md](PLAN-websec-domain-portfolio.md) still apply; this file
orders what is left. Tracking: [TODO-websec-portfolio-followup.md](TODO-websec-portfolio-followup.md).

## Starting point (checked on 2026-11-28)

- Portfolio store, ownership proof, stack inventory, RDAP and expiry signals exist in
  `web-sec/engine/websec/`; console routes and three MCP tools exist; there is no
  dashboard view.
- `cve-lab/engine/cvelab/` has sources, store, sync, matching and priority, but **no
  command line, console adapter, lab registration or bundle entry**, so nothing runs it.
- Nothing schedules per-domain checks or turns expiry signals into events.
- No live advisory, RDAP or WHOIS request has ever been made.
- No way to remove a verification from the CLI, console or MCP (`clear_verification`
  is only a store function).

## Batches

The percentage is cumulative from 0 to 100.

| Batch | Work | % |
|-------|------|---|
| F0 | Verify the starting point against current code; confirm the live API shapes with the owner's permission (GitHub paging, NVD date window, EPSS page size) | 0 → 5 |
| F1 | WSD-05 Domains row: list, add, edit, remove, verify and unverify, authorize intrusive checks (human only), stack chips, import from scope and monitor; e2e and 7 locales | 5 → 22 |
| F2 | WSD-08–10: per-domain, per-check scheduler in the monitor, expiry signals as events, per-check timeline, "test everything now" | 22 → 40 |
| F3 | WSD-12–15: desktop, email, webhook and inbox channels, routing, digests, quiet hours, acknowledge, snooze, escalate, resolve; inbox view | 40 → 62 |
| F4 | WSD-16: notification MCP tools; no secret ever returned | 62 → 67 |
| F5 | CVE Lab runnable: command line, console adapter, readiness, lab registration, app bundle, scheduled sync | 67 → 78 |
| F6 | CVE-05, 07, 08: warnings with evidence, dashboard views, triage, MCP tools | 78 → 92 |
| F7 | `lat.md/cve-lab.md`, scope and authorization reasons for every source, translations, verification proofs, CI on all platforms | 92 → 100 |

## Rules

- A person authorizes: no MCP tool turns on intrusive checks, edits the scope or
  records a verification the lab did not issue.
- Secrets (SMTP password, webhook URL, API key) live in the OS keychain or an
  env-referenced file, never in a store, log, report or MCP result.
- Scheduled checks stay passive unless the domain is verified and authorized.
- New network destinations need a written reason and an allowlist. Tests are offline.
- Files shared with #423 (`console/oslab.py`, MCP server, UI and verification files,
  locale catalogs, dashboard shell, `app/scripts/stage-runtime.mjs`, `runtime.rs`,
  `scripts/run-tests.sh`) get small own-lab additions without reformatting.

## Not in scope

Exploitation or verification of a CVE against a site, exploit code, targets outside the
scope, and any hosted service.
