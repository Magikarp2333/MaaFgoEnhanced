"""Offline checks for the release engine and the Android host integration."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from agent.battle_editor.farm import bridge
from tools import android_laplace as mobile


def write(path, data=b"test"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def elf(abi):
    return b"\x7fELF\x02\x01" + bytes(12) + mobile.TARGETS[abi][1].to_bytes(2, "little")


class AndroidLaplaceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.shell = self.root / "Android/MaaFwApp"
        self.sdk = self.root / "flutter"
        self.settings = self.shell / "app" / mobile.PACKAGE / "SettingsScreen.kt"
        self.entry = (mobile.SECTION + "\n" + mobile.SEARCH).encode()
        write(self.settings, self.entry)
        write(self.shell / "local.properties", b"pi.profile=../profile.yaml")
        write(self.shell / ".maafwversion")
        write(self.shell / ".maa-cache/archive")
        write(self.shell / ".maafw/cache")
        write(self.shell / ".git")
        write(self.shell / mobile.GIT_VERSION, b"rootProject.projectDir\n" * 3)
        write(self.sdk / "LICENSE")
        write(self.sdk / "bin/cache/engine.stamp")
        (self.sdk / "bin/cache/dart-sdk").mkdir()
        for abi in mobile.TARGETS:
            write(self.shell / "app/src/main/jniLibs" / abi / "libMaaFramework.so")
            jar = mobile._engine_jar(self.sdk, abi)
            jar.parent.mkdir(parents=True)
            with zipfile.ZipFile(jar, "x") as archive:
                archive.writestr(f"lib/{abi}/libflutter.so", elf(abi))
                archive.writestr("io/flutter/FlutterInjector.class", b"class")

    @staticmethod
    def make_engine(work, sdk, abi, source, offline):
        write(work / "LICENSE")
        built = work / "build/bridge"
        write(built / abi / "app.so", elf(abi))
        write(built / "flutter_assets/NativeAssetsManifest.json", b'{"native-assets":{}}')
        for name in ("AssetManifest.bin", "NOTICES.Z"):
            write(built / "flutter_assets" / name)

    def test_staging_keeps_runtime_and_original_checkout_intact(self):
        for abi in mobile.TARGETS:
            with self.subTest(abi=abi), patch.object(mobile, "compile_engine", self.make_engine):
                with mobile.staged_shell(self.shell, abi, self.sdk) as staged:
                    self.assertEqual(staged.parent, self.shell.parent)
                    for name in (".maafwversion", "local.properties", f"app/src/main/jniLibs/{abi}/libMaaFramework.so"):
                        self.assertEqual((staged / name).read_bytes(), (self.shell / name).read_bytes())
                    for name in (".git", ".maafw", ".maa-cache"):
                        self.assertFalse((staged / name).exists())
                    self.assertIn("../MaaFwApp", (staged / mobile.GIT_VERSION).read_text())
                    app = staged / "app"
                    ui = app / mobile.PACKAGE
                    settings = (ui / "SettingsScreen.kt").read_text(encoding="utf-8")
                    self.assertIn("LaplaceSection()", settings)
                    self.assertIn("laplaceSearchEntry", settings)
                    self.assertIn("growthSearchEntry", settings)
                    self.assertLess(settings.index("GrowthSection()"), settings.index("LaplaceSection()"))
                    for name in mobile.GROWTH_SOURCES:
                        self.assertEqual((ui / name).read_bytes(), (mobile.MOBILE / name).read_bytes())
                    self.assertEqual((app / "src/main/assets/laplace/growth_cn.json").read_bytes(),
                                     mobile.GROWTH.read_bytes())
                    content = (ui / "LaplaceSection.kt").read_text(encoding="utf-8")
                    for field in ("SOURCE_URL", "SOURCE_SHA", "SOURCE_SIZE", "REVISION"):
                        self.assertIn(str(getattr(mobile.shared, field)), content)
                    # The source updater must survive staging on both ABIs. It
                    # has a separate release pin from the engine built above.
                    for item in (bridge.STABLE_TAG, bridge.STABLE_REVISION, bridge.STABLE_SHA,
                                 "自动更新 Chaldea 源码", "检查源码更新", "导出正式版源码",
                                 "下载 Chaldea 源码", 'prefs.getBoolean("auto", false)'):
                        self.assertIn(item, content)
                    with zipfile.ZipFile(app / "libs/laplace-embedding.jar") as jar:
                        self.assertEqual(jar.namelist(), ["io/flutter/FlutterInjector.class"])
                    apk = staged / "test.apk"
                    with zipfile.ZipFile(apk, "x") as out:
                        for name, folder in (("lib", "jniLibs"), ("assets", "assets")):
                            tree = app / "src/main" / folder
                            for path in tree.rglob("*"):
                                if path.is_file():
                                    out.write(path, Path(name) / path.relative_to(tree))
                    with zipfile.ZipFile(apk) as archive:
                        mobile.validate_bridge(archive, abi)
                        wrong = self.root / "growth_cn.json"
                        write(wrong, b"{}")
                        with patch.object(mobile, "GROWTH", wrong), self.assertRaisesRegex(RuntimeError, "养成规划"):
                            mobile.validate_bridge(archive, abi)
                        with patch.object(mobile.shared, "SOURCE_SHA", "wrong"), self.assertRaises(RuntimeError):
                            mobile.validate_bridge(archive, abi)
                self.assertFalse(staged.exists())
                self.assertEqual(self.settings.read_bytes(), self.entry)
                self.assertFalse((self.shell / "app/libs/laplace-embedding.jar").exists())

    def test_wrong_abi_and_changed_settings_fail_closed(self):
        def wrong(work, sdk, abi, source, offline):
            self.make_engine(work, sdk, abi, source, offline)
            write(work / "build/bridge" / abi / "app.so", elf("x86_64"))

        with patch.object(mobile, "compile_engine", wrong), self.assertRaisesRegex(RuntimeError, "架构"):
            with mobile.staged_shell(self.shell, "arm64-v8a", self.sdk):
                self.fail("wrong architecture accepted")
        write(self.settings, b"updated shell")
        with patch.object(mobile, "compile_engine", self.make_engine), self.assertRaisesRegex(RuntimeError, "设置"):
            with mobile.staged_shell(self.shell, "arm64-v8a", self.sdk):
                self.fail("stale settings injection accepted")
        self.assertFalse(list(self.shell.parent.glob(".laplace-*")))

    def test_assemble_uses_shared_preparation_and_target_abi(self):
        work = self.root / "source"
        source = self.root / "official.zip"
        (work / "lib/maafgo").mkdir(parents=True)
        with patch.object(mobile.shared, "prepare_android") as prepare, patch.object(mobile.subprocess, "run") as run:
            mobile.compile_engine(work, self.sdk, "x86_64", source, True)
        prepare.assert_called_once_with(work, source, flutter=self.sdk, offline=True)
        self.assertEqual(run.call_args.kwargs["cwd"], work)
        cmd = run.call_args.args[0]
        self.assertIn("-dTargetFile=lib/maafgo/android.dart", cmd)
        self.assertIn("android_aot_bundle_release_android-x64", cmd)
        self.assertTrue((work / "lib/maafgo/android.dart").is_file())
