"""Monitor, suggestion and quick-clean settings that fit this computer.

A pure function over a finished measurement: the home disk, the memory size, what the
monitor has already seen and the user's current choices. It recommends; applying is a
separate, confirmed step that only adds bookmarks and never edits or removes one the
user made.
"""
from __future__ import annotations

from .catalog import NEVER_PRESELECTED
from .suggest import _Reclaim, unsafe_reason

GIB = 1024 ** 3
#: Smallest entry worth a quick-clean bookmark.
QUICK_MIN_BYTES = 100 * 1024 * 1024
#: Entries watched for growth, and the smallest threshold worth alerting on.
SIZE_ALERTS = 2
ALERT_MIN_BYTES = 2 * GIB


def _round_gib(value):
    return int(round(value / float(GIB))) * GIB


def monitor_config(total_bytes, free_bytes, memory_bytes, events, current):
    """``(config, reasons)``: thresholds scaled to the disk and the swap macOS may need."""
    memory = memory_bytes or 8 * GIB
    percent = 10.0
    floor = _round_gib(max(15 * GIB, min(memory + 4 * GIB, total_bytes * 0.15)))
    warning = max(floor, int(total_bytes * percent / 100.0))
    critical = min(_round_gib(max(8 * GIB, memory * 0.75)), _round_gib(warning * 0.75))
    seen_critical = any(event.get("kind") == "critical" for event in events or [])
    low = free_bytes < warning
    interval = 60 if low or seen_critical else 300
    reasons = [
        "Warn below {0:.0f} GB free: 10 % of this disk, and room for swap and updates.".format(warning / 1e9),
        "Critical below {0:.0f} GB free: memory pressure can write that much swap.".format(critical / 1e9),
    ]
    if seen_critical:
        reasons.append("This disk has already been critically low, so check every {0} seconds.".format(interval))
    others = [row for row in current["volumes"] if row["mountPoint"] not in ("",)]
    config = {
        "enabled": True,
        "intervalSeconds": interval,
        "cooldownSeconds": 3600,
        "reminderSeconds": 4 * 3600 if low else 86400,
        "notify": True,
        "showApp": True,
        "volumes": [{"mountPoint": "", "minFreeBytes": floor, "minFreePercent": percent,
                     "criticalFreeBytes": critical, "enabled": True}] + others,
    }
    return config, reasons


def recommend(catalog, scan_entries, *, total_bytes, free_bytes, memory_bytes=None, events=(),
              monitor_current, preferences_current, bookmarks_current=(), on_volume=None,
              full_disk_access=None):
    """The full recommendation. ``catalog`` and ``scan_entries`` are the API payload lists."""
    by_id = {entry["id"]: entry for entry in catalog}
    rows = [row for row in scan_entries if row.get("id") in by_id]
    config, monitor_reasons = monitor_config(total_bytes, free_bytes, memory_bytes, list(events), monitor_current)
    warning = max(config["volumes"][0]["minFreeBytes"],
                  int(total_bytes * config["volumes"][0]["minFreePercent"] / 100.0))
    suggestion = dict(preferences_current, mode="auto", minEntryBytes=QUICK_MIN_BYTES,
                      targetFreeBytes=_round_gib(warning + 5 * GIB))

    reclaim = _Reclaim(rows, on_volume)
    sizes = {}
    for row in rows:
        sizes[row["id"]] = _Reclaim(rows, on_volume).add(row["id"])
    excluded = set(preferences_current.get("exclude", []))
    existing = {item["entryId"]: item for item in bookmarks_current}

    quick, review, elsewhere = [], [], []
    for entry_id in sorted(sizes, key=lambda key: -sizes[key]):
        entry = by_id[entry_id]
        measured = next(row.get("sizeBytes") or 0 for row in rows if row["id"] == entry_id)
        if measured < QUICK_MIN_BYTES:
            continue
        if sizes[entry_id] <= 0:
            elsewhere.append({"entryId": entry_id, "name": entry["name"], "bytes": measured,
                              "reason": "On another volume; cleaning it frees nothing on this disk."})
            continue
        blocked = unsafe_reason(entry)
        if blocked is None and entry.get("risk") != "low":
            blocked = "{0} risk: check what it holds before cleaning".format(entry.get("risk"))
        if blocked is None and entry_id in NEVER_PRESELECTED:
            blocked = "never preselected"
        if blocked is None and entry_id in excluded:
            blocked = "you excluded it"
        if blocked is not None:
            review.append({"entryId": entry_id, "name": entry["name"], "bytes": sizes[entry_id],
                           "risk": entry.get("risk"), "reason": blocked})
            continue
        added = reclaim.add(entry_id)
        if added < QUICK_MIN_BYTES:
            continue  # already covered by a larger folder in the set
        quick.append({"entryId": entry_id, "name": entry["name"], "bytes": added,
                      "bookmarked": entry_id in existing})

    for index, item in enumerate(quick):
        watch = index < SIZE_ALERTS
        item["priority"] = index + 1
        item["quickClean"] = True
        # A Trash move frees nothing until the Trash is emptied, so no automatic cleaning.
        item["autoCleanHook"] = False
        item["sizeAlertBytes"] = max(ALERT_MIN_BYTES, _round_gib(item["bytes"] * 1.5)) if watch else None

    everything = _Reclaim(rows, on_volume)
    measured_bytes = sum(everything.add(row["id"]) for row in
                         sorted(rows, key=lambda row: -(row.get("sizeBytes") or 0)))
    used = max(0, total_bytes - free_bytes)
    quick_bytes = sum(item["bytes"] for item in quick)
    return {
        "disk": {"totalBytes": total_bytes, "freeBytes": free_bytes, "warningBytes": warning,
                 "underPressure": free_bytes < warning},
        "monitor": {"config": config, "reasons": monitor_reasons},
        "preferences": suggestion,
        "bookmarks": quick,
        "quickCleanBytes": quick_bytes,
        "coversShortfall": quick_bytes >= max(0, warning - free_bytes),
        "review": review,
        "otherVolumes": elsewhere,
        "coverage": {
            "usedBytes": used,
            "measuredBytes": measured_bytes,
            "unmeasuredBytes": max(0, used - measured_bytes),
            "fullDiskAccess": full_disk_access,
            "notScanned": sorted(set(by_id) - {row["id"] for row in rows}),
        },
        "notes": [
            "Moving to the Trash frees space only after the Trash is emptied.",
            "Automatic cleaning stays off for the same reason.",
        ],
    }


def merge_bookmarks(current, recommended, *, clock):
    """The user's bookmarks unchanged, plus the recommended ones that are missing."""
    present = {item["entryId"] for item in current}
    priority = max((item["priority"] for item in current), default=0)
    merged = list(current)
    added = []
    for item in recommended:
        if item["entryId"] in present:
            continue
        priority += 1
        threshold = item.get("sizeAlertBytes")
        record = {"entryId": item["entryId"], "createdAt": clock(), "priority": priority,
                  "quickClean": True}
        if threshold:
            record["sizeAlert"] = {"enabled": True, "thresholdBytes": threshold}
        merged.append(record)
        added.append(item["entryId"])
    return merged, added


__all__ = ["merge_bookmarks", "monitor_config", "recommend"]
