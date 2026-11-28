# Plan: finish the other labs (follow-up to #423)

Continues [PLAN-labs-completion.md](PLAN-labs-completion.md) (#423), which closed C0 and C5 and parts
of C2 and C4. Tracking: [TODO-labs-followup.md](TODO-labs-followup.md). Evidence per lab:
[LABS-FEATURE-MATRIX.md](LABS-FEATURE-MATRIX.md).

**F0–F3 are merged in #427 (56%) and ship in app 0.4.19.** The batches below stay as the record of
the whole sequence; the open work, its order and the decision it needs are in
[Remaining](#remaining-f4f8).

## Starting point

| Area | State after #423 |
|------|------------------|
| Findings L1–L15 and the feature matrix | done (C0) |
| Source engine map, Web Lab Windows CI leg | done (C5) |
| Widgets | `android/plan`, `source/plan`, `linux/doctor`, `linux/status` render real views with render tests; 20 files still call `JSON.stringify` on tool data |
| Windows Apps | elevated-window refusal, paste, frame fingerprints and a read-only CLI exist; mocked tests only, never run on a Windows host |
| First run (C1) | not started; it was blocked by #422, which is now merged |
| MCP coverage (C3), browser specs (C6), final proof (C7) | not started |

This was read from the repository. No lab was started, no MCP UI host was opened and nothing ran on
Windows or Linux. Verify every item in code before implementing it.

## Batches

The percentage is cumulative. Work in this order; each batch ends with light checks, ticked TODO
items, `lat.md` updates, a commit and a push.

| Batch | Work | Covers | % |
|-------|------|--------|---|
| F0 | Verify the starting point, mark anything already done | all | 0 → 4 |
| F1 | First run per lab from a staged runtime | L15 | 4 → 18 |
| F2 | Real views for the remaining 20 raw-JSON files | L1, L3 | 18 → 34 |
| F3 | MCP coverage | L4–L9 | 34 → 56 |
| F4 | Windows Apps: element actions | L10 | 56 → 68 |
| F5 | Windows Apps: windows, deep inspect, display and capture gaps | L10 | 68 → 78 |
| F6 | Windows Apps: dashboard leftovers and real Windows CI | L10 | 78 → 84 |
| F7 | Browser specs, UX evidence passes, translations | L12–L14 | 84 → 94 |
| F8 | Cross-platform CI, documentation, verification proofs, final matrix | all | 94 → 100 |

### F0: verify

Compare each TODO item with the code on current master. Tick with evidence what already exists.

### F1: first run

For Android, Windows, Linux, iOS, macOS, Source, Web, Windows Apps and Firewall:

- Stage the runtime with `app/scripts/stage-runtime.mjs` and compare its required-file list, and the
  matching list in `app/src-tauri/src/runtime.rs`, with every file the lab's entry points read.
- Check from a copy of the staged tree, never the checkout: readiness is honest, each setup action in
  `console/oslab.py` works or the page shows a plain manual step, and nothing writes into the bundle.
- Fix only what fails. Add a bundle-contract case per fix. Host work (Docker, VMs, installers) is
  planned and shown, not run.

### F2: widget views

Follow the pattern of `console/mcp_widgets/linux/status.html`: named fields, every value escaped,
empty and error states, Refresh that sends the tool's required arguments. Prefer the shared helpers
#422 added (`console/mcp_widgets/websec/_kit.js`) over a fifth copy of `esc`/`row`; if they are
generalised, move them out of the Web Sec folder without changing Web Sec behaviour. Each file gets a
case in `android-lab/lab/tests/test_mcp_widget_render.py` fed with real tool output, and only then
becomes `verified` in `console/mcp_verification.json`.

Files: `mcp_widgets/android/{frida,jobs,status}`, `ios/{devices,resources,screenshot,simulator,status}`,
`source/{analyzer,candidates,status}`, `web/{engine,injections,profiles,status,windows}` and
`mcp_apps/{android,ios,source,web}/overview.html`.

### F3: MCP coverage

| Item | Tools and files | Limits |
|------|-----------------|--------|
| Windows VM lab | new `console/mcp_windows.py`: status, doctor, plan, jobs, with widgets; model on `console/mcp_linux.py` | do not confuse with `winapps_*` |
| Linux | job list and job read in `console/mcp_linux.py`; `mcp_apps/linux/overview.html` | — |
| Firewall | one catalog source for all nine tools (`console/mcp_firewall.py` reads `firewall-lab/catalog.json` in places, `firewall_catalog.Catalog.load` reads the content pack); widgets and app | say which source and version answered |
| Windows Apps | widgets for the read tools | — |
| Web window tools | UI for open, close, navigate, click, eval, cookies, storage, events, screenshot | existing confirmations stay; cookie and storage values are not shown unless the tool already returns them |

Register every new tool and resource in `console/mcp_ui.py`, `console/mcp_server.py`,
`console/mcp_verification.json`, prompts and skills.

### F4: element actions

Element read, set and perform on Windows UI Automation, matching `macos_get_app_state`,
`macos_set_value` and `macos_perform`. Use only COM slots verified against the interface headers.
Set and perform go through `console/winapps_input_gate.py`: arm, allowlist, preview, confirmation,
audit with no values or titles, re-check of the element and window immediately before acting.

Also decide, with the owner, what an **unknown elevation state** should do. Today
`require_deliverable_input` lets it through, so input to a window whose token Windows will not show
can be dropped silently.

### F5: windows, deep inspect, display

- Menu bar, focused element, child windows and dialogs (`macos_menubar`, `macos_focused`).
- Deep-inspect sessions with stable element ids, bounded in time and size.
- Mixed DPI and multiple monitors: capture and click mapping, with tests on the coordinate math.
- Capture gaps (occluded, GPU-drawn, UWP, protected windows): detect and report instead of showing a
  blank frame.
- The frame fingerprint is taken immediately after the input is sent. Check on a real host whether a
  short bounded wait is needed before `frameChanged` means anything.

### F6: dashboard and CI

- Session panel, audit panel with download, and the not-ready teaser in
  `dashboard/src/views/winapps-app-mirror.tsx`; thumbnails for WINMIR-06 if they keep the no-titles rule.
- Run the Windows Apps tests on a real `windows-latest` job, plus a packaging check that the staged
  runtime contains the `winapps*` modules, and `cargo test` for the bundle list in CI.

### F7: browser specs and UX

Specs for the Android, iOS, Linux and Windows lab pages and readiness states in `dashboard/e2e/`.
Run the evidence passes in [UX_GUIDELINE_PATCH_TODO.md](UX_GUIDELINE_PATCH_TODO.md): final acceptance
for A–C and I–M, then D–H, N, V3–V4; fix only failed cells. Web Lab preview, popups, downloads and
setup on Linux and Windows stay unverified until tried on those hosts.

### F8: proof

All CI jobs green on every platform, `lat.md`, `console/capabilities.json`, prompts, skills,
verification proofs, and a final feature matrix that says what was not tried.

## Remaining (F4–F8)

| Batch | Work | Weight | Gate |
|-------|------|--------|------|
| F4 | Windows Apps element read, set and perform | 12 | Owner decision on unknown elevation (below), then code and tests |
| F5 | Menu bar and focused element, child windows and dialogs, deep-inspect sessions, mixed DPI and monitors, capture gaps | 10 | F4, because element ids and the input gate are shared |
| F6 | Session and audit panels, not-ready teaser, a real `windows-latest` job, the staged-runtime check | 6 | F5's payloads are final |
| F7 | Android, iOS, Linux and Windows browser specs; UX evidence passes; translations | 10 | After F6 stops changing the pages |
| F8 | CI on every platform, `lat.md`, capabilities, prompts, skills, proofs, final matrix | 6 | Everything above |

Order: F4 → F5 → F6 → F7 → F8. Each batch ends with light checks, a commit, a push and the TODO
ticked. Nothing is reported as done until it has run where it needs to: a real Windows host for the
Windows Apps input and capture work, Linux and Windows hosts for the Web Lab pages.

### Decision needed before F4

`console/winapps.py#require_deliverable_input` refuses input only when `elevated is True`. When
Windows will not report the token the state is unknown and input is allowed today, so input to an
elevated window can be dropped silently. Choose **fail closed** (refuse unknown, matching the rule
that an unproven state is not treated as safe) or **keep allowing it** with the reason recorded.
The choice changes the gate, its tests and the dashboard copy.

## Rules

- Same console API and guards for dashboard, CLI and MCP.
- New MCP tools take typed values only. Reading and planning are free; anything that changes the host
  keeps its preview, confirmation and human gate. The earlier read-only tool limits are lifted
  (2026-11-28, owner decision): a `macos_arm` tool, Windows Apps click/input tools and firewall
  mutation tools are allowed, behind the same gate.
- Widgets escape all data and use no external resources.
- New UI copy is translated in all seven locales, not added to the translation baseline.
- A platform or device that was not tried is reported as unverified.
- If a write guard refuses a file, do not get around it by another write method, a rename or a
  rewording. Record the file, the refusal and the needed change, report it, and continue elsewhere.

## Working beside merged pull requests

#422, #425 and #427 are merged. No file is owned by an open PR: keep shared-file additions small
and lab-specific, do not reformat or reorder them, and merge `origin/master` at the start of each
work phase.

## Not in scope

As listed in [PLAN-labs-completion.md](PLAN-labs-completion.md#not-in-scope).

## Progress log

2026-11-28. 56% (F0 4, F1 14, F2 16, F3 22). F2 and F3 are recorded item by item in
[TODO-labs-followup.md](TODO-labs-followup.md#f2-real-widget-views-with-render-tests-l1-l3).

- F2: the twenty remaining widget and app files render named fields with escaped data and error,
  empty and Refresh states; the shared kit lives in `console/mcp_widgets/_kit.js`; a Node stub host
  runs each widget's own script against real tool output.
- F3: `console/mcp_windows.py` (status, doctor, plan, jobs, job) with widgets; Linux jobs, job and
  overview app; the Firewall tools on one catalog source with nine widgets and the app; five
  Windows Apps widgets; the nine Web Lab window tools' widgets; the `windows_lab_flow` prompt, a
  `windows` skill, updated skill text and five rebuilt host plugins; the verification registry's
  `windows` section.

Checked with local unit tests only (208 widget-render tests and 205 MCP/plugin tests). No MCP UI
host was opened, nothing ran on a Windows, Linux or KVM host, and no browser run was made; the
Windows Apps and Web action payloads in the render tests follow the serving code, not a live call.
