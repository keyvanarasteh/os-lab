# TODO: Web Sec Lab in the installed app

Plan and reasoning: [PLAN-websec-installed-app.md](PLAN-websec-installed-app.md).

## Phase 1: embed (0 → 30%)

- [x] 1. Bundle `web-sec` in the stage and runtime lists (10%)
- [x] 2. Test that every lab folder is bundled (20%)
- [x] 3. Test readiness from a staged copy (30%)

## Phase 2: automatic setup (30 → 65%)

- [x] 4. Create storage automatically (36%)
- [x] 5. Create a loopback-only starter scope, never overwriting (44%)
- [x] 6. Scope editor with authorization statement (56%)
- [x] 7. Honest readiness messages and in-app actions (61%)
- [x] 8. Confirm the app's Python on all platforms (65%)

## Phase 3: platforms (65 → 80%)

- [x] 9. Cancel scans and bulk runs on Windows (70%)
- [x] 10. System DNS resolvers on Windows (77%)
- [x] 11. Monitor alerts on Windows (80%)

## Phase 4: pages (80 → 92%)

- [x] 12. Page spacing on both Web Sec pages (85%)
- [x] 13. Single clear unavailable state (89%)
- [x] 14. Sidebar badge updates after setup (92%)

## Phase 5: verification (92 → 100%)

- [x] 15. Tests, translations and `lat.md` (96%)
- [ ] 16. CI on three platforms and installed-app check (100%) — CI is the merge gate; by the owner's decision the installed app is tested after the next release, so this stays open until then

## Formerly blocked

Items 4–6 and the B1 scope read tool were parked because another agent's write guard
refused those files. They were written afterwards in a separate session. The automatic
setup runs at console start (`ensure_ready`), not inside `lab_status`, so that readiness
checks and tests never create files.

## Part B: every Web Sec feature in MCP

Starts after items 1–16. Own 0–100 scale; gaps G1–G13 are in the plan. Feature inventory:
[WEB_SEC_MCP_MATRIX.md](WEB_SEC_MCP_MATRIX.md).

- [x] B0. Feature matrix, open-world annotations (G12), verification reset to `pending` (G13), shared widget kit and a report fixture from the engine's builder (10%)
- [x] B1. Readiness, doctor, setup and plugins tools; a status widget that reads the real payload; a setup view (22%)
- [x] B2. Catalogue, guides and preferences widgets (32%)
- [x] B3. CVE lookup, timeout and deadline; fixed review widget (refusal, run count, intrusive confirmation); job widget with progress and a confirmed cancel (48%)
- [x] B4. PDF and DOCX exports with cover fields; report widget with grade, severity filters, per-check detail and guide ids (62%)
- [x] B5. Baseline compare and severity gate on a scan; reports, compare, history and stats widgets with confirmed deletion (74%)
- [x] B6. Bulk CSV and concurrency; bulk and monitor widgets with config editing (84%)
- [x] B7. Fixed workbench app (`entries`, no `alert()`); scan, reports, history, monitor and setup apps (92%)
- [x] B8. Per-tool tests, `websec_scope`, skill text, `lat.md`; verification: engine use proven by tests, widgets and apps stay `pending` until a UI host renders them (100%)

The structural proofs for every widget and app are in
`android-lab/lab/tests/test_mcp_websec_ui.py` (resource reads, kit injection, the fields each
widget reads, every action naming a real tool, escaping, annotations). Tool behaviour is in
`test_mcp_websec.py`. No UI host (ChatGPT, Claude Desktop, …) has been tried yet.
