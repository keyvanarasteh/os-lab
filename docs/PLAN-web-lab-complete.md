# Plan: complete the Web Lab

Closes the gaps found in a review of `web-lab/` on 2026-11-28. Tracking:
[TODO-web-lab-complete.md](TODO-web-lab-complete.md). Items 1–4 land in #410; the
rest land in the follow-up pull request that adds this plan.

## Security and correctness (#410)

1. Engine API access control: loopback `Host`, no browser `Origin`, per-run token.
2. Proxy the screenshot route so the live preview works through the console.
3. Run the engine's format, lint and tests in CI.
4. Direct tests for `console/web_api.py`.

## Features

- **Injections (bug found during implementation).** Registered scripts were never
  installed. Add them as initialization scripts and evaluate them in open windows.
- 5. **MCP tools** to open, close, navigate, click, run JavaScript, read events,
  cookies and storage, and take a screenshot. Anything that changes a page or reads
  session data needs `confirm: true`; cookie values are redacted unless requested.
- 6. **Capture depth:** native cookie store (includes HttpOnly), cookie import,
  opt-in fetch/XHR bodies per window, opt-in web inspector per window.
- 7. **Preview:** snapshots on Linux (WebKitGTK) and Windows (WebView2), and clicks
  forwarded as DOM clicks (`isTrusted` is false).
- 8. **Popups and downloads:** allow `http(s)`/`about:` popups with their opener,
  save downloads under `storage/downloads/`, and log both.
- 9. **Profiles and injections:** create and remove profiles, toggle injections,
  persist both, and isolate named profiles on macOS 14+.
- 10. **Session import:** import a cookie file the user exported. The lab does not
  read or decrypt another browser's stores.
- 11. **Tracking:** this plan and its TODO.
- 12. **Setup:** install WebKitGTK packages on apt systems; set up and control the
  lab on Windows without `make` or `bash`.

## Not planned here

A **CDP attach mode**. WKWebView has no Chrome DevTools Protocol, and a
Windows-only bridge needs its own design and a Windows host to verify. The
per-window web inspector covers manual protocol-level inspection until then.
