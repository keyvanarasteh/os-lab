# Plan: pick items in the confirm dialog, and clean high-risk entries

Two Cleanup Lab asks from 2026-11-29.

1. The confirm dialog groups ready items by entry in collapsed rows, but nothing in
   it can be ticked: it is all or nothing.
2. High-risk and administrator rows cannot be selected at all.

## Decisions

Made by the maintainer on 2026-11-29.

- Root-owned items get an **administrator delete**: the desktop asks for the
  password and the selected items are removed permanently. This replaces the earlier
  rule that no plan item is ever removed with elevation.
- **Every high-risk row** becomes selectable, including toolchains and user data.
  Credential and configuration files stay refused.

## Design

### Opt-in

- `POST /api/cleanup/plan` takes `includeProtected: true`. Without it nothing
  changes, so quick clean, auto-clean, schedules, `labctl` and MCP keep refusing
  these entries.
- A **protected** item is one that is ready only because of that flag: its entry is
  high risk or needs administrator rights.
- `cleanable: false` is lifted for high-risk entries only. Other report-only entries
  (agent homes, credentials) stay refused.

### Selection

- Each plan item has an `id`. `POST /api/cleanup/clean` takes optional `itemIds`;
  the page can only narrow a plan, never add a path.
- Unticked items report `skipped` / `deselected` and are not re-verified.
- A selection holding a protected item needs `confirmProtected: true`. It is checked
  before the single-use plan is claimed.

### Administrator delete

- Only fixed entry ids and path shapes, held in code
  (`privilege.ADMIN_DELETE`), so a catalog overlay cannot widen what root removes.

| Entry | Allowed target | Removed |
| --- | --- | --- |
| `system.shared-temp` | a direct child of `/private/tmp`, `/tmp`, `/var/tmp` | the item |
| `system.crash-reports-system` | `/Library/Logs/DiagnosticReports` | its contents |
| `system.shared-font-caches` | `/var/cache/fontconfig` | its contents |
| `system.spotlight-index` | `/.Spotlight-V100`, `/Volumes/<name>/.Spotlight-V100` | its contents |

- `/private/var/folders` is never removed: macOS keeps every account's live temporary
  and cache folders there.
- One fixed script receives paths as positional arguments, so a file name is never
  parsed as shell. One password prompt covers the whole run.
- An item is `deleted` only when the script reports it and it is verified; anything
  else is `failed` with no bytes credited.
- macOS and Linux only. Windows keeps skipping these items.

### Dashboard

- Confirm dialog: a tri-state checkbox per group, one per item, select all and
  select none; the totals follow the selection, and unticked paths stay unticked
  when the plan is rebuilt.
- Running a selection with protected items opens a second confirmation that lists
  what breaks and needs an explicit tick.
- Catalogs, Advanced scan and the entry menu allow high-risk and administrator rows.
  *Select visible* still skips them; the Advanced scan path opens the dialog with
  protected items unticked, because its *All* button selects everything.

## Todo

- [x] Engine: opt-in protected plan items, item ids
- [x] Engine: selection narrowing with confirmation check
- [x] Engine: administrator delete with the fixed allowlist
- [x] Engine: fix the macOS AppleScript quoting (privileged actions never compiled)
- [x] Console: new request keys and validation
- [x] Dashboard: checkboxes in the confirm dialog
- [x] Dashboard: protected confirmation dialog
- [x] Dashboard: selectable high-risk and administrator rows
- [x] Translations for the seven locales
- [x] Engine and console tests
- [ ] e2e specs for the new dialog flows (skipped for the first merge)
- [x] `lat.md` nodes and `lat check`
