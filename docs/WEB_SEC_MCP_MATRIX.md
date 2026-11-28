# Web Sec Lab: MCP coverage matrix

Every ability of the lab is reachable over the os-lab MCP server, on the same console API, engine
and scope guard as the dashboard (Part B of
[PLAN-websec-installed-app.md](PLAN-websec-installed-app.md)). This file is the inventory the plan
calls for in B0: each dashboard row, console route and CLI command maps to a tool, a UI and a test.

Legend: **tool** is the MCP tool; **UI** is the widget (a `ui://os-lab/websec/widgets/…` resource
linked from the tool) or the app; **test** is the proof in the repository. `n/a` means the ability
is deliberately not exposed, with the reason in the last section.

The proofs exist for every resource (resource reads, kit injection, the fields each widget reads,
every action naming a real tool, escaping) in `android-lab/lab/tests/test_mcp_websec_ui.py`, and
for the tool behaviour in `android-lab/lab/tests/test_mcp_websec.py`. No UI host has been tried
yet, so widget and app verification entries stay `pending`.

## Portfolio

| Ability | Tool | UI | Test |
|---------|------|----|------|
| List the portfolio, or one domain | `websec_portfolio` | pending (workbench row) | `test_mcp_websec.py` |
| Add, update, remove (authorizing intrusive checks is CLI and console only) | `websec_portfolio_edit` (`confirm: true`) | pending (workbench row) | `test_mcp_websec.py` |
| Issue an ownership proof, or check and record it | `websec_portfolio_verify` (`confirm: true` when checking) | pending (workbench row) | `test_mcp_websec.py` |

## Notifications and CVE Lab

| Ability | Tool | UI | Test |
|---------|------|----|------|
| Channels, routing and the inbox | `websec_notify` | workbench rows; no widget | `test_mcp_websec.py` |
| Acknowledge or snooze | `websec_notify_ack`, `websec_notify_snooze` (`confirm: true`) | workbench Inbox; no widget | `test_mcp_websec.py` |
| Configure channels (not the SMTP server, account or secret names) | `websec_notify_config` (`confirm: true`) | workbench Notifications; no widget | `test_mcp_websec.py` |
| CVE readiness and sources | `websec_cve_status` | workbench Vulnerabilities; no widget | `test_mcp_websec.py` |
| Matches for the recorded stack | `websec_cve_matches` | workbench Vulnerabilities; no widget | `test_mcp_websec.py` |
| Record a triage decision | `websec_cve_triage` (`confirm: true`) | workbench Vulnerabilities; no widget | `test_mcp_websec.py` |

## Workbench

| Ability | Tool | UI | Test |
|---------|------|----|------|
| Readiness, requirements, reasons, notes | `websec_status` | `status.html` | `test_mcp_websec_ui.py` |
| Doctor checks | `websec_doctor` | `setup.html` | `test_mcp_websec_ui.py` |
| Create storage (no downloads) | `websec_setup` | `setup.html` | `test_mcp_websec_ui.py` |
| Plugin load errors | `websec_plugins` | `setup.html` | `test_mcp_websec.py` |
| Scan a target (one primary action) | `websec_scan` | `job.html` | `test_mcp_websec.py` |
| Intrusive opt-in, asked again | `websec_scan` (`active` + `confirm`) | `review.html`, `job.html` | `test_mcp_websec.py` |
| Scan options: preset, scheme, checks | `websec_scan`, `websec_review` | `job.html` | `test_mcp_websec.py` |
| Scan options: CVE lookup, timeout, deadline | `websec_scan`, `websec_review` | `job.html` | `test_mcp_websec.py` |
| Saved choices (engine store) | `websec_preferences`, `websec_preferences_save` | `preferences.html` | `test_mcp_websec_ui.py` |
| Findings and per-check detail | `websec_report` (`document`) | `report.html` | `test_mcp_websec.py` |
| Exports: Markdown, JSON, SARIF, HTML | `websec_report` | `report.html` | `test_mcp_websec.py` |
| Exports: PDF and DOCX | `websec_report` (`pdf`, `docx`, base64) | `report.html` | `test_mcp_websec.py` |
| Report cover (client, author, title) | `websec_report` (`cover`) | `report.html` | `test_mcp_websec.py` |
| Stored reports of a target | `websec_reports` | `reports.html` | `test_mcp_websec_ui.py` |
| Compare two runs | `websec_compare` | `compare.html` | `test_mcp_websec.py` |
| Scan against a baseline, severity gate | `websec_scan` (`baseline`, `failOn`) | `job.html` | `test_mcp_websec.py` |
| History | `websec_history`, `websec_stats` | `history.html`, `stats.html` | `test_mcp_websec.py` |
| Favourite, delete, clear stored runs | `websec_favourite`, `websec_delete_runs`, `websec_clear_history` | `history.html` | `test_mcp_websec.py` |
| Monitor config, warnings and events | `websec_monitor`, `websec_monitor_config`, `websec_monitor_run` | `monitor.html` | `test_mcp_websec.py` |
| Bulk validation | `websec_bulk` (JSON or CSV) | `bulk.html` | `test_mcp_websec.py` |
| Catalogue | `websec_catalogue` | `catalogue.html` | `test_mcp_websec_ui.py` |
| SecOps guides | `websec_guides` | `guides.html` | `test_mcp_websec_ui.py` |
| Environment (Python, storage, version) | `websec_status`, `websec_doctor` | `status.html` | `test_mcp_websec_ui.py` |
| Job progress and cancel | `websec_job`, `websec_scan_cancel` | `job.html` | `test_mcp_websec.py` |
| History in one app | `websec_app_history` | `history.html` | `test_mcp_websec.py` |
| The whole workbench in one app | `websec_app_workbench` | `workbench.html` | `test_mcp_websec_ui.py` |
| Scan, reports, monitor, setup apps | `websec_app_scan`, `websec_app_reports`, `websec_app_monitor`, `websec_app_setup` | `scan.html`, `reports.html`, `monitor.html`, `setup.html` | `test_mcp_websec_ui.py` |
| Read the declared scope | `websec_scope` | `setup.html` | `test_mcp_websec.py` |
| Edit the scope | n/a | dashboard Scope row | `test_websec_scope.py` |

## Console routes (`console/websec_api.py`)

| Route | Tool |
|-------|------|
| `GET /api/websec/status` | `websec_status` |
| `GET /api/websec/scope` | `websec_scope` |
| `POST /api/websec/scope/hosts`, `/hosts/remove` | n/a: dashboard only |
| `GET /api/websec/modules`, `/plugins` | `websec_catalogue`, `websec_plugins` |
| `GET /api/websec/preferences`, `POST` | `websec_preferences`, `websec_preferences_save` |
| `GET /api/websec/history`, `/reports` | `websec_history`, `websec_reports` |
| `GET /api/websec/report` | `websec_report` |
| `GET /api/websec/compare` | `websec_compare` |
| `GET /api/websec/guides` | `websec_guides` |
| `POST /api/websec/plan` | `websec_review` |
| `POST /api/websec/scans`, `GET`, `DELETE` | `websec_scan`, `websec_job`, `websec_scan_cancel` |
| `POST /api/websec/bulk`, `GET` | `websec_bulk`, `websec_job` |
| `GET /api/websec/monitor`, `POST /config`, `/run` | `websec_monitor`, `websec_monitor_config`, `websec_monitor_run` |
| `GET /api/websec/runs/stats`, `POST /runs/*` | `websec_stats`, `websec_favourite`, `websec_delete_runs`, `websec_clear_history` |

## Command line (`./labctl websec …`)

| Command | Tool |
|---------|------|
| `status`, `doctor`, `setup` | `websec_status`, `websec_doctor`, `websec_setup` |
| `modules --json`, `guides --json`, `plugins --json` | `websec_catalogue`, `websec_guides`, `websec_plugins` |
| `prefs --json`, `prefs --save` | `websec_preferences`, `websec_preferences_save` |
| `plan` | `websec_review` |
| `scan` (preset, modules, scheme, timeout, deadline, cve lookup, active) | `websec_scan` |
| `scan --diff`, `--fail-on` | `websec_scan` (`baseline`, `failOn`) |
| `bulk --json` | `websec_bulk` |
| `bulk --csv`, `--concurrency` | `websec_bulk` (`format: "csv"`, `concurrency`) |
| `history`, `report`, `compare`, `runs stats|favourite|delete|clear` | `websec_history`, `websec_report`, `websec_compare`, `websec_stats`, `websec_favourite`, `websec_delete_runs`, `websec_clear_history` |
| `monitor status|config|run|tick` | `websec_monitor`, `websec_monitor_config`, `websec_monitor_run` |
| `scan --progress <file>` | `websec_job` (progress in the job view) |

## Not applicable

- `--scope`, `--out`, `--progress <file>` and the bulk targets file take paths or write files; tools
  take typed values only and must never name a path.
- `scan --progress` as a file is replaced by `websec_job`'s `progress` field.
- Editing the scope (`scope.json`) stays a human action in the dashboard; no tool may add, change or
  remove a rule.
- Raw report files (`.json`, `.sarif`, `.pdf`, `.docx` on disk) are returned as content, capped, with
  an explicit `truncated` flag.
