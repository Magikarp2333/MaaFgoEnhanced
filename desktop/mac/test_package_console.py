"""Test macOS disk layout, offline copy and bundle signature boundaries."""
from pathlib import Path
import plistlib
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from desktop.mac import package_console as package
from desktop.release_version import Release


class MacPackageTests(unittest.TestCase):
    def setUp(self):
        self.work = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.mount = self.work / "安装 映像"
        self.app = self.mount / package.APP
        self.root = self.app / package.PAYLOAD
        self.root.mkdir(parents=True)
        self.runtime = self.root / "python"
        self.installed = self.work / "个人应用程序"

    def add_runtime(self):
        for filename in ("agent/project_mcp.py", "console/stdio_host.py", "console/macos_data.py",
                         "python/bin/python3.12", "assets/interface.json"):
            path = self.root / filename
            path.parent.mkdir(exist_ok=True, parents=True)
            path.touch()
        (self.runtime / "python3").symlink_to("bin/python3.12")

    def test_wrong_archive_rejected_before_extraction(self):
        archive = self.work / "python.tar.gz"
        archive.write_bytes(b"corrupt")
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            package.bundle_python(self.root, archive)
        self.assertFalse(self.runtime.exists())

    def test_release_plist_and_embedded_metadata_are_ready_before_signing(self):
        release = Release("0.1.42", 42, "a" * 40, "macos", "arm64")
        builder = package.build_console

        def inspect(*args):
            if args[0] == "codesign" and "--sign" in args and args[-1].suffix == ".app":
                app = args[-1]
                info = plistlib.loads((app / "Contents/Info.plist").read_bytes())
                self.assertEqual(info["CFBundleShortVersionString"], release.version)
                self.assertEqual(info["CFBundleVersion"], str(release.build))
                release.verify(app / package.PAYLOAD)
            if args[0] == "ditto" and args[-1].name == "MaaFgo":
                args[-1].mkdir()

        with (patch.object(builder, "CONSOLE", self.work),
              patch.object(builder, "release_version", return_value=release),
              patch.object(builder, "run", side_effect=inspect) as run,
              patch.object(builder, "install_bundle"), patch("builtins.print")):
            result = builder.package(destination=self.work, payload=self.root)
        self.assertEqual(result, release)
        self.assertTrue(any(call.args[-1].suffix == ".app" for call in run.call_args_list
                            if call.args[0] == "codesign" and "--sign" in call.args))

    def test_xcode_16_lipo_requires_filename_before_architecture_list(self):
        self.add_runtime()
        contents = self.app / "Contents"
        (contents / "Frameworks/App.framework").mkdir(parents=True)
        with patch.object(package, "run") as run:
            package.verify_installation(self.app)
        binaries = [contents / "MacOS/MaaFgoConsole", contents / "Frameworks/App.framework/App",
                    self.runtime / "bin/python3.12"]
        for binary in binaries:
            run.assert_any_call("lipo", binary, "-verify_arch", "arm64")
        run.assert_any_call("codesign", "--verify", "--deep", "--strict", self.app)
        (self.root / "console/macos_data.py").unlink()
        with self.assertRaises(FileNotFoundError):
            package.verify_installation(self.app)

    def test_runtime_requires_native_libraries_but_not_android_helpers(self):
        files = ("lib/libpython3.12.dylib", "lib/maa/bin/libMaaFramework.dylib",
                 "lib/numpy/module.so", "lib/MaaAgentBinary/minicap/arm64-v8a/minicap.so")
        for filename in files:
            path = self.runtime / filename
            path.parent.mkdir(exist_ok=True, parents=True)
            path.touch()
        self.assertCountEqual(package.native_python_files(self.runtime),
                              [self.runtime / name for name in ("bin/python3.12", *files[:3])])

    def test_no_dependency_on_builder_or_absolute_links(self):
        self.runtime.mkdir()
        outside = self.work / "python3"
        outside.touch()
        link = self.runtime / "python3"
        for target in (outside, Path(os.path.relpath(outside, self.runtime))):
            link.symlink_to(target)
            with self.assertRaises(ValueError):
                package.verify_installation(self.app)
            link.unlink()

    def test_disk_detached_even_if_copy_fails(self):
        with patch.object(package, "run") as run, patch.object(
                package, "copy_from_image", side_effect=OSError("copy failed")):
            with self.assertRaisesRegex(OSError, "copy failed"):
                package.install_image(self.work / "test.dmg", self.work)
        self.assertIn("-readonly", run.call_args_list[-2].args)
        self.assertEqual(run.call_args.args, ("hdiutil", "detach", self.work / "mount"))

    def test_reject_loose_files_and_wrong_shortcut(self):
        shortcut = self.mount / "Applications"
        shortcut.symlink_to("/tmp")
        with self.assertRaises(ValueError):
            package.copy_from_image(self.mount, self.installed)
        shortcut.unlink()
        shortcut.symlink_to("/Applications")
        (self.mount / "install.command").touch()
        with self.assertRaises(ValueError):
            package.copy_from_image(self.mount, self.installed)
        self.assertFalse(self.installed.exists())

    @unittest.skipUnless(sys.platform == "darwin", "Requires macOS codesign and ditto")
    def test_drag_copy_only_app_preserves_sealed_runtime(self):
        self.add_runtime()
        contents = self.app / "Contents"
        binary = contents / "MacOS/MaaFgoConsole"
        binary.parent.mkdir()
        shutil.copyfile("/usr/bin/true", binary)
        binary.chmod(0o755)
        (contents / "Info.plist").write_bytes(plistlib.dumps({
            "CFBundleIdentifier": "local.maafgo.installer-test",
            "CFBundleExecutable": binary.name, "CFBundleVersion": "1", "CFBundlePackageType": "APPL",
        }))
        subprocess.run(["codesign", "--force", "--sign", "-", "--timestamp=none", self.app],
                       check=True, stderr=subprocess.PIPE)
        (self.mount / "Applications").symlink_to("/Applications")
        (self.mount / ".DS_Store").touch()
        package.copy_from_image(self.mount, self.installed)
        self.mount.rename(self.work / "ejected")
        copy = self.installed / "MaaFgo Enhanced.app"
        self.assertEqual(list(self.installed.iterdir()), [copy])
        root = copy / "Contents/Resources/MaaFgo"
        self.assertEqual((root / "python/python3").readlink(), Path("bin/python3.12"))
        verify = ["codesign", "--verify", "--deep", "--strict", copy]
        subprocess.run(verify, check=True)
        (root / "console/stdio_host.py").write_bytes(b"changed")
        self.assertNotEqual(subprocess.run(verify, stderr=subprocess.PIPE).returncode, 0)
