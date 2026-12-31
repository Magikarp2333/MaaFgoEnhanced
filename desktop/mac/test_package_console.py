"""Exercise macOS packaging boundaries without a disk or GUI."""
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from desktop.mac import package_console as package


class MacPackageTests(unittest.TestCase):
    def setUp(self):
        self.work = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.root = self.work / "安装 目录"
        self.root.mkdir()
        self.runtime = self.root / "python"

    def test_wrong_archive_rejected_before_extraction(self):
        archive = self.work / "python.tar.gz"
        archive.write_bytes(b"corrupt")
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            package.bundle_python(self.root, archive)
        self.assertFalse(self.runtime.exists())

    def test_xcode_16_lipo_requires_filename_before_architecture_list(self):
        app = self.root / "MaaFgo Console.app/Contents"
        (app / "Frameworks/App.framework").mkdir(parents=True)
        with patch.object(package, "run") as run:
            package.verify_installation(self.root)
        binaries = [app / "MacOS/MaaFgoConsole", app / "Frameworks/App.framework/App",
                    self.runtime / "bin/python3.12"]
        for binary in binaries:
            run.assert_any_call("lipo", binary, "-verify_arch", "arm64")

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
        for target in (outside, Path("../../python3")):
            link.symlink_to(target)
            with self.assertRaisesRegex(ValueError, "Non-portable link"):
                package.verify_installation(self.root)
            link.unlink()

    def test_disk_detached_even_if_install_fails(self):
        commands = []

        def fail_install(*args):
            commands.append(args)
            if args[0] == "/usr/bin/env":
                raise OSError("installer failed")

        with patch.object(package, "run", side_effect=fail_install):
            with self.assertRaisesRegex(OSError, "installer failed"):
                package.install_image(self.work / package.ARTIFACT, self.work)
        self.assertIn("-readonly", commands[-3])
        self.assertEqual(commands[-2], ("/usr/bin/env", f"HOME={self.work}",
                                        self.work / "mount" / package.INSTALLER))
        self.assertEqual(commands[-1], ("hdiutil", "detach", self.work / "mount"))


@unittest.skipUnless(sys.platform == "darwin", "Requires macOS codesign and ditto")
class MacInstallerTests(unittest.TestCase):
    def setUp(self):
        self.work = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.home = self.work / "测试 用户"
        self.home.mkdir()
        self.env = {"HOME": str(self.home), "PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "TMPDIR": str(self.work)}
        self.apps = self.home / "Applications"
        self.target = self.apps / package.FOLDER
        image = self.work / "安装 映像"
        self.source = image / package.FOLDER
        self.source.mkdir(parents=True)
        self.installer = image / package.INSTALLER
        shutil.copyfile(Path(__file__).with_name(package.INSTALLER), self.installer)
        self.installer.chmod(0o755)
        (self.source / "console").mkdir()
        (self.source / "console/stdio_host.py").touch()
        (self.source / "python").mkdir()
        (self.source / "python/python3.12").touch(mode=0o755)
        (self.source / "python/python3").symlink_to("python3.12")

        self.app = self.source / "MaaFgo Console.app"
        contents = self.app / "Contents"
        binary = contents / "MacOS/MaaFgoConsole"
        binary.parent.mkdir(parents=True)
        shutil.copyfile("/usr/bin/true", binary)
        binary.chmod(0o755)
        (contents / "Info.plist").write_bytes(plistlib.dumps({
            "CFBundleIdentifier": "local.maafgo.installer-test",
            "CFBundleExecutable": binary.name, "CFBundleVersion": "1", "CFBundlePackageType": "APPL",
        }))
        self.resource = contents / "Resources/fixture.txt"
        self.resource.parent.mkdir()
        self.resource.write_bytes(b"signed resource")
        subprocess.run(["/usr/bin/codesign", "--force", "--sign", "-", "--timestamp=none", self.app],
                       env=self.env, check=True, stderr=subprocess.PIPE)

    def install(self):
        return subprocess.run([self.installer], cwd=self.home, env=self.env, capture_output=True,
                              encoding="utf-8", timeout=30)

    def test_incomplete_runtime_does_not_install(self):
        (self.source / "python/python3.12").unlink()
        result = self.install()
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.target.exists())

    def test_install_complete_folder_once_and_keep_user_files(self):
        result = self.install()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.target / "console/stdio_host.py").is_file())
        self.assertEqual((self.target / "python/python3").readlink(), Path("python3.12"))
        subprocess.run(["/usr/bin/codesign", "--verify", "--deep", "--strict", self.target / self.app.name],
                       env=self.env, check=True)
        settings = self.target / "config/user.json"
        settings.parent.mkdir()
        settings.write_bytes(b"keep")
        (self.source / "new-file").touch()
        self.assertNotEqual(self.install().returncode, 0)
        self.assertEqual(settings.read_bytes(), b"keep")
        self.assertFalse((self.target / "new-file").exists())
        self.assertEqual(list(self.apps.iterdir()), [self.target])

    def test_reject_redirected_applications_and_dangling_destination(self):
        outside = self.work / "other"
        outside.mkdir()
        self.apps.symlink_to(outside, target_is_directory=True)
        self.assertNotEqual(self.install().returncode, 0)
        self.assertEqual(list(outside.iterdir()), [])
        self.assertEqual(self.apps.readlink(), outside)
        self.apps.unlink()
        self.apps.mkdir()
        self.target.symlink_to(outside / "missing")
        self.assertNotEqual(self.install().returncode, 0)
        self.assertEqual(self.target.readlink(), outside / "missing")
        self.assertEqual(list(outside.iterdir()), [])
        self.assertEqual(list(self.apps.iterdir()), [self.target])

    def test_reject_finder_info_without_changing_source_metadata(self):
        finder_info = b"TEXTttxt" + bytes(24)
        subprocess.run(["/usr/bin/xattr", "-wx", "com.apple.FinderInfo", finder_info.hex(), self.resource],
                       env=self.env, check=True)
        result = self.install()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("签名校验失败", result.stderr)
        metadata = subprocess.check_output(["/usr/bin/xattr", "-px", "com.apple.FinderInfo", self.resource],
                                           env=self.env, text=True)
        self.assertEqual(bytes.fromhex(metadata), finder_info)
        self.assertFalse(self.target.exists())

    def test_failed_copy_removes_only_staging_directory(self):
        self.apps.mkdir()
        other = self.apps / ".maafgo.existing"
        other.mkdir()
        unreadable = self.source / "unreadable"
        unreadable.write_bytes(b"cannot copy")
        unreadable.chmod(0)
        if os.access(unreadable, os.R_OK):
            self.skipTest("This account bypasses file read permissions")
        result = self.install()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(str(self.target), result.stdout)
        self.assertEqual(list(self.apps.iterdir()), [other])
