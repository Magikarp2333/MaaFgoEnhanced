"""Verify the release layout and cross-architecture checks without building Windows binaries."""
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

if __package__:
    from . import build
else:
    import build


class WindowsBundleTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        ui = self.root / build.UI
        (ui / "data/flutter_assets").mkdir(parents=True)
        for name in ("app.so", "icudtl.dat", "flutter_assets/AssetManifest.bin"):
            (ui / "data" / name).write_bytes(b"asset")
        runtime = self.root / "python"
        maa = runtime / "Lib/site-packages/maa/bin"
        maa.mkdir(parents=True)
        self.binaries = [
            ui / "maafgo_enhanced.exe", ui / "flutter_windows.dll",
            runtime / "python.exe", runtime / "python312.dll",
            maa / "MaaFramework.dll", maa / "MaaAgentClient.dll", maa / "MaaAgentServer.dll",
        ]

    def test_never_label_mixed_payloads_as_native(self):
        for arch, machine in (("x64", 0x8664), ("arm64", 0xAA64)):
            native = struct.pack("<2s58xI4sH", b"MZ", 64, b"PE\0\0", machine)
            for path in self.binaries:
                path.write_bytes(native)
            build.verify_install(self.root, arch)
            for path in self.binaries:
                with self.subTest(arch=arch, path=path.name):
                    path.write_bytes(native[:-2] + (b"\x64\x86" if arch == "arm64" else b"\x64\xaa"))
                    with self.assertRaises(ValueError):
                        build.verify_install(self.root, arch)
                    path.write_bytes(native)
            (self.root / build.UI / "data/app.so").write_bytes(b"")
            with self.assertRaises(FileNotFoundError):
                build.verify_install(self.root, arch)
            (self.root / build.UI / "data/app.so").write_bytes(b"asset")

    def test_reject_non_executable_and_truncated_files(self):
        for invalid in (b"not a PE", b"MZ" + bytes(128), b"MZ" + bytes(58) + b"\xff" * 4):
            path = self.binaries[0]
            path.write_bytes(invalid)
            with self.assertRaises(ValueError):
                build.check_machine(path, "x64")

    def test_installer_and_checksum_use_the_same_release_as_the_console(self):
        release = build.Release("0.1.42", 42, "a" * 40, "windows", "x64")
        name = "MaaFgoEnhanced-0.1.42-aaaaaaaa-Windows-x64-Setup.exe"

        def compile_fake(command, *, check):
            self.assertTrue(check)
            self.assertIn("/DVersion=0.1.42", command)
            self.assertIn("/DArch=x64", command)
            self.assertIn(f"/F{Path(name).stem}", command)
            (self.root / "output" / name).write_bytes(b"installer")

        with (patch.object(build.shutil, "which", return_value="ISCC.exe"),
              patch.object(build.subprocess, "run", side_effect=compile_fake)):
            installer = build.compile_setup(self.root, release)
        self.assertEqual(installer.name, name)
        self.assertFalse((installer.parent / (name + ".sha256")).exists())
        installer.write_bytes(installer.read_bytes() + b"-signed")
        build.write_checksum(installer)
        digest = build.hashlib.sha256(b"installer-signed").hexdigest()
        self.assertEqual((installer.parent / (name + ".sha256")).read_bytes(), f"{digest}  {name}\n".encode())
