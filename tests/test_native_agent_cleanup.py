"""Exercise the owned child lifetime without loading a controller or game client."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "agent"))
from battle_editor.local_runner import _shutdown_agent, start_agent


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
        child = start_agent(root, Mock(identifier="offline"), root)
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
            _shutdown_agent(client, child)
        self.assertIsNotNone(child.poll())
        self.assertTrue(child.stdin.closed)

    def test_kill_is_a_last_resort_after_two_timeouts(self):
        child = Mock()
        child.wait.side_effect = [subprocess.TimeoutExpired("agent", 5)] * 2 + [0]
        _shutdown_agent(None, child)
        child.terminate.assert_called_once_with()
        child.kill.assert_called_once_with()
        self.assertEqual(child.wait.call_count, 3)
        child.stdin.close.assert_called_once_with()
