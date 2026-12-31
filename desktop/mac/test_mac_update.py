"""Exercise ad-hoc signatures, ditto and Darwin's directory swap on tiny app fixtures."""
import json
from pathlib import Path
import platform
import plistlib
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from console import update_install as update


def app_fixture(app, meta):
    root = app / update.PAYLOAD
    for name in ("console/stdio_host.py", "agent/project_mcp.py", "assets/interface.json"):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(meta["commit"].encode())
    (root / update.VERSION).write_text(json.dumps(meta), encoding="utf-8")
    info = dict(CFBundleIdentifier="local.maafgo.enhanced.console", CFBundleExecutable="MaaFgoConsole",
                CFBundleShortVersionString=meta["version"], CFBundleVersion=str(meta["build"]),
                CFBundlePackageType="APPL")
    (app / "Contents/Info.plist").write_bytes(plistlib.dumps(info))
    main = app / "Contents/MacOS/MaaFgoConsole"
    main.parent.mkdir()
    subprocess.run(["/usr/bin/clang", "-arch", "arm64", "-x", "c", "-", "-o", main],
                   input=b"int main(void) { return 0; }", check=True)
    binary = root / "python/bin/python3.12"
    binary.parent.mkdir(parents=True)
    shutil.copy(main, binary)
    (root / "python/python3").symlink_to("bin/python3.12")
    update._run("/usr/bin/codesign", "--force", "--sign", "-", "--timestamp=none", app)


@unittest.skipUnless(sys.platform == "darwin" and platform.machine() == "arm64", "Apple Silicon only")
class MacUpdateTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.app = self.base / "自定义 名称.app"
        self.root = self.app / update.PAYLOAD
        self.package = self.base / "Update.dmg"
        self.package.touch()
        self.candidate = self.base / "image/MaaFgo Enhanced.app"
        self.meta = dict(version="0.1.42", build=42, platform="macos", arch="arm64", commit="a" * 40)
        self.old = dict(self.meta, version="0.1.9", build=9, commit="b" * 40)
        app_fixture(self.app, self.old)
        app_fixture(self.candidate, self.meta)
        self.data = self.base / "Library/Application Support/MaaFgo Enhanced/config/BOX.json"
        self.data.parent.mkdir(parents=True)
        self.data.write_bytes(b"local")
        self.mount = None
        self.run = update._run
        self.enterContext(patch.object(update, "_run", side_effect=self.image))

    def image(self, command, *args):
        # Mounting would need disk access. Emulate only the DMG, using real
        # codesign, ditto and renamex_np for every operation on the apps.
        if command == "/usr/bin/hdiutil":
            if args[0] == "attach":
                self.assertIn("-readonly", args)
                self.mount = args[args.index("-mountpoint") + 1]
                shutil.copytree(self.candidate, self.mount / self.candidate.name, symlinks=True)
            elif args[0] == "detach":
                self.assertEqual(args[1], self.mount)
                shutil.rmtree(self.mount / self.candidate.name)
            return
        if args[-1] != self.package:
            self.run(command, *args)

    def tearDown(self):
        if self.mount:
            self.assertFalse(self.mount.exists())
        self.assertEqual(list(self.base.glob(".maafgo-*")), [])
        self.assertEqual(self.data.read_bytes(), b"local")

    def prepare(self):
        return update.prepare(self.root, self.package, self.meta)

    def test_cancel_then_update_a_renamed_app(self):
        with self.prepare():
            self.assertFalse(self.mount.exists())
        update._verify_app(self.app, self.old)
        with self.prepare() as apply:
            update._verify_app(self.app, self.old)
            apply()
        update._verify_app(self.app, self.meta)

    def test_invalid_signature_and_identifier(self):
        (self.candidate / update.PAYLOAD / "assets/interface.json").write_bytes(b"modified")
        with self.assertRaises(ValueError), self.prepare():
            self.fail("invalid signature accepted")
        info_path = self.candidate / "Contents/Info.plist"
        info = plistlib.loads(info_path.read_bytes())
        info_path.write_bytes(plistlib.dumps(dict(info, CFBundleIdentifier="local.other")))
        with self.assertRaisesRegex(ValueError, "标识"), self.prepare():
            self.fail("unrelated app accepted")
        update._verify_app(self.app, self.old)

    def test_denied_swap_keeps_old_version(self):
        with self.prepare() as apply, patch.object(update, "_swap_mac", side_effect=PermissionError):
            with self.assertRaises(ValueError):
                apply()
        update._verify_app(self.app, self.old)

    def test_never_discard_an_app_with_embedded_user_data(self):
        (self.root / "config").mkdir()
        with self.assertRaises(ValueError), self.prepare():
            self.fail("an app containing user data was staged for replacement")
        self.assertTrue((self.root / "config").is_dir())
