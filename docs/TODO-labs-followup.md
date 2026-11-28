# TODO: finish the other labs (follow-up to #423)

Plan, file references and rules: [PLAN-labs-followup.md](PLAN-labs-followup.md).
Progress is the sum of finished batch weights: F0 4, F1 14, F2 16, F3 22, F4 12, F5 10, F6 6, F7 10, F8 6.

**Progress: 4%.**

## F0: verify

- [x] Compare every item below with current master; tick with evidence what already exists

### F0 evidence notes (2026-11-28)

- Starting-point correction: the plan table undercounts the Windows Apps lab. #423 also landed
  WINMIR-01a-d (click, double/right click, type, key, scroll, paste, UIPI refusal, frame
  verification), WINMIR-02a/b (element tree read with revision and diff overlay), WINMIR-12b
  (`console/capabilities.json`) and the read-only CLI (`win-lab/PLAN-winapps-parity.md`).
- F1: not started. Staging tooling exists (`app/scripts/stage-runtime.mjs` with
  `app/scripts/stage-runtime.test.mjs`; `app/src-tauri/src/runtime.rs` has inline bundle-list
  tests) but no lab has been run from a staged tree.
- F2: all 20 listed widget/app files still end in `JSON.stringify`; their `mcp_verification.json`
  entries are `widget: pending` / `app: pending`. Render tests cover only `source/plan.html` +
  `android/plan.html` (`android-lab/lab/tests/test_mcp_widget_render.py:54`) and `linux/status.html`
  + `linux/doctor.html` (`:126`), matching the four `verified` widgets. Shared helpers exist only
  as `console/mcp_widgets/websec/_kit.js` (#422).
- F3: `console/mcp_windows.py` missing; `console/mcp_linux.py` has only status/doctor/plan (no job
  tools) and there is no `mcp_apps/linux/`; FWX-01 confirmed — `firewall_status`/`firewall_catalog`
  read `firewall-lab/catalog.json` directly (`console/mcp_firewall.py:275`) while the ranked tools
  go through `Catalog.load` with provenance; no firewall widgets/app; all five `winapps_*` tools
  have `widget: none`; the nine `web_*` window tools exist with confirmations but `widget: none`.
- F4: element set/perform missing. Element read exists at dashboard level (WINMIR-02a, #316:
  `winapps_window_elements`/`winapps_search_elements`, `android-lab/lab/tests/test_winapps.py:591`,
  routes in `android-lab/lab/web_ui.py:670`, `dashboard/src/lib/api.ts:1203`) but there is no
  agent-facing tool matching `macos_get_app_state`. Unknown elevation is still allowed:
  `require_deliverable_input` refuses only `elevated is True` (`console/winapps.py:439`). Owner
  decision pending.
- F5: menubar/focused (WINMIR-10a), child windows (10b) and deep-inspect sessions (05) missing.
  Mixed DPI: per-monitor DPI awareness and coordinate-math tests exist
  (`test_winapps.py:232`, `:854`) but hardware is unverified (WINMIR-03 open). Capture gaps:
  occlusion/hung-window fallbacks exist (`test_winapps.py:382`, `:522`, `:534`) but UWP/GPU/DRM gaps
  are not detected or reported. `frameChanged` timing unverified on a host.
- F6: `dashboard/src/views/winapps-app-mirror.tsx` renders audit rows but has no session panel, no
  audit download and no not-ready teaser; no winapps tests on `windows-latest`; `web-lab.yml` runs
  `cargo test` but there is no staged-runtime winapps packaging check.
- F7: e2e specs exist for source, web-lab, web-sec, winapps, firewall-devices, cleanup and the
  shell; no Android/iOS/Linux/Windows lab-page or readiness specs; UX evidence passes not started;
  translations pending on new copy.
- F8: not started.

## F1: first run from a staged runtime (L15)

- [ ] Android
- [ ] Windows (VM)
- [ ] Windows Apps
- [ ] Linux
- [ ] iOS
- [ ] macOS
- [ ] Source
- [ ] Web
- [ ] Firewall
- [ ] Bundle lists (`stage-runtime.mjs`, `runtime.rs`) and a bundle-contract case per fix

## F2: real widget views with render tests (L1, L3)

- [ ] Android: `frida`, `jobs`, `status`
- [ ] iOS: `devices`, `resources`, `screenshot`, `simulator`, `status`
- [ ] Source: `analyzer`, `candidates`, `status`
- [ ] Web: `engine`, `injections`, `profiles`, `status`, `windows`
- [ ] Apps: Android, iOS, Source and Web `overview`
- [ ] Shared widget helpers instead of per-file copies
- [ ] Verification entries set to `verified` only where a render test covers the file

## F3: MCP coverage (L4–L9)

- [ ] Windows Lab status tool and widget
- [ ] Windows Lab doctor tool and widget
- [ ] Windows Lab plan tool and widget
- [ ] Windows Lab job tools and widget
- [ ] Linux Lab job tools
- [ ] Linux Lab app
- [ ] Firewall single data source for all tools, source and version reported (FWX-01)
- [ ] Firewall widgets and app
- [ ] Windows Apps widgets
- [ ] UI for the nine Web Lab window tools
- [ ] Registry, prompts and skills entries

## F4: Windows Apps element actions (L10)

- [ ] Element read (WINMIR-07)
- [ ] Element set, armed, confirmed, audited without the value
- [ ] Element perform, armed, confirmed, audited
- [ ] Owner decision on unknown elevation state, then code and tests

## F5: Windows Apps windows, deep inspect, display (L10)

- [ ] Menu bar and focused element (WINMIR-10a)
- [ ] Child windows and dialogs
- [ ] Deep-inspect sessions with stable element ids (WINMIR-05)
- [ ] Mixed DPI and multiple monitors (WINMIR-03)
- [ ] Capture gaps detected and reported
- [ ] `frameChanged` timing checked on a real host

## F6: Windows Apps dashboard and CI (L10)

- [ ] Session panel
- [ ] Audit panel with download; thumbnails only without titles (WINMIR-06)
- [ ] Not-ready teaser
- [ ] Windows Apps tests on a real `windows-latest` job
- [ ] Staged-runtime packaging check and `cargo test` for the bundle list in CI

## F7: browser specs and UX (L12–L14)

- [ ] Android lab page and readiness spec
- [ ] iOS lab page and readiness spec
- [ ] Linux lab page and readiness spec
- [ ] Windows lab page and readiness spec
- [ ] UX final acceptance: A–C, I–M
- [ ] UX evidence passes: D–H, N, V3–V4; failed cells fixed
- [ ] Web Lab on Linux: preview, popups, downloads, setup
- [ ] Web Lab on Windows: preview, popups, downloads, setup, engine control
- [ ] Translations for all new copy

## F8: proof

- [ ] CI green on all platforms
- [ ] `lat.md`, capabilities, prompts, skills
- [ ] Verification proofs
- [ ] Final feature matrix with unverified items named
