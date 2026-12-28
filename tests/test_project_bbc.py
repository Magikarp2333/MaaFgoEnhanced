"""Native BBC isolation with fake ports, process handles and emulators only."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/"agent"), str(ROOT/"agent/custom")]
from battle_editor import project_bbc as bbc
from battle_editor.instance_lock import acquire, LeaseError
import bbc_connection_manager as connections


class BbcIsolationTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home),
                                     MAAFGO_PROJECT_DEVICE="localhost:16384"))
        self.enterContext(patch.object(tempfile, "tempdir", str(self.home)))
        self.root = self.home / "first"
        self.other = self.home / "second"
        self.device = "127.0.0.1:16384"
        for base in (self.root, self.other):
            exe = base / bbc.EXE
            exe.parent.mkdir(parents=True)
            exe.touch()
        self.guard = bbc.ProjectBbc(self.root, self.device)
        self.proc = Mock(pid=41)
        self.proc.create_time.return_value = 42.01
        self.proc.exe.return_value = str(self.guard.exe)
        self.proc.is_running.return_value = True
        self.child = Mock(pid=41)
        self.child.poll.return_value = None
        self.enterContext(patch("psutil.Process", return_value=self.proc))
        self.scan = self.enterContext(patch("psutil.process_iter", side_effect=AssertionError("global scan")))
        self.enterContext(patch.object(connections, "mfaalog"))

    def test_preflight_and_device_pinning(self):
        self.assertFalse(bbc.bbc_blockers(self.root, "localhost:16384"))
        for serial in (None, "auto", "emulator-5554", "127.0.0.1:0", "localhost:65536", "127.0.0.1:11 & x"):
            self.assertTrue(bbc.bbc_blockers(self.root, serial))
        self.assertTrue(bbc.bbc_blockers(self.home / "not-installed", self.device))
        self.assertTrue(self.guard.matches(self.status(self.device)))
        self.assertFalse(self.guard.matches(self.status("127.0.0.1:16416")))
        self.assertFalse(self.guard.matches(self.status(self.device, True)))
        self.assertFalse(self.guard.matches({"connected": True, "running": False, "device_info": 42}))
        self.assertFalse(self.guard.matches({"available": True}))

    @staticmethod
    def status(device, busy=False):
        return {"connected": True, "running": busy, "device_info": {"emulator_params": {"ip": device}}}

    def test_other_native_instance_remains_available(self):
        with bbc.bbc_lease():
            with self.assertRaises(LeaseError), bbc.bbc_lease():
                pass
            with acquire(self.other, "127.0.0.1:16416", None):
                pass
        with bbc.bbc_lease():
            pass

    def test_lease_shared_between_processes_with_different_temps(self):
        code = """
import sys, tempfile
sys.path.insert(0,'agent')
tempfile.tempdir = sys.argv[1]
from battle_editor.project_bbc import bbc_lease
from battle_editor.instance_lock import LeaseError
try:
    with bbc_lease():
        print('available')
except LeaseError as exc:
    print(exc.code)
"""
        def attempt():
            return subprocess.check_output([sys.executable, "-B", "-c", code, str(self.other)],
                                           cwd=ROOT, text=True, timeout=10,
                                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).strip()
        with bbc.bbc_lease():
            self.assertEqual(attempt(), "external_busy")
        self.assertEqual(attempt(), "available")

    def test_only_registered_installation_device_and_birth_match(self):
        self.assertTrue(self.guard.stop())
        self.proc.terminate.assert_not_called()
        self.guard.register(self.child)
        with self.assertRaises(ValueError):
            bbc.ProjectBbc(self.root, "localhost:16416").stop()
        self.proc.exe.return_value = str(self.other/bbc.EXE)
        with self.assertRaises(ValueError):
            self.guard.stop()
        self.proc.exe.return_value = str(self.guard.exe)
        self.proc.create_time.return_value = 99
        with self.assertRaises(ValueError):
            self.guard.stop()
        self.proc.terminate.assert_not_called()
        self.proc.create_time.return_value = 42.01
        self.assertTrue(self.guard.stop())
        self.proc.terminate.assert_called_once_with()
        self.scan.assert_not_called()

    def test_tcp_peer_must_be_owned(self):
        self.guard.register(self.child)
        sock = Mock()
        sock.getpeername.return_value = bbc.COMMAND
        sock.getsockname.return_value = ("127.0.0.1", 54321)
        self.proc.net_connections.return_value = []
        with self.assertRaises(ValueError):
            self.guard.check_peer(sock)
        self.proc.net_connections.return_value = [SimpleNamespace(
            status="ESTABLISHED", laddr=bbc.COMMAND, raddr=sock.getsockname())]
        self.guard.check_peer(sock)

    def test_busy_callback_port_does_not_kill_owner(self):
        with patch.object(connections.socket, "socket") as socket, \
             patch.object(connections.subprocess, "run") as run, \
             patch("battle_editor.project_bbc.managed_project", return_value=self.guard):
            socket.return_value.bind.side_effect = OSError("port in use")
            with self.assertRaises(RuntimeError):
                connections.BbcConnectionManager()
            socket.return_value.close.assert_called_once()
            run.assert_not_called()
        self.proc.kill.assert_not_called()
        self.proc.terminate.assert_not_called()

    def test_busy_command_port_refuses_launch(self):
        with patch.object(bbc.socket, "socket") as socket, patch.object(connections.subprocess, "Popen") as launch:
            socket.return_value.__enter__.return_value.bind.side_effect = OSError("port in use")
            manager = object.__new__(connections.BbcConnectionManager)
            manager.project = self.guard
            with self.assertRaises(OSError):
                manager._launch_bbc()
            launch.assert_not_called()
            self.scan.assert_not_called()

    def test_forced_adb_and_final_verification(self):
        manager = object.__new__(connections.BbcConnectionManager)
        manager.project = self.guard
        manager.send_command = Mock(side_effect=[{"success": True}, self.status("127.0.0.1:16416")])
        with patch.object(connections.time, "sleep"):
            self.assertFalse(manager.connect_emulator("auto", {"mode": "auto"}))
        self.assertEqual(manager.send_command.call_args_list[0].args, ("connect_adb", {"ip": self.device}))
        manager.send_command.assert_called_with("get_connection", {}, timeout=5)

    def test_battle_command_requires_fresh_device_match(self):
        manager = object.__new__(connections.BbcConnectionManager)
        manager.project = self.guard
        manager.send_command = Mock(return_value=self.status("127.0.0.1:16416"))
        for command in ("load_config", "start_battle", "stop_battle", "connect_mumu", "connect_ld", "connect_adb"):
            result = connections.BbcConnectionManager.send_command(manager, command, {})
            self.assertFalse(result["success"])
        self.assertEqual(manager.send_command.call_count, 3)
