---
name: os-lab-mcp-windows
description: Observe the os-lab Windows VM Lab over MCP (windows_status, windows_doctor, windows_plan, windows_jobs, windows_job) without starting the VM; boot and setup stay in the dashboard's confirm flow.
---

# Windows VM Lab MCP

Related MCP tools: `windows_status, windows_doctor, windows_plan, windows_jobs, windows_job`.

These tools observe the `dockur/windows` stack in `win-lab/` (a Windows VM on a Linux/KVM host, or Windows with WSL2). They are not the Windows Apps Lab tools (`winapps_*`), which mirror desktop apps on a Windows host.

## Rules

- Readiness first: `windows_status`, then repeat its reasons. A host that was not tried is reported as unverified, never as done.
- `windows_doctor` shows host virtualization, KVM/WSL signals, the lab status and a doctor plan preview without running anything.
- `windows_plan` previews a guarded action (typed `action`, optional `profile`); nothing runs. Boot, reset and setup stay on the dashboard, behind its confirmation.
- `windows_jobs` and `windows_job` follow console jobs; they never start or stop the VM.
- Every tool links a widget that renders the same payload; `windows_plan`, `windows_status`, `windows_doctor` and `windows_jobs` are the ones a host shows.
- When verifying, update `console/mcp_verification.json` (`engineUsage` / `widget` / `app`) with a proof (test name or PR).

## Verification fields

| Field | Default | Proof slot |
| --- | --- | --- |
| engineUsage | none / pending | test or fixture that called the tool |
| widget | none / pending | UI host rendered the resourceUri |
| app | none / pending | UI host rendered the lab app |
