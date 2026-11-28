# Web Lab

Web Lab is the embedded-browser lab: a Rust engine (`weblab`) hosts real webview
windows whose pages can be instrumented with JavaScript and observed through a
captured event log. It studies the in-app browser component that apps embed.

## Architecture

[[web-lab/browser]] is a standalone crate: `wry` + `tao` (the webview stack
under the Tauri app) with no async runtime. The tao event loop owns every
webview on the main thread; a `tiny_http` thread serves 127.0.0.1 commands.

[[web-lab/browser/src/bootstrap.rs#BOOTSTRAP_JS]] is the injected telemetry
bootstrap plus the self-contained eval wrapper; results travel back over the
wry IPC bridge and become events.
[[web-lab/knowledge/injection-model.md]] records the three injection layers
and their limits.

## Engine-style lab

Like [[source-lab]], Web Lab boots no VM: `./labctl web <command>` execs
`make -C web-lab` ([[web-lab/Makefile]]).

[[web-lab/scripts/setup-ubuntu.sh]] installs the Rust toolchain via rustup if
cargo is missing, then builds the engine with `cargo build --release`.
For desktop distribution, [[app/scripts/stage-runtime.mjs]] bundles the Web Lab
manifest and pre-built engine binary into the staged app resources, enabling
ready-to-use in-app browsing without requiring host Cargo installation. macOS
releases pass `--engine-target`, so a universal app carries an engine merged for
both processors, and a failed engine build stops the release.

Profiles are webview data directories (or incognito for `ephemeral`);
[[web-lab/knowledge/sessions.md]] documents the per-platform isolation limits
and that nothing is persisted outside `web-lab/storage/`.

## Console integration

[[console/web_api.py]] reports readiness, starts/stops the engine process and
proxies the engine's JSON API; [[android-lab/lab/web_ui.py#LabHttpHandler]]
mounts `/api/web/*` beside the Cleanup Lab routes. `console/oslab.py`
registers the lab (`native-rust` provider and action plans).

The dashboard's generic lab page covers readiness and actions; the workbench
at `/web-lab/` ([[dashboard/src/views/web-lab/pages.tsx]]) starts a stopped
engine once when opened (not after the user stopped it), opens windows,
manages injections, runs eval and tails the event log. A docked right panel
is open by default (collapsible to the centered workbench or expandable to
full width) showing a live preview of the active window: window tabs bar,
address bar navigation, back/reload/forward buttons, polled JPEG snapshots from
`GET /api/web/windows/{id}/screenshot`, and a device size toggle that resizes
the real window through `POST /api/web/windows/{id}/viewport` (presets plus a
custom width/height pair, clamped to 200–4000). A click on the snapshot is
forwarded as a DOM click.
[[web-lab/browser/src/capture.rs]] asks the platform webview (WKWebView,
WebKitGTK, WebView2) for the snapshot, so no screen recording permission is
needed. Both routes return JSON, so the console proxy passes them through. It is a console-only route: it appears in neither the
Pages deploy keep-list nor the public navigation.

## Safety stance

The engine binds to loopback only, starts no privilege, and checks every
request ([[web-lab#Control API access]]). It keeps captures in
memory (capped ring buffer, 8 KiB per string). Targets must be owned or
explicitly authorized — the same ground rules as every lab.

## Control API access

Loopback is reachable by any web page on the host, so [[web-lab/browser/src/auth.rs#authorize]] checks Host, refuses browser origins and requires a per-run token.

`/healthz` alone needs no token and reports `auth: true`. The token is written
after the port is bound, to `engine-<port>.token` in the data folder (mode 0600
on Unix). [[console/web_api.py#WebLabAPI]] presents it and refuses an engine
that does not report `auth`, except to stop it. `cargo fmt`, clippy and the
engine tests run in the `web-lab` workflow on Linux, macOS and Windows, so every
capture backend compiles and is tested.

## Capture, profiles and popups

[[web-lab/browser/src/app.rs]] installs registered injections as initialization scripts, reads the native cookie store, and logs popups and downloads.

Body capture and the web inspector are chosen per window. Injections and custom
profiles persist in `state.json` ([[web-lab/browser/src/state.rs#SharedState]]);
a file that cannot be parsed is left alone. Cookie import takes only a JSON array
the user supplies.

## Finding Cargo

The desktop app starts with a minimal `PATH`, so [[console/web_api.py#find_cargo]] also reads the user's shell environment before reporting Cargo missing.

It takes only `PATH`, `CARGO_HOME` and `RUSTUP_HOME`, then falls back to the
Cargo home folder. [[console/web_api.py#cargo_environment]] hands the result to
Web Lab jobs, so setup can build with that toolchain.

## MCP actions

[[console/mcp_web.py]] exposes observation tools and actions; every action needs `confirm: true`, and cookie values are redacted unless requested.

Each tool links a widget that renders its result. The window action widgets offer
"Run again" with the call's own arguments (a Refresh that dropped `windowId` would answer
`Missing argument(s)`), `web_events` refreshes after the last sequence, and
`web_screenshot` returns the JPEG beside a text and structured result.
[[android-lab/lab/tests/test_mcp_widget_render.py]] renders all nine with engine-shaped
payloads; no MCP UI host was opened for them.

On Windows the console runs [[console/web_api.py]] and a PowerShell setup script
in place of `make` and `bash`.

