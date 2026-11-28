# Lab completion feature matrix

C0 of [PLAN-labs-completion.md](PLAN-labs-completion.md): every finding checked against the
code on master `6e54915eb` (2026-11-28), not against an older checklist. Read-only inspection
and light tests on one Mac. No lab was started, no VM or container was touched, no MCP UI host
was opened, and nothing ran on Windows or Linux. A ✔ in *Platforms* means the code path exists
and its mocked tests pass here; real-host verification is still owed per lab.

## Per-lab matrix

| Lab | Dashboard | Console engine | CLI | MCP tools | Widget / app | Tests here | Platforms |
|-----|-----------|----------------|-----|-----------|--------------|------------|-----------|
| Android | `/android/` workbench (console, workflows, providers, analytics, sitemap) + `/labs/android/` | `/api/*` workbench + `/api/labs/*` | `labctl android` | 6 read-only: status, frida inventory, plan, jobs, job, overview | 4 widgets + 1 app; 3 widgets dump raw JSON | `test_mcp_labs`, `test_mcp_android`-style console suite, e2e `health-and-content` | macOS partial, Linux full, Windows partial |
| Windows (VM) | `/labs/windows/` | `/api/labs/*` | `labctl win` | **none** | **none** | `test_preflight`, `test_oslab_console`; no e2e spec | Linux full, Windows partial, macOS none |
| Windows Apps | `/labs/winapps/` mirror panel | `/api/labs/winapps/*` | **none** (`labctl: None`) | 5 read-only on Windows only | **none** | `test_mcp_winapps`, `test_scope_guard`; e2e `winapps` | Windows only |
| Linux | `/labs/linux/` | `/api/labs/*` | `labctl linux` | 3 read-only: status, doctor, plan | 2 widgets (both raw JSON), no app | `test_mcp_labs`, `linux-lab/tests`; no e2e spec | Linux full, Windows partial, macOS none |
| iOS | `/labs/ios/` + simulator drawer | `/api/labs/ios/{simulator,screenshot,devices,resources}` | `labctl ios` / `make -C ios-lab mac-*` | 8 read-only | 5 widgets (4 raw JSON) + 1 app | `test_mcp_labs`; e2e `health-and-content`, `lab-switcher` only | macOS full, Linux/Windows partial |
| macOS | `/labs/macos/` mirror + engine panel | `/api/labs/macos/*` | `make -C ios-lab mac-*` | 23 (observe + guarded input) | 2 widgets + 1 app | `test_macos_parity`, `test_mcp_verification`, e2e `health-and-content` | macOS only |
| Source | `/source/{,analyzer,evidence,deep-analysis,pipeline,brain,sources,settings/runtime}/` | `/api/source/*` + jobs | `labctl source` | 9 read-only | 4 widgets (3 raw JSON) + 1 app | `source-lab/engine` suite, `test_source_*`, e2e `source` | macOS, Linux, Windows (native Python) |
| Web | `/labs/web/` + `/web-lab/` workbench | `/api/web/*` proxy | `labctl web` | 15: 6 observe/control + 8 confirmed actions + 1 overview app | 5 widgets (4 raw JSON) + 1 app; **no UI for the 9 window tools** | `test_mcp_web`, e2e `web-lab` | macOS full, Linux/Windows unverified |
| Firewall | `/firewall/`, `/firewall/devices/`, `/firewall/device/`, `/firewall/<company>/` | read-only catalog API | `labctl` (no dedicated verb) | 9 read-only | **none** | `test_mcp_firewall`, `firewall-devices.test.mjs`, e2e `firewall-devices` | Content-only, every platform |
| Cleanup | `/cleanup/*` (dashboard, scan, space, results, settings, relocation) | `/api/cleanup/*` | `labctl cleanup` | 57 (CUX-10) | 12 widgets + 3 apps | `test_mcp_cleanup*`, many e2e specs | macOS, Linux, Windows |
| Web Sec | `/web-sec/`, `/labs/websec/` | `/api/websec/*` | `labctl websec` | 21 | 3 widgets + 1 app | `test_mcp_websec`, e2e `web-sec` | Owned by #422, not touched here |

MCP counts are the tool entries in `console/mcp_verification.json` grouped by section; the total
is 200 entries, which must match `mcp_server.TOOLS + WIN_TOOLS`
(`test_mcp_verification.py::test_verification_registry_covers_every_defined_tool`).

## Findings, re-checked

| # | Verdict | Evidence |
|---|---------|----------|
| L1 | **Confirmed.** 15 of the 24 Android/iOS/Linux/Source/Web widgets and apps print the whole tool result as raw JSON: `android/{frida,jobs,plan}`, `ios/{devices,resources,screenshot,simulator}`, `linux/doctor`, `source/{analyzer,candidates,plan}`, `web/{engine,injections,profiles,windows}`. The remaining nine render a status headline plus a JSON tail. | `console/mcp_widgets/`, `console/mcp_apps/` |
| L2 | **Confirmed.** `android/plan.html` and `source/plan.html` Refresh calls `callTool(<plan>, {})` while `action` is required. `android_plan`/`source_plan` answer `Missing argument(s): action`. iOS plan has no widget, so it is not affected. | same files; `console/mcp_android.py`, `console/mcp_source.py` |
| L3 | **Confirmed.** `test_mcp_ui_hosts.py` reads each resource, requires `__oslabUi`, checks tool→resource links and `structuredContent`; no test executes a widget's render function against tool output. | `android-lab/lab/tests/test_mcp_ui_hosts.py` |
| L4 | **Confirmed.** No Windows VM tool: `WIN_TOOLS` is `winapps_*` only, and winapps is a different lab. | `console/mcp_server.py#WIN_TOOLS` |
| L5 | **Confirmed.** Linux has `linux_status`, `linux_doctor`, `linux_plan`; no job tool, no app. | `console/mcp_linux.py` |
| L6 | **Confirmed.** Nine `firewall_*` tools, zero widgets/apps, `widgets: none, apps: none`. | `console/mcp_firewall.py`, verification registry |
| L7 | **Confirmed (FWX-01).** `firewall_status`/`firewall_catalog` read `firewall-lab/catalog.json`; `firewall_devices` and every ranked tool go through `Catalog.load`, which prefers the downloaded content pack. Counts can disagree. | `console/mcp_firewall.py`, `console/firewall_catalog.py#Catalog.load` |
| L8 | **Confirmed.** Five read-only `winapps_*` tools on Windows, no widget or app. | `console/mcp_server.py`, verification registry |
| L9 | **Confirmed.** Nine window tools have no UI: open, close, navigate, click, eval, cookies, storage, events, screenshot. | `console/mcp_web.py` |
| L10 | **Partly stale.** Of 21 unchecked parity items, three are already implemented in code: element diff overlay (`_diff_ui_elements` + `revision`), the read-only MCP tools, and most dashboard parity (hotspots, preview/confirm, arm/stop, stream). The CLI wrapper is partial (`python console/winapps.py --doctor` only). Still missing: paste, UIPI refusal, frame verification, element read/set/perform, menus/focused/child windows, deep-inspect sessions, mixed DPI/multi-monitor, capture-gap report, session JSONL audit, capabilities entries, labctl wrapper, scope-guard routing, Windows CI runner. | `win-lab/PLAN-winapps-parity.md`, `console/winapps.py`, `dashboard/src/views/winapps-app-mirror.tsx` |
| L11 | **Confirmed.** `source-lab/TODO.md` NEXT-03 is open; the Pipeline view imports the pinned `console/source_pipeline.json`, Brain reads operator files, and no generator exists. | `source-lab/TODO.md`, `dashboard/src/views/source/{pipeline,brain-data}.tsx` |
| L12 | **Confirmed.** `docs/TODO-web-lab-complete.md` keeps Linux and Windows preview/popup/download/setup unchecked. | that file |
| L13 | **Confirmed.** No `android-*`, `ios-*`, `linux-*` or `windows-*` spec; Android and iOS only appear inside shared specs, Linux and Windows (VM) pages have none. | `dashboard/e2e/` |
| L14 | **Confirmed.** `docs/UX_GUIDELINE_PATCH_TODO.md`: A–C and I–M are "implemented on draft PR #142; final acceptance still pending"; D–H, N, V3–V4 are open. | that file |
| L15 | **Open by definition.** First run in the installed app is unproven per lab and platform; #422's F1–F4 show how it fails silently. C1 depends on files #422 owns. | `docs/PLAN-labs-completion.md`, PR #422 |

## Verification registry changes (C0)

`widgets`/`apps` entries for Android, iOS, Linux, Source and Web were `verified` with
`test_mcp_ui_hosts.py`, which only proves the resource loads and is linked. They are now
`pending` with that reason, until C2 adds a render test that executes each widget against real
tool output. Web Sec entries stay as #422 has them. Cleanup, macOS and the agent-plugin widgets
have the same proof gap; C2's harness covers them too, and their entries change only when that
test exists.

## What each batch must still deliver

- **C4** — Windows Apps: the missing safety and input items listed under L10.
- **C5** — a source data generator with `--check`, and Web Lab Linux/Windows CI smoke.
- **C2** — real widget views for the 15 raw-JSON files, the plan-widget `action`, render tests
  fed with recorded tool output.
- **C3** — Windows VM MCP tools (status, doctor, plan, jobs; no apply), Linux jobs + app,
  Firewall one data source + widgets + app, Windows Apps widgets, UI for the nine Web tools.
- **C1** — staged-runtime first run per lab; blocked while #422 owns `stage-runtime.mjs`,
  `runtime.rs` and `unit.yml`.
- **C6** — browser specs for the lab pages and readiness states, UX evidence passes.
- **C7** — cross-platform CI, `lat.md`, capabilities, prompts, skills, final matrix.
