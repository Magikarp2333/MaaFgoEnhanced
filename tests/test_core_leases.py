"""Exercise native lease boundaries using only synthetic project and device keys."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from agent.core import leases


ROOT = Path(__file__).resolve().parents[1]


class CoreLeaseTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home)))
        self.enterContext(patch.object(tempfile, "tempdir", str(self.home)))
        self.project = self.home / "first"

    def test_native_and_offline_imports_share_reentry_and_thread_ownership(self):
        # Fresh interpreters exercise both import orders without altering the test runner's path.
        code = """
from concurrent.futures import ThreadPoolExecutor
from importlib import import_module
from pathlib import Path
import sys, tempfile
sys.path[:0] = [sys.argv[1], str(Path(sys.argv[1]) / "agent")]
original = sys.path.copy()
first, second = (import_module(name) for name in sys.argv[2:])
assert not any("battle_editor" in name.split(".") or name == "maa" for name in sys.modules)
assert sys.path == original
legacy = import_module("battle_editor.instance_lock")
assert first.LeaseError is second.LeaseError is legacy.LeaseError
tempfile.tempdir = str(Path.home())
project, other = Path.home() / "first", Path.home() / "other"
def refused(acquire, root, device):
    try:
        with acquire(root, device, None):
            raise AssertionError("lease was granted")
    except first.LeaseError as exc:
        return exc.code, exc.scope
with first.acquire(project, "localhost:1234", None):
    assert refused(second.acquire, project, "other") == ("nested_lock", "project")
    assert refused(legacy.acquire, other, "127.0.0.1:1234") == ("nested_lock", "device")
    with ThreadPoolExecutor(max_workers=1) as pool:
        assert pool.submit(refused, second.acquire, other, "[::1]:1234").result() == ("local_busy", "device")
    with legacy.acquire(other, "127.0.0.1:1235", None):
        pass
with second.acquire(project, "[::1]:1234", None):
    assert refused(first.acquire, project, "other") == ("nested_lock", "project")
"""
        names = ("agent.core.leases", "core.leases")
        for order in (names, names[::-1]):
            with self.subTest(first=order[0]):
                result = subprocess.run([sys.executable, "-I", "-S", "-B", "-X", "utf8", "-c", code,
                                         str(ROOT), *order], cwd=self.home, capture_output=True, timeout=20)
                self.assertEqual(result.returncode, 0, result.stderr.decode("utf8", errors="replace"))

    def test_desktop_reservations_must_pair_and_still_obtain_both_leases(self):
        binding = self.project, "localhost:1234", None
        self.assertEqual(leases.occupancy(*binding), {})
        project, device = leases.desktop_markers(*binding)
        self.assertFalse(project.parent.exists())
        project.parent.mkdir()
        project.write_bytes(b"owner-a")
        device.write_bytes(b"owner-b")
        with self.assertRaisesRegex(leases.LeaseError, "external_busy"):
            leases.acquire(*binding, desktop_task=True)
        device.write_bytes(b"owner-a")
        with self.assertRaisesRegex(leases.LeaseError, "external_busy"):
            leases.acquire(*binding)
        with leases.acquire(*binding, desktop_task=True):
            with self.assertRaisesRegex(leases.LeaseError, "nested_lock"):
                leases.acquire(self.home / "other", "127.0.0.1:1234", None)
        self.assertTrue(leases.occupancy(*binding)["externalBusy"])

    def test_window_and_adb_keys_are_disjoint(self):
        from agent.battle_editor import instance_lock
        self.assertIs(instance_lock.acquire, leases.acquire)
        with instance_lock.acquire(self.project, None, 1234):
            with leases.acquire(self.home / "other", "1234", None):
                with self.assertRaisesRegex(leases.LeaseError, "nested_lock") as rejection:
                    instance_lock.acquire(self.home / "third", None, 1234)
                self.assertEqual(rejection.exception.scope, "device")
