"""Exercise local release selection and export without accessing a real keychain."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from desktop.mac import local_dmg as dmg


class LocalDmgTests(unittest.TestCase):
    def setUp(self):
        self.work = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.commit = "01234567" + "a" * 32
        self.row = dict(head_sha=self.commit, head_branch="main", event="push",
                        path=".github/workflows/packages.yml", run_number=25)
        self.name = "fixture.dmg"
        self.output, self.dest = self.work / "output", self.work / "安装包"
        self.output.mkdir()
        for suffix in ("", ".sig", ".sha256"):
            (self.output / (self.name + suffix)).write_bytes(b"test")

    def test_version_is_for_this_main_push_only(self):
        foreign = [dict(self.row, run_number=26, **changes) for changes in (
            {"head_sha": "01234567" + "b" * 32}, {"head_branch": "dev"},
            {"event": "workflow_dispatch"}, {"path": ".github/workflows/check.yml"})]
        foreign.extend(dict(self.row, run_number=n) for n in (None, 0, -3, 65536, True, "25"))
        self.assertIsNone(dmg.run_number(foreign, self.commit))
        self.assertEqual(dmg.run_number([self.row, *foreign], self.commit), 25)

    def test_export_only_release_files_and_preserve_siblings(self):
        (self.output / "intermediate").touch()
        self.dest.mkdir()
        (self.dest / "other.exe").touch()
        dmg.publish(self.output, self.dest, self.name)
        self.assertEqual({p.name for p in self.dest.iterdir()},
                         {"fixture.dmg", "fixture.dmg.sha256", "fixture.dmg.sig", "other.exe"})
        (self.output / self.name).write_bytes(b"changed")
        with self.assertRaises(FileExistsError):
            dmg.publish(self.output, self.dest, self.name)
        self.assertEqual((self.dest / self.name).read_bytes(), b"test")

    def test_partial_or_redirected_output_fails_closed(self):
        (self.output / "fixture.dmg.sig").unlink()
        with self.assertRaises(FileNotFoundError):
            dmg.publish(self.output, self.dest, self.name)
        self.assertEqual(list(self.dest.iterdir()), [])
        link = self.work / "redirect"
        link.symlink_to(self.dest)
        with self.assertRaises(ValueError):
            dmg.publish(self.output, link, self.name)

    def test_keychain_is_not_read_if_backup_is_shared_or_redirected(self):
        file = self.work / "macos.p12"
        file.write_bytes(b"fixture")
        file.chmod(0o644)
        with patch.object(dmg, "BACKUP", self.work), patch.object(dmg.subprocess, "check_output") as read:
            with self.assertRaises(ValueError):
                dmg.credential("macos")
            file.chmod(0o600)
            (self.work / "update.pem").symlink_to(file)
            with self.assertRaises(ValueError):
                dmg.credential("update")
            read.assert_not_called()

    def test_failed_download_cannot_replace_cached_python(self):
        class Package:
            PYTHON_SHA256 = "aa" * 32
            @staticmethod
            def sha256(path):
                return "bb" * 32
        with patch.object(dmg, "CACHE", self.work), patch.object(dmg, "run"):
            with self.assertRaises(ValueError):
                dmg.prepare_runtime(self.work, Package)
        self.assertFalse((self.work / "python.tar.gz").exists())
        self.assertFalse(list((self.work / "runtime").iterdir()))
