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
