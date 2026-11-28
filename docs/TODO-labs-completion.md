# TODO: complete the other labs

Plan, findings L1–L15 and rules: [PLAN-labs-completion.md](PLAN-labs-completion.md). Open items moved to
[TODO-labs-followup.md](TODO-labs-followup.md).
Runs in parallel with #422. Order: C0 → C4 → C5 → C2 → C3 → C1 → C6 → C7 (see "Working beside #422" in the plan). Progress is the sum of finished batch weights: C0 10, C1 12, C2 20, C3 18, C4 18, C5 6, C6 10, C7 6.

**Progress: 16% (C0 and C5 finished).** C4 and C2 are partly done and are not counted until their
remaining items close; see the progress log in [PLAN-labs-completion.md](PLAN-labs-completion.md#progress-log).

- [x] C0. Verify findings, per-lab feature matrix, mark stale items, reset unproven verification ([matrix](LABS-FEATURE-MATRIX.md))
- [ ] C1. First run per lab from a staged runtime: bundle, readiness, setup actions
- [ ] C2. Real widget views instead of raw JSON, plan widget fix, render tests
      — **partly done**: the two plan widgets and the two Linux widgets now render named fields
      with escaped data, error and empty states; Refresh sends the `action` the plan tools require
      (L2 fixed for `android_plan` and `source_plan`). `android-lab/lab/tests/test_mcp_widget_render.py`
      runs the widget's own script under a Node stub host with real tool output (10 + 8 assertions),
      and the four widget entries in `console/mcp_verification.json` are `verified` again.
      Still raw: android (status, jobs, frida, overview app), ios (status, devices, resources,
      screenshot, simulator, overview app), source (status, analyzer, candidates, overview app),
      web (status, engine, injections, profiles, windows, overview app).

## C3: MCP coverage

- [ ] Windows Lab status, doctor, plan and jobs tools with widgets
- [ ] Linux Lab jobs and app
- [ ] Firewall single data source, widgets and app
- [ ] Windows Apps widgets
- [ ] UI for the Web Lab window tools

## C4: Windows Apps parity

- [x] Elevated-window refusal (`ELEVATED_TARGET` in the gate and at send time) and frame verification in audit rows
- [x] Paste (clipboard + Ctrl+V, submit-class confirm, dashboard preview)
- [x] Scope guard: withdrawn. macOS input gates on `ios-lab/mac/agent-apps.json`, not
      `scope_guard.py`, and Windows app names do not fit the guard's `package` rule; the Windows
      equivalent (the `winapps-policy.json` allowlist) already ships. See the plan's progress log.
- [ ] Element read, set and perform
- [ ] Menu bar, focused element, child windows and dialogs (diff overlay already shipped)
- [ ] Deep-inspect sessions
- [ ] Mixed DPI and multiple monitors; report capture gaps
- [x] CLI wrapper and `capabilities.json` entries
- [ ] Dashboard parity leftovers: session panel, audit panel, not-ready teaser
      (blocked this session: `dashboard/src/views/winapps-app-mirror.tsx` cannot be written, see the plan's progress log)
- [x] Bonus tasks page for the Windows lab (`dashboard/src/views/win-lab-tasks.tsx`, eight WINMIR items, translated in the seven locales)
- [ ] Tests on a real Windows CI runner

## C5–C7

- [x] C5a. Generated Source engine map: `source-lab/scripts/build_reference_data.py --write/--check`
      replaces the unused hand-made graph with a deterministic map (78 modules, 345 symbols, 123 import
      edges), provenance in `console/source_pipeline.json`, shown in the Pipeline view, covered by
      `source-lab/engine/tests/test_reference_data.py`
- [x] C5b. Web Lab CI smoke: `windows-latest` added to `.github/workflows/web-lab.yml` beside Linux and
      macOS; the Windows engine leg passed on the pull request
- [ ] C6. Lab page browser specs, UX evidence passes and fixes, translations
- [ ] C7. Cross-platform CI, `lat.md`, capabilities, prompts, skills, verification proofs, final matrix
