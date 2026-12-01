"""The scan cache: kept across app updates, rebuilt on a schema change, never trusted to skip."""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cleanup_lab import scan, scancache  # noqa: E402


def entry(entry_id, path, **overrides):
    record = {"id": entry_id, "name": entry_id, "family": "developers", "category": "developer", "risk": "low",
              "hint": "hint", "impact": "impact", "defaultSelected": False, "needsPrivilege": False,
              "owningProcesses": [], "detector": "paths", "paths": {"macos": [path]}}
    record.update(overrides)
    return record


class ScanCacheTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="cln-cache-")
        self.addCleanup(self.tmp.cleanup)
        self.home = os.path.realpath(self.tmp.name)
        self.env = {"HOME": self.home, "OSLAB_CLEANUP_STATE": os.path.join(self.home, "state")}
        for name in ("a", "b"):
            os.makedirs(os.path.join(self.home, name, "deep"))
            self.write(name, "deep", "file", size=10)
        self.entries = [entry("developers.a", "~/a"), entry("developers.b", "~/b")]

    def write(self, *parts, size):
        with open(os.path.join(self.home, *parts), "wb") as handle:
            handle.write(b"x" * size)

    def scan_and_store(self, ids=None, entries=None):
        entries = entries or self.entries
        taken = scancache.snapshot(None, ids, env=self.env, platform="macos", entries=entries)
        result = scan.scan_catalog(None, ids, env=self.env, platform="macos", catalog_entries=entries)
        return scancache.store(result, taken, env=self.env, platform="macos")

    def load(self, entries=None, **kwargs):
        return scancache.load(None, env=self.env, platform="macos", entries=entries or self.entries, **kwargs)

    def by_id(self, report):
        return {item["id"]: item for item in report["entries"]}

    def test_a_finished_scan_is_read_back_and_is_private(self):
        self.assertEqual(self.scan_and_store(), 2)
        report = self.load()
        self.assertTrue(report["complete"])
        self.assertEqual(self.by_id(report)["developers.a"]["sizeBytes"], 10)
        self.assertFalse(self.by_id(report)["developers.a"]["stale"])
        mode = os.stat(scancache.cache_path(self.env, "macos")).st_mode & 0o777
        self.assertEqual(mode, 0o600)

    def test_a_partial_scan_merges_and_names_what_was_never_measured(self):
        self.scan_and_store(["developers.a"])
        report = self.load()
        self.assertEqual(report["unmeasured"], ["developers.b"])
        self.assertFalse(report["complete"])
        self.scan_and_store(["developers.b"])
        self.assertTrue(self.load()["complete"])

    def test_growth_deep_inside_is_found_by_the_next_scan(self):
        self.scan_and_store()
        self.write("a", "deep", "file", size=5000)  # the root folder's mtime does not move
        self.scan_and_store()
        self.assertEqual(self.by_id(self.load())["developers.a"]["sizeBytes"], 5000)

    def test_a_changed_root_and_an_old_measurement_are_marked_stale(self):
        self.scan_and_store()
        self.write("a", "new", size=1)
        os.utime(os.path.join(self.home, "a"), ns=(1, 1))
        found = self.by_id(self.load())
        self.assertEqual(found["developers.a"]["staleReasons"], ["folder-changed"])
        self.assertFalse(found["developers.b"]["stale"])
        later = self.load(clock=lambda: __import__("time").time() + scancache.MAX_AGE_SECONDS + 5)
        self.assertIn("expired", self.by_id(later)["developers.b"]["staleReasons"])

    def test_a_folder_that_appears_after_the_scan_is_stale(self):
        entries = [entry("developers.c", "~/c/*", detector="profile-glob")]
        self.scan_and_store(entries=entries)
        os.makedirs(os.path.join(self.home, "c", "one"))
        report = self.load(entries=entries)
        self.assertEqual(self.by_id(report)["developers.c"]["staleReasons"], ["paths-changed"])

    def test_an_app_update_keeps_the_cache_unless_a_definition_changed(self):
        self.scan_and_store()
        updated = [entry("developers.a", "~/a", hint="new words", name="Renamed"),
                   entry("developers.b", "~/b", cleanable=False), entry("developers.new", "~/new")]
        report = self.load(entries=updated)
        self.assertEqual([item["id"] for item in report["entries"]], ["developers.a"])
        self.assertEqual(report["discarded"], ["developers.b"])
        self.assertEqual(report["unmeasured"], ["developers.b", "developers.new"])
        self.assertIsNone(report["rebuilt"])

    def test_a_schema_change_removes_the_file_and_the_next_scan_rebuilds_it(self):
        for target, name in ((scancache, "CACHE_SCHEMA"), (scan, "SCAN_SCHEMA")):
            self.scan_and_store()
            with mock.patch.object(target, name, getattr(target, name) + 1):
                report = self.load()
                self.assertFalse(report["available"], name)
                self.assertIn("changed", report["rebuilt"])
                self.assertFalse(os.path.exists(scancache.cache_path(self.env, "macos")))
                self.assertEqual(self.scan_and_store(), 2)
                self.assertTrue(self.load()["complete"])
            os.unlink(scancache.cache_path(self.env, "macos"))

    def test_a_corrupt_file_is_removed(self):
        self.scan_and_store()
        path = scancache.cache_path(self.env, "macos")
        for body in ("{", "[]", '{"entries": 3}'):
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(body)
            report = self.load()
            self.assertFalse(report["available"])
            self.assertTrue(report["rebuilt"])
            self.assertFalse(os.path.exists(path))

    def test_a_cancelled_scan_and_a_failed_path_are_never_cached(self):
        self.scan_and_store()
        taken = scancache.snapshot(None, None, env=self.env, platform="macos", entries=self.entries)
        result = scan.scan_catalog(None, None, env=self.env, platform="macos", catalog_entries=self.entries)
        self.assertEqual(scancache.store(dict(result, cancelled=True), taken, env=self.env, platform="macos"), 0)
        result["entries"][0]["paths"][0].update(error="OSError: boom", measured=False)
        result["finishedAt"] += 1
        self.assertEqual(scancache.store(result, taken, env=self.env, platform="macos"), 1)
        self.assertEqual(self.load()["unmeasured"], ["developers.a"])

    def test_an_older_scan_does_not_replace_a_newer_one(self):
        taken = scancache.snapshot(None, None, env=self.env, platform="macos", entries=self.entries)
        older = scan.scan_catalog(None, None, env=self.env, platform="macos", catalog_entries=self.entries)
        self.write("a", "deep", "file", size=99)
        self.scan_and_store()
        older["finishedAt"] -= 100
        self.assertEqual(scancache.store(older, taken, env=self.env, platform="macos"), 0)
        self.assertEqual(self.by_id(self.load())["developers.a"]["sizeBytes"], 99)

    def test_the_stored_shape_is_pinned_to_the_schema_number(self):
        # Changing these shapes needs a new CACHE_SCHEMA (file) or SCAN_SCHEMA (measurement).
        self.scan_and_store()
        with open(scancache.cache_path(self.env, "macos"), encoding="utf-8") as handle:
            data = json.load(handle)
        self.assertEqual((scancache.CACHE_SCHEMA, scan.SCAN_SCHEMA), (1, 1))
        self.assertEqual(set(data), {"cacheSchema", "scanSchema", "platform", "home", "entries"})
        record = data["entries"]["developers.a"]
        self.assertEqual(set(record), {"definition", "roots", "measuredAt", "result"})
        self.assertEqual(set(record["result"]["paths"][0]), {
            "template", "path", "reason", "source", "missing", "symlink", "sizeBytes", "sizeOnDiskBytes",
            "files", "folders", "unreadable", "error", "measured", "modifiedAt"})


if __name__ == "__main__":
    unittest.main()
