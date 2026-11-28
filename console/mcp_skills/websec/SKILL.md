---
name: os-lab-mcp-websec
description: Use the os-lab MCP Web Sec Lab MCP tools (websec_*). Prefer guarded review→confirm flows; fill verification proofs in console/mcp_verification.json.
---

# Web Sec Lab MCP

Related MCP tools: `websec_* including websec_app_workbench`.

Scope-guarded. Passive by default; active+confirm for intrusive.

Start with `websec_status`, then `websec_review` before `websec_scan`. `websec_scope`
reads the declared scope; no tool changes it, so ask the user to add hosts in the
dashboard's Scope row. Apps: `websec_app_workbench`, `websec_app_scan`,
`websec_app_reports`, `websec_app_history`, `websec_app_monitor`, `websec_app_setup`.

## Rules

- Call only tools from `tools/list` on the os-lab stdio server (`console/mcp_server.py`).
- Read `docs/PLAN-mcp-coverage.md` for gaps; do not fabricate missing tools.
- When verifying, update `console/mcp_verification.json` (`engineUsage` / `widget` / `app`) with a proof (test name, PR, or artifact).
- Prefer MCP prompts: `cleanup_review_flow`, `macos_observe_act_verify`, `websec_scoped_scan`, `mcp_verify_tool`, `mcp_coverage_status`, `mcp_gap_plan`.

## Verification fields

| Field | Default | Proof slot |
| --- | --- | --- |
| engineUsage | none / pending | test or fixture that called the tool |
| widget | none / pending | UI host rendered the resourceUri |
| app | none / pending | UI host rendered the lab app |
