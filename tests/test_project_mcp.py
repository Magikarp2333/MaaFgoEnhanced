"""Project server tests never connect to a controller."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "agent"))
from project_mcp import Backend, NativeRunner
from battle_editor.local_runner import build_override, controller_for
from battle_editor.bbc_import import import_bbc_document


class ProjectServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        raw = json.loads((ROOT / "tests/fixtures/bbc/爱尔奎特_光狐_光狐.json").read_text("utf-8-sig"))
        cls.doc = import_bbc_document(ROOT, raw)["data"]
        cls.catalog = Backend(ROOT, None).catalog

    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.server = Backend(self.root, NativeRunner(self.root))
        self.server._catalog = self.catalog

    def test_project_create_read_conflict_offline_and_permissions(self):
        args = {"name": "测试", "data": self.doc}
        saved = self.server.call("create_project", args)
        self.assertTrue(saved["hash"])
        with self.assertRaisesRegex(ValueError, "版本"):
            self.server.call("start", {"name": "测试", "hash": "stale"})
        with self.assertRaisesRegex(ValueError, "ADB"):
            self.server.call("start", {"name": "测试", "hash": saved["hash"]})
        config = self.root / "config/Tactics/projects/测试.json"
        config.parent.mkdir(parents=True)
        config.write_text(json.dumps({"sha256": saved["hash"], "flames": {"123": 13}}))
        read = self.server.call("read_project", {"name": "测试"})
        self.assertEqual(read["localPolicy"]["flames"], {123: 13})
        self.assertNotIn("localPolicy", read["data"])
        self.assertEqual(self.server.call("status", {}), {"status": "idle"})

    def test_bad_requests_do_not_create_files_or_trigger_runs(self):
        def invoke(tool, args):
            request = {"jsonrpc": "2.0", "id": 10, "method": "tools/call", "params": {"name": tool, "arguments": args}}
            return self.server.dispatch(request)["result"]["isError"]
        for tool, args in (("create_project", {"name": "../escape", "data": self.doc}),
                           ("start", {"name": "x", "hash": "h", "count": True}),
                           ("start", {"name": "x", "hash": "h", "seals": 3}),
                           ("start", {"name": "x", "hash": "h", "device": "other"}),
                           ("post_task", {"command": "x"})):
            self.assertTrue(invoke(tool, args))
        self.assertFalse(invoke("catalog", {"query": "光"}))
        self.assertIsNone(self.server.dispatch({"jsonrpc": "2.0", "method": "notifications/initialized"}))
        self.assertEqual(self.server.dispatch({"jsonrpc": "2.0", "id": [], "method": "ping"})["error"]["code"], -32600)

    def test_native_and_bounds(self):
        for auto in (True, False):
            entry, override = build_override(ROOT, "甲", 999, auto, True)
            self.assertEqual(override[entry]["attach"]["battle_count"], 999)
            self.assertEqual(override[entry]["action"]["param"]["custom_action"], "auto_battle_repeat")
            self.assertEqual(override["Chaldea助战action"]["attach"]["chaldea_import_source"], "甲.json")
        for count in (0, True, 1000):
            with self.assertRaises(ValueError):
                build_override(ROOT, "甲", count, False, False)

    def test_bond_forecast_imported_bbc_and_saved_project_are_identical(self):
        server = Backend(ROOT, None)
        server._catalog = self.catalog
        server.storage = self.server.storage
        saved = server.storage.save_battle("预估", self.doc, create=True)
        options = {"bondBase": 4748, "runs": 10, "teaRuns": 2, "useInventory": False}
        preview = server.call("bond_forecast", {"data": self.doc, "options": options})
        self.assertEqual(preview["summary"]["gross"], 2 * 6770 * 12)
        response = server.dispatch({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                    "params": {"name": "bond_forecast", "arguments": {
                                        "name": "预估", "options": options}}})["result"]
        self.assertFalse(response["isError"])
        self.assertEqual(json.loads(response["content"][0]["text"]), preview)
        self.assertEqual(server.storage.read_battle("预估")["hash"], saved["hash"])
        for invalid in ({}, {"name": "预估", "data": self.doc}):
            with self.assertRaises(ValueError):
                server.call("bond_forecast", {**invalid, "options": options})

    def test_separate_capture_and_input_do_not_guess_an_instance(self):
        from maa.define import MaaAdbScreencapMethodEnum as Screen, MaaAdbInputMethodEnum as Input
        target = Mock(address="device1", screencap_methods=64, input_methods=1, config={"instance": 1})
        with patch("maa.toolkit.Toolkit.find_adb_devices", return_value=[target]) as find, \
             patch("maa.controller.AdbController") as ctrl:
            controller_for("adb", "device1", "EmulatorExtras", "AdbShell")
            ctrl.assert_called_once_with("adb", "device1", Screen.EmulatorExtras, Input.AdbShell, target.config)
            for addr, method in (("device2", "AdbShell"), ("device1", "EmulatorExtras")):
                with self.assertRaises(ValueError):
                    controller_for("adb", addr, "EmulatorExtras", method)
            find.return_value = [target, target]
            with self.assertRaises(ValueError):
                controller_for("adb", "device1", "EmulatorExtras", "AdbShell")
            self.assertEqual(ctrl.call_count, 1)

    def test_mac_window_is_local_and_mutually_exclusive(self):
        with patch("maa.controller.MacOSController") as mac, patch("sys.platform", "darwin"):
            controller_for(None, None, window=17)
            mac.assert_called_once_with(17)
            with self.assertRaises(ValueError):
                controller_for("adb", "other", window=17)

    def test_pause_and_stop_do_not_change_terminal_status(self):
        runner = self.server.runner
        runner.thread = Mock()
        runner.temp = TemporaryDirectory(dir=self.root)
        self.addCleanup(runner.temp.cleanup)
        pause = Path(runner.temp.name) / "pause"
        runner.info["status"] = "running"
        runner.control("pause")
        self.assertTrue(pause.is_file())
        runner.control("resume")
        self.assertFalse(pause.exists())
        runner.control("pause")
        self.assertEqual(runner.control("stop")["status"], "stopping")
        self.assertTrue(runner.stop.is_set())
        self.assertFalse(pause.exists())
        runner.info.update(status="failed")
        self.assertEqual(runner.control("stop")["status"], "failed")
