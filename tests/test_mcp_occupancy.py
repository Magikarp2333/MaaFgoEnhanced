"""Native lease discovery across independent local processes, without controllers."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "agent"))

import project_mcp as api
from battle_editor import run_history
from battle_editor.instance_lock import LeaseError, acquire, occupancy
from battle_editor.native_jobs import Job
from battle_editor.scheduler import Scheduler


HOLDER = """
import sys, tempfile
sys.path.insert(0, "agent")
from battle_editor.instance_lock import acquire
tempfile.tempdir = sys.argv[1]
with acquire(sys.argv[2], sys.argv[3], None):
    print("locked", flush=True)
    sys.stdin.readline()
"""


class OccupancyTests(unittest.TestCase):
    def setUp(self):
        self.temp = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ, HOME=str(self.temp), USERPROFILE=str(self.temp)))
        self.enterContext(patch.object(tempfile, "tempdir", str(self.temp)))
        self.root = self.temp / "test-project"
        self.root.mkdir()
        self.runner = api.NativeRunner(self.root, "simulated", "localhost:12345")
        self.addCleanup(self.runner.close)
        self.backend = api.Backend(self.root, self.runner)
        self.preview = lambda: self.backend.call("preview_job", {"kind": "inventory"})
        self.enterContext(patch("battle_editor.local_runner.controller_for", side_effect=AssertionError("no device")))

    @contextmanager
    def holder(self, project, device, *, temp=None, crash=False):
        cmd = [sys.executable, "-B", "-X", "utf8", "-c", HOLDER, str(temp or self.temp), str(project), device]
        with subprocess.Popen(cmd, cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as owner:
            try:
                self.assertEqual(owner.stdout.readline().strip(), "locked")
                yield
            finally:
                if crash:
                    owner.kill()
                owner.communicate(None if crash else "\n", timeout=10)
                self.assertEqual(owner.returncode == 0, not crash)

    def test_distinct_temp_roots_share_both_leases_and_release_after_crash(self):
        host, sandbox = self.temp / "host", self.temp / "sandbox"
        host.mkdir()
        sandbox.mkdir()
        other = self.temp / "another"
        for first, second, crash in ((host, sandbox, False), (sandbox, host, True)):
            with patch.object(tempfile, "tempdir", str(second)):
                with self.holder(self.root, "127.0.0.1:12345", temp=first, crash=crash):
                    self.assertEqual(self.runner.status()["status"], "external_busy")
                    self.assertFalse(self.preview()["canStart"])
                    for project, device, scope in ((self.root, "other", "project"),
                                                   (other, "localhost:12345", "device")):
                        self.assertEqual(occupancy(project, device, None)["busyScope"], scope)
                        with self.assertRaisesRegex(LeaseError, "external_busy") as refusal:
                            acquire(project, device, None)
                        self.assertEqual(refusal.exception.scope, scope)
                    with acquire(other, "localhost:12346", None):
                        self.assertEqual(occupancy(other, None, None)["busyScope"], "project")
                self.assertEqual(self.runner.status()["status"], "idle")
                with acquire(self.root, "localhost:12345", None):
                    pass

    def test_cannot_fall_back_to_private_temp_when_user_root_is_unavailable(self):
        with patch.object(Path, "home", side_effect=RuntimeError("no home")):
            self.assertEqual(self.runner.status()["status"], "lock_unavailable")
            self.assertFalse(self.preview()["canStart"])
            with self.assertRaisesRegex(LeaseError, "lock_unavailable"):
                acquire(self.root, "localhost:12345", None)
        self.assertFalse((self.temp / "maafgo-native-locks").exists())

    def test_bound_desktop_queue_and_mcp_exclude_each_other_without_attach_flag(self):
        from formation_test_support import repeat_action as repeat
        (self.temp / "enhanced-instances.json").write_text("{}", "utf-8")
        spec = SimpleNamespace(root=self.root, device=self.runner.device, window=None)
        self.enterContext(patch.dict(os.environ, MAAFGO_PROGRESS_DIR=""))
        self.enterContext(patch.object(repeat, "__file__", str(self.root / "agent/custom/repeat.py")))
        self.enterContext(patch("battle_editor.instances.load_instances", return_value=({"one": spec}, 1)))
        self.enterContext(patch.object(repeat.mfaalog, "error"))
        ctx = Mock()
        ctx.get_node_data.return_value = {}
        ctx.get_task_job.return_value.job_id = 701
        ctx.tasker.stopping = False
        action = repeat.AutoBattleRepeatAction()
        arg = SimpleNamespace(node_name=repeat._NODE_REPEAT)
        other = self.temp / "other"
        session = self.enterContext(patch.object(action, "_run_session"))
        for root, device in ((self.root, "another"), (other, "127.0.0.1:12345")):
            with self.holder(root, device):
                self.assertFalse(action.run(ctx, arg).success)
                session.assert_not_called()
        seen = []
        def inspect(*_):
            code = """
import sys, tempfile, json
sys.path.insert(0, "agent")
from battle_editor.instance_lock import occupancy
tempfile.tempdir = sys.argv[1]
print(json.dumps([occupancy(p, d, None).get('busyScope') for p, d in (
    (sys.argv[2], "other"), (sys.argv[3], "127.0.0.1:12345"), (sys.argv[3], "independent"))]))
"""
            seen.append(json.loads(subprocess.check_output(
                [sys.executable, "-B", "-c", code, str(self.temp), str(self.root), str(other)],
                cwd=ROOT, timeout=10, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))))
            raise RuntimeError("interrupted")
        session.side_effect = inspect
        self.assertFalse(action.run(ctx, arg).success)
        self.assertEqual(seen, [["project", "device", None]])
        self.assertEqual(occupancy(self.root, spec.device, None), {})
        session.side_effect = None
        for success in (True, False):
            session.return_value = SimpleNamespace(success=success)
            self.assertEqual(action.run(ctx, arg).success, success)
            self.assertEqual(occupancy(self.root, spec.device, None), {})
        with acquire(self.root, spec.device, None), patch.dict(os.environ, MAAFGO_PROGRESS_DIR=str(self.temp)):
            session.return_value = SimpleNamespace(success=True)
            self.assertTrue(action.run(ctx, arg).success)
        ctx.run_task.assert_not_called()

    def test_second_process_cannot_issue_control_or_start_and_release_is_observable(self):
        self.assertEqual(self.runner.status(), {"status": "idle"})
        old_plan = self.preview()["planId"]
        self.assertFalse((self.temp / "maafgo-native-locks").exists())
        self.assertFalse((self.temp / ".maafgo-native-locks").exists())
        worker = SimpleNamespace(info={"instance": "test"}, call=self.backend.call, close=lambda: None)
        scheduler = Scheduler({"test": "test"}, 1, api.IDENTITY, lambda *_: worker, monitor=False)
        self.addCleanup(scheduler.close)
        with self.holder(self.root, "another"):
            state = self.backend.call("status", {})
            self.assertEqual(state["status"], "external_busy")
            self.assertTrue(state["externalBusy"])
            self.assertEqual(state["busyScope"], "project")
            self.assertNotIn("runId", state)
            self.assertEqual(self.backend.call("capabilities", {})["native"]["status"], "external_busy")
            self.assertEqual(scheduler.call("instances", {})["instances"][0]["status"], "external_busy")
            self.assertEqual(scheduler.call("instances", {})["instances"][0]["busyScope"], "project")
            self.assertTrue(self.backend.call("capabilities", {})["native"]["externalBusy"])
            self.assertTrue(self.backend._busy())
            self.assertEqual(scheduler.call("capabilities", {})["instances"][0]["status"], "external_busy")
            preview = self.preview()
            self.assertFalse(preview["canStart"])
            self.assertNotIn("planId", preview)
            self.assertIn(state["busyReason"], preview["blockers"])
            self.assertEqual(self.backend.call("job_history", {})["runs"], [])
            for action in ("pause", "resume", "stop"):
                with self.assertRaises(ValueError):
                    self.backend.call(action, {})
                with self.assertRaises(ValueError):
                    self.backend.call(action, {"runId": "someone-else"})
            with self.assertRaises(ValueError):
                self.backend.call("start_job", {"planId": old_plan})
            self.assertFalse(self.runner.stop.is_set())
        self.assertEqual(self.runner.status(), {"status": "idle"})
        self.assertTrue(self.preview()["canStart"])
        self.assertEqual(scheduler.call("instances", {})["instances"][0]["status"], "idle")

    def test_distinct_projects_still_share_device_alias_lease(self):
        with self.holder(self.temp / "other", "127.0.0.1:12345"):
            self.assertEqual(self.runner.status()["busyScope"], "device")
            self.assertFalse(self.preview()["canStart"])
            self.assertEqual(occupancy(self.root, None, None), {})
            self.assertEqual(occupancy(self.root, "localhost:12346", None), {})
            with acquire(self.root, "localhost:12346", None):
                self.assertEqual(self.runner.status()["busyScope"], "project")
        with acquire(self.temp / "window", None, 123):
            self.assertEqual(occupancy(self.root, None, 123)["busyScope"], "device")
            self.assertEqual(occupancy(self.root, None, 124), {})

    def test_previous_status_and_history_are_retained_and_do_not_cache_occupancy(self):
        self.runner.info.update(status="completed", runId="earlier", kind="battle", project="local.json",
                                hash="version", requested=1, startedAt=time.time()-10, endedAt=time.time()-2)
        progress = {"completed": 1, "observedAt": time.time()-3}
        run_history.begin(self.runner, Job("battle", {}), self.runner.info)
        run_history.finish(self.root, {**self.runner.info, "progress": progress})
        self.runner.temp = tempfile.TemporaryDirectory()
        (Path(self.runner.temp.name) / "progress.json").write_text(json.dumps(progress), "utf-8")
        with self.holder(self.root, "other"):
            state = self.backend.call("status", {})
            self.assertEqual((state["runId"], state["status"]), ("earlier", "completed"))
            self.assertEqual(state["progress"]["completed"], 1)
            self.assertTrue(state["externalBusy"])
            self.assertFalse(self.preview()["canStart"])
            item = self.backend.call("job_history", {"runId": "earlier"})
            self.assertEqual(item["progress"]["completed"], 1)
            self.assertFalse(self.backend.call("battle_state", {"runId": "earlier"})["available"])
            self.runner.close()
            self.assertNotIn("externalBusy", self.runner.info)
        self.assertNotIn("externalBusy", self.runner.status())
        self.assertEqual(self.runner.status()["runId"], "earlier")
        self.assertTrue(self.preview()["canStart"])

    def test_own_live_thread_and_cleanup_never_probe_their_own_lease(self):
        active, end, cleaning, done = (threading.Event() for _ in range(4))
        def fake_run(plan):
            with self.runner.lock:
                self.runner.info.update(status="running")
            active.set()
            end.wait(5)
            with self.runner.lock:
                self.runner.info.update(status="stopped")
            cleaning.set()
            done.wait(5)

        with patch.object(self.runner, "_run", side_effect=fake_run), \
             patch("battle_editor.local_runner.occupancy", side_effect=AssertionError("self probe")):
            try:
                self.runner.launch(Job("inventory", {}))
                self.assertTrue(active.wait(5))
                self.assertEqual(self.runner.status()["status"], "running")
                self.assertFalse(self.preview()["canStart"])
                end.set()
                self.assertTrue(cleaning.wait(5))
                state = self.runner.status()
                self.assertEqual(state["status"], "stopped")
                self.assertTrue(state["cleanupPending"])
                self.assertFalse(self.preview()["canStart"])
            finally:
                end.set()
                done.set()
                self.runner.thread.join(5)
        self.assertFalse(self.runner.thread.is_alive())
        self.assertNotIn("cleanupPending", self.runner.status())
        self.assertTrue(self.preview()["canStart"])

    def test_unreadable_lock_is_not_reported_as_idle(self):
        with patch.object(Path, "open", side_effect=PermissionError):
            state = self.runner.status()
            self.assertTrue(state["lockUnavailable"])
            self.assertEqual(state["status"], "lock_unavailable")
            self.assertFalse(Job("inventory", {}).preview(self.runner, {})["canStart"])
        self.assertEqual(self.runner.status(), {"status": "idle"})


if __name__ == "__main__":
    unittest.main()
