# Sessions and profiles

A **session** is one engine run: `weblab serve` binds the loopback control API,
and everything it keeps stays under `web-lab/storage/`. Between runs it holds
profile web storage, downloads, and `state.json` (injections and custom profiles).

## Profiles

| Profile | Behaviour |
|:--|:--|
| `default` | Persistent webview storage under `storage/profiles/default` |
| `ephemeral` | Incognito/private webview; nothing is written to disk |
| any custom id | Persistent webview storage under `storage/profiles/<id>` |

Linux (WebKitGTK) and Windows (WebView2) keep each profile in its own data
directory. macOS 14 and later gives each custom profile its own WebKit data store;
`default` uses the system store, and older macOS versions share it. Removing a
profile forgets it but leaves its web data on disk.

## Evidence handling

- Events live in a 5 000-entry ring buffer in engine memory; nothing is
  written to disk automatically.
- `storage/engine-<port>.token` holds the current run's control API token,
  readable by its owner only; the next run replaces it.
- `storage/engine.log` holds engine stdout/stderr only (startup line, bind
  errors) — never page content.
- The console never forwards captured events anywhere: the control API binds
  to `127.0.0.1`, and the dashboard reaches it only through the local console
  proxy.

## Operating rules

- Only point the lab at sites you own or are authorized to test; os-lab's
  ground rules (CONTRIBUTING.md) apply.
- Stop the engine (`./labctl web stop` or `POST /api/web/engine/stop`) before
  rebuilding it; the binary cannot be replaced while running.
- Profiles are disposable: delete `storage/profiles/<id>` to forget a site's
  web storage for that profile.
