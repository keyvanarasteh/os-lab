"""CLN-13 tests: plan → verify → clean with Trash by default and honest results.

The three behaviours the task calls out get dedicated tests: a failed Trash must
never become a permanent delete, a partial failure keeps the rest honest, and a
plan whose items changed is refused. Every test runs on a generated tree under
``tempfile`` — never a real user folder (rule 8).
"""
import errno
import os
import shutil
import sys
import tempfile
import threading
import unittest
from unittest import mock

sys.path.insert(0, os.path.realpath(os.path.join(os.path.dirname(__file__), "..")))

from cleanup_lab import clean  # noqa: E402
from cleanup_lab import paths as paths_module  # noqa: E402


def make_entry(entry_id, paths, **overrides):
    entry = {
        "id": entry_id,
        "name": entry_id,
        "family": entry_id.split(".")[0],
        "category": "system",
        "risk": "low",
        "hint": "hint",
        "impact": "impact",
        "defaultSelected": True,
        "needsPrivilege": False,
        "owningProcesses": [],
        "detector": "paths",
        "paths": paths,
    }
    entry.update(overrides)
    return entry


class FlipAfter:
    """A cancel flag that flips to True after N calls — a deterministic mid-run cancel."""

    def __init__(self, calls):
        self.calls = calls

    def is_set(self):
        self.calls -= 1
        return self.calls < 0


class CleanTests(unittest.TestCase):
    platform = "macos"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="cln-clean-")
        self.home = self.tmp.name
        self.env = {"HOME": self.home, "USERPROFILE": self.home}

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, relative, size):
        target = os.path.join(self.home, relative)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, "wb") as handle:
            handle.write(b"x" * size)
        return target

    def caches_entry(self, template="~/Library/Caches", **overrides):
        return make_entry("system.caches", {"macos": [template], "linux": [template]}, **overrides)

    def trash_dir(self):
        return paths_module.trash_dir(self.env, self.platform)

    def build(self, entries, entry_ids=None, **kwargs):
        entry_ids = entry_ids or [entry["id"] for entry in entries]
        return clean.build_plan(
            None,
            entry_ids,
            env=self.env,
            platform=self.platform,
            catalog_entries=entries,
            **kwargs,
        )

    def run_plan(self, plan, **kwargs):
        """verify + execute, the way the console job runs a confirmed plan."""
        measures = clean.verify_plan(plan, **kwargs.pop("verify_kwargs", {}))
        return clean.execute_plan(plan, measures, env=self.env, platform=self.platform, **kwargs)

    def plan_and_run(self, entries, entry_ids=None, **kwargs):
        plan = self.build(entries, entry_ids, **kwargs.pop("plan_kwargs", {}))
        return plan, self.run_plan(plan, **kwargs)

    # ── the plan ─────────────────────────────────────────────────────────────

    def test_plan_lists_sizes_and_marks_ready_items(self):
        self.write("Library/Caches/app/one.bin", 100)
        self.write("Library/Caches/app/two.bin", 50)
        plan = self.build([self.caches_entry()])
        self.assertEqual(plan.mode, "trash")
        items = plan.payload["items"]
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["status"], "ready")
        self.assertEqual(items[0]["sizeBytes"], 150)
        self.assertEqual(items[0]["files"], 2)
        self.assertEqual(plan.payload["totals"]["ready"], 1)
        self.assertEqual(plan.payload["totals"]["bytes"], 150)
        self.assertEqual(plan.id, plan.payload["planId"])
        self.assertEqual(len(plan.fingerprints), 1)  # one fingerprint per ready item

    def agent_home(self):
        self.write(".codex/auth.json", 10)
        self.write(".codex/config.toml", 20)
        self.write(".codex/memories_1.sqlite", 30)
        self.write(".codex/packages/pkg/bin", 400)
        self.write(".codex/plugins/p/lib", 300)
        self.write(".codex/sessions/2026/s.jsonl", 200)

    def codex_bulk(self, **overrides):
        dirs = ["packages", "plugins"]
        templates = ["~/.codex/" + name for name in dirs]
        return make_entry("agents.codex-bulk", {"macos": templates, "linux": templates}, risk="medium",
                          defaultSelected=False, cleanable=True, **overrides)

    def test_agent_bulk_is_cleaned_while_credentials_and_history_stay(self):
        self.agent_home()
        plan, result = self.plan_and_run([self.codex_bulk()])
        self.assertEqual(plan.payload["totals"]["bytes"], 700)
        self.assertFalse(os.path.exists(os.path.join(self.home, ".codex/packages")))
        self.assertFalse(os.path.exists(os.path.join(self.home, ".codex/plugins")))
        for kept in (".codex/auth.json", ".codex/config.toml", ".codex/memories_1.sqlite",
                     ".codex/sessions/2026/s.jsonl"):
            self.assertTrue(os.path.exists(os.path.join(self.home, kept)), kept)

    def test_a_report_only_agent_parent_is_still_refused(self):
        self.agent_home()
        parent = make_entry("agents.codex", {"macos": ["~/.codex"], "linux": ["~/.codex"]}, risk="credentials",
                            defaultSelected=False, cleanable=False)
        plan = self.build([parent])
        self.assertEqual(plan.payload["items"][0]["code"], "not-cleanable")
        self.assertTrue(os.path.exists(os.path.join(self.home, ".codex/auth.json")))

    def test_the_plan_refuses_a_credential_path_even_if_the_entry_says_cleanable(self):
        self.agent_home()
        sneaky = make_entry("agents.codex-sneaky", {"macos": ["~/.codex/auth.json", "~/.codex"],
                                                    "linux": ["~/.codex/auth.json", "~/.codex"]},
                            risk="medium", defaultSelected=False, cleanable=True)
        plan = self.build([sneaky])
        codes = [item["code"] for item in plan.payload["items"]]
        self.assertEqual(codes, ["credentials", "credentials"])
        self.assertEqual(plan.payload["totals"]["bytes"], 0)

    def test_the_guard_refuses_running_apps_and_privileged_entries(self):
        self.write("Library/Caches/app/data.bin", 10)
        busy = self.caches_entry(owningProcesses=["DemoApp"])
        plan = self.build([busy], names=["DemoApp"])
        self.assertEqual(plan.payload["items"][0]["code"], "app-running")
        plan = self.build([busy], names=["SomethingElse"])
        self.assertEqual(plan.payload["items"][0]["status"], "ready")

        privileged = self.caches_entry(id="system.spotlight", needsPrivilege=True)
        plan = self.build([privileged])
        self.assertEqual(plan.payload["items"][0]["code"], "privileged")
        self.assertEqual(plan.payload["totals"]["ready"], 0)
        self.assertEqual(plan.fingerprints, {})

    def test_duplicate_and_nested_paths_yield_to_the_first_item(self):
        self.write("Library/Caches/Foo/data.bin", 10)
        outer = self.caches_entry()
        inner = self.caches_entry("~/Library/Caches/Foo", id="system.caches-foo")
        plan = self.build([outer, inner])
        statuses = {item["template"]: item for item in plan.payload["items"]}
        self.assertEqual(statuses["~/Library/Caches"]["status"], "ready")
        self.assertEqual(statuses["~/Library/Caches/Foo"]["code"], "nested")

        same = self.caches_entry(id="system.caches-again")
        plan = self.build([outer, same])
        codes = [item["code"] for item in plan.payload["items"]]
        self.assertEqual(codes, ["", "duplicate"])

    def test_many_items_are_checked_for_nesting_one_resolve_each(self):
        ready = [{"path": os.path.join(self.home, "tmp", str(n)), "status": "ready"} for n in range(500)]
        inner = {"path": os.path.join(ready[7]["path"], "deep", "file"), "status": "ready"}
        sibling = {"path": ready[7]["path"] + "-more", "status": "ready"}
        with mock.patch("os.path.realpath", side_effect=os.path.abspath) as resolve:
            clean._skip_nested([*ready, inner, sibling], {})
        self.assertEqual(resolve.call_count, 502)
        self.assertEqual(inner["code"], "nested")
        self.assertEqual({item["status"] for item in [*ready, sibling]}, {"ready"})

    def test_a_stop_during_the_nesting_check_leaves_no_plan(self):
        self.write("Library/Caches/Foo/data.bin", 10)
        cancel = threading.Event()
        real = clean._skip_nested

        def stop_here(ready, fingerprints, *, cancel):
            cancel.set()
            real(ready, fingerprints, cancel=cancel)

        with mock.patch.object(clean, "_skip_nested", stop_here):
            plan = self.build([self.caches_entry()], cancel=cancel)
        self.assertIsNone(plan.payload)
        self.assertEqual(plan.progress["phase"], "cancelled")

    def test_a_fifo_is_planned_as_not_cleanable(self):
        if not hasattr(os, "mkfifo"):
            self.skipTest("no mkfifo on this platform")
        os.makedirs(os.path.join(self.home, "Library", "Caches"), exist_ok=True)
        os.mkfifo(os.path.join(self.home, "Library", "Caches", "pipe"))
        pipe_entry = self.caches_entry("~/Library/Caches/pipe")
        plan = self.build([pipe_entry])
        self.assertEqual(plan.payload["items"][0]["code"], "not-cleanable")
        self.assertEqual(plan.payload["totals"]["ready"], 0)

    def test_a_cancelled_plan_build_makes_no_plan(self):
        self.write("Library/Caches/app/data.bin", 10)
        plan = self.build([self.caches_entry()], cancel=FlipAfter(1))
        self.assertIsNone(plan.payload)

    def test_the_trash_cannot_be_moved_into_itself(self):
        os.makedirs(self.trash_dir(), exist_ok=True)
        self.write(".Trash/inside.bin", 10)
        trash_entry = make_entry("system.trash", {"macos": ["~/.Trash"]})
        plan = self.build([trash_entry])
        self.assertEqual(plan.payload["items"][0]["code"], "trash-nesting")
        inner = make_entry("system.trash-inner", {"macos": ["~/.Trash/inside.bin"]})
        plan = self.build([inner])
        self.assertEqual(plan.payload["items"][0]["code"], "trash-nesting")

    def test_planning_is_read_only(self):
        self.write("Library/Caches/app/data.bin", 10)
        before = os.stat(os.path.join(self.home, "Library/Caches/app/data.bin")).st_mtime_ns
        self.build([self.caches_entry()])
        after = os.stat(os.path.join(self.home, "Library/Caches/app/data.bin")).st_mtime_ns
        self.assertTrue(os.path.exists(os.path.join(self.home, "Library/Caches/app/data.bin")))
        self.assertEqual(before, after)

    # ── cleaning: trash by default ───────────────────────────────────────────

    def test_a_confirmed_plan_trashes_items_by_default(self):
        self.write("Library/Caches/app/data.bin", 120)
        plan = self.build([self.caches_entry()])
        result = self.run_plan(plan)
        item = result["results"][0]
        self.assertEqual(item["status"], "trashed")
        self.assertFalse(os.path.exists(os.path.join(self.home, "Library/Caches/app")))
        trashed = item["trashPath"]
        self.assertTrue(trashed and os.path.exists(trashed))
        with open(os.path.join(trashed, "app", "data.bin"), "rb") as handle:
            self.assertEqual(len(handle.read()), 120)
        self.assertEqual(result["totals"], {
            "items": 1, "trashed": 1, "deleted": 0, "skipped": 0, "failed": 0,
            "bytes": 120, "files": 1, "folders": 2,
        })

    def test_a_trash_collision_gets_a_new_name(self):
        self.write("Library/Caches/one.bin", 10)
        os.makedirs(self.trash_dir(), exist_ok=True)
        os.makedirs(os.path.join(self.trash_dir(), "Caches"), exist_ok=True)
        with open(os.path.join(self.trash_dir(), "Caches", "keep.bin"), "wb") as handle:
            handle.write(b"keep")
        plan = self.build([self.caches_entry()])
        result = self.run_plan(plan)
        self.assertEqual(os.path.basename(result["results"][0]["trashPath"]), "Caches.1")
        self.assertTrue(os.path.exists(os.path.join(self.trash_dir(), "Caches", "keep.bin")))
        with open(os.path.join(self.trash_dir(), "Caches.1", "one.bin"), "rb") as handle:
            self.assertEqual(handle.read(), b"x" * 10)

    def test_a_failed_trash_is_a_failure_not_a_delete(self):
        self.write("Library/Caches/app/data.bin", 10)
        plan = self.build([self.caches_entry()])
        measures = clean.verify_plan(plan)

        def refusing_rename(src, dst):
            raise OSError(errno.EACCES, "Permission denied")

        result = clean.execute_plan(
            plan, measures, env=self.env, platform=self.platform, rename=refusing_rename
        )
        item = result["results"][0]
        self.assertEqual(item["status"], "failed")
        self.assertIn("Permission denied", item["error"])
        # The Qleaner bug: the item would now be gone. Here it is still in place…
        self.assertTrue(os.path.exists(os.path.join(self.home, "Library/Caches/app/data.bin")))
        # …nothing is in the Trash on its behalf, and no bytes were counted.
        self.assertIsNone(item["trashPath"])
        self.assertEqual(result["totals"]["bytes"], 0)
        self.assertEqual(result["totals"]["failed"], 1)

    def test_transient_trash_errors_are_retried_then_succeed(self):
        self.write("Library/Caches/app/data.bin", 10)
        plan = self.build([self.caches_entry()])
        measures = clean.verify_plan(plan)
        calls = []
        sleeps = []

        def flaky_rename(src, dst):
            calls.append(src)
            if len(calls) <= 2:
                raise OSError(errno.EBUSY, "Device busy")
            return os.rename(src, dst)

        result = clean.execute_plan(
            plan, measures, env=self.env, platform=self.platform,
            rename=flaky_rename, sleep=sleeps.append,
        )
        self.assertEqual(len(calls), 3)
        self.assertEqual(sleeps, [clean.RETRY_DELAY, clean.RETRY_DELAY * 2])
        self.assertEqual(result["results"][0]["status"], "trashed")
        self.assertEqual(result["totals"]["bytes"], 10)

    def test_a_partial_failure_keeps_the_rest_honest(self):
        self.write("Library/Caches/good.bin", 30)
        self.write("Library/Logs/bad.bin", 70)
        good = self.caches_entry()
        bad = make_entry("system.logs", {"macos": ["~/Library/Logs"]})
        plan = self.build([good, bad])
        measures = clean.verify_plan(plan)

        def failing_for_logs(src, dst):
            if "Logs" in src:
                raise OSError(errno.EPERM, "Operation not permitted")
            return os.rename(src, dst)

        result = clean.execute_plan(
            plan, measures, env=self.env, platform=self.platform, rename=failing_for_logs
        )
        statuses = {item["path"].split("/")[-1]: item["status"] for item in result["results"]}
        self.assertEqual(statuses, {"Caches": "trashed", "Logs": "failed"})
        self.assertEqual(result["totals"], {
            "items": 2, "trashed": 1, "deleted": 0, "skipped": 0, "failed": 1,
            "bytes": 30, "files": 1, "folders": 1,
        })
        self.assertTrue(os.path.exists(os.path.join(self.home, "Library/Logs/bad.bin")))
        self.assertFalse(os.path.exists(os.path.join(self.home, "Library/Caches/good.bin")))

    def test_a_cancel_stops_before_the_next_item(self):
        self.write("Library/Caches/one.bin", 10)
        self.write("Library/Logs/two.bin", 20)
        plan = self.build([self.caches_entry(), make_entry("system.logs", {"macos": ["~/Library/Logs"]})])
        measures = clean.verify_plan(plan)
        result = clean.execute_plan(
            plan, measures, env=self.env, platform=self.platform, cancel=FlipAfter(1)
        )
        self.assertTrue(result["cancelled"])
        statuses = [item["status"] for item in result["results"]]
        self.assertEqual(statuses, ["trashed", "skipped"])
        self.assertEqual(result["results"][1]["code"], "cancelled")
        self.assertEqual(result["totals"]["bytes"], 10)
        self.assertTrue(os.path.exists(os.path.join(self.home, "Library/Logs/two.bin")))

    def test_a_cross_volume_trash_copies_verifies_then_removes(self):
        self.write("Library/Caches/app/data.bin", 100)
        os.symlink(
            os.path.join(self.home, "Library/Caches/app/data.bin"),
            os.path.join(self.home, "Library/Caches/app/link.bin"),
        )
        plan = self.build([self.caches_entry()])
        measures = clean.verify_plan(plan)

        def cross_device_rename(src, dst):
            raise OSError(errno.EXDEV, "Cross-device link")

        result = clean.execute_plan(
            plan, measures, env=self.env, platform=self.platform, rename=cross_device_rename
        )
        item = result["results"][0]
        self.assertEqual(item["status"], "trashed")
        self.assertFalse(os.path.exists(os.path.join(self.home, "Library/Caches/app/data.bin")))
        # The copy replaced the original, byte for byte, links as links…
        moved = item["trashPath"]
        with open(os.path.join(moved, "app", "data.bin"), "rb") as handle:
            self.assertEqual(len(handle.read()), 100)
        self.assertTrue(os.path.islink(os.path.join(moved, "app", "link.bin")))
        # …and only the verified move was counted: 100 bytes, one file, two folders.
        self.assertEqual(
            (result["totals"]["bytes"], result["totals"]["files"], result["totals"]["folders"]),
            (100, 1, 2),
        )

    def test_a_failed_removal_after_a_copy_keeps_the_backup(self):
        self.write("Library/Caches/app/data.bin", 10)
        plan = self.build([self.caches_entry()])
        measures = clean.verify_plan(plan)

        def cross_device_rename(src, dst):
            raise OSError(errno.EXDEV, "Cross-device link")

        real_unlink = os.unlink

        def failing_unlink(target):
            if target.endswith("data.bin"):
                raise OSError(errno.EPERM, "Operation not permitted")
            return real_unlink(target)

        result = clean.execute_plan(
            plan, measures, env=self.env, platform=self.platform,
            rename=cross_device_rename, unlink=failing_unlink,
        )
        item = result["results"][0]
        self.assertEqual(item["status"], "failed")
        self.assertIn("verified copy stays in the Trash", item["error"])
        self.assertEqual(result["totals"]["bytes"], 0)
        # The copy is the only remaining bytes of the item: it must still exist.
        backup = os.path.join(self.trash_dir(), "Caches")
        self.assertTrue(os.path.exists(backup))
        self.assertTrue(os.path.exists(os.path.join(backup, "app", "data.bin")))

    def test_linux_trash_writes_the_freedesktop_sidecar(self):
        self.platform = "linux"
        try:
            self.write("Library/Caches/data.bin", 10)
            entry = make_entry("system.caches", {"linux": ["~/Library/Caches"]})
            plan = self.build([entry])
            result = self.run_plan(plan)
            self.assertEqual(result["results"][0]["status"], "trashed")
            info_dir = os.path.join(self.trash_dir(), "info")
            infos = os.listdir(info_dir)
            self.assertEqual(len(infos), 1)
            with open(os.path.join(info_dir, infos[0]), "r", encoding="utf-8") as handle:
                body = handle.read()
            self.assertTrue(body.startswith("[Trash Info]"))
            self.assertIn("Path=", body)
            self.assertIn("DeletionDate=", body)
            self.assertTrue(os.path.exists(os.path.join(self.trash_dir(), "files", "Caches", "data.bin")))
        finally:
            self.platform = "macos"

    # ── cleaning: explicit delete ────────────────────────────────────────────

    def test_delete_mode_removes_permanently_when_planned(self):
        self.write("Library/Caches/app/data.bin", 10)
        plan = self.build([self.caches_entry()], mode="delete")
        result = self.run_plan(plan)
        self.assertEqual(result["results"][0]["status"], "deleted")
        self.assertIsNone(result["results"][0]["trashPath"])
        self.assertFalse(os.path.exists(os.path.join(self.home, "Library/Caches/app")))
        self.assertEqual(result["totals"]["deleted"], 1)
        self.assertEqual(result["totals"]["bytes"], 10)

    # ── the plan expires when items change ───────────────────────────────────

    def test_a_changed_item_expires_the_plan(self):
        target = self.write("Library/Caches/app/data.bin", 10)
        plan = self.build([self.caches_entry()])
        with open(target, "ab") as handle:
            handle.write(b"grew")
        with self.assertRaises(clean.PlanError) as caught:
            clean.verify_plan(plan)
        self.assertEqual(caught.exception.code, "stale")
        self.assertTrue(os.path.exists(target))  # nothing was removed

    def test_a_new_file_under_an_item_expires_the_plan(self):
        self.write("Library/Caches/app/data.bin", 10)
        plan = self.build([self.caches_entry()])
        self.write("Library/Caches/app/added.bin", 5)
        with self.assertRaises(clean.PlanError) as caught:
            clean.verify_plan(plan)
        self.assertEqual(caught.exception.code, "stale")

    def test_a_vanished_item_expires_the_plan(self):
        target = self.write("Library/Caches/app/data.bin", 10)
        plan = self.build([self.caches_entry()])
        os.remove(target)
        with self.assertRaises(clean.PlanError) as caught:
            clean.verify_plan(plan)
        self.assertEqual(caught.exception.code, "stale")

    def test_a_live_folder_that_keeps_changing_is_still_cleaned(self):
        for mode, status in (("trash", "trashed"), ("delete", "deleted")):
            with self.subTest(mode=mode):
                target = self.write("Library/Caches/app/data.bin", 10)
                plan = self.build([self.caches_entry(liveContent=True)], mode=mode)
                self.assertTrue(plan.payload["items"][0]["liveContent"])
                with open(target, "ab") as handle:
                    handle.write(b"grew")
                self.write("Library/Caches/other/added.bin", 5)
                result = self.run_plan(plan)
                item = result["results"][0]
                self.assertEqual(item["status"], status)
                self.assertEqual(item["bytes"], 19)  # what the run measured, not the preview
                self.assertFalse(os.path.exists(os.path.join(self.home, "Library/Caches")))

    def test_a_replaced_live_folder_expires_the_plan(self):
        self.write("Library/Caches/app/data.bin", 10)
        plan = self.build([self.caches_entry(liveContent=True)])
        caches = os.path.join(self.home, "Library", "Caches")
        os.rename(caches, caches + ".old")  # kept, so the new folder cannot reuse its inode
        self.write("Library/Caches/app/data.bin", 10)
        with self.assertRaises(clean.PlanError) as caught:
            clean.verify_plan(plan)
        self.assertEqual(caught.exception.code, "stale")

    def test_a_live_folder_swapped_for_a_link_expires_the_plan(self):
        if not hasattr(os, "symlink") or os.name == "nt":
            self.skipTest("needs symlinks")
        self.write("Library/Caches/app/data.bin", 10)
        self.write("precious/keep.bin", 10)
        plan = self.build([self.caches_entry(liveContent=True)])
        caches = os.path.join(self.home, "Library", "Caches")
        os.rename(caches, caches + ".old")
        os.symlink(os.path.join(self.home, "precious"), caches)
        with self.assertRaises(clean.PlanError) as caught:
            clean.verify_plan(plan)
        self.assertEqual(caught.exception.code, "stale")
        self.assertTrue(os.path.exists(os.path.join(self.home, "precious", "keep.bin")))

    def test_a_vanished_live_folder_expires_the_plan(self):
        self.write("Library/Caches/app/data.bin", 10)
        plan = self.build([self.caches_entry(liveContent=True)])
        os.rename(os.path.join(self.home, "Library", "Caches"), os.path.join(self.home, "gone"))
        with self.assertRaises(clean.PlanError) as caught:
            clean.verify_plan(plan)
        self.assertEqual(caught.exception.code, "stale")

    def test_only_low_risk_cleanable_entries_may_be_live(self):
        from cleanup_lab import catalog

        shipped = catalog.load(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
        live = {entry["id"] for entry in shipped if entry["liveContent"]}
        self.assertLessEqual({"system.user-caches", "system.user-logs"}, live)
        self.assertNotIn("system.trash", live)
        for bad in ({"risk": "medium"}, {"cleanable": False}, {"liveContent": "yes"}):
            record = make_entry("system.caches", {"macos": ["~/Library/Caches"]}, liveContent=True)
            record.pop("family")
            record.update(bad)
            with self.assertRaises(catalog.CatalogError):
                catalog._check_entry(record, "system", "<test>", 0)

    def test_verify_plan_reports_progress(self):
        self.write("Library/Caches/app/data.bin", 10)
        plan = self.build([self.caches_entry()])
        ticks = []
        clean.verify_plan(plan, progress_callback=ticks.append)
        self.assertGreaterEqual(len(ticks), 2)
        self.assertEqual(ticks[0]["phase"], "verifying")
        self.assertEqual(ticks[0]["itemsDone"], 0)
        self.assertGreaterEqual(ticks[-1]["itemsTotal"], 1)
        self.assertEqual(ticks[-1]["itemsDone"], ticks[-1]["itemsTotal"])

    def test_an_expired_plan_is_refused_by_the_clock(self):
        self.write("Library/Caches/app/data.bin", 10)
        plan = self.build([self.caches_entry()], clock=lambda: 1000.0)
        self.assertEqual(plan.expires_at, 1000.0 + clean.PLAN_TTL)
        with self.assertRaises(clean.PlanError) as caught:
            clean.verify_plan(plan, clock=lambda: 1000.0 + clean.PLAN_TTL + 1)
        self.assertEqual(caught.exception.code, "expired")

    def test_planned_skips_and_failures_carry_reasons_not_bytes(self):
        self.write("Library/Caches/app/data.bin", 10)
        busy = self.caches_entry(owningProcesses=["DemoApp"])
        plan = self.build([busy], names=["DemoApp"])
        result = self.run_plan(plan)
        item = result["results"][0]
        self.assertEqual(item["status"], "skipped")
        self.assertEqual(item["code"], "app-running")
        self.assertEqual(item["bytes"], 0)
        self.assertEqual(result["totals"]["skipped"], 1)

    def test_bad_plan_requests_are_refused(self):
        # build_plan directly: the build() helper defaults empty id lists away.
        for entry_ids in (None, [], "system.caches", [""], ["a", "a"], [3]):
            with self.assertRaises(clean.PlanError):
                clean.build_plan(
                    None, entry_ids, env=self.env, platform=self.platform,
                    catalog_entries=[self.caches_entry()],
                )
        with self.assertRaises(clean.PlanError):
            self.build([self.caches_entry()], mode="shred")
        with self.assertRaises(clean.PlanError):
            self.build([self.caches_entry()], entry_ids=["nope.entry"])

    def test_workers_are_bounded(self):
        with self.assertRaises(clean.PlanError):
            self.build([self.caches_entry()], workers=clean.scan.MAX_WORKERS + 1)


class ProtectedPlanTests(unittest.TestCase):
    """High-risk and administrator entries, and running only part of a plan.

    The administrator allowlist is patched to folders under ``tempfile``, and the
    elevated removal is a local stand-in: nothing here asks for a password.
    """

    platform = "macos"
    tearDown = CleanTests.tearDown

    def setUp(self):
        CleanTests.setUp(self)
        # macOS puts tempfile trees under /private/var/folders, which is never
        # removed as root; one test below covers that refusal.
        patch = mock.patch.object(clean, "_NEVER_AS_ADMIN", ())
        patch.start()
        self.addCleanup(patch.stop)

    write = CleanTests.write
    build = CleanTests.build
    run_plan = CleanTests.run_plan
    caches_entry = CleanTests.caches_entry
    trash_dir = CleanTests.trash_dir

    def toolchain(self, **overrides):
        self.write(".nvm/versions/node", 40)
        values = {"risk": "high", "cleanable": False, "defaultSelected": False}
        values.update(overrides)
        return make_entry("developers.nvm", {"macos": ["~/.nvm"], "linux": ["~/.nvm"]}, **values)

    def root_entry(self, entry_id, relative):
        return make_entry(entry_id, {"macos": ["~/" + relative], "linux": ["~/" + relative]},
                          risk="medium", needsPrivilege=True, defaultSelected=False)

    def allow(self, entry_id, kind, folder):
        resolved = os.path.realpath(os.path.join(self.home, folder))
        return mock.patch.dict(clean.privilege.ADMIN_DELETE,
                               {"macos": {entry_id: (kind, (resolved,))}})

    def test_a_high_risk_report_only_entry_needs_the_request_flag(self):
        entry = self.toolchain()
        self.assertEqual(self.build([entry]).payload["items"][0]["code"], "not-cleanable")
        plan = self.build([entry], include_protected=True)
        item = plan.payload["items"][0]
        self.assertEqual((item["status"], item["protected"], item["admin"]), ("ready", True, False))
        self.assertEqual(plan.payload["totals"]["protected"], 1)

    def test_the_flag_does_not_unlock_other_report_only_or_credential_entries(self):
        medium = self.toolchain(risk="medium")
        plan = self.build([medium], include_protected=True)
        self.assertEqual(plan.payload["items"][0]["code"], "not-cleanable")
        self.write(".codex/auth.json", 10)
        secret = make_entry("agents.secret", {"macos": ["~/.codex/auth.json"]}, risk="high",
                            defaultSelected=False, cleanable=False)
        plan = self.build([secret], include_protected=True)
        self.assertEqual(plan.payload["items"][0]["code"], "credentials")

    def test_a_protected_selection_needs_its_confirmation(self):
        plan = self.build([self.toolchain()], include_protected=True)
        for ids in (None, [plan.payload["items"][0]["id"]]):
            with self.assertRaises(clean.PlanError) as raised:
                clean.select_items(plan, ids)
            self.assertEqual(raised.exception.code, "confirm-required")
        confirmed = clean.select_items(plan, None, confirm_protected=True)
        result = self.run_plan(confirmed)
        self.assertEqual(result["totals"]["trashed"], 1)
        self.assertFalse(os.path.exists(os.path.join(self.home, ".nvm")))

    def test_unticked_items_stay_and_are_not_verified_again(self):
        self.write("Library/Caches/app/data.bin", 10)
        self.write("Library/Logs/app.log", 20)
        logs = self.caches_entry("~/Library/Logs", id="system.logs")
        plan = self.build([self.caches_entry(), logs])
        caches_id = plan.payload["items"][0]["id"]
        self.write("Library/Logs/new.log", 5)  # would expire the full plan
        result = self.run_plan(clean.select_items(plan, [caches_id]))
        self.assertEqual([row["status"] for row in result["results"]], ["trashed", "skipped"])
        self.assertEqual(result["results"][1]["code"], "deselected")
        self.assertTrue(os.path.exists(os.path.join(self.home, "Library/Logs/app.log")))
        self.assertEqual(plan.payload["items"][1]["status"], "ready")  # the stored plan is untouched

    def test_a_selection_can_only_narrow_the_plan(self):
        self.write("Library/Caches/app/data.bin", 10)
        plan = self.build([self.caches_entry()])
        for ids in ([], ["7"], ["0", "0"], [0], "0", ["/etc"]):
            with self.assertRaises(clean.PlanError):
                clean.select_items(plan, ids)

    def admin_plan(self, *names):
        for name in names:
            self.write("shared/{0}/file".format(name), 10)
        entry = self.root_entry("system.shared-temp", "shared/" + names[0])
        entry["paths"] = {"macos": ["~/shared/" + name for name in names]}
        with self.allow("system.shared-temp", "child", "shared"):
            return self.build([entry], include_protected=True, uid=os.getuid() + 1)

    def test_another_accounts_item_runs_as_one_administrator_batch(self):
        calls = []

        def remove(targets, **_kwargs):
            calls.append(targets)
            shutil.rmtree(targets[0][1])
            return [True, False]

        with self.allow("system.shared-temp", "child", "shared"):
            plan = self.admin_plan("a", "b")
            self.assertEqual([(i["admin"], i["mode"]) for i in plan.payload["items"]],
                             [(True, "delete")] * 2)
            result = self.run_plan(clean.select_items(plan, None, confirm_protected=True),
                                   admin_delete=remove)
        self.assertEqual(len(calls), 1)
        self.assertEqual([row["status"] for row in result["results"]], ["deleted", "failed"])
        self.assertEqual(result["totals"]["bytes"], 10)
        self.assertTrue(os.path.exists(os.path.join(self.home, "shared/b/file")))

    def test_a_refused_prompt_fails_the_items_and_removes_nothing(self):
        def refuse(targets, **_kwargs):
            raise clean.privilege.PrivilegeError("User canceled.")

        with self.allow("system.shared-temp", "child", "shared"):
            plan = self.admin_plan("a")
            result = self.run_plan(clean.select_items(plan, None, confirm_protected=True),
                                   admin_delete=refuse)
        self.assertEqual(result["results"][0]["status"], "failed")
        self.assertIn("User canceled", result["results"][0]["error"])
        self.assertEqual(result["totals"]["bytes"], 0)

    def test_a_success_report_is_checked_against_the_disk(self):
        with self.allow("system.shared-temp", "child", "shared"):
            plan = self.admin_plan("a")
            result = self.run_plan(clean.select_items(plan, None, confirm_protected=True),
                                   admin_delete=lambda targets, **_kwargs: [True])
        self.assertEqual(result["results"][0]["status"], "failed")

    def test_a_system_folder_is_emptied_and_kept(self):
        self.write("reports/old.crash", 30)
        entry = self.root_entry("system.crash-reports-system", "reports")

        def empty(targets, **_kwargs):
            os.unlink(os.path.join(targets[0][1], "old.crash"))
            return [True]

        with self.allow("system.crash-reports-system", "contents", "reports"):
            plan = self.build([entry], include_protected=True)
            self.assertTrue(plan.payload["items"][0]["admin"])
            self.write("reports/new.crash", 5)  # the system keeps writing; identity only
            result = self.run_plan(clean.select_items(plan, None, confirm_protected=True),
                                   admin_delete=empty)
        self.assertEqual(result["results"][0]["status"], "deleted")
        self.assertTrue(os.path.isdir(os.path.join(self.home, "reports")))

    def test_an_administrator_path_off_the_list_is_refused(self):
        self.write("shared/a/file", 10)
        entry = self.root_entry("system.shared-temp", "shared/a")
        plan = self.build([entry], include_protected=True, uid=os.getuid() + 1)
        self.assertEqual(plan.payload["items"][0]["code"], "admin-unsupported")
        self.assertEqual(plan.payload["totals"]["ready"], 0)

    def test_per_account_folders_are_never_planned_even_for_their_owner(self):
        self.write("shared/a/file", 10)
        entry = self.root_entry("system.shared-temp", "shared/a")
        root = os.path.realpath(os.path.join(self.home, "shared"))
        with mock.patch.object(clean, "_NEVER_AS_ADMIN", (root,)):
            plan = self.build([entry], include_protected=True)
        self.assertEqual(plan.payload["items"][0]["code"], "admin-unsupported")
        self.assertIn("per-account", plan.payload["items"][0]["reason"])

    def test_the_users_own_temporary_item_still_goes_to_the_trash(self):
        self.write("shared/a/file", 10)
        entry = self.root_entry("system.shared-temp", "shared/a")
        with self.allow("system.shared-temp", "child", "shared"):
            plan = self.build([entry], include_protected=True)
        item = plan.payload["items"][0]
        self.assertEqual((item["status"], item["admin"], item["mode"]), ("ready", False, "trash"))
        self.assertTrue(item["protected"])


if __name__ == "__main__":
    unittest.main()
