"""Exercise the shared installer staging step on a small Git checkout."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from tools.stage_console import REQUIRED, stage


class ConsolePackageTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / "source"
        self.output = self.root.parent / "测试 安装包"
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)
        for name in (*REQUIRED, "docs/weekly-vision.md", "assets/示例.json",
                     "tools/verify_enhanced_mcp.py", "console/test/test_demo.py",
                     "assets/MaaCommonAssets/OCR/unused.onnx", "config/gui-instances.json"):
            path = self.root / name
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_bytes(b"tracked")
        subprocess.run(["git", "add", "-f", "."], cwd=self.root, check=True)

    def test_only_distribute_indexed_runtime_files(self):
        (self.root / "agent/local.json").write_bytes(b"local")
        (self.root / "console/stdio_host.py").write_bytes(b"uncommitted")
        stage(self.root, self.output)
        for name in (*REQUIRED, "docs/weekly-vision.md", "assets/示例.json",
                     "tools/verify_enhanced_mcp.py"):
            self.assertEqual((self.output / name).read_bytes(), b"tracked")
        for name in ("agent/local.json", "config", "assets/MaaCommonAssets", "console/test"):
            self.assertFalse((self.output / name).exists())

    def test_refuse_to_mix_a_new_package_with_existing_data(self):
        self.output.mkdir()
        existing = self.output / "local.json"
        existing.write_bytes(b"keep")
        with self.assertRaises(ValueError):
            stage(self.root, self.output)
        self.assertEqual(existing.read_bytes(), b"keep")

    def test_missing_ocr_file_stops_packaging(self):
        path = "assets/resource/model/ocr/keys.txt"
        subprocess.run(["git", "rm", "--cached", "-q", path], cwd=self.root, check=True)
        with self.assertRaisesRegex(FileNotFoundError, "keys.txt"):
            stage(self.root, self.output)

    def test_untracked_storm_module_stops_packaging(self):
        # The Flutter console can build even when a dynamically loaded action is missing.
        path = "agent/custom/storm_exchange.py"
        subprocess.run(["git", "rm", "--cached", "-q", path], cwd=self.root, check=True)
        self.assertTrue((self.root / path).is_file())
        with self.assertRaisesRegex(FileNotFoundError, r"storm_exchange\.py"):
            stage(self.root, self.output)
