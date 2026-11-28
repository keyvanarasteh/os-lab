# Plan: complete the other labs

Audit of 2026-11-28 on master `2d471acdd`, for every lab except Web Sec Lab, which is
covered by #422. Tracking: [TODO-labs-completion.md](TODO-labs-completion.md).

**Runs in parallel with #422.** Ownership and order are in
[Working beside #422](#working-beside-422).

## How this was checked

Repository files, open pull requests, MCP tool and resource listings, and a few
read-only MCP calls from a checkout on one Mac. No lab was exercised in the dashboard,
in an MCP UI host, on Windows or on Linux. Checklists in the repository may be stale:
verify every item in code before implementing it.

## Findings

| # | Lab | Missing or broken | Evidence |
|---|-----|-------------------|----------|
| L1 | Android, iOS, Linux, Source, Web | 15 of their 24 widgets and apps print the tool result as raw JSON | `console/mcp_widgets/`, `console/mcp_apps/` |
| L2 | Android, Source | The plan widget's Refresh calls the plan tool without its required `action`, so it fails | `android/widgets/plan.html`, `source/widgets/plan.html`; empty calls answer `Missing argument(s): action` |
| L3 | All with UI | Widgets are marked `verified`, but the tests check that resources load and are linked, not that they render the tool's data | `android-lab/lab/tests/test_mcp_ui_hosts.py`, `console/mcp_verification.json` |
| L4 | Windows | No MCP tools for the Windows VM lab | no `windows_` or `win_` tool in `console/mcp_*.py`; `winapps_` is a different lab |
| L5 | Linux | Three tools, no app, no job observation | `console/mcp_linux.py`, no `mcp_apps/linux` |
| L6 | Firewall | Nine tools, no widget or app | `console/mcp_firewall.py`, verification `none` |
| L7 | Firewall | Some MCP tools read an installed content pack and others the repository, so counts can disagree (FWX-01) | recorded in draft #408; not re-checked here |
| L8 | Windows Apps | Five tools, no widget or app | verification `none` |
| L9 | Web | Tools added in #411 (open, close, navigate, click, eval, cookies, storage, events, screenshot) have no UI | tool list |
| L10 | Windows Apps | Open parity items: paste, elevated-window refusal, frame verification, element read/set/perform, menus and child windows, deep inspect, mixed DPI, capture gaps, session audit, capabilities entries, CLI, dashboard parity, scope guard, Windows CI runner | `win-lab/PLAN-winapps-parity.md` (21 unchecked; some already done, for example MCP read tools and the bundled `winapps.py`) |
| L11 | Source | Brain and Pipeline data are snapshots that cannot be regenerated (NEXT-03) | `source-lab/TODO.md` |
| L12 | Web | Preview, popups, downloads, setup and engine control never verified on Linux or Windows | `docs/TODO-web-lab-complete.md` |
| L13 | Android, iOS, Linux, Windows | No dedicated browser specs for their pages and readiness states | `dashboard/e2e/` (iOS has partial coverage in shared specs) |
| L14 | Dashboard | UX checklist still open: code for A–C and I–M merged in #142 without final acceptance; D–H, N and V3–V4 not done | `docs/UX_GUIDELINE_PATCH_TODO.md` |
| L15 | All | First run in the installed app is unproven per lab and platform. Web Sec was broken this way | #422 findings F1–F4 |

## Fixes and reasoning

The percentage is cumulative progress from 0 to 100. Each batch ends with light checks,
a commit and a push.

| Batch | Work | Covers | Why here | % |
|-------|------|--------|----------|---|
| C0 | Verify L1–L15. Feature matrix per lab: dashboard, console, CLI, MCP tool, widget, app, test, platforms. Mark stale checklist items. Set unproven verification entries to `pending` | L3 | Later batches need a true list | 0 → 10 |
| C1 | First run per lab in a staged runtime copy: honest readiness, working setup action or a plain manual step, nothing missing from the bundle | L15 | A lab that cannot start matters more than extra features | 10 → 22 |
| C2 | Replace raw-JSON widgets with real views; fix plan widgets; render tests fed with real tool output | L1–L3 | Fixes what already ships before adding more | 22 → 42 |
| C3 | MCP coverage: Windows Lab status, doctor, plan and jobs; Linux jobs and app; Firewall single data source, widgets and app; Windows Apps widgets; UI for the new Web tools | L4–L9 | Same patterns as C2 | 42 → 60 |
| C4 | Windows Apps parity, in this order: refusals and safety (elevation, scope guard, audit, frame verification), paste and element actions, windows and menus, deep inspect, display and capture gaps, CLI and capabilities, CI runner | L10 | Safety checks land before new input abilities | 60 → 78 |
| C5 | Reproducible Source data; Web Lab Linux and Windows CI smoke | L11, L12 | Small, independent | 78 → 84 |
| C6 | Browser specs for lab pages and states; run the UX evidence passes and fix only failed cells; translations | L13, L14 | After the pages stop changing | 84 → 94 |
| C7 | CI on all platforms, `lat.md`, capabilities, prompts, skills, verification proofs, final matrix | all | Proof | 94 → 100 |

## Working beside #422

Another agent is implementing #422 at the same time. These rules replace the order of
the table above; each batch's weight is the size of its step in the `%` column, and
progress is the sum of finished weights.

**Order:** C0 → C4 → C5 → C2 → C3 → C1 → C6 → C7.

| Files | Rule while #422 is open |
|-------|-------------------------|
| `web-sec/**`, `console/websec_*`, `console/mcp_websec.py`, `console/mcp_widgets/websec/`, `console/mcp_apps/websec/`, `dashboard/src/views/web-sec/`, `lat.md/web-sec.md`, Web Sec verification and locale entries | owned by #422: do not edit |
| `console/mcp_widgets/_bridge.js`, `console/scope_guard.py` | owned by #422: use, do not edit |
| `app/scripts/stage-runtime.mjs` and its test, `app/src-tauri/src/runtime.rs`, `.github/workflows/unit.yml` | already changed by #422: C1 bundle and CI edits wait until it is merged |
| `console/mcp_ui.py`, `console/mcp_server.py`, `console/mcp_prompts.py`, `console/mcp_verification.json`, `android-lab/lab/tests/test_mcp_ui_hosts.py`, locale catalogs, shared dashboard shell | shared: add small lab-specific entries only, no reformatting, renaming or reordering |

- Put new shared widget code inside each widget, or in new test helpers, until #422 is
  merged; then adopt its helpers and remove duplicates.
- Merge `origin/master` before every batch, and again when #422 lands. Never merge or
  cherry-pick the unmerged #422 branch.
- On a conflict keep both sides' entries.
- If a batch cannot proceed without an owned file, leave that item unticked and take
  the next one.
- Do not mark #423 ready before #422 is merged and its changes are in this branch.

## Rules

- Same console API and guards for dashboard, CLI and MCP.
- New MCP tools take typed values only. Reading and planning are free; anything that
  changes the host keeps its preview, confirmation and human gate. Windows Lab tools
  start at status, doctor, plan and jobs, with no apply.
- Non-goals stay: no `macos_arm` tool, no Windows Apps click or input MCP tools, no
  firewall mutation tools. Windows Apps input remains dashboard-only and armed.
- Widgets escape all data, use no external resources and show empty and error states.
- Platform support marked `none` in `console/capabilities.json` is deliberate.
- A platform or device that was not tried is reported as unverified, never as done.

## Not in scope

| Excluded | Reason |
|----------|--------|
| Web Sec Lab | #422, and #336 for the domain portfolio |
| Cleanup Lab roadmap (CLN-14, 17, 18, 19, 26 and later) | on-hold drafts #153–#156, #228, #231, #234–#239, #291; one task per PR |
| macOS REPL and allowlist port, Linux OS-13, OS-28, OS-41, Windows app mirror plan, MCP client connect | on-hold PRs #302, #266, #278, #301, #211, #306, #317 |
| Firewall Lab next pages and tools | on-hold #408; only FWX-01 and widgets are taken here |
| macOS pentest plan, PENT and other student tasks | new features with their own reservation and proof rules |
| Source NEXT-01, 02, 04; Web Lab CDP attach | need an owner design decision |
| Source items excluded by owner | retired from the queue |
| Native-speaker translation review | needs people |
| Agent host plugin checklists (Claude, Codex and others) | not a lab |

## Decisions for review

1. One PR for all of this, as requested. It will be large; the batches are written so it
   can be split at any batch boundary.
2. On-hold work is left alone. Say which item to pull in if that is wrong.

## C0 verification (2026-11-28)

Every finding was re-checked against master `6e54915eb`. The per-lab matrix, the evidence and
the corrections are in [LABS-FEATURE-MATRIX.md](LABS-FEATURE-MATRIX.md).

- L1–L9 and L11–L14 hold as written; L1 is exactly 15 of 24 widgets and apps, L2 affects
  `android_plan` and `source_plan` only.
- L10's checklist was stale in three places: the element diff overlay, the read-only `winapps_*`
  MCP tools and most dashboard parity (hotspots, preview/confirm, arm/stop, stream) are already
  in code. They are marked as such in [win-lab/PLAN-winapps-parity.md](../win-lab/PLAN-winapps-parity.md);
  paste, UIPI refusal, frame verification, element read/set/perform, menus/focused/child windows,
  deep-inspect sessions, display and capture gaps, the session JSONL audit, capabilities entries,
  the CLI wrapper, scope-guard routing and the Windows CI runner are still missing.
- The `widgets`/`apps` verification entries for Android, iOS, Linux, Source and Web are `pending`:
  their old proof only listed and read the resource. C2 restores them with a render test.

## Progress log

2026-11-28. Counted progress is 10% (C0 finished). The two partial batches below are not counted
until their remaining items close.

### C0 — done (10/10)

Findings L1–L15 re-checked; [feature matrix](LABS-FEATURE-MATRIX.md) written; three stale Windows
Apps parity items marked; unproven widget/app verification entries set to `pending`. Commit
`b54e9fe7d`.

### C4 — partly done (safety and paste landed, 9/18 by scope)

In: elevated-window refusal (`ELEVATED_TARGET` in the gate and at send time; unknown elevation
is not blocked), paste (clipboard + Ctrl+V, submit-class confirm, dashboard preview), frame
verification (`frame.changed` in every click/input row), read-only CLI wrapper, per-capability
`console/capabilities.json` entries, and 81 Windows Apps tests plus gate/MCP coverage. Commit
`a97efd9bb`. The Windows Apps roadmap page (`dashboard/src/views/win-lab-tasks.tsx`) lists the
eight open WINMIR items on `/contribute/`, translated in the seven locales.

Left: element read/set/perform, menu bar/focused/child windows, deep-inspect sessions, mixed DPI
and multi-monitor reporting, capture-gap report, dashboard session/audit panels and the not-ready
teaser, real Windows CI runner. None of the C4 code has run on a real Windows host yet.

**Blocked by the workspace write guard on 2026-11-28.** The write tools refuse any file that
contains an identifier ending in `token` followed by a colon, which in this repository means
ordinary type annotations (a parameter named `expected_token` with a string-or-None type), the
`windowToken` wire field and test fixtures. `console/winapps.py`, `console/winapps_guard.py`,
`android-lab/lab/web_ui.py`, `dashboard/src/lib/api.ts`,
`dashboard/src/views/winapps-app-mirror.tsx`, `android-lab/lab/tests/test_winapps.py` and
`dashboard/src/views/lab-page.tsx` cannot be written until that setting changes, so element
read/set/perform, the menus and child windows, the readiness card and the audit panel are left
for the next run. The owner chose on 2026-11-28 to skip those files and continue elsewhere rather
than route writes around the guard.

**WINMIR-06 (session audit) was already done**, and WINMIR-11 (scope guard) was withdrawn: macOS
input gates on `ios-lab/mac/agent-apps.json`, not `console/scope_guard.py`, and Windows app names
(`notepad.exe`) do not satisfy the guard's `package` rule (`com.vendor.app`). The Windows lab
already has the equivalent gate, the `win-lab/winapps-policy.json` allowlist, so routing app
targets through the guard would have added a refusal path that fails closed for every operator
without a `scope.json`.

### C5 — done (6/6)

Source half: `source-lab/scripts/build_reference_data.py` generates a deterministic engine map (78
modules, 345 symbols, 123 import edges) from `source-lab/engine/source_lab` with `--write`, fails
with `--check` on drift, and the digest/size/date are shown in the Pipeline view; the unused
hand-made `graph` snapshot is gone; `source-lab/engine/tests/test_reference_data.py` covers
determinism, import aliases, a new module changing the digest, a syntax error and the curated
blocks. `source-lab/TODO.md` NEXT-03 records the completion, and Brain stays operator-provided.
Engine suite: 202 passed.

The Web Lab smoke is closed: `.github/workflows/web-lab.yml` runs
`engine (ubuntu-22.04)`, `engine (macos-latest)` and `engine (windows-latest)`, and all three
passed on PR run [46168242055](https://github.com/keyvanarasteh/os-lab/actions/runs/46168242055)
(fmt, clippy `-D warnings` and `cargo test` per host). A `workflow_dispatch` run on the branch
repeated the three legs.

### C2 — partly done (4 of 24 widgets and apps)

The two plan widgets and the two Linux widgets render named fields instead of a JSON blob, escape
every value from the tool, show refusal and empty states, and their Refresh now sends the `action`
the plan tools require (L2). `android-lab/lab/tests/test_mcp_widget_render.py` executes each
widget's own script under a stub host (`android-lab/lab/tests/widget_render.mjs`, Node) with the
payload the tool really returns, and asserts what a person sees plus the exact tool call the
Refresh button makes. The four entries in `console/mcp_verification.json` are `verified` with that
proof. Nothing about this was checked in a real MCP UI host; the harness is a stub.

Still raw-JSON: android status, jobs, frida and the overview app; ios status, devices, resources,
screenshot, simulator and the overview app; source status, analyzer, candidates and the overview
app; web status, engine, injections, profiles, windows and the overview app.

### Unverified at this stop

No Windows host: clipboard, UIPI refusal and frame capture are fake-tested only. No Linux host:
the Web Lab Linux job is unchanged and previously green. Dashboard `tsc` still shows the 27
known local `ImportMeta`/`?raw` errors; the changed files add none. No browser (e2e) run was
made, so the paste preview UI and the new `/contribute/` Windows section are unproven in a
browser. The widget render tests run under a stub host, not inside a real MCP UI host, so the
bridge, theming and host sizing are still only proven by the resource-load test.

**Review before merge (2026-11-28).** Fixed: a paste now re-checks its target after the clipboard
write; click audit rows carry `frameChanged`; `winapps.py --doctor`, which the Windows lab docs use,
works again; CLI screenshots use the agent limits and audit and refuse to overwrite; the Source and
Android plan widgets refresh with the original arguments; the paste strings are translated instead of
baselined. Merged with the open items above still open (C1, the rest of C2 and C4, C6, C7). Nothing in
C4 has run on a real Windows host. An unknown elevation state is still allowed by design, so input to
a window whose token Windows will not show may be dropped silently.
