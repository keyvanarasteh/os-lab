"""The last finished measurement of each catalog entry, kept between runs.

What the cache is for: showing sizes at once after a restart, suggesting from the
last scan, and feeding the widget. What it is **never** for: skipping a walk or
building a plan. A folder's modification time says nothing about files that grew
deeper inside it, so a scan always measures every requested path again and a plan
always measures and fingerprints its own items.

Validity, most severe first:

* the file's ``cacheSchema`` or ``scanSchema`` differs, it is corrupt, or it was
  written for another platform or home folder: the whole file is removed and the
  next scan rebuilds it. An app update that changes neither number keeps it.
* an entry's catalog definition changed, or the catalog dropped it: that entry is
  discarded and reported as unmeasured.
* the entry resolves to other paths, a path appeared, vanished or was replaced,
  or the measurement is older than :data:`MAX_AGE_SECONDS`: kept and marked
  ``stale`` with the reasons.

Bump :data:`CACHE_SCHEMA` when the stored shape changes, and
:data:`scan.SCAN_SCHEMA` when the walk starts to measure something differently.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import threading
import time

from . import scan
from .catalog import load as catalog_load, resolve as catalog_resolve
from .paths import home_dir, platform_id, state_dir

#: Shape of the stored file. A different number discards it.
CACHE_SCHEMA = 1
CACHE_FILE = "scan-cache.json"
MAX_AGE_SECONDS = 24 * 60 * 60
#: A cache file larger than this is not one this module wrote.
MAX_FILE_BYTES = 32 * 1024 * 1024
#: Catalog fields that change what a measurement means. Wording (name, hint) does not.
DEFINITION_KEYS = ("paths", "detector", "cleanable", "cacheEnv", "envSuffix", "probeArgv", "contentsOnly")

_LOCK = threading.Lock()


def cache_path(env=None, platform=None):
    return os.path.join(state_dir(env, platform), CACHE_FILE)


def definition_hash(entry):
    shape = {key: entry.get(key) for key in DEFINITION_KEYS}
    return hashlib.sha256(json.dumps(shape, sort_keys=True, default=str).encode("utf-8")).hexdigest()


def _stamp(path):
    """Identity and modification time of one root, or ``None`` when it is not there."""
    try:
        info = os.lstat(path)
    except OSError:
        return None
    return [info.st_dev, info.st_ino, info.st_mtime_ns]


def snapshot(root, entry_ids=None, *, env=None, platform=None, entries=None):
    """What a scan is about to measure: each entry's definition and resolved roots.

    Taken *before* the walk, so a change made while it runs shows up as stale later.
    """
    env = os.environ if env is None else env
    target = platform or platform_id()
    entries = catalog_load(root, env) if entries is None else entries
    wanted = None if entry_ids is None else set(entry_ids)
    result = {}
    for entry in entries:
        if wanted is not None and entry["id"] not in wanted:
            continue
        roots = {item["path"]: _stamp(item["path"])
                 for item in catalog_resolve(entry, target, env) if item.get("path")}
        result[entry["id"]] = {"definition": definition_hash(entry), "roots": roots,
                               "temp": entry.get("detector") == "temp"}
    return result


@contextlib.contextmanager
def _exclusive(path):
    """One writer at a time, across threads and (on POSIX) across processes."""
    with _LOCK:
        try:
            import fcntl
        except ImportError:  # Windows: the atomic replace still keeps the file whole
            yield
            return
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        descriptor = os.open(path + ".lock", os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX)
            yield
        finally:
            os.close(descriptor)


def _discard(path):
    with contextlib.suppress(OSError):
        os.unlink(path)


def _read(path, platform, env):
    """``(entries, rebuilt_reason)``. An unusable file is removed and its reason returned."""
    try:
        if os.path.islink(path):
            raise ValueError("the cache file is a symlink")
        if os.path.getsize(path) > MAX_FILE_BYTES:
            raise ValueError("the cache file is too large")
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except FileNotFoundError:
        return {}, None
    except (OSError, ValueError, RecursionError) as exc:
        _discard(path)
        return {}, "The scan cache was unreadable and was removed ({0}).".format(exc)
    expected = {"cacheSchema": CACHE_SCHEMA, "scanSchema": scan.SCAN_SCHEMA,
                "platform": platform, "home": home_dir(env)}
    if not isinstance(data, dict) or not isinstance(data.get("entries"), dict):
        _discard(path)
        return {}, "The scan cache had an unknown shape and was removed."
    changed = [key for key, value in expected.items() if data.get(key) != value]
    if changed:
        _discard(path)
        return {}, "The scan cache was removed because {0} changed.".format(", ".join(changed))
    entries = {
        key: value for key, value in data["entries"].items()
        if isinstance(value, dict) and isinstance(value.get("result"), dict)
        and isinstance(value.get("measuredAt"), (int, float))
        and isinstance(value.get("definition"), str) and isinstance(value.get("roots"), dict)
    }
    return entries, None


def _write(path, platform, env, entries):
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    temporary = "{0}.tmp-{1}".format(path, os.getpid())
    payload = {"cacheSchema": CACHE_SCHEMA, "scanSchema": scan.SCAN_SCHEMA,
               "platform": platform, "home": home_dir(env), "entries": entries}
    try:
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, separators=(",", ":"))
        os.replace(temporary, path)
    finally:
        _discard(temporary)


def _complete(result):
    """Whether every path of an entry was walked to the end."""
    return all(item.get("path") is None or item.get("missing") or item.get("symlink")
               or (item.get("measured") and not item.get("error"))
               for item in result.get("paths", []))


def store(result, taken, *, env=None, platform=None):
    """Merge a finished scan into the cache; returns how many entries were stored.

    A cancelled scan stores nothing: its sizes are partial. An entry with a path
    that failed is dropped from the cache, so an older number never stands in for
    a measurement that just failed.
    """
    env = os.environ if env is None else env
    target = platform or platform_id()
    if not isinstance(result, dict) or result.get("cancelled"):
        return 0
    path = cache_path(env, target)
    measured_at = result.get("finishedAt") or time.time()
    stored = 0
    with _exclusive(path):
        entries, _reason = _read(path, target, env)
        for item in result.get("entries", []):
            known = taken.get(item.get("id"))
            if known is None:
                continue
            previous = entries.get(item["id"])
            if previous is not None and previous["measuredAt"] > measured_at:
                continue  # a newer scan already finished
            if not _complete(item):
                entries.pop(item["id"], None)
                continue
            entries[item["id"]] = {"definition": known["definition"], "roots": known["roots"],
                                   "measuredAt": measured_at, "result": item}
            stored += 1
        _write(path, target, env, entries)
    return stored


def _stale_reasons(record, now_known, age):
    reasons = []
    before, after = record["roots"], now_known["roots"]
    if set(before) != set(after):
        reasons.append("paths-changed")
    # Temporary folders change all the time; only their set of paths and age matter.
    elif not now_known.get("temp") and any(before[key] != after[key] for key in before):
        reasons.append("folder-changed")
    if age > MAX_AGE_SECONDS or age < -60:
        reasons.append("expired")
    return reasons


def load(root, *, env=None, platform=None, clock=time.time, entries=None):
    """The cache checked against today's catalog and disk. Walks nothing."""
    env = os.environ if env is None else env
    target = platform or platform_id()
    path = cache_path(env, target)
    catalog = catalog_load(root, env) if entries is None else entries
    wanted = [entry["id"] for entry in catalog if entry["paths"].get(target)]
    with _exclusive(path) if os.path.exists(path) else contextlib.nullcontext():
        stored, rebuilt = _read(path, target, env)
    known = snapshot(root, [key for key in wanted if key in stored], env=env, platform=target, entries=catalog)
    now = clock()
    fresh_entries, unmeasured, discarded = [], [], []
    for entry_id in wanted:
        record = stored.get(entry_id)
        if record is None:
            unmeasured.append(entry_id)
            continue
        if record["definition"] != known[entry_id]["definition"]:
            discarded.append(entry_id)
            unmeasured.append(entry_id)
            continue
        age = now - record["measuredAt"]
        reasons = _stale_reasons(record, known[entry_id], age)
        fresh_entries.append(dict(record["result"], measuredAt=record["measuredAt"],
                                  ageSeconds=max(0, int(age)), stale=bool(reasons), staleReasons=reasons))
    return {
        "cacheSchema": CACHE_SCHEMA,
        "scanSchema": scan.SCAN_SCHEMA,
        "available": bool(fresh_entries),
        "complete": bool(fresh_entries) and not unmeasured,
        "entries": fresh_entries,
        "unmeasured": unmeasured,
        "discarded": discarded,
        "rebuilt": rebuilt,
        "measuredAt": min((item["measuredAt"] for item in fresh_entries), default=None),
        "note": "Cached sizes are for display and suggestions. Scan again to find what changed; "
                "a cleaning plan always measures its items again.",
    }


__all__ = ["CACHE_SCHEMA", "MAX_AGE_SECONDS", "cache_path", "definition_hash", "load", "snapshot", "store"]
