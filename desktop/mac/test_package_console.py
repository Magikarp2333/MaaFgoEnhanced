"""Exercise macOS packaging boundaries without a disk or GUI."""
from pathlib import Path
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

        def fail_copy(*args):
            commands.append(args)
            if args[0] == "ditto":
                raise OSError("copy failed")

        with patch.object(package, "run", side_effect=fail_copy):
            with self.assertRaisesRegex(OSError, "copy failed"):
                package.install_image(self.work / package.ARTIFACT, self.work)
        self.assertIn("-readonly", commands[-3])
        self.assertEqual(commands[-1], ("hdiutil", "detach", self.work / "mount"))
