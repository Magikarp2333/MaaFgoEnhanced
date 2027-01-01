"""Exercise the updater handshake with real, isolated project and device locks."""
from contextlib import ExitStack
from io import StringIO
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, call, patch

from console import desktop_update as updater


class UpdateTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(updater, "ROOT", self.root))
        self.enterContext(patch.object(Path, "home", return_value=self.root))
        self.enterContext(patch.object(updater, "installation_data_root", return_value=self.root))
        self.enterContext(patch.object(tempfile, "gettempdir", return_value=str(self.root)))
        self.profiles = []
        for name, device in (("first", "adb-1"), ("second", "localhost:5555")):
            (self.root / name).mkdir()
            self.profiles.append({"projectRoot": str(self.root / name), "device": device})
        self.parent = Mock(pid=101)
        self.parent.is_running.return_value = True
        self.psutil = Mock(NoSuchProcess=ProcessLookupError)
        self.psutil.Process.return_value = self.parent
        self.psutil.wait_procs.return_value = ([self.parent], [])
        self.enterContext(patch.dict(sys.modules, psutil=self.psutil))
        self.emit = self.enterContext(patch.object(updater, "emit"))
        self.apply = Mock()

    def request(self, workers=()):
        return json.dumps({"command": "install", "profiles": self.profiles, "workers": workers}) + "\n"

    def authorize(self, commands):
        return updater.authorize(StringIO(commands), self.parent, self.apply)

    def assert_released(self):
        with ExitStack() as locks:
            updater.reserve(locks, self.profiles)

    def test_busy_external_device_then_cancel(self):
        with updater.leases.acquire(self.root, "127.0.0.1:5555", None):
            self.assertFalse(self.authorize(self.request() + '{"command":"cancel"}\n'))
            self.emit.assert_called_once_with("busy")
            self.psutil.wait_procs.assert_not_called()
            self.apply.assert_not_called()
        self.assert_released()

    def test_other_shared_instance_blocks_update(self):
        hidden = self.root / "Instances" / "third"
        hidden.mkdir(parents=True)
        (hidden / ".shared-runtime").touch()
        with updater.leases.acquire(hidden, "third", None):
            self.assertFalse(self.authorize(self.request()))
            self.emit.assert_called_once_with("busy")
        self.apply.assert_not_called()
        self.assert_released()

    def test_retain_explicit_instance_selection(self):
        self.parent.cmdline.return_value = ["console", "--other", "--workshop", "--instances", "custom.json"]
        self.parent.cwd.return_value = str(self.root)
        self.assertEqual(updater.launch_args(self.parent),
                         ["--workshop", "--instances", str(self.root / "custom.json")])

    def test_detached_windows_runtime_includes_only_update_dependencies(self):
        install = self.root / "installed"
        source = install / "python"
        site = "Lib/site-packages/"
        expected = ["python.exe", "python312._pth", "python312.zip",
                    site + "psutil/__init__.py", site + "cryptography/hazmat/bindings/_rust.pyd",
                    site + "_cffi_backend.cp312-win_arm64.pyd", site + "cffi/__init__.py",
                    site + "pycparser/__init__.py", site + "typing_extensions.py"]
        for name in [*expected, site + "maa/bin/MaaFramework.dll"]:
            path = source / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"test")
        with patch.object(updater, "ROOT", install):
            runtime = updater.windows_runtime().parent
        self.assertFalse(runtime.is_relative_to(install))
        self.assertEqual({p.relative_to(runtime).as_posix() for p in runtime.rglob("*") if p.is_file()},
                         set(expected))

    def test_failed_signature_does_not_prepare_or_execute_an_installer(self):
        with patch.object(updater.update_feed, "download", side_effect=updater.update_feed.UpdateError("签名验证失败")), \
                patch.object(updater.update_install, "prepare") as stage:
            with self.assertRaisesRegex(updater.update_feed.UpdateError, "签名验证失败"):
                updater.stage_and_install({}, self.parent, lambda: self.fail("should not exit"))
        stage.assert_not_called()
        self.emit.assert_not_called()

    def test_retry_after_external_task_finishes(self):
        marker = updater.leases.desktop_markers(self.root / "second", "localhost:5555", None)[0]
        marker.parent.mkdir()
        marker.touch()

        def notify(event):
            if event == "busy":
                marker.unlink()

        self.emit.side_effect = notify
        self.assertTrue(self.authorize(self.request() * 2 + "exit\n"))
        self.assertEqual(self.emit.call_args_list, [call("busy"), call("armed")])
        self.apply.assert_called_once_with()
        self.assert_released()

    def test_unavailable_lock_blocks_install(self):
        (self.root / ".maafgo-native-locks").touch()
        with self.assertRaisesRegex(ValueError, "锁状态"):
            self.authorize(self.request() + "exit\n")
        self.emit.assert_not_called()
        self.apply.assert_not_called()

    def test_empty_or_duplicate_profiles_block_install(self):
        original = self.profiles
        for profiles in ([], [original[0], original[0]]):
            with self.subTest(profiles=profiles):
                self.profiles = profiles
                with self.assertRaises(ValueError):
                    self.authorize(self.request() + "exit\n")
                self.emit.assert_not_called()
                self.apply.assert_not_called()
        self.profiles = original
        self.assert_released()

    def test_cancel_or_eof_after_armed(self):
        for response in ("cancel\n", ""):
            with self.subTest(response=response):
                self.assertFalse(self.authorize(self.request() + response))
                self.emit.assert_called_with("armed")
                self.psutil.wait_procs.assert_not_called()
                self.apply.assert_not_called()
                self.assert_released()

    def test_parent_disappears_before_confirmation(self):
        self.parent.is_running.side_effect = [True, False]
        self.assertFalse(self.authorize(self.request() + "exit\n"))
        self.emit.assert_not_called()
        self.apply.assert_not_called()
        self.assert_released()

    def test_worker_exit_timeout(self):
        worker = Mock()
        worker.ppid.return_value = self.parent.pid
        self.psutil.Process.return_value = worker
        self.psutil.wait_procs.return_value = ([self.parent], [worker])
        with self.assertRaisesRegex(ValueError, "未退出"):
            self.authorize(self.request([102]) + "exit\n")
        self.psutil.wait_procs.assert_called_once_with([self.parent, worker], timeout=60)
        worker.terminate.assert_not_called()
        worker.kill.assert_not_called()
        self.apply.assert_not_called()
        self.assert_released()

    def test_hold_all_leases_while_waiting_and_replacing(self):
        worker, other = Mock(), Mock()
        worker.ppid.return_value = self.parent.pid
        other.ppid.return_value = 999
        self.psutil.Process.side_effect = [worker, other, ProcessLookupError()]

        def check_locked():
            for profile in self.profiles:
                with self.assertRaises(updater.leases.LeaseError):
                    with updater.leases.acquire(profile["projectRoot"], "unused", None):
                        self.fail("project was unlocked")
                with self.assertRaises(updater.leases.LeaseError):
                    with updater.leases.acquire(self.root, profile["device"], None):
                        self.fail("device was unlocked")

        def wait(processes, timeout):
            self.emit.assert_called_once_with("armed")
            self.apply.assert_not_called()
            check_locked()
            return processes, []

        self.psutil.wait_procs.side_effect = wait
        self.apply.side_effect = check_locked
        self.assertTrue(self.authorize(self.request([102, 103, 104]) + "exit\n"))
        self.psutil.wait_procs.assert_called_once_with([self.parent, worker], timeout=60)
        self.apply.assert_called_once_with()
        self.assert_released()

    def test_release_must_still_match_before_download(self):
        exe = self.root / "console.exe"
        exe.touch()
        self.parent.exe.return_value = str(exe)
        restart = self.enterContext(patch.object(updater, "restart"))
        self.enterContext(patch.object(updater, "executable", return_value=exe))
        latest = self.enterContext(patch.object(updater.update_feed, "latest"))
        download = self.enterContext(patch.object(updater.update_feed, "download"))
        for release in (None, {"sha256": "a" * 64}):
            with self.subTest(release=release):
                latest.return_value = release
                with self.assertRaisesRegex(ValueError, "重新检查"):
                    updater.install({}, "stable", "b" * 64, self.parent.pid)
                latest.assert_called_with({}, "stable")
                download.assert_not_called()
                restart.assert_not_called()


if __name__ == "__main__":
    unittest.main()
