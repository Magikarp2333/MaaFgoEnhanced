"""Pinned emulator identities with real local leases and no adb process."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "agent"))
import project_mcp as api
from battle_editor import adb_identity, battle_probe
from battle_editor.instance_lock import acquire, LeaseError
from battle_editor.instances import load_instances

SERIAL = "emulator-5556"
AVD = "Pixel_7-API_36.1"


class AdbIdentityTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ, HOME=str(self.root), USERPROFILE=str(self.root)))
        self.enterContext(patch.object(tempfile, "tempdir", str(self.root)))
        self.runner = api.NativeRunner(self.root, "adb mock", SERIAL, avd=AVD)
        self.addCleanup(self.runner.close)

    def test_manifest_and_cli_validate_the_binding(self):
        folder = self.root / "agent"
        folder.mkdir()
        for name in ("main.py", "project_mcp.py"):
            (folder / name).touch()
        self.profile = self.root / "instances.json"

        def load(**row):
            data = {"instances": [dict(alias="vm", root=".", **row)]}
            self.profile.write_text(json.dumps(data), "utf8")
            return load_instances(self.profile)[0]["vm"]

        target = dict(adb=sys.executable, device=SERIAL)
        legacy = load(**target)
        self.assertIsNone(legacy.avd)
        self.assertFalse(legacy.autoReconnect)
        self.assertNotIn("--avd", legacy.argv())
        spec = load(**target, autoReconnect=True, avd=AVD)
        self.assertTrue(spec.autoReconnect)
        self.assertEqual(spec.argv()[-2:], ["--avd", AVD])
        self.assertNotIn("autoReconnect", spec.argv())
        cmd = [sys.executable, "-B", str(ROOT / "agent/project_mcp.py"), *spec.argv(), "--print-config", "json"]
        output = subprocess.check_output(cmd, cwd=self.root, timeout=10)
        self.assertEqual(json.loads(output)["mcpServers"]["maafgo_enhanced"]["args"][-2:], ["--avd", AVD])
        self.assertTrue(load(adb=sys.executable, device="localhost:5565", autoReconnect=True).autoReconnect)
        for row in ({"autoReconnect": False}, {"avd": AVD}, dict(target, autoReconnect=1),
                    dict(target, autoReconnect=None), dict(target, autoReconnect="true"),
                    dict(target, avd=AVD, device="127.0.0.1:5556"),
                    dict(target, avd=AVD, device="emulator-5556x")):
            with self.subTest(row=row), self.assertRaises(ValueError):
                load(**row)
        for avd in (None, False, "", "a"*129, "a b", "../a", "a\nb", "a\x00", "--test", "."):
            with self.subTest(avd=avd), self.assertRaises(ValueError):
                load(**target, avd=avd)

    def test_query_accepts_one_name_only_and_never_chooses_a_device(self):
        with patch.object(adb_identity.subprocess, "run") as run:
            for output in (AVD+"\r\nOK\r\n", AVD+"\n"):
                run.return_value = subprocess.CompletedProcess([], 0, output, "")
                self.assertEqual(adb_identity.adb_avd_name("adb mock", SERIAL), AVD)
                self.assertEqual(run.call_args.args[0], ["adb mock", "-s", SERIAL, "emu", "avd", "name"])
                self.assertEqual(run.call_args.kwargs["stdin"], subprocess.DEVNULL)
            for code, output in ((1, AVD), (0, ""), (0, "OK"), (0, "KO: device missing"),
                                 (0, AVD+"\nother\nOK"), (0, AVD+" \nOK")):
                run.return_value = subprocess.CompletedProcess([], code, output, "")
                with self.subTest(output=output), self.assertRaises(ValueError):
                    adb_identity.adb_avd_name("adb mock", SERIAL)
            for error in (OSError(), subprocess.TimeoutExpired("adb", 1), UnicodeError()):
                run.side_effect = error
                with self.assertRaises(ValueError):
                    adb_identity.adb_avd_name("adb mock", SERIAL)

    def test_launch_and_capture_refuse_wrong_device_inside_lease(self):
        backend = api.Backend(self.root, self.runner)
        self.addCleanup(backend.desktop.closed.set)

        def swapped(adb, device):
            self.assertEqual((adb, device), ("adb mock", SERIAL))
            with self.assertRaises(LeaseError):
                acquire(self.root / "another", device, None)
            return AVD.lower()

        with (patch.object(adb_identity, "adb_avd_name", side_effect=swapped) as check,
              patch.object(battle_probe, "_probe") as probe, patch.object(self.runner, "_run") as task):
            self.assertEqual(backend.call("capabilities", {})["native"]["avd"], AVD)
            preview = backend.call("preview_job", {"kind": "inventory"})
            check.assert_not_called()
            with self.assertRaisesRegex(ValueError, "AVD"):
                backend.call("start_job", {"planId": preview["planId"]})
            with self.assertRaisesRegex(ValueError, "AVD"):
                backend.call("capture_battle", {})
            self.assertEqual(check.call_count, 2)
            self.assertEqual(self.runner.status(), {"status": "idle"})
            probe.assert_not_called()
            task.assert_not_called()
            with acquire(self.root, SERIAL, None):
                pass

    def test_queue_rechecks_before_opening_controller_and_old_bindings_skip_probe(self):
        with (patch.object(adb_identity, "adb_avd_name", side_effect=[AVD, "Swapped"]) as check,
              patch("battle_editor.local_runner.controller_for") as controller):
            with acquire(self.root, SERIAL, None):
                self.runner.checked_controller()
                with self.assertRaisesRegex(ValueError, "AVD"):
                    self.runner.checked_controller()
            controller.assert_called_once()
            legacy = api.NativeRunner(self.root, "unused", SERIAL)
            with patch.object(battle_probe, "_probe", return_value={"frame": 1}):
                self.assertEqual(battle_probe.capture_battle(legacy), {"frame": 1})
            self.assertEqual(check.call_count, 2)
