"""Keep Cleanup Lab job answers small enough for an MCP client to read.

The console returns whole jobs: a full scan is 170 KB, the leftovers inventory over
1 MB. Clients refuse or spill answers that size, so the MCP tools return summaries
with honest counts of what was left out. The console and the dashboard are unchanged.
"""
from __future__ import annotations

TOP = 25
MAX_LEFTOVERS = 60
TREE_DEPTH = 2
PLAN_KEYS = ("id", "entryId", "entryName", "risk", "path", "status", "code", "reason", "sizeBytes",
             "mode", "admin", "protected", "sizeUnknown")


def _request(request):
    ids = request.get("entryIds") if isinstance(request, dict) else None
    if isinstance(ids, list) and len(ids) > TOP:
        rest = {key: value for key, value in request.items() if key != "entryIds"}
        return dict(rest, entryCount=len(ids))
    return request


def _scan(result):
    if "entries" not in result:
        return result
    entries = sorted(result["entries"], key=lambda item: -(item.get("sizeBytes") or 0))
    return {"cancelled": result.get("cancelled"), "totals": result.get("totals"),
            "largest": [{"id": item["id"], "name": item.get("name"), "sizeBytes": item.get("sizeBytes"),
                         "unreadable": len(item.get("unreadable", []))} for item in entries[:TOP]]}


def _leftovers(result):
    items = result.get("items")
    if not isinstance(items, list) or len(items) <= MAX_LEFTOVERS:
        return result
    counts = {}
    for item in items:
        counts[item.get("status", "unknown")] = counts.get(item.get("status", "unknown"), 0) + 1
    candidates = [item for item in items if item.get("status") not in ("installed", "system")]
    candidates.sort(key=lambda item: -(item.get("sizeBytes") or 0))
    shown = candidates[:MAX_LEFTOVERS]
    unreadable = result.get("unreadable") or []
    return dict(result, items=shown, statusCounts=counts, omittedItems=len(items) - len(shown),
                unreadable=unreadable[:TOP], omittedUnreadable=max(0, len(unreadable) - TOP))


def _tree(node, depth):
    if not isinstance(node, dict) or not isinstance(node.get("children"), list):
        return node
    children = sorted(node["children"], key=lambda item: -(item.get("sizeBytes") or 0))
    kept = [] if depth >= TREE_DEPTH else [_tree(child, depth + 1) for child in children[:TOP]]
    omitted = len(children) - len(kept)
    return dict(node, children=kept, **({"omittedChildren": omitted} if omitted else {}))


def _plan(result):
    items = result.get("items")
    if not isinstance(items, list) or len(items) <= TOP:
        return result
    return dict(result, items=[{key: item[key] for key in PLAN_KEYS if key in item} for item in items])


def job(value):
    """One job dict (or anything else, returned untouched) made compact."""
    if hasattr(value, "to_dict"):
        value = value.to_dict()
    if not isinstance(value, dict) or "kind" not in value:
        return value
    data = dict(value, request=_request(value.get("request")))
    result = data.get("result")
    if not isinstance(result, dict):
        return data
    kind = data["kind"]
    if kind == "scan" and data.get("state") == "done":
        data["result"] = _scan(result)
    elif "leftovers" in kind:
        data["result"] = _leftovers(result)
    elif "explorer" in kind and "tree" in result:
        data["result"] = dict(result, tree=_tree(result["tree"], 0))
    elif kind == "plan":
        data["result"] = _plan(result)
    return data


def cache(report):
    """The scan cache as sizes and staleness; per-path detail stays on the console."""
    entries = sorted(report.get("entries", []), key=lambda item: -(item.get("sizeBytes") or 0))
    return dict(report, entries=[
        {key: item.get(key) for key in ("id", "name", "sizeBytes", "risk", "ageSeconds", "stale", "staleReasons")}
        for item in entries])
