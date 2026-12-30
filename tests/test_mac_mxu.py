"""Source-build invariants. No GUI, account or connected device required."""
import json
import os
from pathlib import Path
import tempfile
import unittest

from desktop.mac import build
from tools.mxu_runtime import configure_agent


class SharedMXUTests(unittest.TestCase):
    def test_shared_agent_entry(self):
        for platform, expected in (("win32", "./python/python.exe"),
                                   ("darwin", "./python/bin/python3"), ("linux", "python3")):
            interface = {"agent": {"timeout": 90}}
            configure_agent(interface, platform)
            self.assertEqual(interface["agent"], {"child_exec": expected,
                                                  "child_args": ["-u", "./agent/main.py"], "timeout": 90})

    def test_safe_instances(self):
        source = json.loads((build.ROOT / "assets/interface.json").read_text(encoding="utf-8"))
        config = build.initial_profile(source, [(2, 5565), (3, 5575)])
        self.assertTrue(config["presetInitialized"])
        self.assertFalse(config["settings"]["autoRunOnLaunch"])
        self.assertFalse(config["settings"]["webServerEnabled"])
        self.assertFalse(config["settings"]["mirrorChyan"]["autoUpdateEnabled"])
        self.assertEqual(config["lastActiveInstanceId"], "avo2")
        self.assertEqual(len(config["instances"]), 2)
        for instance, port in zip(config["instances"], [5565, 5575]):
            self.assertEqual(instance["savedDevice"]["adbDeviceAddress"], f"127.0.0.1:{port}")
            self.assertEqual([t["taskName"] for t in instance["tasks"]], ["截图"])


@unittest.skipIf(os.name == "nt", "The macOS source install uses POSIX symlinks")
class SourceLayoutTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())) / "测试 MXU"
        self.root.mkdir()
        self.packages = self.root / ".venv/site-packages"
        (self.packages / "maa/bin").mkdir(parents=True)
        (self.packages / "maa/bin/libMaaFramework.dylib").touch()
        (self.packages / "MaaAgentBinary").mkdir()
        self.adb = self.root / "path with spaces/adb"
        self.adb.parent.mkdir()
        self.adb.touch()
        (self.root / "assets").symlink_to(build.ROOT / "assets", target_is_directory=True)
        self.profile = self.root / "config/mxu-MaaFgo.json"

    def prepare(self):
        build.prepare_runtime(self.root, self.packages, self.adb)

    def test_runtime_reuses_windows_resources_and_imports(self):
        self.prepare()
        source = json.loads((self.root / "assets/interface.json").read_text(encoding="utf-8"))
        local = json.loads((self.root / "interface.json").read_text(encoding="utf-8"))
        for key in ("controller", "resource", "task", "option", "import", "global_option"):
            self.assertEqual(local[key], source[key])
        for path in local["import"]:
            self.assertTrue((self.root / path).samefile(self.root / "assets" / path), path)
        self.assertEqual(local["agent"], {"child_exec": "./.venv/bin/python",
                                         "child_args": ["-u", "./agent/main.py"]})
        self.assertNotIn("mirrorchyan_rid", local)
        self.assertTrue((self.root / "maafw/adb").samefile(self.adb))
        self.assertTrue((self.root / "maafw/libMaaFramework.dylib").samefile(
            self.packages / "maa/bin/libMaaFramework.dylib"))
        self.assertTrue((self.root / "config/Battle").is_dir())
        generic = json.loads(self.profile.read_text(encoding="utf-8"))["instances"][0]
        self.assertNotIn("savedDevice", generic)
        self.assertEqual([t["taskName"] for t in generic["tasks"]], ["截图"])

    def test_reinstall_preserves_existing_tasks_and_settings(self):
        launcher = self.root.parent / "Avo-FGO/VM/Avo VM 3.command"
        launcher.parent.mkdir(parents=True)
        launcher.touch()
        self.prepare()
        data = json.loads(self.profile.read_text(encoding="utf-8"))
        self.assertEqual(data["lastActiveInstanceId"], "avo3")
        self.assertEqual(len(data["instances"]), 1)
        self.profile.write_bytes(b"existing settings")
        self.prepare()
        self.assertEqual(self.profile.read_bytes(), b"existing settings")

    def test_does_not_replace_unmanaged_files(self):
        interface = self.root / "interface.json"
        interface.write_bytes(b"unrelated")
        with self.assertRaises(FileExistsError):
            self.prepare()
        self.assertEqual(interface.read_bytes(), b"unrelated")
