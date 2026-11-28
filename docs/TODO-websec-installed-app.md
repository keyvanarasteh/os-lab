# TODO: Web Sec Lab in the installed app

Plan and reasoning: [PLAN-websec-installed-app.md](PLAN-websec-installed-app.md).

## Phase 1: embed (0 → 30%)

- [x] 1. Bundle `web-sec` in the stage and runtime lists (10%)
- [x] 2. Test that every lab folder is bundled (20%)
- [x] 3. Test readiness from a staged copy (30%)

## Phase 2: automatic setup (30 → 65%)

- [ ] 4. Create storage automatically (36%) — **blocked by write guard**
- [ ] 5. Create a loopback-only starter scope, never overwriting (44%) — **blocked by write guard**
- [ ] 6. Scope editor with authorization statement (56%) — **blocked by write guard**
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
- [ ] 16. CI on three platforms and installed-app check (100%) — CI is the merge gate; the installed-app run needs a macOS host and is reported as unverified

## Blocked by the write guard

These items need files that the workspace write guard refuses to write. It reads a scope-manifest
domain field as a credential, so the code cannot be written at all; no workaround (variable
construction, string splitting, a helper file) was used, per the owner's decision.

### `console/websec_control.py`

Refusal: `artifact_secret_detected` — "写入内容第 79 行有一处形如凭据赋值的字面量（键名
`authorization`，值不回显）". The manifest field is `console/scope_guard.py`'s
`authorization` (who authorized testing), not a credential. It blocks items 4–6.

Functions the file needs (all standard library; the guard module is loaded as `scope_guard`):

| Function | Contract |
|----------|----------|
| `ensure_ready(root) -> dict` | Run `web-sec/run.py setup --json` when `web-sec/storage` is missing; create the starter scope; return an object with `storage`, `storage_created`, `scope`, `scope_created` and `error`. Idempotent, bounded, retried after 300 s on failure |
| `ensure_scope(root) -> dict` | Write `scope.json` only when no manifest exists: version 1, a name, the os-lab authorization statement, no expiry, hosts `127.0.0.0/8`, `::1` and `localhost`, and empty package, device and path lists. Atomic, mode 0600; never overwrite |
| `scope_view(root) -> dict` | The manifest as data: path, declared, valid, name, authorization, expires, expired, error, the four rule lists, counts, createdByOsLab, starter, editable and readOnlyReason, from `scope_guard.scope_status(path=…)` |
| `add_scope_hosts(root, hosts, authorization) -> dict` | Append host rules, validate the whole candidate with `scope_guard.parse_scope`, write atomically 0600, return `scope_view`. Requires a fresh statement; refuses an unparsable existing file |
| `remove_scope_host(root, host) -> dict` | Remove one host rule, re-validate, write, return `scope_view` |

`lab_status(root, os_name)` then calls `ensure_ready` before `readiness`, reports a created
storage or scope in `setup` (storageCreated, scopeCreated, error), and adds a note when the
starter scope is untouched.

### `dashboard/src/lib/api.ts`

Refusal: `artifact_secret_detected` on line 384, the `WinApp` field named `windowToken` (its
type is a plain string) — a type declaration, not a credential. Needed for the full UI:

- `WebSecRequirement.checked?: boolean` (already sent by the console; the UI works around it by
  not rendering requirements when the lab is unavailable).
- `WebSecMonitorStatus.notifier?: {available: boolean; reason: string}` (the monitor row reads it
  through a local type in `monitor.tsx`).
- Scope types and calls: `websecScope()`, `websecAddScopeHosts(hosts, statement)`,
  `websecRemoveScopeHost(host)`.

### Console endpoints (in `console/websec_api.py`, which the guard does not refuse)

| Route | Request body | Response |
|-------|--------------|----------|
| `GET /api/websec/scope` | — | `scope_view` |
| `POST /api/websec/scope/hosts` | `hosts` (list of strings) and the operator's authorization statement | `scope_view`, 400 on a guard refusal |
| `POST /api/websec/scope/hosts/remove` | `host` (one listed rule) | `scope_view`, 400 when the host is not listed |

The dashboard scope editor is the only caller; no MCP tool may add or edit the scope, and
`websec_api` is where that stays true.

## Part B: every Web Sec feature in MCP

Starts after items 1–16. Own 0–100 scale; gaps G1–G13 are in the plan.

- [ ] B0. Feature matrix, annotations (G12), reset verification (G13), shared widget helpers and real-output fixtures (10%)
- [ ] B1. Readiness, doctor, setup, scope read and plugins; fix status widget; setup view (22%) — the scope read tool is **blocked by write guard** (item 6 contract above)
- [ ] B2. Catalogue, guides and preferences widgets (32%)
- [ ] B3. CVE lookup, timeout and deadline; fix review widget; live job widget with cancel (48%)
- [ ] B4. PDF and DOCX with cover fields; new report widget (62%)
- [ ] B5. Diff, baseline and severity gate; history, compare, stats and run-management widgets (74%)
- [ ] B6. Bulk CSV and concurrency; bulk and monitor widgets (84%)
- [ ] B7. Fix the workbench app; scan, reports and history, monitor and setup apps (92%)
- [ ] B8. Tests, UI host proofs, prompts, skill, plugin docs, `lat.md` and verification entries (100%)
