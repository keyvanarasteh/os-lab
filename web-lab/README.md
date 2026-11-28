# Web Lab

A local security lab for studying **in-app / embedded browsers**: real webview
windows (WKWebView on macOS, WebView2 on Windows, WebKitGTK on Linux) whose
every page can be observed and instrumented from the os-lab console. The same
category of component apps embed for help pages, OAuth flows and chat-side
browsers — this lab makes one available as a controlled research instrument.

Part of [os-lab](../README.md). Run everything from the repository root:

```bash
./labctl web doctor              # cargo + platform webview check
./labctl web setup               # build the engine (cargo build --release)
./labctl web up                  # start the engine on 127.0.0.1:5077
./labctl web open https://example.com
```

Then use the console (`./labctl ui`) → **Web Lab** workbench to open windows,
inject scripts and read the captured telemetry. The engine talks to nothing but
the local console: it binds to `127.0.0.1` only and never uploads data.

## What the lab does

The Rust engine (`browser/`, crate `weblab`) hosts webview windows and exposes
a small JSON control API (`/api/web/*`) that the console proxies. The console
dashboard renders the workbench; the engine does the work.

### Control API access

A loopback port is reachable from every page open on this computer, including
pages inside lab windows, so the engine checks each request:

- `Host` must be `127.0.0.1`, `localhost` or `[::1]` with the engine's port;
- a request with a browser `Origin` header is refused;
- everything except `/healthz` needs `Authorization: Bearer <token>`. Each run
  writes a new token to `storage/engine-<port>.token` (owner-only on macOS and
  Linux). The console, `weblab open` and the Makefile read it for you.

After updating os-lab, stop a running engine and run `./labctl web setup`: the
console refuses an engine that does not require the token.

### Injection abilities

| Ability | Mechanism | Notes |
|:--|:--|:--|
| Init scripts (before page JS, every navigation) | wry initialization scripts | New windows get registered injections before page scripts; open windows run them once by eval. Injections can be disabled and are saved |
| On-demand JavaScript | `evaluate_script` | Result comes back asynchronously as an `eval-result` event |
| Console capture | bootstrap init script wraps `console.*` | levels log/info/warn/error/debug |
| Error capture | `window.onerror`, `unhandledrejection` | |
| Network observation | bootstrap wraps `fetch` and `XMLHttpRequest` | URL, method, status, duration. Bodies (clipped to 8 KiB) only when the window was opened with body capture |
| Bridge | `window.ipc.postMessage` IPC handler | Page→engine messages become events; 8 KiB capture cap |
| Cookies | the webview's native cookie store | Includes HttpOnly cookies |
| Cookie import | `POST /api/web/windows/{id}/cookies/import` | A JSON array you exported yourself; the lab never reads another browser's stores |
| Storage snapshot | eval over `localStorage`/`sessionStorage` | |
| User-agent override | per-window `with_user_agent` | |
| Viewport presets | window size presets (mobile/tablet/desktop) | Real emulation (DPR, meta viewport quirks) is not claimed |
| Isolated profiles | per-profile web-context folders (Linux, Windows) or WebKit data stores (macOS 14+) | Private profiles run incognito. On older macOS, named profiles share the default store |
| Navigation log | navigation + page-load handlers | Every attempted navigation is recorded |
| Live preview + device toggle | `GET /api/web/windows/{id}/screenshot` (JPEG, base64) and `POST /api/web/windows/{id}/viewport` | WKWebView, WebKitGTK and WebView2 snapshots; no screen recording permission |
| Preview clicks | `POST /api/web/windows/{id}/click` | A synthetic DOM click (`isTrusted` is false); typing happens in the real window |
| Popups | new-window handler | `http(s)` and `about:` popups open with their opener; other schemes are refused; each is logged |
| Downloads | download handlers | Saved under `storage/downloads/` with a timestamped, cleaned name; treat them as untrusted |
| Web inspector | per-window `devtools` flag | The platform inspector, for protocol-level inspection by hand |

Not built: a CDP attach mode and typing into the preview. See
[the TODO](../docs/TODO-web-lab-complete.md).

## MCP tools

`console/mcp_web.py` offers status and list tools, `web_events` and
`web_screenshot` read-only, and `web_open_window`, `web_close_window`,
`web_navigate`, `web_click`, `web_eval`, `web_cookies` and `web_storage`, which
need `confirm: true`. Cookie values are redacted unless requested.

## Authorization and scope

The lab drives a browser on **your** host against targets you choose. Only
analyze applications and sites you own or are explicitly authorized to test —
the same ground rules as the rest of os-lab. The engine adds no privilege, has
no remote interface, and keeps all evidence under `storage/`.

## Layout

- `browser/` — Rust crate `weblab`: tao event loop, wry webviews, loopback
  control API (`server.rs`), injection registry (`bootstrap.rs`, `state.rs`)
- `Makefile` — `preflight/doctor`, `setup`, `up`, `stop`, `status`, `open`,
  `events`, `test`, `clean` (`./labctl web <target>` delegates here)
- `knowledge/` — the injection model and session/profile model
- `storage/` — runtime data (gitignored): engine log, pid, per-profile data

## Platform notes

- **macOS** (primary): WKWebView is a system framework; `cargo` + Xcode CLT.
- **Windows**: WebView2 runtime ships with Windows 10/11. The console sets up
  and controls the lab with PowerShell and Python; `make` and `bash` are not needed.
- **Linux**: WebKitGTK 4.1 development packages are required
  (`libwebkit2gtk-4.1-dev`, `libgtk-3-dev`); setup installs them with apt, and
  `make doctor` checks for them.

## Checks

```bash
make test                                   # engine unit tests
cd browser && cargo fmt --check && cargo clippy --all-targets -- -D warnings
```

Console-side checks follow the repository standard: `npm run check`,
`npm run test:i18n`, `npm run build`, `npm run test:e2e` from `dashboard/`.
