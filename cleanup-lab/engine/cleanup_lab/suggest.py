"""CUX-08: what to clean, chosen from a finished scan, the disk's pressure and the user's preferences.

A pure function. The old dashboard suggested ``defaultSelected`` entries only, so a Mac
with 4 GB free of 245 GB was offered the same 3 GB whether the disk was healthy or nearly
full, and the user's choices had nowhere to live. Here:

* ``recommended`` is the catalog's own default set;
* ``extended`` is every safe measured entry;
* ``auto`` (the default) is ``recommended`` on a healthy disk and, while free space is below
  the warning level, adds the safest largest entries until the shortfall is covered;
* the user's ``include`` list adds entries, the ``exclude`` list removes them, ``minEntryBytes``
  hides entries too small to matter.

Safety is not negotiable: high, privacy and credentials entries, entries that need
administrator rights and entries the catalog marks ``cleanable: false`` are never suggested,
even when the user lists them under ``include`` (they come back in ``skipped`` with the reason).
"""
from __future__ import annotations

UNSAFE_RISKS = ("high", "privacy", "credentials")
RISK_ORDER = {"low": 0, "medium": 1}


def unsafe_reason(entry):
    if entry.get("risk") in UNSAFE_RISKS:
        return "{0} risk entries are never suggested".format(entry.get("risk"))
    if entry.get("needsPrivilege"):
        return "needs administrator rights"
    if entry.get("cleanable") is False:
        return "measured only, the catalog never cleans it"
    return None


def _within(path, parent):
    return path == parent or path.startswith(parent.rstrip("/\\") + "/") or path.startswith(parent.rstrip("/\\") + "\\")


class _Reclaim:
    """Bytes each pick adds on the volume under pressure, never counting a folder twice."""

    def __init__(self, scan_entries, on_volume):
        self.on_volume = on_volume
        self.claimed = []  # (path, bytes)
        self.rows = {item["id"]: item for item in scan_entries if item.get("id")}

    def _paths(self, entry_id):
        row = self.rows.get(entry_id, {})
        listed = [item for item in row.get("paths") or [] if item.get("path")]
        if not listed:
            return [(None, row.get("sizeBytes") or 0)]
        return [(item["path"], item.get("sizeBytes") or 0) for item in listed
                if self.on_volume is None or self.on_volume(item["path"])]

    def add(self, entry_id):
        total = 0
        for path, size in self._paths(entry_id):
            if path is None:
                total += size
                continue
            if any(_within(path, other) for other, _ in self.claimed):
                continue
            inside = [item for item in self.claimed if _within(item[0], path)]
            total += max(0, size - sum(bytes_ for _, bytes_ in inside))
            self.claimed = [item for item in self.claimed if item not in inside]
            self.claimed.append((path, size))
        return total


def suggest(catalog, scan_entries, preferences, *, free_bytes=None, threshold_bytes=None, on_volume=None):
    """Build the suggestion. ``catalog`` and ``scan_entries`` are the API payload lists."""
    by_id = {entry["id"]: entry for entry in catalog}
    measured = {item["id"]: item.get("sizeBytes") or 0 for item in scan_entries if item.get("id") in by_id}
    mode = preferences["mode"]
    exclude = set(preferences["exclude"])
    include = [item for item in preferences["include"] if item in by_id]
    unknown = [item for item in preferences["include"] + preferences["exclude"] if item not in by_id]
    minimum = preferences["minEntryBytes"]
    target = preferences.get("targetFreeBytes") or threshold_bytes
    pressure = free_bytes is not None and target is not None and free_bytes < target
    need = max(0, target - free_bytes) if pressure else 0

    skipped, picked, reasons, reclaimed = [], [], {}, {}
    reclaim = _Reclaim(scan_entries, on_volume)

    def take(entry_id, reason):
        if entry_id not in reasons:
            reasons[entry_id] = reason
            picked.append(entry_id)
            reclaimed[entry_id] = reclaim.add(entry_id)

    candidates = []
    for entry_id, size in measured.items():
        entry = by_id[entry_id]
        if entry_id in exclude or size <= 0 or size < minimum:
            continue
        if unsafe_reason(entry):
            continue
        candidates.append(entry)

    defaults = sorted((e for e in candidates if e.get("defaultSelected")), key=lambda e: -measured[e["id"]])
    others = sorted((e for e in candidates if not e.get("defaultSelected")),
                    key=lambda e: (RISK_ORDER.get(e.get("risk"), 2), -measured[e["id"]]))
    if mode in ("recommended", "auto"):
        for entry in defaults:
            take(entry["id"], "recommended")
    if mode == "extended":
        for entry in defaults:
            take(entry["id"], "recommended")
        for entry in others:
            take(entry["id"], "safe")
    if mode == "auto" and pressure:
        for entry in others:
            if sum(reclaimed.values()) >= need:
                break
            # An entry on another volume, or inside one already picked, frees nothing here.
            trial = _Reclaim(scan_entries, on_volume)
            trial.claimed = list(reclaim.claimed)
            if trial.add(entry["id"]) > 0:
                take(entry["id"], "extra for space")
    for entry_id in include:
        entry = by_id[entry_id]
        reason = unsafe_reason(entry)
        if reason:
            skipped.append({"id": entry_id, "reason": reason})
        elif entry_id in exclude:
            continue
        elif measured.get(entry_id, 0) > 0:
            take(entry_id, "included by you")
        else:
            skipped.append({"id": entry_id, "reason": "nothing measured to clean"})

    items = [{"id": item, "name": by_id[item]["name"], "bytes": measured[item], "risk": by_id[item]["risk"], "reason": reasons[item],
              "reclaimableBytes": reclaimed[item]}
             for item in picked]
    total_bytes = sum(item["bytes"] for item in items)
    reclaimable = sum(reclaimed.values())
    return {
        "mode": mode,
        "items": items,
        "totalBytes": total_bytes,
        "pressure": {
            "underPressure": bool(pressure), "freeBytes": free_bytes, "targetFreeBytes": target,
            "shortfallBytes": need, "covers": (not pressure) or reclaimable >= need,
            "remainingBytes": max(0, need - reclaimable) if pressure else 0,
            "reclaimableBytes": reclaimable,
            # A move to the Trash frees nothing until the Trash is emptied.
            "freesAfterTrashEmptied": bool(pressure),
        },
        "skipped": skipped,
        "ignoredIds": sorted(set(unknown)),
    }


__all__ = ["suggest", "unsafe_reason"]
