"""Exercise the exact first-launch helper with disposable user accounts."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[2] / "console/macos_data.py"


class MacDataTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve() / "测试 用户"
        self.home.mkdir()
        self.old = self.home / "Applications/MaaFgo Enhanced"
        self.data = self.home / "Library/Application Support/MaaFgo Enhanced"

    def prepare(self, *, fail=False):
        result = subprocess.run([sys.executable, "-I", "-B", SCRIPT], cwd=self.home,
                                env={**os.environ, "HOME": str(self.home)}, timeout=20,
                                capture_output=True, encoding="utf-8")
        if fail:
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(result.stdout)
            self.assertIn("用户数据", result.stderr)
        else:
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, f"{self.data}\n")
            self.assertTrue(self.data.is_dir())

    def legacy(self):
        (self.old / "MaaFgo Console.app").mkdir(parents=True)
        (self.old / "agent").mkdir()
        (self.old / "agent/project_mcp.py").touch()
        (self.old / "config").mkdir()

    def test_fresh_install_then_upgrade_never_overlays_data(self):
        self.prepare()
        self.assertEqual(self.data.stat().st_mode & 0o777, 0o700)
        self.legacy()
        (self.old / "config/gui-instances.json").write_bytes(b"bad")
        (self.data / "config").mkdir()
        (self.data / "config/settings.json").write_bytes(b"keep")
        self.prepare()
        self.assertEqual((self.data / "config/settings.json").read_bytes(), b"keep")
        self.assertFalse((self.data / "config/gui-instances.json").exists())

    def test_existing_accounts_history_and_multiple_instances_migrate_once(self):
        self.legacy()
        first = self.old / "Instances/玩家一"
        first.mkdir(parents=True)
        (first / ".shared-runtime").touch()
        (self.old / "Instances/second/agent").mkdir(parents=True)
        (self.old / "Instances/second/agent/project_mcp.py").touch()
        manifest = {
            "maxParallel": 2,
            "instances": [
                {"root": str(self.old), "alias": "local"},
                {"root": str(first), "alias": "first", "adb": "../../bin/adb"},
                {"root": "../Instances/second", "alias": "second", "adb": "/usr/local/bin/adb"},
            ],
        }
        original = json.dumps(manifest)
        settings = "config/gui-instances.json"
        (self.old / settings).write_text(original)
        (self.old / settings).chmod(0o755)
        for name in ("config/Battle/编队.json", "config/BoxAccounts/CN/sample/owner.json",
                     "Instances/玩家一/config/MCP/history.sqlite3", "Instances/second/debug/screencap/1.png",
                     "history/log", "cache/config_backup/profile", "BBchannel/example.json",
                     "config/Farm/grand-engine/flutter_tester", "config/Farm/v1.0.0/engine/bin", "config/code.py"):
            path = self.old / name
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_bytes(name.encode())
        self.prepare()
        self.assertEqual((self.old / settings).read_text(), original)
        self.assertEqual((self.data / settings).stat().st_mode & 0o777, 0o600)
        migrated = json.loads((self.data / settings).read_bytes())
        self.assertEqual(migrated["maxParallel"], 2)
        rows = migrated["instances"]
        self.assertEqual([row["root"] for row in rows],
                         ["..", "../Instances/玩家一", "../Instances/second"])
        self.assertTrue((self.data / "Instances/second/.shared-runtime").is_file())
        self.assertEqual(rows[1]["adb"], str(self.old.parent / "bin/adb"))
        self.assertEqual(rows[2]["adb"], "/usr/local/bin/adb")
        for path in self.old.rglob("*"):
            if path.is_file() and path.name != "gui-instances.json":
                copy = self.data / path.relative_to(self.old)
                if path.suffix == ".py" or "Farm" in path.parts:
                    self.assertFalse(copy.exists())
                else:
                    self.assertEqual(copy.read_bytes(), path.read_bytes())
        (self.data / settings).write_bytes(b"new")
        self.prepare()
        self.assertEqual((self.data / settings).read_bytes(), b"new")

    def test_bad_manifest_never_publishes_partial_data_and_can_be_fixed(self):
        self.legacy()
        manifest = self.old / "config/gui-instances.json"
        manifest.write_bytes(b'{"instances":[{"root":"..","root":"/"}]}')
        self.prepare(fail=True)
        self.assertEqual(list(self.data.parent.iterdir()), [])
        manifest.write_bytes(b'{"instances":[{"root":"..","alias":"main"}]}')
        self.prepare()
        self.assertTrue((self.data / "config/gui-instances.json").is_file())

    def test_redirected_data_does_not_import_external_files_or_write_through_links(self):
        self.legacy()
        other = self.home / "other"
        other.mkdir()
        (other / "private").touch()
        (self.old / "config/Inventory").symlink_to(other)
        self.prepare(fail=True)
        self.assertFalse(self.data.exists())
        self.data.symlink_to(other)
        self.prepare(fail=True)
        self.assertEqual(list(other.iterdir()), [other / "private"])

    def test_external_instance_is_not_automatically_loaded_or_partially_migrated(self):
        self.legacy()
        manifest = self.old / "config/gui-instances.json"
        manifest.write_bytes(b'{"instances":[{"root":"../../other","alias":"other"}]}')
        self.prepare(fail=True)
        self.assertFalse(self.data.exists())
        self.assertTrue(manifest.is_file())
