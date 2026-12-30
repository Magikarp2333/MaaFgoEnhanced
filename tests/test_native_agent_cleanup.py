"""Exercise the owned child lifetime without loading a controller or game client."""
from contextlib import closing
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "agent"))
from battle_editor import local_runner


class AgentLifetimeTests(unittest.TestCase):
    def child(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        package = root / "agent/battle_editor"
        package.mkdir(parents=True)
        shutil.copytree(ROOT / "agent/core", root / "agent/core", ignore=shutil.ignore_patterns("__pycache__"))
        # The packaged Windows interpreter ignores PYTHONPATH.
        for name in ("__init__.py", "local_runner.py", "adb_identity.py", "instance_lock.py", "run_history.py", "storage.py"):
            shutil.copyfile(ROOT / "agent/battle_editor" / name, package / name)
        (root / "agent/main.py").write_text(
            'from pathlib import Path\nimport time, numpy\nPath("ready").touch()\ntime.sleep(30)\n', "utf-8")
        child = local_runner.start_agent(root, Mock(identifier="offline"), root)
        self.addCleanup(child.stdin.close)
        self.addCleanup(child.wait, timeout=5)
        self.addCleanup(child.kill)
        deadline = time.monotonic() + 5
        while not (root / "ready").exists() and time.monotonic() < deadline:
            self.assertIsNone(child.poll())
            time.sleep(.02)
        self.assertTrue((root / "ready").exists())
        return child

    def test_broken_owner_pipe_stops_its_agent_only(self):
        child = self.child()
        child.stdin.close()
        self.assertEqual(child.wait(timeout=5), 1)

    def test_disconnect_exception_cannot_skip_reaping(self):
        child = self.child()
        client = Mock(connected=True)
        client.disconnect.side_effect = RuntimeError("IPC failure")
        with self.assertRaisesRegex(RuntimeError, "IPC failure"):
            local_runner._shutdown_agent(client, child)
        self.assertIsNotNone(child.poll())
        self.assertTrue(child.stdin.closed)

    def test_kill_is_a_last_resort_after_two_timeouts(self):
        child = Mock()
        child.wait.side_effect = [subprocess.TimeoutExpired("agent", 5)] * 2 + [0]
        local_runner._shutdown_agent(None, child)
        child.terminate.assert_called_once_with()
        child.kill.assert_called_once_with()
        self.assertEqual(child.wait.call_count, 3)
        child.stdin.close.assert_called_once_with()


class AgentSessionTests(unittest.TestCase):
    def setUp(self):
        self.runner = Mock(root=ROOT, layer="cn", device="fake")
        self.plan = Mock(action="battle", fusion={})
        self.start = self.enterContext(patch.object(local_runner, "start_agent"))
        for target in ("maa.toolkit.Toolkit", "maa.tasker.Tasker", "maa.resource.Resource",
                       "maa.agent_client.AgentClient"):
            self.enterContext(patch(target))

    def test_queue_checks_native_entries_before_starting_agent(self):
        self.plan.steps = [Mock(host="sleep"), Mock(host=None, entry="missing")]
        with closing(local_runner.AgentSession(ROOT)) as session:
            session.resource.node_list = ["other"]
            with self.assertRaisesRegex(ValueError, "安装中缺少"):
                session.connect(self.runner, self.plan, queued=True)
        self.start.assert_not_called()

    def test_only_queued_jobs_pass_the_project_device(self):
        self.plan.steps = [Mock(host="sleep"), Mock(host=None, entry="task")]
        with closing(local_runner.AgentSession(ROOT)) as session:
            session.resource.node_list = ["task"]
            session.connect(self.runner, self.plan, queued=True)
        self.assertEqual(self.start.call_args.kwargs["project_device"], self.runner.device)

    def test_single_job_rejects_unregistered_action_and_reaps_child(self):
        with closing(local_runner.AgentSession(ROOT)) as session:
            session.client.custom_action_list = ["other"]
            with self.assertRaisesRegex(RuntimeError, "未注册 battle"):
                session.connect(self.runner, self.plan)
        self.assertIsNone(self.start.call_args.kwargs.get("project_device"))
        self.start.return_value.wait.assert_called_once()
        self.start.return_value.stdin.close.assert_called_once()
