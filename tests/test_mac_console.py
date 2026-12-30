"""Check the local Flutter installer without launching a GUI or an emulator."""
import json
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from desktop.mac import build_console


class ConsoleInstallTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve() / "Flutter 工程"
        self.root.mkdir()
        self.manifest = self.root / "config/gui-instances.json"
        self.adb = self.root / "platform tools/adb"
        self.adb.parent.mkdir()
        self.adb.touch()

    def launcher(self, vm):
        script = self.root.parent / f"Avo-FGO/VM/Avo VM {vm}.command"
        script.parent.mkdir(parents=True, exist_ok=True)
        script.touch()

    def test_only_one_device_per_project_and_no_replacement_on_update(self):
        self.launcher(2)
        self.launcher(3)
        build_console.configure_avo(self.root, self.adb)
        doc = json.loads(self.manifest.read_text(encoding="utf-8"))
        self.assertEqual(doc["maxParallel"], 1)
        self.assertEqual(doc["instances"], [{
            "alias": "avo2", "root": "..", "layer": "cn", "adb": str(self.adb),
            "device": "127.0.0.1:5565", "capture": "RawWithGzip", "input": "AdbShell",
        }])
        self.manifest.write_bytes(b"existing settings")
        build_console.configure_avo(self.root, self.adb)
        self.assertEqual(self.manifest.read_bytes(), b"existing settings")

    def test_use_only_an_available_launcher(self):
        build_console.configure_avo(self.root, self.adb)
        self.assertFalse(self.manifest.exists())
        self.launcher(3)
        build_console.configure_avo(self.root, None)
        self.assertFalse(self.manifest.exists())
        build_console.configure_avo(self.root, self.adb)
        instance, = json.loads(self.manifest.read_text(encoding="utf-8"))["instances"]
        self.assertEqual(instance["alias"], "avo3")
        self.assertEqual(instance["device"], "127.0.0.1:5575")

    def test_explicit_sdk_overrides_path(self):
        sdk = self.root / "Flutter SDK"
        with patch.dict(os.environ, FLUTTER_ROOT=str(sdk)):
            self.assertEqual(build_console.flutter_bin(), sdk / "bin/flutter")

    def test_only_install_verified_releases_without_merging_old_assets(self):
        target = self.root / "MaaFgo Console.app"
        (target / "Contents").mkdir(parents=True)
        info = target / "Contents/Info.plist"
        info.write_bytes(plistlib.dumps({"CFBundleIdentifier": "unrelated"}))
        (target / "old").touch()
        app = self.root / "new.app"
        app.mkdir()
        (app / "new").touch()
        with self.assertRaises(FileExistsError):
            build_console.install_bundle(app, target)
        info.write_bytes(plistlib.dumps({"CFBundleIdentifier": build_console.BUNDLE_ID}))

        def simulate(*args):
            if args[0] == "ditto":
                shutil.copytree(*args[-2:])
            elif args[0] == "codesign":
                if not (args[-1] / "signed").exists():
                    raise subprocess.CalledProcessError(1, args)
            else:
                self.fail(args)

        with patch.object(build_console, "run", side_effect=simulate):
            with self.assertRaises(subprocess.CalledProcessError):
                build_console.install_bundle(app, target)
            self.assertTrue((target / "old").exists())
            (app / "signed").touch()
            build_console.install_bundle(app, target)
            self.assertTrue((target / "new").exists())
            self.assertFalse((target / "old").exists())

    @unittest.skipUnless(os.name == "posix", "macOS launcher uses a POSIX shell")
    def test_editor_goes_directly_to_flutter_without_web_dependencies(self):
        editor = self.root / "打开编队编辑器.command"
        shutil.copy2(build_console.ROOT / editor.name, editor)
        launcher = self.root / "打开增强控制台.command"
        launcher.write_text('#!/bin/sh\nprintf "%s\\n" "$PWD" "$@"\n', encoding="utf-8")
        launcher.chmod(0o700)
        result = subprocess.run([str(editor)], cwd=self.root.parent, capture_output=True,
                                encoding="utf-8", timeout=5, check=True)
        self.assertEqual(result.stdout.splitlines(), [str(self.root), "--workshop"])
        mxu = self.root / "MaaFgo MXU.app/Contents/MacOS/mxu"
        mxu.parent.mkdir(parents=True)
        mxu.touch(mode=0o700)
        (self.root / "MaaFgo Console.app").mkdir()
        result = subprocess.run([str(editor)], cwd=self.root.parent, capture_output=True,
                                encoding="utf-8", timeout=5, check=True)
        self.assertEqual(result.stdout.splitlines(), [str(self.root), "--workshop"])

    @unittest.skipUnless(os.name == "posix", "macOS launcher uses a POSIX shell")
    def test_unbuilt_launcher_reports_install_entry(self):
        launcher = self.root / "打开增强控制台.command"
        shutil.copy2(build_console.ROOT / launcher.name, launcher)
        result = subprocess.run([str(launcher)], cwd=self.root.parent, capture_output=True,
                                encoding="utf-8", timeout=5)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("安装Mac环境.command", result.stderr)
