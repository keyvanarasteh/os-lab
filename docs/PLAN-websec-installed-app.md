# Plan: Web Sec Lab works out of the box in the installed app

Reported on 2026-11-28 from the installed macOS app: the sidebar shows **N/A**, the
workbench shows **Unavailable** with four setup messages, and the page has no spacing.
The goal is a lab that is embedded in every installer and sets itself up on macOS,
Windows and Linux. Tracking: [TODO-websec-installed-app.md](TODO-websec-installed-app.md).

## Findings

| # | Symptom | Cause | Evidence |
|---|---------|-------|----------|
| F1 | "The web-sec lab folder is missing", N/A, Unavailable | `web-sec` is not in the app's bundle list | `INCLUDE` in `app/scripts/stage-runtime.mjs` selects 0 of 81 tracked `web-sec` files; the app data folder has no `web-sec/` |
| F2 | "Install Python 3.9+" | False message. With no engine there is no readiness report, so the Python version reads as missing | `console/websec_control.py#lab_status`; a copy that includes `web-sec` reports Python found |
| F3 | "Run ./labctl websec setup, or point WEBSEC_STORAGE…" | Same false negative for storage. The command also means nothing to an app user, and `labctl` is a Bash script | same function |
| F4 | "Copy console/scope.example.json to scope.json" | Real: nothing creates a scope, and the dashboard cannot create one | with `web-sec` present this is the only message left |
| F5 | Content touches the window edges | Both Web Sec pages use a bare `<main className="space-y-…">`; other labs add width and padding | `dashboard/src/views/web-sec/pages.tsx`, `public-page.tsx` |
| F6 | Not visible yet: stopping a scan on Windows | `os.killpg` does not exist on Windows; the `AttributeError` is not caught | `console/websec_api.py#WebSecAPI.cancel` (read from code, not run on Windows) |
| F7 | Not visible yet: DNS on Windows | Without `/etc/resolv.conf` the engine silently uses `1.1.1.1` and `9.9.9.9`, so target names go to public resolvers and internal names fail | `web-sec/engine/websec/net/dns.py#_system_servers` (read from code) |
| F8 | Not visible yet: monitor alerts on Windows | No Windows notifier, so alerts are skipped | `web-sec/engine/websec/notify.py#command` |

How F1 was checked: `console/`, `web-sec/` and `labctl` were exported to an empty
folder. Readiness there was `needs-setup` with only the scope message, and `ready`
after adding a scope. The engine has no third-party dependencies and its tracked
files are about 0.4 MB.

## Fixes and reasoning

The percentage is cumulative progress from 0 to 100.

### Phase 1: embed the lab (0 → 30%)

1. **Bundle `web-sec`** (10%). Add it to `INCLUDE`, and its entry points to
   `REQUIRED` and to `BUNDLE_FILES` in `app/src-tauri/src/runtime.rs`.
   *Why:* fixes F1–F3 at the source. The two lists make a release without the lab
   fail instead of shipping.
2. **Guard against the next omitted lab** (20%). A test that every lab folder in
   `console/oslab.py#LABS` is bundled.
   *Why:* `web-sec` was added to the console and never to the bundle; nothing noticed.
3. **Check the staged copy** (30%). A test stages the runtime files into a temporary
   folder and runs `web-sec/run.py status --json` from there.
   *Why:* a file list can be complete while the engine still cannot import or find
   `console/scope_guard.py`.

### Phase 2: set itself up (30 → 65%)

4. **Create storage automatically** (36%). The console runs the engine's idempotent
   `setup` when the lab is installed and storage is missing.
   *Why:* it downloads nothing and only creates private folders, so there is nothing
   to ask. Storage is already preserved across app updates.
5. **Create a local-only starter scope** (44%). When no manifest exists, write
   `scope.json` with loopback hosts only (`127.0.0.0/8`, `::1`, `localhost`) and empty
   package, device and path lists. Never overwrite an existing file, valid or not, and
   respect `OSLAB_SCOPE_FILE`. Label it in the UI as created by os-lab.
   *Why:* the lab becomes ready without authorizing anything beyond this computer. The
   manifest is shared with other labs, so the starter must not grant them anything.
   The example file is not used because it also lists private ranges, packages and devices.
6. **Scope editor in the dashboard** (56%). Show hosts and expiry; add and remove
   hosts through a typed endpoint that validates with `console/scope_guard.py`,
   writes atomically with mode 0600, and requires the operator to state who authorized
   testing. No MCP tool can widen the scope.
   *Why:* without it, scanning a real target still means editing JSON in a hidden app
   folder. Widening scope stays a deliberate human action.
7. **Honest readiness messages** (61%). Report Python and storage only when they
   were actually checked; otherwise report why the engine did not answer. Replace
   terminal commands with in-app actions, keeping commands only for a git checkout.
   *Why:* three of the four messages in the report pointed at the wrong problem.
8. **Python per platform** (65%). Confirm the lab runs on the interpreter the app
   already finds or installs (3.11+) and add no second setup path.
   *Why:* the engine needs 3.9+, so the app's own interpreter is enough.

### Phase 3: platform behaviour (65 → 80%)

9. **Cancel on Windows** (70%). Stop the process tree with `taskkill /T /F` on
   Windows and keep process groups elsewhere; cover scan and bulk jobs.
10. **System DNS on Windows** (77%). Read the configured resolvers (PowerShell
    `Get-DnsClientServerAddress`, fixed arguments); if none can be read, say in the
    report that public resolvers were used.
    *Why:* silently sending target names to a third party is the wrong default.
11. **Monitor alerts on Windows** (80%). Either add a notifier with fixed arguments
    or state in the Monitor row that alerts show only in the dashboard.

### Phase 4: pages and navigation (80 → 92%)

12. **Page spacing** (85%). Give both pages the container other labs use
    (`mx-auto flex w-full max-w-5xl flex-col gap-5 p-4 sm:p-6`) and review the header,
    banner and row spacing at narrow, normal, wide and right-to-left layouts.
13. **Unavailable state** (89%). When the lab cannot run, show one explanation with
    its fix instead of a disabled form followed by empty rows. Re-check the red dot on
    Scan options, which comes from preferences failing to load.
14. **Sidebar badge** (92%). Verify it reads Ready after automatic setup and updates
    without a reload.

### Phase 5: prove it (92 → 100%)

15. **Tests, translations and docs** (96%). Console and engine tests for items 4–11,
    an end-to-end spec for first run, translations for the seven locales, and
    `lat.md/web-sec.md`.
16. **Installed-app check** (100%). CI builds on three platforms; open the macOS app
    on a clean data folder and one upgraded from 0.4.17; Windows and Linux first run
    is verified by CI smoke steps or reported as unverified.

## Decision for review

Item 5 creates a loopback-only scope without asking. The alternative is a one-click
"Allow this computer" button, which is stricter but leaves the lab showing Setup on
first launch. The plan takes the automatic option because the request asks for
automatic setup and the grant covers only this computer.

## Not in scope

Domain portfolio, scheduled portfolio checks and the CVE Lab are planned separately
in #336.

## Part B: every Web Sec feature in MCP

Added on 2026-11-28 at the owner's request. Start after Part A (fixes 1–16) is done,
in the same branch and PR. Part B has its own 0–100 scale; Part A percentages are
unchanged. The goal is that every lab feature is usable through the os-lab MCP server,
with a widget or MCP App wherever a person needs to see or decide something.

### Current state (read from code, not tried in a UI host)

`console/mcp_websec.py` already has 22 `websec_*` tools, three widgets (status,
review, report), one app (workbench) and the `websec_scoped_scan` prompt.

| # | Gap | Evidence |
|---|-----|----------|
| G1 | Scan options `cveLookup`, `timeout` and `deadline` are not reachable | the console accepts them (`PAYLOAD_KEYS`); `SCAN` and `_scan_payload` omit them |
| G2 | PDF and DOCX reports are not reachable | `websec_report` lists five text formats; the console has `binary_report` |
| G3 | No tool for plugins and their load errors, or for doctor and setup | `WebSecAPI.plugins`, engine `doctor` and `setup` |
| G4 | Scope contents cannot be read | no scope tool; `/api/websec/scope` returns only readiness. Fix 6 adds the data |
| G5 | CLI-only features: scan diff, severity gate and baseline, report cover fields, bulk CSV and concurrency, compare gate | `web-sec/engine/websec/cli.py#build_parser`; the console does not accept them |
| G6 | The workbench app always shows "No runs yet" | it reads `runs`, `items` or `history`; the engine returns `entries` |
| G7 | The status widget shows empty scope and storage and no requirements | it reads `scope`, `summary` and a storage object; status returns `requirements`, `reasons` and a storage path |
| G8 | The review widget hides a scope refusal and which checks will run | it ignores `scope.allowed`, `runs` and `note` |
| G9 | The report widget prints raw text and cuts it at 12,000 characters without saying so | `console/mcp_widgets/websec/report.html` |
| G10 | The workbench app uses `alert()` and prints preferences as raw JSON | `console/mcp_apps/websec/workbench.html`; sandboxed frames may block dialogs |
| G11 | No widget for history, compare, job, bulk, monitor, stats, catalogue, guides, preferences or run management | `console/mcp_widgets/websec/` |
| G12 | `websec_scan`, `websec_bulk` and `websec_monitor_run` declare `openWorldHint: false` although they contact targets | annotation loop in `console/mcp_websec.py` |
| G13 | Verification says widgets and apps are `verified` despite G6–G8 | `console/mcp_verification.json` |

### Rules

- Same console API, engine and scope guard as the dashboard; no second implementation.
- Tools take typed values only: never a path, URL, command or file content. CLI
  options that take paths (`--scope`, `--out`, `--progress`, bulk file) stay out.
- No MCP tool adds to or edits the scope. Scope is read-only over MCP.
- `confirm: true` stays required for intrusive scans and deletions. A widget button
  never sets it without a visible confirmation of what will happen.
- Every tool keeps a useful text result for hosts without UI.
- Widgets are self-contained (empty CSP domains), escape all scanned data (it comes
  from untrusted targets), follow host theme variables, work at narrow width, and
  show loading, empty, refused and error states.
- Keep `macos_task` refusing `websec_*` tools.

### Batches

The percentage is cumulative within Part B. Each batch ends with tests, a commit and a
push.

| Batch | Features | Tools | Widgets and apps | % |
|-------|----------|-------|------------------|---|
| B0 | Inventory and contract | Feature matrix: every dashboard row, console route and CLI command mapped to a tool, a UI and a test; fix G12; reset G13 to `pending` | Shared escaping, state and theme helpers; test fixtures taken from real engine output | 0 → 10 |
| B1 | Readiness, setup, scope | status; add doctor, setup, scope read, plugins (G3, G4) | Fix status (G7); setup view | 10 → 22 |
| B2 | Catalogue, guides, preferences | existing tools | Catalogue, guides and preferences widgets | 22 → 32 |
| B3 | Review and scan | add G1 options; job progress; cancel | Fix review (G8); live job widget with per-check state and cancel | 32 → 48 |
| B4 | Reports and exports | add PDF and DOCX with cover fields (G2, G5) | Fix report (G9): grade, severity filters, per-check detail, guide links | 48 → 62 |
| B5 | History, compare, run management | scan diff, baseline and severity gate (G5); stats, favourite, delete, clear | History, compare and stats widgets with confirmed deletion | 62 → 74 |
| B6 | Bulk and monitor | bulk CSV and concurrency (G5); monitor tools | Bulk results and monitor widgets with config editing | 74 → 84 |
| B7 | MCP Apps | one tool per app that needs one | Fix workbench (G6, G10); apps for scan, reports and history, monitor, setup | 84 → 92 |
| B8 | Prove and document | tool, resource, annotation and refusal tests | UI host tests per widget and app; prompts, `console/mcp_skills/websec`, plugin docs, `lat.md/web-sec.md`, verification proofs | 92 → 100 |

Notes:

- G5 features need a typed console parameter before the MCP argument. Return large or
  binary results with an explicit size cap and say when something was cut.
- Mark a verification entry `verified` only with a test or artifact that exercises
  that widget or app. Say which UI hosts were not tried.
- If a feature should stay out of MCP, record it in the matrix as not applicable with
  the reason.

## Part B progress (2026-11-28)

Batches B0–B7 are implemented on `fix/websec-installed-app`; B8 remains. The inventory is
[WEB_SEC_MCP_MATRIX.md](WEB_SEC_MCP_MATRIX.md).

- **B0:** open-world annotations for the three tools that contact a target (G12), verification
  entries reset to `pending` where they only proved that the HTML reads (G13), a shared widget
  kit (`console/mcp_widgets/websec/_kit.js`, injected by `console/mcp_ui.py`) and a report
  fixture captured from the engine's own report builder.
- **B1:** `websec_doctor`, `websec_setup` and `websec_plugins`; the status widget now reads the
  real readiness payload (G7) and a setup view shows doctor checks, plugins and storage. The
  scope read tool is **blocked**: the write guard refuses `console/websec_control.py`, so
  `scope_view` cannot be written (see the TODO for the contract).
- **B2–B6:** catalogue, guides, preferences, review, job, report, reports, compare, history,
  stats, bulk and monitor widgets; scan options (CVE lookup, timeout, deadline), baseline
  compare, severity gate, PDF/DOCX with cover fields, bulk CSV and concurrency.
- **B7:** the workbench app reads `entries` (G6) and uses no `alert()` (G10); scan, reports,
  history, monitor and setup apps were added.
- **B8 (open):** per-tool proofs for doctor, setup, plugins and the app tools; prompts,
  `console/mcp_skills/websec`, plugin docs, `lat.md`; verification entries stay `pending` until
  each UI has its own proof. No UI host (ChatGPT, Claude Desktop, …) has been tried; the current
  proofs are structural (`android-lab/lab/tests/test_mcp_websec_ui.py`).

## Completion pass (2026-11-28)

Items 4–6, the scope read tool and B8 were finished, and a review of Part B fixed:

- the workbench app read saved choices one level too high;
- the monitor app always said the monitor was unavailable (nested status);
- history, report, scan and setup views blanked after their own action;
- a refused scan passed the severity gate;
- an unknown baseline was only refused after the target had been scanned;
- PDF and DOCX exports dropped the cover fields;
- the review widget ran the whole preset instead of the reviewed checks;
- the scan app listed intrusive checks outside the chosen preset;
- three widgets were titled `{title}`;
- Windows placeholder IPv6 resolvers were treated as configured.

Unverified: any MCP UI host (including whether a host shows the result of a button in
the same view), Windows and Linux first run, and the installed app on a clean and an
upgraded data folder (item 16).
