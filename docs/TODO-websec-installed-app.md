# TODO: Web Sec Lab in the installed app

Plan and reasoning: [PLAN-websec-installed-app.md](PLAN-websec-installed-app.md).

## Phase 1: embed (0 → 30%)

- [ ] 1. Bundle `web-sec` in the stage and runtime lists (10%)
- [ ] 2. Test that every lab folder is bundled (20%)
- [ ] 3. Test readiness from a staged copy (30%)

## Phase 2: automatic setup (30 → 65%)

- [ ] 4. Create storage automatically (36%)
- [ ] 5. Create a loopback-only starter scope, never overwriting (44%)
- [ ] 6. Scope editor with authorization statement (56%)
- [ ] 7. Honest readiness messages and in-app actions (61%)
- [ ] 8. Confirm the app's Python on all platforms (65%)

## Phase 3: platforms (65 → 80%)

- [ ] 9. Cancel scans and bulk runs on Windows (70%)
- [ ] 10. System DNS resolvers on Windows (77%)
- [ ] 11. Monitor alerts on Windows (80%)

## Phase 4: pages (80 → 92%)

- [ ] 12. Page spacing on both Web Sec pages (85%)
- [ ] 13. Single clear unavailable state (89%)
- [ ] 14. Sidebar badge updates after setup (92%)

## Phase 5: verification (92 → 100%)

- [ ] 15. Tests, translations and `lat.md` (96%)
- [ ] 16. CI on three platforms and installed-app check (100%)

## Part B: every Web Sec feature in MCP

Starts after items 1–16. Own 0–100 scale; gaps G1–G13 are in the plan.

- [ ] B0. Feature matrix, annotations (G12), reset verification (G13), shared widget helpers and real-output fixtures (10%)
- [ ] B1. Readiness, doctor, setup, scope read and plugins; fix status widget; setup view (22%)
- [ ] B2. Catalogue, guides and preferences widgets (32%)
- [ ] B3. CVE lookup, timeout and deadline; fix review widget; live job widget with cancel (48%)
- [ ] B4. PDF and DOCX with cover fields; new report widget (62%)
- [ ] B5. Diff, baseline and severity gate; history, compare, stats and run-management widgets (74%)
- [ ] B6. Bulk CSV and concurrency; bulk and monitor widgets (84%)
- [ ] B7. Fix the workbench app; scan, reports and history, monitor and setup apps (92%)
- [ ] B8. Tests, UI host proofs, prompts, skill, plugin docs, `lat.md` and verification entries (100%)
