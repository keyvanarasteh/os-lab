# TODO: finish the other labs (follow-up to #423)

Plan, file references and rules: [PLAN-labs-followup.md](PLAN-labs-followup.md).
Progress is the sum of finished batch weights: F0 4, F1 14, F2 16, F3 22, F4 12, F5 10, F6 6, F7 10, F8 6.

**Progress: 0%.**

## F0: verify

- [ ] Compare every item below with current master; tick with evidence what already exists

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
