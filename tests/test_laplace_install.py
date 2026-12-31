"""Offline tests for the on-demand desktop Laplace installer."""
import contextlib
import hashlib
import io
import json
from pathlib import Path
import stat
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from agent.battle_editor.farm import laplace
from tools import install_farm_laplace as install


def sha(content):
    return hashlib.sha256(content).hexdigest()


def archive(path, entries):
    with zipfile.ZipFile(path, "w") as bundle:
        for name, data in entries.items():
            bundle.writestr(name, data)
    return sha(path.read_bytes())


class DownloadedInstallationTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="计算组件 "))).resolve()
        self.target = self.root / "config/Farm" / install.RELEASE
        self.windows = self.root / "windows.zip"
        self.mac = self.root / "mac.zip"
        self.engine = "FGO-MAA/runtime/laplace/"
        self.entries = {self.engine + name: name.encode() for name in (*laplace.WINDOWS_PIN, *install.SHARED_FILES)}
        self.entries.update({
            self.engine + "manifest.json": json.dumps(dict(
                protocol=4, revision=laplace.REVISION, kernel_sha256=laplace.KERNEL_SHA, features=["manual_plan_v1"]
            )).encode(),
            self.engine + "icudtl.dat": b"windows",
            "FGO-MAA/data/laplace/public/constData.json": b"{}",
            "FGO-MAA/data/laplace/public/CN/quest/1_1.json": b"{}",
            "FGO-MAA/config/local.json": b"private",
            "FGO-MAA/FGO-MAA.exe": b"client",
        })
        self.mac_entries = {name: name.encode() for name in install.MAC_FILES}
        self.mac_entries["other.dylib"] = b"not needed"
        for pins in (laplace.WINDOWS_PIN, laplace.MAC_PIN):
            self.enterContext(patch.dict(pins, {n: sha(n.encode()) for n in pins}))
        self.enterContext(patch.object(install, "SOURCE_SHA", sha(b"sources/chaldea-source.zip")))
        self.enterContext(patch.object(install, "ADAPTER_SHA", sha(b"sources/fgomaa-adapter-source.zip")))
        self.sign = self.enterContext(patch.object(subprocess, "run"))
        self.enterContext(patch.object(install.urllib.request, "urlopen", side_effect=AssertionError("network")))

    def prepare(self):
        self.enterContext(patch.object(install, "SHA", archive(self.windows, self.entries)))
        self.enterContext(patch.object(install, "MAC_SHA", archive(self.mac, self.mac_entries)))

    def test_windows_installs_only_the_worker_and_data_without_stdout_or_overwriting(self):
        self.prepare()
        with contextlib.redirect_stdout(io.StringIO()) as stdout:
            self.assertEqual(install.install_downloaded(self.windows, self.root), self.target)
        self.assertEqual(stdout.getvalue(), "")
        self.assertEqual({p.name for p in self.target.iterdir()}, {"engine", "public"})
        self.assertTrue((self.target / "public/CN/quest/1_1.json").is_file())
        self.assertEqual(laplace.verify_runtime(self.target, mac=False), {})
        self.sign.assert_not_called()
        with self.assertRaises(FileExistsError):
            install.install_downloaded(self.windows, self.root, mac_archive=self.mac)
        self.assertTrue((self.target / "engine/flutter_tester.exe").exists())

    def test_mac_combines_only_portable_parts_with_verified_native_files(self):
        self.prepare()
        target = install.install_downloaded(self.windows, self.root, mac_archive=self.mac)
        self.assertEqual(laplace.verify_runtime(target, mac=True), {})
        self.assertFalse(any(p.suffix in {".dll", ".exe", ".dylib"} for p in target.rglob("*")))
        for name in (*install.SHARED_FILES, *install.MAC_FILES):
            self.assertTrue((target / "engine" / name).is_file(), name)
        self.sign.assert_called_once()
        self.assertEqual(self.sign.call_args.args[0][:3], ["/usr/bin/codesign", "--verify", "--strict"])
        self.assertTrue(self.sign.call_args.kwargs["check"])

    def test_corrupt_archive_never_publishes(self):
        for path in (self.windows, self.mac):
            with self.subTest(path=path):
                self.prepare()
                path.write_bytes(b"truncated")
                with self.assertRaisesRegex(ValueError, "发布包校验失败"):
                    install.install_downloaded(self.windows, self.root, mac_archive=self.mac)
                self.assertEqual(list(self.target.parent.iterdir()), [])
        self.sign.assert_not_called()

    def test_broken_payloads_are_rejected_even_inside_an_approved_archive(self):
        for name, content in (
            ("flutter_tester.exe", b"tampered"), ("manifest.json", b"{}"),
            ("sources/chaldea-source.zip", b"tampered"), ("sources/fgomaa-adapter-source.zip", b"tampered"),
            ("licenses/Chaldea-AGPL-3.0.txt", b""), ("assets/NOTICES.Z", b""),
        ):
            with self.subTest(name=name), patch.dict(self.entries, {self.engine + name: content}):
                self.prepare()
                with self.assertRaises(ValueError):
                    install.install_downloaded(self.windows, self.root)
                self.assertFalse(self.target.exists())

    def test_invalid_mac_signature_does_not_leave_an_installation(self):
        self.prepare()
        self.sign.side_effect = subprocess.CalledProcessError(1, "codesign")
        with self.assertRaises(subprocess.CalledProcessError):
            install.install_downloaded(self.windows, self.root, mac_archive=self.mac)
        self.assertEqual(list(self.target.parent.iterdir()), [])

    def test_unsafe_archive_members_are_rejected(self):
        link = zipfile.ZipInfo(self.engine + "link")
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        for name in (self.engine + "../escape", self.engine + "C:/escape", self.engine + "..\\escape", link):
            with self.subTest(name=name), patch.dict(self.entries, {name: b"elsewhere"}):
                self.prepare()
                with self.assertRaisesRegex(ValueError, "路径无效"):
                    install.install_downloaded(self.windows, self.root)
                self.assertEqual(list(self.target.parent.iterdir()), [])

    def test_redirected_installation_directory_is_rejected(self):
        self.prepare()
        self.target.parent.mkdir(parents=True)
        try:
            self.target.symlink_to(self.root / "other", target_is_directory=True)
        except OSError:
            self.skipTest("directory symlinks are unavailable")
        with self.assertRaisesRegex(ValueError, "重定向"):
            install.install_downloaded(self.windows, self.root)
        self.assertTrue(self.target.is_symlink())
        self.assertFalse((self.root / "other").exists())

    def test_cancellation_during_extraction_and_after_signature_verification(self):
        self.prepare()
        for phase in ("extract", "publish"):
            def check():
                if self.sign.called or (phase == "extract" and any(self.target.parent.glob("*/package/engine/*"))):
                    raise InterruptedError(phase)

            with self.subTest(phase=phase), self.assertRaisesRegex(InterruptedError, phase):
                install.install_downloaded(self.windows, self.root, mac_archive=self.mac, checkpoint=check)
            self.assertEqual(self.sign.called, phase == "publish")
            self.assertEqual(list(self.target.parent.iterdir()), [])

    def test_another_installation_appearing_before_publish_is_preserved(self):
        self.prepare()

        def check():
            if self.sign.called:
                self.target.mkdir(exist_ok=True)

        with self.assertRaises(FileExistsError):
            install.install_downloaded(self.windows, self.root, mac_archive=self.mac, checkpoint=check)
        self.assertEqual(list(self.target.iterdir()), [])
