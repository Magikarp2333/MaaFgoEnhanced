"""Simulate Setup and filesystem conflicts without requiring Windows or real user data."""
from contextlib import nullcontext
import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import MagicMock, call, patch

from console import update_install as update


def payload(root, meta):
    for name in update._WIN_DIRS:
        (root / name).mkdir(parents=True)
    for name in (*update._WIN_FILES, "console/stdio_host.py", "agent/project_mcp.py", "assets/interface.json"):
        (root / name).write_bytes(meta["commit"].encode())
    (root / update.VERSION).write_text(json.dumps(meta), encoding="utf-8")
    for name in (update.WIN_EXE, "python/python.exe"):
        path = root / name
        path.parent.mkdir(exist_ok=True, parents=True)
        machine = 0x8664 if meta["arch"] == "x64" else 0xAA64
        path.write_bytes(struct.pack("<2s58xI4sH", b"MZ", 64, b"PE\0\0", machine))


class WindowsUpdateTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.root = self.base / "旧版 Console"
        self.package = self.base / "Update 42.exe"
        self.package.touch()
        self.meta = dict(version="0.1.42", build=42, platform="windows", arch="x64", commit="a" * 40)
        self.old = dict(self.meta, version="0.1.9", build=9, commit="b" * 40)
        payload(self.root, self.old)
        for name in ("config/Farm/user.json", "BOX/a.json", "Instances/A/profile",
                     "cache/other", "debug/file.log", "history/data", "unins000.dat"):
            file = self.root / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(b"local")
        self.before = self.files()
        self.enterContext(patch.object(update.sys, "platform", "win32"))
        self.setup = self.enterContext(patch.object(update, "_run", side_effect=self.unpack))
        self.mutex = self.enterContext(patch.object(update, "_setup_mutex", side_effect=nullcontext))
        self.registry = MagicMock(KEY_QUERY_VALUE=1, KEY_SET_VALUE=2, REG_SZ=1)
        self.registry.QueryValueEx.return_value = (str(self.root), 1)
        self.enterContext(patch.dict(update.sys.modules, {"winreg": self.registry}))

    def files(self):
        return {path: path.read_bytes() for path in self.root.rglob("*") if path.is_file()}

    def unpack(self, exe, *options):
        self.assertEqual(self.package, exe)
        self.assertIn("/MaaFgoStage=1", options)
        self.assertIn("/NOCLOSEAPPLICATIONS", options)
        self.assertIn("/NORESTART", options)
        directory, = [Path(o[5:]) for o in options if o.startswith("/DIR=")]
        self.assertTrue(directory.is_relative_to(self.base))
        self.assertFalse(directory.exists())
        self.stage = directory
        payload(directory, self.meta)

    def tearDown(self):
        self.assertEqual(list(self.base.glob(".maafgo-*")), [])

    def prepare(self):
        return update.prepare(self.root, self.package, self.meta)

    def test_cancellation_leaves_the_running_app_untouched(self):
        with self.prepare() as apply:
            self.assertTrue(self.stage.is_dir())
            self.assertEqual(self.files(), self.before)
        with self.assertRaises(ValueError):
            apply()
        self.assertEqual(self.files(), self.before)

    def test_switch_preserves_user_files_and_uninstaller(self):
        with self.prepare() as apply:
            apply()
            with self.assertRaises(ValueError):
                apply()
        self.assertEqual(update._version(self.root), self.meta)
        self.registry.OpenKey.assert_called_once_with(
            self.registry.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Uninstall\MaaFgoEnhanced.Console.x64_is1", 0, 3)
        entry = self.registry.OpenKey.return_value.__enter__.return_value
        self.assertEqual(self.registry.SetValueEx.call_args_list, [
            call(entry, "DisplayVersion", 0, 1, "0.1.42"),
            call(entry, "DisplayName", 0, 1, "MaaFgo Enhanced 0.1.42 (x64)"),
        ])
        for path, content in self.before.items():
            if content == b"local":
                self.assertEqual(path.read_bytes(), content)

    def test_portable_copy_never_rewrites_another_installs_registry(self):
        self.registry.QueryValueEx.return_value = (str(self.base / "elsewhere"), 1)
        with self.prepare() as apply:
            apply()
        self.registry.SetValueEx.assert_not_called()

    def test_registry_denied_does_not_invalidate_an_update(self):
        self.registry.OpenKey.side_effect = PermissionError
        with self.prepare() as apply:
            apply()
        self.assertEqual(update._version(self.root), self.meta)
        self.registry.SetValueEx.assert_not_called()

    def test_wrong_architecture_unexpected_data_or_version_rejected(self):
        def corrupt(*args):
            self.unpack(*args)
            if issue == "arch":
                (self.stage / update.WIN_EXE).write_bytes(
                    struct.pack("<2s58xI4sH", b"MZ", 64, b"PE\0\0", 0xAA64))
            elif issue == "files":
                (self.stage / "config").mkdir()
            else:
                (self.stage / update.VERSION).write_text(json.dumps(self.old), encoding="utf-8")

        self.setup.side_effect = corrupt
        for issue in ("arch", "files", "version"):
            with self.subTest(issue=issue), self.assertRaises(ValueError), self.prepare():
                self.fail("bad candidate was staged")
        self.assertEqual(self.files(), self.before)

    def test_other_install_completed_during_wait(self):
        with self.prepare() as apply:
            (self.root / update.VERSION).write_text(json.dumps(self.meta), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "修改"):
                apply()
        self.assertEqual((self.root / "agent/project_mcp.py").read_text(), self.old["commit"])
        with self.assertRaises(ValueError), self.prepare():
            self.fail("same release was staged")
        self.setup.assert_called_once()

    def test_damaged_manifest_rejected_before_switch(self):
        with self.prepare() as apply:
            (self.root / update.VERSION).write_bytes(b"{")
            with self.assertRaisesRegex(ValueError, "无法解析"):
                apply()
        self.assertEqual((self.root / "agent/project_mcp.py").read_text(), self.old["commit"])

    def test_tampering_during_wait_aborts_before_switch(self):
        with self.prepare() as apply:
            (self.stage / "agent/project_mcp.py").write_bytes(b"c" * 40)
            with self.assertRaisesRegex(ValueError, "更改"):
                apply()
        self.assertEqual(self.files(), self.before)

    def test_manual_setup_holds_the_installer_mutex(self):
        self.mutex.side_effect = ValueError("安装程序正在运行")
        with self.prepare() as apply:
            with self.assertRaisesRegex(ValueError, "安装程序"):
                apply()
        self.assertEqual(self.files(), self.before)

    def test_lingering_process_or_partial_copy_rolls_back(self):
        rename = Path.rename

        def move(src, dst):
            if src == locked:
                raise PermissionError("file in use")
            return rename(src, dst)

        for phase in ("old", "new"):
            with self.subTest(phase=phase), self.prepare() as apply:
                locked = (self.root if phase == "old" else self.stage) / "agent"
                with patch.object(Path, "rename", move), self.assertRaisesRegex(ValueError, "退出其他实例"):
                    apply()
            self.assertEqual(self.files(), self.before)
            self.registry.SetValueEx.assert_not_called()
