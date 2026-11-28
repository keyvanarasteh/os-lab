"""Windows VM Lab tools for the os-lab MCP server — readiness, doctor depth, plan preview, jobs.

The Windows VM Lab is the dockur/windows stack in win-lab/ (a Windows VM on a KVM Linux
host, or WSL2). These tools observe it; they never start, stop or configure it — the plan
tool previews the guarded dashboard flow, and jobs are read-only console job rows. They are
not the Windows Apps Lab tools: those are the winapps_* mirror of desktop apps on a Windows
host and live behind winapps_guard.
"""
from __future__ import annotations

import mcp_common as common
import mcp_ui
import oslab

W = mcp_ui.WINDOWS_WIDGET

TOOLS = common.annotate_ro([
    mcp_ui.tool("windows_status",
                "Windows VM Lab readiness: ready / needs-setup / unavailable, provider (KVM Linux host or WSL2), "
                "reasons and available actions. Read-only.",
                common.obj(), read_only=True, idempotent=True, resource_uri=W["status"]),
    mcp_ui.tool("windows_doctor",
                "Windows VM Lab doctor depth without running the script: host OS/arch, virtualization, KVM/WSL "
                "signals, lab status and a doctor plan preview. Read-only.",
                common.obj(), read_only=True, idempotent=True, resource_uri=W["doctor"]),
    mcp_ui.tool("windows_plan",
                "Build a guarded labctl plan for a Windows VM Lab action without running it. Read-only preview.",
                common.obj({
                    "action": {"type": "string", "description": "Action id from windows_status.actions"},
                    "profile": {"type": "string"},
                }, ["action"]), read_only=True, resource_uri=W["plan"]),
    mcp_ui.tool("windows_jobs",
                "List Windows VM Lab console jobs (observe only; does not start or stop the VM). Prefers the "
                "running console on OSLAB_CONSOLE_PORT.",
                common.obj(), read_only=True, idempotent=True, resource_uri=W["jobs"]),
    mcp_ui.tool("windows_job",
                "Poll one Windows VM Lab console job by id (observe only).",
                common.obj({"jobId": {"type": "string"}}, ["jobId"]), read_only=True, idempotent=True,
                resource_uri=W["jobs"]),
])
NAMES = {tool["name"] for tool in TOOLS}
_UI_FOR = {tool["name"]: tool["_meta"]["ui"]["resourceUri"]
           for tool in TOOLS if tool.get("_meta", {}).get("ui", {}).get("resourceUri")}


def call(name, args, root):
    args = args if isinstance(args, dict) else {}
    return mcp_ui.result(_dispatch(name, args, root), resource_uri=_UI_FOR.get(name))


def _dispatch(name, args, root):
    if name == "windows_status":
        common.check(args, [])
        return common.lab_status(root, "windows")
    if name == "windows_doctor":
        common.check(args, [])
        host = oslab.host_info(root)
        host = {**host, "root": root}
        status = oslab.lab_status("windows", host)
        plan = None
        try:
            plan = oslab.plan(root, {"lab": "windows", "action": "doctor"})
        except oslab.PlanError as exc:
            plan = {"error": str(exc), "code": getattr(exc, "code", None)}
        return {
            "host": {
                "os": host.get("os"),
                "arch": host.get("arch"),
                "virt": host.get("virt") or host.get("virtualization"),
                "kvm": host.get("kvm"),
                "wsl": host.get("wsl") or host.get("inWsl"),
                "docker": host.get("docker"),
                "disk": host.get("disk") or host.get("storage"),
            },
            "status": status,
            "doctorPlan": plan,
            "note": "Observe-only doctor depth. Run the real doctor via the dashboard confirm flow or windows_plan + console start.",
        }
    if name == "windows_plan":
        common.check(args, ["action", "profile"], ["action"])
        request = {"lab": "windows", "action": args["action"]}
        if args.get("profile"):
            request["profile"] = args["profile"]
        return oslab.plan(root, request)
    if name == "windows_jobs":
        common.check(args, [])
        return common.list_console_jobs(root, "windows")
    if name == "windows_job":
        common.check(args, ["jobId"], ["jobId"])
        return common.get_console_job(root, args["jobId"], "windows")
    raise oslab.PlanError("Unknown tool {0}".format(name), code="INVALID_ARGS")
