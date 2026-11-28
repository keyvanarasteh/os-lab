---
name: os-lab-mcp-linux
description: Use the os-lab MCP Linux Lab tools (linux_status, linux_doctor, linux_plan, linux_jobs, linux_job, linux_app_overview). Prefer guarded review→confirm flows; fill verification proofs in console/mcp_verification.json.
---

# Linux Lab MCP

Related MCP tools: `linux_status, linux_doctor, linux_plan, linux_jobs, linux_job, linux_app_overview`.

Coverage checklist: docs/PLAN-mcp-coverage.md (remaining TODOs complete on this branch).

## Rules

- Call only tools from `tools/list` on the os-lab stdio server (`console/mcp_server.py`).
- `linux_jobs` and `linux_job` follow console jobs; they never start or stop the VM. `linux_app_overview` is the read-only status card.
- Every tool links a widget (or the lab app) that renders the same payload; setup and lifecycle stay confirm-gated on the dashboard.
- Read `docs/PLAN-mcp-coverage.md` for gaps; do not fabricate missing tools.
- When verifying, update `console/mcp_verification.json` (`engineUsage` / `widget` / `app`) with a proof (test name, PR, or artifact).
- Prefer MCP prompts: `cleanup_review_flow`, `macos_observe_act_verify`, `websec_scoped_scan`, `mcp_verify_tool`, `mcp_coverage_status`, `mcp_gap_plan`.

## Verification fields

| Field | Default | Proof slot |
| --- | --- | --- |
| engineUsage | none / pending | test or fixture that called the tool |
| widget | none / pending | UI host rendered the resourceUri |
| app | none / pending | UI host rendered the lab app |
