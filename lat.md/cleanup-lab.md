# Cleanup Lab

A disk-cleanup lab: measure reclaimable space, show every item with its size and
risk, and clean only through a confirmed plan. The behaviour is ported from
Qleaner; its code, styling and known bugs are not.

## Layers

The engine is a standard-library Python package; the console and `labctl` are thin
typed layers over it.

The package lives in [[cleanup-lab/engine/cleanup_lab]]. `readiness`, `paths`, the
catalog loader (CLN-02), the scan job (CLN-03), the safety guard (CLN-12) and the
plan → clean executor (CLN-13) and audit history (CLN-15) exist now. `safety.py`
guards filesystem deletion and moves; CLN-08's daemon prune actions use a
separate typed, single-use preview guard.

Target paths are data, never code: every platform path, risk class, owning process
and privilege flag belongs in `cleanup-lab/catalog/*.json` (CLN-02). Per-OS
resolution comes from [[cleanup-lab/engine/cleanup_lab/paths.py]].

[[console/cleanup_api.py]] answers `/api/cleanup/...` with typed, validated calls
and never accepts a command string or a free-form path list from the page.
[[android-lab/lab/web_ui.py]] routes the namespace before the static dashboard
fallthrough. Long work becomes a console job with preview, progress and cancel.

`labctl cleanup status|doctor|history [--json]` runs the same engine through
`cleanup_lab.cli`: exit `0` when ready, `1` when a required check fails, `2` for a
usage error, matching [[lat.md/labctl.md]].

## Catalog

CLN-05 adds [[cleanup-lab/catalog/browser.json]] for Chrome, Edge, Brave,
Opera, Vivaldi, Firefox and Safari.

The `profile-glob` detector expands every matching profile path from catalog
data. Chrome history and extension traces carry `privacy` risk and are never
pre-selected; every browser names its owning process for the running-app guard.

CLN-06 adds [[cleanup-lab/catalog/developers.json]] with per-OS developer cache
defaults, credentials and toolchains.

A real disk review added `uv`, VS Code extensions, `rembg`, Codex runtimes, the whole GOPATH and Cargo home,
the shared os-lab cache, Homebrew's Cellar and system crash reports, plus an `agents` family
([[cleanup-lab/catalog/agents.json]]) for AI agent data. Agent homes (see below), toolchain and workspace entries are
`cleanable: false` and the Cellar is measured only, so a plan skips them and Homebrew packages go through `brew uninstall`.

## Agent homes: report-only parents, cleanable children

Agent home folders hold sign-in state, so the `agents.*` parents stay `cleanable: false` and are only measured.

The regenerable bulk inside them (`~/.codex`, `~/.zcode`, `~/.gemini`) is cleaned through narrow child entries in `cleanup-lab/catalog/agents.json` (`agents.codex-bulk`, `agents.zcode-bulk`, `agents.gemini-bulk`, plus opt-in `privacy` history entries) and `developers.codex-runtimes`.

[[cleanup-lab/engine/cleanup_lab/catalog.py#credential_reason]] rejects any cleanable entry whose path is a credential or configuration file or an agent home root, and [[cleanup-lab/engine/cleanup_lab/clean.py]] re-checks every resolved path at plan time (`credentials` skip code). [[dashboard/src/views/cleanup/catalog-page.tsx]] disables the checkbox of report-only rows and explains a disabled *Review removal* button. High-risk entries are the exception, per [[lat.md/cleanup-lab#Plan → clean#Protected items]].

The catalog reports binary presence through `shutil.which` without a shell.
Shell functions are tracked by their directories. Credential entries are never
pre-selected; toolchains and local clusters have `cleanable: false` and the
plan skips them. CLN-25 resolves developer caches from an environment variable,
an allowlisted fixed-argument tool probe (five-second timeout), or the catalog
default. Invalid probe output falls back safely. The catalog, scan, plan and
result records identify the chosen source for each path.
The cleanup results and plan pages display that source beside the resolved path.


Target paths are data. One JSON file per family under `cleanup-lab/catalog`, validated
against `schema.json`.

[[cleanup-lab/engine/cleanup_lab/catalog.py]] loads it: unique ids, a family prefix,
the known risk classes, and `defaultSelected` refused for `high`, `credentials` and
`privacy`. Templates (`~`, `{cache}`, `${VAR}`, `${VAR:-fallback}`, `%VAR%`) expand per
operating system; an unset variable yields `path: null` plus a reason instead of a
guess. [[cleanup-lab/PARITY.md]] maps every Qleaner detector id to a catalog id or to
why it was dropped, and [[cleanup-lab/catalog/README.md]] documents the format.

## Scan job

CLN-08 offers container and VM detection through typed console endpoints.

[[cleanup-lab/engine/cleanup_lab/containers.py]] reports a responsive Docker
engine or falls back to Podman. It loads fixed preview/prune argv from
[[cleanup-lab/catalog/actions/containers.json]], checks those arguments against
an allowlist, and hides actions when neither engine responds. A preview records
candidate JSON and expires after ten minutes; execution re-previews and refuses
changed candidates. `POST /api/cleanup/containers/prune` accepts only a single-use
preview id, runs as a job and appends its result to the signed audit history.
Volumes are high risk and never pre-selected. `bytesRemoved` remains null when
the engine does not provide a trustworthy byte count.

[[cleanup-lab/engine/cleanup_lab/vms.py]] inventories configured VirtualBox,
VMware, Parallels and UTM locations from [[cleanup-lab/catalog/actions/vms.json]].
Each found bundle is measured read-only and marked `reportOnly`; the API has no
VM deletion action.
[[dashboard/src/views/cleanup/extra-tools.tsx]] shows only actions offered by
the live container engine. It requires a candidate preview before confirmation,
shows risk, command and errors, and reports VM bundles without a delete control.
Public Pages does not request these endpoints.

CLN-04 adds system temp, crash, font and Spotlight catalog entries on the
applicable operating systems. The regular scan remains read-only.

Temp roots enumerate immediate candidates after filtering locks, small files
and symlinks. Spotlight expands indexes on mounted macOS volumes. Shared temp
and Spotlight entries require a later privileged clean flow.

CLN-11 adds read-only package review suggestions.

[[cleanup-lab/engine/cleanup_lab/packages.py]] powers `POST /api/cleanup/packages/scan`, which
accepts no argv or paths and returns a job. Homebrew's `autoremove --dry-run`
identifies unneeded dependencies; pip's `list --not-required --format=json`
and RubyGems' local list identify top-level packages for review. Each result
includes an exact uninstall argv as a preview, but this API has no uninstall
execution endpoint. Missing tools are hidden and parser errors are reported.

CLN-09 adds read-only macOS leftover signatures and a typed scan job.

CLN-10 extends the same identity rules to Linux and Windows. On Linux,
[[cleanup-lab/engine/cleanup_lab/leftovers_cross.py]] queries available dpkg,
rpm, Flatpak and Snap inventories with fixed argv and scans configured XDG
config/share/cache roots. On Windows, it reads uninstall registry keys without
launching a command and scans Roaming and Local AppData. The roots are in
[[cleanup-lab/catalog/signatures/cross-platform-leftovers.json]]. If an inventory
fails, unmatched candidates remain `unknown`; all findings are report-only.
`POST /api/cleanup/leftovers/scan` dispatches by host OS and accepts no paths.
On Linux and Windows, [[dashboard/src/views/cleanup/cross-leftovers.tsx]] uses
that typed job from the leftovers page. It shows inventory sources and errors,
confidence, paths and unreadable items without offering a delete action.

[[cleanup-lab/engine/cleanup_lab/leftovers_macos.py]] reads installed app bundle
ids and optional team ids from `Info.plist` with `plistlib`. It checks candidate
folders under the configured [[cleanup-lab/catalog/signatures/macos-leftovers.json]]
roots by exact bundle id or dotted child, whole team prefix, or normalized app
name. It reports confidence and evidence for potential orphans, hidden apps and
large app data; an empty app inventory produces `unknown` instead of an orphan
claim. `POST /api/cleanup/leftovers/macos/scan` accepts no paths and returns a
job. Every finding is report-only; the endpoint cannot clean it.

CLN-07 adds a read-only project sweep and an Xcode simulator inventory.

[[cleanup-lab/deep-roots.json]] defines selectable root ids; the console accepts
only those ids through `POST /api/cleanup/deep-scan`, with an optional
`minIdleDays` filter, and exposes availability through `GET /api/cleanup/deep-roots`.
The engine stops descending
at a proved `node_modules` or Rust/Maven `target`, measures it without following
links, and reports ecosystem, regeneration hint and project directory age.
`GET /api/cleanup/simulators` reads Xcode's JSON device list with fixed argv,
flags unavailable devices and measures each device directory under the configured
[[cleanup-lab/simulator-roots.json]] root. The inventory is read-only; CLS-01
(see Simulator cleanup) adds the only way to change a device. CLN-24 replaces the first three project checks with marker-verified
signatures from [[cleanup-lab/catalog/signatures/projects.json]].
[[cleanup-lab/engine/cleanup_lab/artifacts.py]] validates the signature data,
refuses symlink markers, checks `CACHEDIR.TAG`, and reports the project's newest
marker age with the ecosystem and regeneration hint.

[[cleanup-lab/engine/cleanup_lab/scan.py]] measures the catalog's resolved paths
read-only, with progress and cancel.

Sizes come from `lstat`; a symlink is never followed or recursed into, a hard link
is counted once per scan by `(device, inode)`, and an unreadable path is reported in
`unreadable` instead of failing the scan. Apparent and on-disk sizes are separate
(on-disk may be `null`). One worker measures one top-level path, at most 16; the
callback is throttled, and a cancel returns the partial counters with
`"cancelled": true`.

## Scan cache

[[cleanup-lab/engine/cleanup_lab/scancache.py]] keeps each entry's last finished measurement for display, suggestions and the widget. A scan or plan never skips a walk because of it.

The file lives in the private state folder. A different `CACHE_SCHEMA` or
`scan.SCAN_SCHEMA`, platform, home folder or a corrupt file removes it, so an
app update that changes neither number keeps it. An entry whose catalog
definition changed is discarded; changed or new paths, a replaced or modified
root folder and an age over a day mark it `stale`. Cancelled scans and paths
that failed are never stored. Plans are not persisted: they stay single-use,
expiring and fingerprinted. `GET /api/cleanup/scan/cache` and
`cleanup_scan` with `cached: true` read it.

## Recommendations

[[cleanup-lab/engine/cleanup_lab/recommend.py]] proposes monitor thresholds, suggestion preferences and quick-clean bookmarks from measured sizes, and reports what was not measured.

Quick clean holds only low-risk entries that free space on the home volume,
without counting a folder twice. Automatic cleaning stays off, because a Trash
move frees nothing until the Trash is emptied. Applying needs `confirm: true`,
replaces only the chosen sections and never edits a user's bookmark.

## Plan → clean

[[cleanup-lab/engine/cleanup_lab/clean.py]] previews and runs destructive work; only a confirmed, unexpired plan can move a file.

Building is read-only: the guard checks each catalog path, one `lstat` walk records
its size and a fingerprint, and the plan lists every item as ready or skipped with a
reason. `POST /api/cleanup/plan` names catalog ids, an optional mode and
`includeProtected`; `POST /api/cleanup/clean {planId}` verifies the fingerprints,
runs once, and reports `trashed` / `deleted` / `skipped` / `failed`. Trash is the default; a failed Trash
is a failed item, never a silent delete, and bytes are counted only when the
original is gone.

Any change to a planned item expires the plan, except for catalog entries marked
`liveContent`: user caches and logs, browser caches and common build caches. Running
apps write there all the time, so an exact fingerprint never survived the confirm
step. Those expire only when the item is gone, unreadable or replaced (another kind,
device or inode); the run removes and credits what the check just measured, and the
confirm dialog says so. The [[cleanup-lab/engine/cleanup_lab/catalog.py#load|loader]]
allows the flag on cleanable low-risk entries only. A plan that failed, ran or timed
out offers **Build a new plan**.

### Selecting items

A run may take part of a plan. The page can only leave items out, never add a path.

Each item has an `id`; `clean` accepts optional `itemIds`, and
[[cleanup-lab/engine/cleanup_lab/clean.py#select_items]] marks the rest
`deselected` and leaves them out of verification. A refused selection does not use
up the single-use plan. The confirm dialog ticks groups and single paths, and keeps
unticked paths unticked across a rebuilt plan.

### Protected items

High-risk and administrator entries are planned only on request and run only after a second confirmation.

Without `includeProtected` they stay skipped, so quick clean, auto-clean,
schedules, `labctl` and the MCP tools never remove them. With it, items are marked
`protected`, `cleanable: false` is lifted for high-risk entries only, credential
and configuration paths stay refused, and a selection holding one needs
`confirmProtected: true`. [[dashboard/src/views/cleanup/protected-confirm.tsx]]
lists what each entry breaks. Plans made from Advanced scan open with protected
items unticked, because its *All* button selects everything.

A root-owned item is marked `admin` and removed permanently, in either mode, by
[[cleanup-lab/engine/cleanup_lab/privilege.py#admin_delete]]: one password prompt
per run, one fixed script that takes paths as arguments, and an allowlist of entry
ids and path shapes held in code so a catalog overlay cannot widen it. Temporary
items are removed whole; the crash report, font cache and Spotlight folders are
emptied and kept. `/private/var/folders` is never removed. An item counts as
`deleted` only when the script reports it and the disk agrees. macOS and Linux
only. A temporary item the user owns still goes to the Trash.

### Folders the system keeps

`contentsOnly` entries (user caches and logs) plan their children, because macOS refuses to rename the folder itself.

On macOS an item on another volume moves to that volume's `.Trashes/<uid>`; it
is never copied onto the system disk. Temporary, privileged, Spotlight and
contents-only folders cannot be relocated.

## Readiness

`readiness.py` reports what the engine can do on this host without writing anything.

[[cleanup-lab/engine/cleanup_lab/readiness.py]] checks the operating system, the
interpreter, the home folder, the Trash target and the private state folder; those
decide `ready`, `needs-setup` or `unavailable`. The detector catalog, the native
scan backend, the tools on `PATH` and the permission probes are optional
capabilities, so a missing one never blocks a scan.

The desktop launcher selects Python 3.11 or newer to satisfy Cleanup Lab. If the
host has only an older interpreter, its Get Python action installs an app-managed
Python 3.12 before the local console starts.

`/cleanup/` renders that probe in the dashboard shell, with scan, plan and clean
actions only when the engine is ready. Public Pages has no engine, so the page
explains local installation without polling, per
[[lat.md/ux-readiness.md]].

## Volumes

CLN-28 adds a read-only volume inventory: [[cleanup-lab/engine/cleanup_lab/volumes.py]]
answers `GET /api/cleanup/volumes` and `labctl cleanup volumes`.

Every local volume is reported with its mount point, filesystem, capacity and
kind (`root` / `internal` / `removable` / `unknown`), the volume holding the
home folder is marked, and usage above 90% raises a pressure warning. Network
and pseudo filesystems are filtered before any capacity call; Windows
enumerates drives through kernel32, Linux reads `/proc/self/mountinfo`, and
macOS parses the fixed `mount` probe plus an optional fixed `diskutil info
-plist` probe. An unreadable volume carries an `error` instead of failing the
probe.

Relocation and the simulator/emulator setup pickers use
`volumes.store_destinations`: `internal` and `removable` user disks (relocation
also lists `root`). Cryptex mounts under
`/private/var/run/com.apple.security.cryptexd`, `/System/Volumes/*`, Preboot /
Recovery / VM / Update, and `com.apple.*` Time Machine volumes stay in the
inventory for pressure and are never offered as a move target. The default pick
is a `/Volumes/…` disk with the most free space, not the first path in mount
order.

The `/cleanup/` volumes card is the dashboard layer's part: the storage card shows the
home volume as the hero, and the other volumes as a closed "Other volumes" section of display-only
cards (name, mount path, used/free bar, sizes, kind) grouped into Disks (open), System,
Simulators and devices, and Temporary. Mounts reporting the same device collapse into one card
that lists its mount points ([[dashboard/src/views/cleanup/volume-cards.tsx]]).

## Privileged actions

CLN-20 adds typed privileged actions: [[cleanup-lab/engine/cleanup_lab/privilege.py]]
previews and runs root-level maintenance through the desktop's own elevation.

System maintenance — `apt-get clean`, a journald vacuum, `apt-get autoremove
--purge`, the Spotlight index rebuild, DISM's component store cleanup — happens
inside the tool itself rather than through an elevated `rm` (the one exception is
the confirmed [[lat.md/cleanup-lab#Plan → clean#Protected items]]), behind the CLN-08 pattern
(fixed argv from a validated allowlist mirrored by
[[cleanup-lab/catalog/actions/privileged.json]], a fingerprinted preview, a
single-use preview id, a fresh candidate check and an audited run). The page
sends an action id and a preview id, never a command string. `GET
/api/cleanup/privileged`, `POST /api/cleanup/privileged/preview` and `POST
/api/cleanup/privileged/run` follow the container contract; readiness gains an
optional `privileged-actions` capability; `system.shared-font-caches` joins
the catalog as a scanned, privilege-flagged Linux path.
`privilege.disk_access()` ports the read-only macOS Full Disk Access probe
with guidance and reports `applicable: False` elsewhere. The `/cleanup/`
privileged card is the dashboard layer's part.

## Relocation

CLN-27 relocates a catalog entry to another volume behind a symlink:
[[cleanup-lab/engine/cleanup_lab/relocation.py]] classifies seven link states
and plans move, restore, relink and resume.

The fixed order — copy → verify (file count + bytes) → rename the original
aside → symlink → verify the link → remove the set-aside original — leaves
either the original or a verified copy at every step. The page sends a catalog
entry id and a destination volume from CLN-28's inventory (`GET
/api/cleanup/relocation` lists both); the store is
`<volume>/oslab-caches/<entry id>`, the pair passes `safety.validate_copy`, the
owning application must not be running, and there is no elevated fallback. An
interrupted move is flagged in the status and continued by a typed resume that
re-verifies the store copy before touching the aside. A resume after a verified
copy can continue before the rename; an existing aside path is never replaced.
`POST
/api/cleanup/relocation/plan` and `POST /api/cleanup/relocation/run` follow the
typed preview → single-use job pattern and are audited.

The dashboard layer is the `/cleanup/relocation/` tab
([[dashboard/src/views/cleanup/relocation-card.tsx]]): one row per relocatable
entry with its path, a Local folder / Linked / Interrupted chip (the status
payload reports relocatable and interrupted; link detail appears on the plan),
a destination select fed by `volumes.store_destinations` (user disks only), and the plan preview behind
the confirm dialog that names the entry, the destination and the symlink fact
before anything moves. A run shows per-step progress with a Cancel that stops
between steps; a completed move shows the store path, a failure says the
original or a verified copy is still in place, and relocation results render
as their own rows on the History tab. The overview's Relocation tile opens the
tab. The first entry in the family is
`simulators.coresimulator-devices`
([[cleanup-lab/catalog/simulators.json]]): the CoreSimulator devices folder,
`cleanable: false` (relocation-only — cleaning is refused), owning processes
Simulator and Xcode, so an iOS Simulator setup can live outside the OS disk
while simulator runtimes stay system-managed.

## Simulator cleanup

CLS-01 erases or deletes Xcode simulator devices through fixed `xcrun simctl` argv.

[[cleanup-lab/engine/cleanup_lab/simulators.py]] offers three actions:
`simulators.delete-unavailable` (`simctl delete unavailable`, low risk),
`simulators.erase-devices` and `simulators.delete-devices` (`simctl erase|delete
<udid>…`, medium and high risk). Device actions take UDIDs only, at most 100,
and every one must be in the live inventory and `Shutdown`. A preview
fingerprints the candidates (id, state, availability, runtime) and sums their
measured size. `POST /api/cleanup/simulators/preview {actionId, deviceIds?}`
registers it single-use for ten minutes; `POST /api/cleanup/simulators/run
{previewId}` re-previews, refuses a changed digest, runs the stored argv without
a shell, and appends the result (`kind: "simulators"`) to the audit history.
`GET /api/cleanup/simulators` adds the action list next to the devices.

The dashboard's `#scan-simulators` section on the Advanced scan tab
([[dashboard/src/views/cleanup/simulators-card.tsx]]) lists devices with
runtime, state and size, locks running ones, previews the command with its risk
before a Confirm, and History renders simulator runs as their own rows. The
overview's Simulators card scrolls to it. CoreSimulator caches stay a normal
catalog entry; the devices folder itself stays relocation-only.

CLS-03 adds downloaded simulator runtimes. `simulators.runtimes()` reads
`xcrun simctl runtime list -j`, a UUID-keyed map of disk images (empty `{}`
when none are installed; a top-level `runtimes` array is also accepted).
Each listed id is the disk-image UUID `simctl runtime delete` takes, not a
`com.apple.CoreSimulator.SimRuntime.*` identifier. `GET /api/cleanup/simulators`
lists runtimes even when device inventory fails, with `runtimeReason` when the
runtime list itself fails. `simulators.delete-runtime` (high risk) takes
exactly one UUID per preview, refuses runtimes Xcode marks as not deletable,
refuses when device inventory is unavailable or the record has no
`runtimeIdentifier` (it cannot prove no booted device uses it), refuses
runtimes a booted device uses, reports how many devices use it, and runs
`xcrun simctl runtime delete <uuid>` through the same single-use preview,
digest re-check and audit record. The card lists runtimes by size with a
Managed by Xcode badge and a per-row Delete.

## Android emulators

CLA-01 lists and cleans Android Virtual Devices on macOS, Linux and Windows.

[[cleanup-lab/engine/cleanup_lab/emulators.py]] reads `*.ini` under
`ANDROID_AVD_HOME` or `~/.android/avd`. Each AVD has a name, `target`, resolved
`path=`, size, and `Shutdown`/`Running` (lock files or qemu/emulator processes).
`GET /api/cleanup/emulators` returns that inventory plus three actions:
`emulators.delete-unavailable` (low), `emulators.wipe-data` (medium; userdata,
cache and snapshots inside the AVD folder) and `emulators.delete-avds` (high;
`avdmanager delete avd -n <name>`). Names must match `[A-Za-z0-9._-]+`, at most
100, and every selected AVD must be `Shutdown`. Delete requires `avdmanager` on
`PATH`. Wipe never follows a symlink and refuses a folder outside the AVD home.
Preview fingerprints id, state, availability, runtime and path; `POST
/api/cleanup/emulators/preview` is single-use for ten minutes;
`POST /api/cleanup/emulators/run` re-previews, refuses a changed digest, and
appends `kind: "emulators"` to the audit history.

The dashboard `#scan-emulators` card on Advanced scan lists AVDs with size and
state, previews the command, and History renders emulator runs as their own
rows. CLA-02 relocates `simulators.android-avd` with CLN-27 to
`<volume>/oslab-caches/simulators.android-avd`. Windows uses a directory
junction; macOS and Linux use a symlink. Do not write `ANDROID_AVD_HOME`.
[[cleanup-lab/engine/cleanup_lab/emulator_storage.py]] stores the destination
and floor; `GET/POST /api/cleanup/emulator-storage` is the setup API.
The destination list is `volumes.store_destinations` (no cryptex or Preboot).
`#emulator-setup` on `/cleanup/` appears when the AVD folder is still local,
the linked disk is missing, a move was interrupted, or unavailable AVDs
exist, and hides when there is no SDK and no AVD folder. The Relocation tab
hosts `#emulator-storage`. docker-android volumes stay in android-lab.

CLA-03 lists installed `system-images;*` packages from `sdkmanager --list_installed`
and uninstalls only packages no AVD still references.

`config.ini` `image.sysdir.1=` maps to a `;`-separated package id.
`emulators.uninstall-images` is a medium-risk, single-use preview through
`sdkmanager --uninstall`. Catalog entry `simulators.android-system-images` is
that SDK subfolder only (relocatable via CLN-27); the whole SDK never moves.

## Simulator storage

CLS-02 sets up where the iOS Simulator devices folder lives and when to suggest moving it.

[[cleanup-lab/engine/cleanup_lab/simulator_storage.py]] keeps a private
`simulator-storage.json` in the cleanup state folder: a destination volume
(one of the offered non-home `internal`/`removable` volumes), whether to
suggest, and a system-disk free-space floor (default 20 GiB). Its read-only
status reports the folder as `local`, `linked` (the folder or a parent such as
`~/Library/Developer/CoreSimulator` is a symlink to another volume),
`disk-missing` (that volume is unplugged) or `missing`, and a suggestion:
`setup` when the folder is local and another volume is connected; `move` when
a destination is saved and connected and the home volume is below the floor;
`reconnect` when the disk is missing. `GET /api/cleanup/simulator-storage`
returns it and `POST` saves `{destination, suggest, floorBytes}`. On a fresh
monitor warning the console sends one desktop notification for `move` and
`reconnect` (`notify.send_message`, fixed argv). `setup` does not notify.

Nothing moves on its own. The Relocation tab's `#simulator-storage` card
([[dashboard/src/views/cleanup/simulator-storage-card.tsx]]) saves the
settings, warns about removable disks, and its Move now asks the Relocation
card to plan `simulators.coresimulator-devices` to the saved disk, which opens
the CLN-27 confirm dialog. The Cleanup dashboard auto-checks on macOS: its
`#simulator-setup` card appears when devices are still local, the linked disk
is missing, a move was interrupted, or unavailable simulators exist. Move,
Resume and Delete unavailable run those same preview → confirm flows in the
card, with progress and a report. `ios-lab/mac/setup-mac.sh` reports where the
devices live and points to Simulator storage. Runtimes stay system-managed.

## Cleaner Pro (CLNP)

The cleaner-pro workstream (PR #214) adds five layers on top of the roadmap.
Task ids are `CLNP-01…23`; the plan and its honest deviations live in
[[cleanup-lab/PLAN-cleaner-pro.md]].

### Permissions (CLNP-01…05)

The read-only permission surface lives in
[[cleanup-lab/engine/cleanup_lab/permissions.py]].

The CLN-20 FDA probe moved here —
`privilege.disk_access()` delegates with a byte-compatible payload. Only the
two silent-failure FDA folders are probed proactively; Desktop/Documents/
Downloads grants are decided reactively, because probing them would raise
the macOS consent dialog. `classify_unreadable()` re-probes each unreadable
scan path read-only and classifies only what still fails with
PermissionError, by demonstrable scope (TCC-protected Library folders →
FDA; the user-folder grants; dot components → hidden roots); a recovered
path makes no claim. Readiness gains the optional `permissions` capability,
`labctl cleanup doctor` prints the probes, and
`GET /api/cleanup/permissions` merges the probes with the latest scan's
classification. The dashboard renders a Permissions card whose grant button
posts `POST /api/cleanup/permissions/open-settings`: the page names a
permission, and the console opens the engine's fixed panes with `open` —
the modern privacy-extension pane first, the legacy pane as fallback. The
old plain anchor is gone: the app webview swallows custom-scheme
navigations, so clicking it never opened anything. The engine stays free of
subprocesses; `settings_urls()` is the whole steerable surface, an unknown
or non-macOS id opens nothing. The page also re-probes the records when the
window regains focus, so a finished grant flips the chips without a reload.

### Background monitor (CLNP-09…13)

The trigger registry, config schema and evaluation are pure functions in
[[cleanup-lab/engine/cleanup_lab/monitor.py]].

The first trigger, `disk-free-space`, warns per volume (absolute and percent
floors from the CLN-28 inventory) with re-arm hysteresis and a cooldown. Config and
bounded events persist as atomic JSON in the private state folder; a corrupt
store disables the monitor and reports why. The console runs one daemon
`MonitorRunner` thread — silent while disabled, re-reading the store every
tick so a saved config applies without a restart. Typed endpoints:
`GET /api/cleanup/monitor`, `POST /api/cleanup/monitor/config` and
`POST /api/cleanup/monitor/evaluate`; `labctl cleanup monitor` prints the
read-only status. The dashboard's monitor card and page-top warning banner
share one poller that only runs while the runner is enabled.

### Disk guard

The desktop app brings itself forward on the Cleanup dashboard when a watched disk becomes low, so a full system disk is seen before the system fails.

`GET /api/cleanup/disk-alert` measures with one `statvfs` per volume, using the
monitor thresholds, or a 3 GiB / 2 % floor on the home volume while the monitor
is off; `showApp: false` silences it. [[app/src-tauri/src/diskguard.rs]] asks
every 15 s, raises once per level, repeats every 10 minutes while critical and
opens the Cleanup dashboard at warning and critical level and starts one review
per half hour, limited to quick-clean bookmarks or low-risk entries: nothing is
cleaned without confirmation. The monitor
keeps reporting when its store cannot be written, and ticks every 60 s (20 s
when critical) while low. Store writes are locked across processes. With the
app closed, only the opt-in LaunchAgent
([[cleanup-lab/engine/cleanup_lab/guard_agent.py]]) opens it.

### Emptying the Trash

A clean moves to the Trash, so [[cleanup-lab/engine/cleanup_lab/trash.py]] empties it as a separate, permanent, previewed and confirmed action. The dashboard confirmation states, before its buttons, that deletion cannot be undone.

macOS asks Finder with fixed argv (every volume's Trash; needs the Automation
permission), Linux removes what is inside the freedesktop Trash and Windows has
no action. The run is audited like other tool actions and counted as reclaimed.

### Bookmarks (CLNP-14…19)

One typed bookmark per catalog entry — never a raw path — lives in
[[cleanup-lab/engine/cleanup_lab/bookmarks.py]], with priority ordering, a
quick-clean flag, a Trash-only `autoCleanHook` and a `sizeAlert` threshold.

Loads that know the catalog drop rows naming entries it no longer lists and
name them in `error` — one stale row used to 409 every add, update and
remove with `Unknown catalog entry` for an entry the request never named.
The healing load persists the healed store itself, so the drop notice is
one-time; a bare load stays a fail-open read that writes nothing.

`plan_entry_ids()` filters by flag in priority order and refuses the
catalog's never-preselect risk classes with per-entry reasons. Quick clean
(`POST /api/cleanup/bookmarks/quick-clean`) runs the existing plan →
confirm → run flow. `run_hook_clean()` in the console executes the
automated clean inside the monitor thread when a free-space crossing fires:
engine-ready and no-overlap guards, Trash-only, audited with
`automated: true`, announced by a post-run banner. The job reports `done`
only after the bookmark's last-run timestamp has been saved. The `bookmark-size`
trigger measures alerted bookmarks with a read-only entry-scoped scan and
folds its events into the monitor store. `labctl cleanup bookmarks` lists
them read-only.

### Custom entries (CLNP-20)

User folders join as `custom.<slug>` entries through
[[cleanup-lab/engine/cleanup_lab/custom_catalog.py]], validated by the
shipped catalog's own `_check_entry`.

They are merged by `catalog.load` after the shipped entries (shipped ids
win; a broken overlay is reported through `catalog.report`'s
`overlayError`). The raw path is validated exactly once
at creation — absolute, an existing folder, never a symlink, never a
protected or system directory — then only ids travel through the API.
Removing a custom entry clears its bookmark and flags.

### Overview and Space Explorer (CLNP-21…23)

The dashboard gains an overview page and a new `space` tab; the walker
behind it is [[cleanup-lab/engine/cleanup_lab/explorer.py]].

`volumes.inventory()` reports `purgeableBytes` from the fixed macOS
`diskutil info -plist` probe; where the system does not answer, the field
is `null` and the dashboard omits the purgeable segment — purgeable is
never guessed. The `/cleanup/` dashboard renders the overview: a readiness
chip and last-scan note in the page head, the storage hero (segmented
used/available bar), the Quick clean and Clean cards and, on the Settings
tab, the grouped capability card grids tied to live readiness. The
Dashboard, Settings and detail tabs (including the `space` tab) navigate
in place (island-internal `pushState`/`popstate` router; static routes and
Public Pages URLs unchanged; core data fetched once per session, per-tab
data live).

[[cleanup-lab/engine/cleanup_lab/explorer.py]] walks a parent-summed size
tree read-only (lstat only, symlinks never followed, hard links counted
once, one filesystem, node/depth budgets that report `truncated`) over
registered roots only — `deep-roots.json` ids plus custom overlay entries.
Entries are traversed by name so a hard link is attributed consistently.
A drill-down walks a relative path that must stay inside the same root, so
no request steers the walker. Console: `GET /api/cleanup/explorer/roots`
and typed `explorer`/`explorer-subtree` jobs. The Space Explorer tab never
deletes; it links cleaning back to the plan flow.

## Cleaner Widgets (CLW)

The cleaner-widgets workstream (PR #226) ports the reference app's macOS
WidgetKit feature to the desktop app. Task ids are `CLW-01…13`; the plan
lives in [[cleanup-lab/PLAN-cleaner-widgets.md]].

### Widget snapshot (CLW-01/02)

[[cleanup-lab/engine/cleanup_lab/widget.py]] folds existing engine payloads
into one typed, path-free snapshot and publishes it into the macOS App
Group container.

The fold covers home-volume disk numbers, the latest finished scan, history
reclaim totals, the monitor's schedule and warnings, bookmark flag counts
and the FDA probe. The container (`group.com.keyvanarasteh.oslab`) is never
created; `OSLAB_WIDGET_GROUP_DIR` is the test seam, and a machine without
the container publishes nothing, honestly. `GET /api/cleanup/widget` builds
and publishes in one call.

### Publishing (CLW-04)

The console republishes the snapshot after job completions, monitor ticks
and the mutating handlers.

The job hook lives once in the spawn wrapper (tolerating rootless workers);
monitor ticks, evaluations, bookmark and custom-entry mutations and monitor
config saves refresh it too. The write is atomic (temp file +
`os.replace`, 0600); the widget re-reads the file per timeline build, so a
corrupt write is never observable.

### Desktop app (CLW-03/05/06)

[[app/widget]] builds two macOS targets with xcodegen + xcodebuild: the
WidgetKit extension and `OSLabWidgetReloader.framework`.

The extension renders small/medium/large layouts in the dashboard's token
mirror (macOS 14+, so older hosts simply never load it). The framework's
`@objc` class is dlopen'd by the Tauri host from `Contents/Frameworks` to
call WidgetCenter. The intent writes a timestamped request file; the host
consumes it once on window focus with a 120-second max age, then drives
`window.__oslabQuickClean`, which follows the dashboard's plan → confirm →
run flow. `oslab://` URLs land as whitelisted routes in `window.__oslabNavigate`
(tab ids or overview section ids, each section id retargeting to the tab that
hosts it: permissions, widgets and bookmarks live on Settings).

### Command bridge (AGQ-01)

[[app/src-tauri/src/deeplink.rs]] gives the host one URL grammar so an external
command button (aBigQ and its family) drives os-lab the way the widget intents
do: `oslab://<command>[/<route>]`.

URL parsers put the token after the scheme in the **host**, so `oslab://scan`
is host `scan` with an empty path. The parser reads both spellings and always
answers with a typed command; nothing is navigated or executed while parsing.

| URL | Effect |
|-----|--------|
| `oslab://scan`, `oslab:///scan`, `oslab://open/scan` | open that dashboard route |
| `oslab://open/labs/macos`, `oslab://jobs`, … | open a plain page |
| `oslab://panic-stop` | `POST /api/labs/macos/stop` — disarm, close sessions |
| `oslab://quick-clean` | open Cleanup and run its quick-clean flow |
| anything else | refused and shown as such |

The bridge can do exactly three things, and two of them are the safe ones the
dashboard already owns: navigation, the idempotent panic stop, and opening the
cleanup plan. It cannot delete, arm control, click, type or run a lab action —
those stay behind the dashboard's preview → token → run and plan → confirm
flow. `panic-stop` is the only command that reaches an endpoint, and its path is
a constant in the same file (`endpoint()`), never assembled from URL text.

[[app/src-tauri/src/console.rs]] adds `post_action`, a loopback `POST` with an
empty JSON body that returns the console's own error text on a non-2xx answer,
so a failure is displayed rather than swallowed.

[[dashboard/src/shell/command-bridge.tsx]] owns `window.__oslabCommand` in the
shell, so a command works on **every** page, not only on Cleanup or the macOS
Lab: routes go to the island router, `panic-stop` reports the result in a
dismissible banner (with the number of closed sessions), and `quick-clean`
hands off to the Cleanup page's dialog. A command that needs a page change waits
in an outbox and is delivered on the page's own load event, so the order is
always page → directive, never a timer.

On Linux and Windows a command button starts a second instance whose only
argument is the URL; the single-instance callback parses it, because this build
does not enable the deep-link plugin's `deep-link` forwarding feature.

### Release embedding (CLW-08/09)

`app/scripts/release-mac.sh` builds the widget products first, embeds them
and rebuilds the app's seal.

After the embed it re-signs appex (with App Sandbox and App Group) →
framework → app (with App Group) with hardened runtime, regenerates and re-signs
the updater tar.gz, re-notarizes the app, and verifies the nested code and
entitlements. Pull-request dry runs compile the widget targets. Build timings,
entitlements checks, codesign verification, and test execution profiles are
documented in [[docs/debug-widget-build.md]].

## Dashboard pages

[[dashboard/src/views/cleanup/pages.tsx]] renders the compact default dashboard at
`/cleanup/`: one read-only catalog scan, measured suggestions, plan review,
confirmation, progress and a result summary.

Its confirmation opens the shared native dialog (focus containment,
Escape/backdrop close, focus return) that lists ready items with sizes and
skipped items with their reasons. The dialog stays open through the run: it
shows verify-then-clean progress (a re-walk of every path, so Finder Trash
stays empty until that finishes), Stop, and the result. Trash is the default;
**Delete permanently instead** rebuilds the same ids as `mode: delete`.

[[dashboard/src/views/cleanup/pages.tsx]] splits the dashboard at `/cleanup/`
into a compact main view and a Settings tab.

The main view keeps only the
cleaning actions and the stats around them: the storage hero, the iOS Simulator
setup card when this Mac still has devices on the system disk (or a missing
disk, an interrupted move, or unavailable simulators), the Android emulator
setup card when AVDs are still local, their disk is missing, a move was
interrupted, or unavailable AVDs exist, the Quick clean
card (one confirmed Trash run over the bookmarks flagged for quick clean; with
none flagged it runs the Clean card's Scan & review on the recommended set,
CUX-02, which also serves the widget intent), the Clean card (one **Scan & review**
click scans every entry, then builds the recommended Trash plan and opens its
confirmation, CUX-01; a stopped or empty scan builds no plan and says so; plan
review, confirmation, progress) and the
latest clean report, plus a compact read-only Monitor stats card
([[dashboard/src/views/cleanup/monitor-card.tsx]] exports `MonitorStatsCard`;
thresholds and volumes are configured in Settings). The Settings tab at
`/cleanup/settings/` hosts the Bookmarks section, the Permissions card, the
full Background monitor card, the Desktop widgets card and the capability
card grid that links to the detail tools. The detail routes — Space Explorer,
Advanced scan, Results, Leftovers, History, Relocation — keep their routes and
behavior; the shared tab row renders on the Settings and detail pages, the
local main page reaches Settings through the page-head action, and Public
Pages keeps the full tab row without engine calls.

The Advanced scan page keeps its Defaults / All / None, sort, "Scan selected",
Cancel and progress in one sticky toolbar under the page top bar, with the
selected measured size beside the count, so a scan starts without scrolling
past the 68-entry grid.

Its confirmation is the same dialog: it stays open for verify/clean progress
and can rebuild the plan as permanent delete.

The recommended preset uses default-selected, nonprivileged entries outside
high/privacy/credentials risk. The extended preset adds other low/medium risk
entries. Both use the same expiring Trash plan. Detailed catalog selection
stays at `/cleanup/scan/`; permanent delete is an explicit choice on the
confirm dialog (and the scan page Mode select). Scan entries are selectable cards
carrying only decision info — category icon, risk badge, measured size and a
relative size bar — sorted largest-first once a scan exists or safest-first
(default-selected, then low to high risk) otherwise. Hints, impacts, resolved
paths, sources and the privilege requirement live in the hover/focus popover
from [[dashboard/src/views/cleanup/info-popover.tsx]]; shared formatting and
ordering live in [[dashboard/src/views/cleanup/format.ts]]. The scan page adds
a "Measured space" summary with a stacked bar by risk class, and selection or
mode changes invalidate the plan.

The page renders
category results at `/cleanup/results/`, skipped/failed and unreadable items at
`/cleanup/leftovers/`, and verified audit records at `/cleanup/history/`.

The typed client is in [[dashboard/src/lib/api.ts]]. Each action shows its own
error; the confirm step names the planned item count, size and mode, stays
open for verify/clean progress, and a changed selection, expired plan or used
plan requires a new preview. Trash is the default.

The local app polls only while a job runs. Public Pages renders the routes without
engine calls or destructive controls. All eight route sets are built, including
the seven translated locales.

### One-click dashboard (CUX-01, 02, 09)

The dashboard has one primary action, **Scan & review** (shortcut `S`): it scans every entry, asks the engine what to clean, builds the Trash plan and opens the confirmation.

Below it, one bordered list of collapsed rows keeps every other ability reachable with a live summary: Suggestions, Quick clean, Alerts (with an attention dot while a low-space warning is active) and All tools, which lists all seventeen capability cards. [[dashboard/src/views/cleanup/care-sections.tsx]] renders the rows and opens one when its id is the URL hash. A stopped scan or an empty suggestion builds no plan and says so.

### Suggestions and preferences (CUX-08)

[[cleanup-lab/engine/cleanup_lab/suggest.py]] chooses what to clean from a finished scan; [[cleanup-lab/engine/cleanup_lab/preferences.py]] stores the user's choices.

Modes: `recommended` (catalog defaults), `extended` (every safe measured entry) and `auto`, which is recommended on a healthy disk and adds the safest largest entries while free space is below the monitor's warning level until the shortfall is covered. When they cannot cover it the result says how much is still missing. `include`, `exclude`, `minEntryBytes` and `targetFreeBytes` customise it; quick-clean bookmarks count as `include`. High, privacy and credentials entries, privileged entries and measured-only entries are never suggested, even when included.

The store is `preferences.json` in the private state folder, written atomically. A store from another version is read, and ids the current catalog lacks are kept and only ignored when suggesting. `GET/POST /api/cleanup/preferences` and `POST /api/cleanup/suggest {jobId}` serve it; [[dashboard/src/views/cleanup/suggestion-settings.tsx]] edits it.

### Monitor alerts (CUX-07)

The monitor escalates, repeats and notifies instead of warning once and going silent.

[[cleanup-lab/engine/cleanup_lab/monitor.py]] adds a `critical` event when free space falls below half the warning level (or `criticalFreeBytes`; `0` turns it off) and a `reminder` while a warning stays true after `reminderSeconds` (default a day, `0` is never). Both re-arm after recovery past the margin. A store written by another version keeps its saved thresholds instead of resetting to defaults. [[cleanup-lab/engine/cleanup_lab/notify.py]] sends one native notification per warning, critical or reminder event when `notify` is on, with fixed argv and the text passed as arguments; the runner also arms the bookmark hook on critical events.

Bookmarks the catalog stops listing are set aside in `retired` rather than deleted, and return when the entry does.

### Reveal and row actions (CUX-04)

The Advanced scan row menu offers Reveal in file manager and Copy path.

`POST /api/cleanup/entries/reveal {entryId}` shows a catalog entry's folder in the file manager through a fixed argv per OS; the page never sends a path. "Never suggest" lives in the Suggestions row.

### MCP tools (CUX-10)

[[console/mcp_cleanup.py]] adds the Cleanup Lab to the os-lab MCP server, on the same engine and guards as the dashboard.

Read-only tools: status, catalog, volumes, monitor, permissions, bookmarks, history, widget, preferences and job. Tools that never apply anything: `cleanup_scan`, `cleanup_suggest`, `cleanup_review`, `cleanup_plan` and `cleanup_quick_clean_plan`. `cleanup_clean` needs `confirm: true` and is Trash only. Settings tools cover preferences, monitor, bookmarks and reveal.

Write counterparts for every mutatable surface already on the dashboard: `cleanup_preferences_save`, `cleanup_monitor_config` / `cleanup_monitor_evaluate`, bookmark add/update/remove, `cleanup_reveal`, `cleanup_job_cancel`, `cleanup_widget_refresh`, and permission helpers `cleanup_permissions_open`, `cleanup_permissions_reveal_app`, `cleanup_permissions_reset` (reset needs `confirm: true`). Every tool carries MCP annotations (`readOnlyHint` / `destructiveHint` / …).

#### MCP widgets and apps

[[console/mcp_ui.py]] registers Cleanup Lab UI resources (`resources/list` / `resources/read`) as `text/html;profile=mcp-app`.

First-batch widgets under [[console/mcp_widgets/cleanup/]] attach to status, volumes, catalog, monitor, permissions, bookmarks, history, widget, preferences, suggest, review and job via `_meta.ui.resourceUri`. Three MCP Apps under [[console/mcp_apps/cleanup/]] mirror the dashboard UX parts: overview (`cleanup_app_overview`), review (`cleanup_app_review`) and settings (`cleanup_app_settings`). Hosts without UI still get the JSON text fallback and `structuredContent`.

#### MCP prompts, verification, skills, plugins

[[console/mcp_prompts.py]] advertises standard prompts (`cleanup_review_flow`, `mcp_verify_tool`, `mcp_gap_plan`, …).

[[console/mcp_verification.json]] holds per-tool and per-section `engineUsage` / widget / app slots (defaults `none`/`pending`, with a `proof` field for contributor PRs). Skills live in [[console/mcp_skills/]]; host scaffolds in [[plugins/mcp/]]. Gap inventory: [[docs/PLAN-mcp-coverage.md]].

The tools take catalog ids, never paths or commands, and are refused inside `macos_task`. Tests: `android-lab/lab/tests/test_mcp_cleanup.py`.

### Advanced scan filter bar

The Advanced scan grid has a filter bar (CUX-03): a search over entry name, id and path, a risk filter, a measured-only toggle and **Select visible / Deselect visible**.

Select visible skips credentials, privacy and high-risk entries, the same rule as Defaults, and the bar reports how many selected entries the filters hide.

### Scan card and Catalogs

The dashboard scan card ([[dashboard/src/views/cleanup/scan-card.tsx]]) shows "Scanning your Mac" with the category being measured, percent, bar, current path and Stop while a scan runs. When it finishes it shows "Scan complete", the selected size, a Clean action and the plan by tool group.

[[dashboard/src/views/cleanup/groups.ts]] classifies every catalog entry into a tool group by id. [[dashboard/src/views/cleanup/catalog-page.tsx]] is `/cleanup/catalog/`: the group list, and with `#<group>` that group's own view (search, Size and Modified filters, sort including oldest first, select, bookmark, Rescan). Modified is the newest file time under each entry, which the scan reports as `modifiedAt` per path and per entry. Review removal sends the selection to the existing plan and confirmation dialog; nothing is cleaned without it. High-risk and administrator rows are ticked one by one; *Select visible* skips them. The sidebar has a Catalogs group with one entry per tool group. [[dashboard/src/views/cleanup/group-icon.tsx]] gives each group one icon and tint, used in the sidebar, the plan rows and the group header, and carries the per-group measured bytes from the page to the sidebar badges through `localStorage` and a window event.

The Permissions card in Settings opens with the Full Disk Access guide ([[dashboard/src/views/cleanup/permission-guide.tsx]]): the app that needs the grant as a tile, Open System Settings, Reveal app again, Reset permissions and, once the toggle is on, Quit & Reopen. The console names the app from its own process tree (`_host_app` in [[console/cleanup_api.py]]) and reveals or resets only that bundle; the page supplies no path.

In the desktop app the tile drags natively and Quit & Reopen relaunches. Both are two narrow commands (`app_drag_self`, `app_relaunch`) granted to the local dashboard origin by `app/src-tauri/capabilities/dashboard-grant.json`; the drag path is always the app's own bundle. The guide draws the Full Disk Access list with this app's row off and re-probes every 3 s on the Settings page. When the grant appears it shows "You're ready"; in the desktop app it relaunches after a 5 s countdown the user can stop, since a running process may not see its own fresh grant. In a browser the tile falls back to Reveal in Finder and the user reopens the app that started the console.

## Console API

`console/cleanup_api.py` answers `/api/cleanup/...`; the web console routes that prefix
before the static dashboard fallthrough.

`GET /api/cleanup/status`, `GET /api/cleanup/catalog` and `GET /api/cleanup/volumes` are read-only.
The cleaner-pro layers add `GET /api/cleanup/permissions` plus the grant
round-trip `POST /api/cleanup/permissions/open-settings`, `GET /api/cleanup/monitor`
(with typed `monitor/config` and `monitor/evaluate` POSTs), the bookmark
endpoints (`bookmarks`, `bookmarks/add|update|remove|quick-clean`), the
custom-entry endpoints (`custom-entries`, `custom-entries/remove`) and the
explorer (`explorer/roots`, typed `explorer` and `explorer-subtree` jobs) —
each typed and validated again by the engine. The cleaner-widgets layer
adds `GET /api/cleanup/widget` (read-only fold, published into the App
Group container as a side effect).
`POST /api/cleanup/scan`, `POST /api/cleanup/plan` and `POST /api/cleanup/clean
{planId}` start jobs whose requests carry catalog ids, an optional worker count or
mode, and a plan id only. `GET /api/cleanup/jobs/<id>` returns progress and result;
`POST /api/cleanup/jobs/<id>/cancel` cancels. A request carries no command string and
no free-form path list: an unknown path is `404`, unexpected or duplicate query
parameters, unknown keys or unknown ids are `400`, and a missing engine is `501`.
A stale, expired or already-used plan is `409`/`410` with nothing removed. The job
lives in the console process, and its worker always ends in `done`, `cancelled` or
`failed` — never `running`. `GET /api/cleanup/history` returns the latest 100
verified runs from the private SQLite store. The store writes each completed
clean result with path, bytes, mode and outcome, chaining records with
HMAC-SHA256 and a random per-install key. `labctl cleanup history --verify`
checks the full chain and exits 1 on tampering. History is durable across console
restarts. Later tasks add ignore rules (CLN-17) and
runtimes (CLN-29) here, each typed and validated again by the
engine.

## Safety

The eight rules in the README are the acceptance criteria for every task.

Every destructive call passes through [[cleanup-lab/engine/cleanup_lab/safety.py]]:
the target is resolved with its symlinks and must stay inside its catalog entry's
roots; it is refused when it is a protected or system root, when it is owned by
another account, or when an owning application is running (whole-name match against
the process table, not a Chrome/Firefox substring). `check_target()` returns a
verdict with a stable `code` and an English reason; `assert_safe_target()` raises
the same pair. Scans stay read-only (`lstat`, symlinks never followed). Cleaning is
plan → confirm → run with Trash by default, and a failed Trash never becomes a silent
permanent delete. Credentials and privacy data are never pre-selected. Bytes are
counted only when removed, every skip and failure carries a reason, and every run is
written to the audit history. Tests use generated temp trees and fake binaries,
never real user files.

## Tests

The engine tests run under `unittest` from the engine folder.

`cd cleanup-lab/engine && python3 -m unittest discover -s tests -p 'test_*.py'`
covers the probe, the catalog, the scan, plan → clean (guard, fingerprints,
Trash by default, honest failures), the path rules, the CLI exit codes, the
volume inventory, the privileged actions, the relocation executor, the
permission probes and classification, the monitor triggers and store, the
bookmarks, the custom overlay, the explorer walker and the widget snapshot
fold; the desktop app's Rust bridge adds `cargo test widget::`, and the command
bridge adds `cargo test deeplink::` plus `cargo test console::tests::post_action`.
Tests live in [[cleanup-lab/engine/tests]]; the console's typed job contract is
covered by [[android-lab/lab/tests/test_cleanup_console.py]]. [[scripts/run-tests.sh]]
runs the same suites next to the reference code tests, the Android suite, `bash -n`,
`lat check` and the dashboard build check.
