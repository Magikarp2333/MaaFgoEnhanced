"""Desktop build identities must agree across runners, retries and package filenames."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from desktop import release_version as versions


class DesktopVersionTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (self.root / "console").mkdir()
        self.pubspec = self.root / "console/pubspec.yaml"
        self.pubspec.write_text("version: 0.1.0+1\n", encoding="utf-8")
        self.enterContext(patch.object(versions, "ROOT", self.root))
        self.commit = "0123456789abcdef" * 2 + "01234567"
        self.enterContext(patch.object(versions.subprocess, "check_output", return_value=self.commit + "\n"))
        self.enterContext(patch.dict(os.environ, clear=True))

    def test_run_number_is_shared_and_stable_across_retries(self):
        os.environ.update(GITHUB_ACTIONS="true", GITHUB_RUN_NUMBER="42", GITHUB_SHA=self.commit,
                          MAAFGO_BUILD_NUMBER="100", GITHUB_RUN_ATTEMPT="1")
        mac = versions.release_version("macos", "arm64")
        self.assertEqual(mac.filename, "MaaFgoEnhanced-0.1.42-01234567-macOS-arm64.dmg")
        os.environ["GITHUB_RUN_ATTEMPT"] = "2"
        self.assertEqual(versions.release_version("macos", "arm64"), mac)
        for arch in ("arm64", "x64"):
            win = versions.release_version("windows", arch)
            self.assertEqual(win.filename, f"MaaFgoEnhanced-0.1.42-01234567-Windows-{arch}-Setup.exe")
            win.write(self.root)
            self.assertEqual(json.loads((self.root / versions.METADATA).read_bytes()), {
                "version": "0.1.42", "build": 42, "commit": self.commit, "platform": "windows", "arch": arch,
            })
            win.verify(self.root)
            with self.assertRaises(ValueError):
                mac.verify(self.root)
        os.environ["GITHUB_RUN_NUMBER"] = "43"
        next_release = versions.release_version("macos", "arm64")
        self.assertEqual((next_release.version, next_release.build), ("0.1.43", 43))
        self.assertEqual(self.pubspec.read_text("utf-8"), "version: 0.1.0+1\n")

    def test_local_build_override_and_new_version_series(self):
        self.pubspec.write_text("version: 1.4.0+1\n", encoding="utf-8")
        os.environ["MAAFGO_BUILD_NUMBER"] = "21"
        self.assertEqual(versions.release_version("macos", "arm64").version, "1.4.21")
        self.assertEqual(versions.pubspec_version(), ("1.4.0", 1))

    def test_invalid_metadata_never_produces_an_installer(self):
        os.environ["GITHUB_ACTIONS"] = "true"
        with self.assertRaises(ValueError):
            versions.release_version("macos", "arm64")
        for bad in ("", "0", "0001", "-1", "1.2", "65536", "2\n"):
            os.environ["GITHUB_RUN_NUMBER"] = bad
            with self.subTest(number=bad), self.assertRaises(ValueError):
                versions.release_version("windows", "x64")
        os.environ["GITHUB_RUN_NUMBER"] = "20"
        with self.assertRaises(ValueError):
            versions.release_version("macos", "x64")
        os.environ["GITHUB_SHA"] = "f" * 40
        with self.assertRaises(ValueError):
            versions.release_version("macos", "arm64")
