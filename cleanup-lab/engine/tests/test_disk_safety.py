"""Cleaning, suggesting, alerting and recommending on a disk that is running out."""
import json
import os
import sys
import tempfile
import unittest
from collections import namedtuple
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cleanup_lab import catalog, clean, leftovers_macos, monitor, recommend, relocation, suggest, widget  # noqa: E402

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
GIB = 1024 ** 3
Usage = namedtuple("Usage", "total used free")


def entry(entry_id, **overrides):
    record = {"id": entry_id, "name": entry_id, "family": entry_id.split(".")[0], "category": "system", "risk": "low",
              "hint": "hint", "impact": "impact", "defaultSelected": False, "needsPrivilege": False,
              "cleanable": True, "owningProcesses": [], "detector": "paths", "paths": {}}
    record.update(overrides)
    return record


class ContentsOnlyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="cln-safety-")
        self.addCleanup(self.tmp.cleanup)
        self.home = os.path.realpath(self.tmp.name)
        self.env = {"HOME": self.home}
        self.caches = os.path.join(self.home, "Library", "Caches")
        for name in ("one", "two"):
            os.makedirs(os.path.join(self.caches, name))
            with open(os.path.join(self.caches, name, "blob"), "w") as handle:
                handle.write(name)

    def plan(self):
        item = entry("system.user-caches", contentsOnly=True, liveContent=True,
                     paths={"macos": ["~/Library/Caches"]})
        return clean.build_plan(None, [item["id"]], env=self.env, platform="macos", catalog_entries=[item], names=())

    def test_the_folder_stays_and_its_contents_move(self):
        plan = self.plan()
        self.assertEqual([item["path"] for item in plan.payload["items"]],
                         [os.path.join(self.caches, "one"), os.path.join(self.caches, "two")])
        real_rename = os.rename

        def macos_rename(source, destination):
            if source == self.caches:  # the "deny delete" rule macOS puts on this folder
                raise PermissionError(13, "Permission denied", source)
            real_rename(source, destination)

        result = clean.execute_plan(plan, clean.verify_plan(plan), env=self.env, platform="macos", rename=macos_rename)
        self.assertEqual(result["totals"]["failed"], 0, result["results"])
        self.assertEqual(result["totals"]["trashed"], 2)
        self.assertEqual(os.listdir(self.caches), [])
        self.assertEqual(sorted(os.listdir(os.path.join(self.home, ".Trash"))), ["one", "two"])

    def test_the_shipped_user_folders_are_contents_only(self):
        shipped = {item["id"]: item for item in catalog.load(ROOT, {"HOME": self.home})}
        for entry_id in ("system.user-caches", "system.user-logs"):
            self.assertTrue(shipped[entry_id]["contentsOnly"], entry_id)

    def test_editor_extensions_are_never_cleaned(self):
        shipped = {item["id"]: item for item in catalog.load(ROOT, {"HOME": self.home})}
        for entry_id in ("developers.vscode-extensions", "developers.vscode-insiders-extensions"):
            self.assertEqual(shipped[entry_id]["risk"], "high")
            self.assertFalse(shipped[entry_id]["cleanable"])

    def test_system_folders_cannot_be_relocated(self):
        for record in (entry("system.shared-temp", needsPrivilege=True), entry("system.temp", detector="temp"),
                       entry("system.spotlight-index", detector="spotlight"),
                       entry("system.user-caches", contentsOnly=True)):
            self.assertTrue(relocation.refusal(record), record["id"])
        self.assertIsNone(relocation.refusal(entry("developers.npm")))


class VolumeTrashTests(unittest.TestCase):
    def fake_lstat(self, path):
        info = mock.Mock()
        info.st_dev = 2 if path == "/Volumes/Data" or path.startswith("/Volumes/Data/") else 1
        return info

    def test_an_item_on_another_volume_uses_that_volumes_trash(self):
        found = clean.volume_trash("/Volumes/Data/node/cache", "/Users/q/.Trash", lstat=self.fake_lstat, uid=501)
        self.assertEqual(found, "/Volumes/Data/.Trashes/501")

    def test_an_item_on_the_home_volume_uses_the_home_trash(self):
        self.assertIsNone(clean.volume_trash("/Users/q/cache", "/Users/q/.Trash", lstat=self.fake_lstat, uid=501))

    def test_a_volume_without_a_trash_is_refused_not_copied(self):
        def broken(*_args, **_kwargs):
            raise PermissionError(1, "Operation not permitted")

        with self.assertRaises(clean.CleanError) as caught:
            clean._prepare_volume_trash("/Volumes/Data/.Trashes/501", makedirs=broken)
        self.assertIn("left in place", str(caught.exception))


class SuggestVolumeTests(unittest.TestCase):
    CATALOG = [entry("system.user-caches", defaultSelected=True), entry("developers.go-build"),
               entry("developers.npm"), entry("developers.uv")]
    ROWS = [
        {"id": "system.user-caches", "sizeBytes": 6, "paths": [{"path": "/home/Caches", "sizeBytes": 6}]},
        {"id": "developers.go-build", "sizeBytes": 5, "paths": [{"path": "/home/Caches/go-build", "sizeBytes": 5}]},
        {"id": "developers.npm", "sizeBytes": 50, "paths": [{"path": "/external/npm", "sizeBytes": 50}]},
        {"id": "developers.uv", "sizeBytes": 3, "paths": [{"path": "/home/uv", "sizeBytes": 3}]},
    ]

    def test_only_space_on_the_low_volume_counts_and_only_once(self):
        prefs = {"mode": "auto", "include": [], "exclude": [], "minEntryBytes": 0, "targetFreeBytes": None}
        result = suggest.suggest(self.CATALOG, self.ROWS, prefs, free_bytes=0, threshold_bytes=40,
                                 on_volume=lambda path: path.startswith("/home"))
        self.assertEqual([item["id"] for item in result["items"]], ["system.user-caches", "developers.uv"])
        self.assertEqual(result["pressure"]["reclaimableBytes"], 9)
        self.assertFalse(result["pressure"]["covers"])
        self.assertEqual(result["pressure"]["remainingBytes"], 31)
        self.assertTrue(result["pressure"]["freesAfterTrashEmptied"])


class DiskAlertTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="cln-alert-")
        self.addCleanup(self.tmp.cleanup)
        self.env = {"HOME": self.tmp.name, "OSLAB_CLEANUP_STATE": self.tmp.name}

    def alert(self, free, total=200 * GIB):
        return monitor.disk_alert(env=self.env, platform="macos", usage=lambda _path: Usage(total, total - free, free))

    def test_with_the_monitor_off_only_a_nearly_full_home_disk_alerts(self):
        self.assertIsNone(self.alert(4 * GIB)["alert"])
        found = self.alert(2 * GIB)
        self.assertEqual((found["alert"]["level"], found["alert"]["source"]), ("critical", "floor"))
        self.assertTrue(found["showApp"])

    def test_the_configured_thresholds_decide_the_level(self):
        config = monitor.default_config()
        config["enabled"] = True
        monitor.save_config(config, env=self.env, platform="macos")
        self.assertIsNone(self.alert(30 * GIB)["alert"])
        self.assertEqual(self.alert(15 * GIB)["alert"]["level"], "warning")
        self.assertEqual(self.alert(5 * GIB)["alert"]["level"], "critical")

    def test_an_old_config_gains_show_app_and_it_can_be_turned_off(self):
        old = monitor.default_config()
        del old["showApp"]
        self.assertTrue(monitor.validate_config(old)["showApp"])
        monitor.save_config(dict(old, showApp=False), env=self.env, platform="macos")
        self.assertFalse(self.alert(1 * GIB)["showApp"])

    def test_a_full_disk_does_not_silence_the_monitor(self):
        config = dict(monitor.default_config(), enabled=True)
        monitor.save_config(config, env=self.env, platform="macos")
        low = {"volumes": [{"mountPoint": "/", "isHome": True, "freeBytes": GIB, "totalBytes": 200 * GIB}]}
        with mock.patch.object(monitor, "_write_atomic", side_effect=OSError(28, "No space left on device")):
            result = monitor.run_evaluation(env=self.env, platform="macos", inventory=lambda: low)
        self.assertIn("critical", [event["kind"] for event in result["newEvents"]])
        self.assertIn("could not be saved", result["state"]["lastError"])

    def test_the_runner_looks_more_often_while_low(self):
        config = dict(monitor.default_config(), intervalSeconds=300)
        low = {"volumes": {"volumes:/": {"state": "warning"}}}
        critical = {"volumes": {"volumes:/": {"state": "critical"}}}
        self.assertEqual(monitor.next_wait(config, {"volumes": {}}), 300)
        self.assertEqual(monitor.next_wait(config, low), monitor.LOW_INTERVAL)
        self.assertEqual(monitor.next_wait(config, critical), monitor.CRITICAL_INTERVAL)


class RecommendTests(unittest.TestCase):
    def build(self, **overrides):
        entries = [entry("system.user-caches", defaultSelected=True), entry("developers.go-build"),
                   entry("developers.npm"), entry("developers.big", risk="medium"), entry("developers.uv")]
        rows = [{"id": item[0], "sizeBytes": item[2] * GIB, "paths": [{"path": item[1], "sizeBytes": item[2] * GIB}]}
                for item in (("system.user-caches", "/home/Caches", 6), ("developers.go-build", "/home/Caches/go", 1),
                             ("developers.npm", "/ext/npm", 9), ("developers.big", "/home/big", 4),
                             ("developers.uv", "/home/uv", 2))]
        arguments = dict(total_bytes=228 * GIB, free_bytes=13 * GIB, memory_bytes=16 * GIB,
                         events=[{"kind": "critical"}], monitor_current=monitor.default_config(),
                         preferences_current={"mode": "auto", "include": [], "exclude": [], "minEntryBytes": 1,
                                              "targetFreeBytes": None},
                         on_volume=lambda path: path.startswith("/home"))
        arguments.update(overrides)
        return recommend.recommend(entries, rows, **arguments)

    def test_quick_clean_holds_only_safe_space_on_this_disk(self):
        report = self.build()
        self.assertEqual([item["entryId"] for item in report["bookmarks"]], ["system.user-caches", "developers.uv"])
        self.assertEqual([item["entryId"] for item in report["review"]], ["developers.big"])
        self.assertEqual([item["entryId"] for item in report["otherVolumes"]], ["developers.npm"])
        self.assertFalse(any(item["autoCleanHook"] for item in report["bookmarks"]))
        self.assertEqual(report["coverage"]["measuredBytes"], 12 * GIB)

    def test_the_monitor_fits_the_disk_and_passes_validation(self):
        config = self.build()["monitor"]["config"]
        self.assertEqual(monitor.validate_config(config), config)
        self.assertEqual(config["intervalSeconds"], 60)
        row = config["volumes"][0]
        self.assertGreaterEqual(row["minFreeBytes"], 20 * GIB)
        self.assertEqual(row["criticalFreeBytes"], 12 * GIB)

    def test_applying_never_edits_a_users_bookmark(self):
        mine = [{"entryId": "developers.uv", "priority": 1, "quickClean": False}]
        merged, added = recommend.merge_bookmarks(mine, self.build()["bookmarks"], clock=lambda: 1.0)
        self.assertEqual(merged[0], mine[0])
        self.assertEqual(added, ["system.user-caches"])
        self.assertEqual(merged[1]["priority"], 2)


class SmallFixTests(unittest.TestCase):
    def test_apple_data_and_vendor_folders_are_not_orphans(self):
        installed = [{"bundleId": "com.google.chrome", "names": {"googlechrome"}, "teamId": None}]
        self.assertEqual(leftovers_macos.classify("com.apple.geod", "bundle", installed)[0], "system")
        self.assertEqual(leftovers_macos.classify("Google", "name", installed)[0], "unknown")
        self.assertEqual(leftovers_macos.classify("com.gone.app", "bundle", installed)[0], "orphan")

    def test_the_widget_counts_space_freed_by_tool_actions(self):
        history = {"entries": [{"result": {"totals": {"bytes": 5}, "finishedAt": 1}},
                               {"result": {"bytesFreed": 7, "finishedAt": 2}}]}
        snapshot = widget.build([], [], platform="macos", env={"HOME": "/nonexistent"},
                                volumes_fn=lambda **_: {"volumes": []}, history_fn=lambda **_: history,
                                monitor_fn=lambda **_: {"state": {}}, bookmarks_fn=lambda **_: {"bookmarks": []},
                                fda_fn=lambda **_: {"granted": None})
        self.assertEqual(snapshot["cleanup"]["totalReclaimedBytes"], 12)


if __name__ == "__main__":
    unittest.main()
