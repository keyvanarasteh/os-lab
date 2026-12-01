"""Emptying the Trash and the opt-in disk guard agent, with fake processes only."""
import os
import sys
import tempfile
import unittest
from collections import namedtuple

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cleanup_lab import guard_agent, trash  # noqa: E402

Done = namedtuple("Done", "returncode stdout stderr")


class TrashTests(unittest.TestCase):
    def test_macos_counts_then_empties_through_finder_with_fixed_argv(self):
        calls = []

        def run(argv, **_kwargs):
            calls.append(argv)
            return Done(0, "4\n", "")

        plan = trash.preview(platform="macos", run=run)
        self.assertEqual(plan.count, 4)
        self.assertEqual(calls, [list(trash.COUNT_ARGV)])
        record = trash.execute(plan, env={"HOME": "/"}, run=run)
        self.assertEqual((record["status"], calls[-1]), ("completed", list(trash.EMPTY_ARGV)))

    def test_a_refused_automation_permission_is_explained(self):
        run = lambda *_a, **_k: Done(1, "", "execution error: Not authorised (-1743)")
        with self.assertRaises(trash.TrashError) as caught:
            trash.preview(platform="macos", run=run)
        self.assertIn("Automation", str(caught.exception))

    def test_linux_removes_only_what_is_inside_the_trash(self):
        with tempfile.TemporaryDirectory() as home:
            env = {"HOME": home}
            files = os.path.join(home, ".local", "share", "Trash", "files")
            os.makedirs(os.path.join(files, "folder"))
            keep = os.path.join(home, "keep")
            open(keep, "w").close()
            os.symlink(keep, os.path.join(files, "link"))
            plan = trash.preview(env=env, platform="linux")
            self.assertEqual(plan.count, 2)
            self.assertEqual(trash.execute(plan, env=env)["status"], "completed")
            self.assertEqual(os.listdir(files), [])
            self.assertTrue(os.path.exists(keep))


class GuardAgentTests(unittest.TestCase):
    ALERT = {"showApp": True, "alert": {"level": "critical", "volume": "/", "freeBytes": 1}}

    def tick(self, home, running, reading=None, now=10_000.0):
        calls = []

        def run(argv, **_kwargs):
            calls.append(argv[0])
            return Done(0 if argv[0] == "pgrep" and running else 1, "", "")

        original = guard_agent.notify.send_message
        guard_agent.notify.send_message = lambda *a, **k: None
        try:
            state = guard_agent.check(env={"HOME": home, "OSLAB_CLEANUP_STATE": home}, platform="macos", run=run,
                                      alert_fn=lambda: reading or self.ALERT, clock=lambda: now)
        finally:
            guard_agent.notify.send_message = original
        return state, calls

    def test_it_opens_the_closed_app_once_per_cooldown(self):
        with tempfile.TemporaryDirectory() as home:
            self.assertEqual(self.tick(home, running=False), ("opened", ["pgrep", "open"]))
            self.assertEqual(self.tick(home, running=False)[0], "cooldown")
            later = 10_000.0 + guard_agent.REOPEN_SECONDS + 1
            self.assertEqual(self.tick(home, running=False, now=later)[0], "opened")

    def test_it_stays_quiet_when_healthy_off_or_already_running(self):
        with tempfile.TemporaryDirectory() as home:
            self.assertEqual(self.tick(home, False, {"showApp": True, "alert": None}), ("healthy", []))
            self.assertEqual(self.tick(home, False, dict(self.ALERT, showApp=False)), ("healthy", []))
            self.assertEqual(self.tick(home, True), ("app-running", ["pgrep"]))


if __name__ == "__main__":
    unittest.main()
