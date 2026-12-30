"""Verify the release layout and cross-architecture checks without building Windows binaries."""
from pathlib import Path
import struct
import tempfile
import unittest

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
