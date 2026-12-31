"""Exercise both Laplace workers with synthetic runtime files and no real account."""
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from agent.battle_editor.farm import laplace
from agent.core import paths
from tools import install_farm_laplace as installer


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(data, encoding="utf-8")


def fixture(pins, folder):
    for name in pins:
        write(folder / name, name)
    return {name: hashlib.sha256(name.encode()).hexdigest() for name in pins}


class LaplacePlatformTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="Laplace 试算 "))).resolve()
        self.public = laplace.PublicData(self.root, offline=True)
        self.release = self.public.release

    def mac_source(self):
        source = self.root / "fgomaa"
        engine = source / "runtime/laplace"
        self.enterContext(patch.dict(laplace.MAC_PIN, fixture(laplace.MAC_PIN, engine)))
        (engine / "flutter_tester").chmod(0o700)
        write(engine / "manifest.json", json.dumps(dict(protocol=4, revision=laplace.REVISION,
            kernel_sha256=laplace.KERNEL_SHA, features=["manual_plan_v1"])))
        for name in ("NOTICE.txt", "LICENSE.artifacts.md", "assets/NOTICES.Z", "licenses/Chaldea-AGPL-3.0.txt",
                     "licenses/Flutter-LICENSE.txt", "sources/chaldea-source.zip", "sources/fgomaa-adapter-source.zip"):
            write(engine / name, "test")
        for name in ("constData.json", "CN/MC/20.json", "CN/quest/1_2.json", "JP/quest/1_2.json",
                     "CN/account/1.json", "CN/MC/private.json"):
            write(source / "data/laplace/public" / name, "{}")
        return source

    def test_mac_install_scoped_idempotent_and_no_network(self):
        source = self.mac_source()
        with (patch.object(installer.urllib.request, "urlopen") as network,
              patch.object(subprocess, "run") as sign):
            installer.install(None, self.root, mac_source=source)
            installer.install(None, self.root, mac_source=source)
            network.assert_not_called()
            self.assertEqual(sign.call_count, 2)
            self.assertEqual(sign.call_args.args[0][:3], ["/usr/bin/codesign", "--verify", "--strict"])
            self.assertTrue(sign.call_args.kwargs["check"])
        public = self.release / "public"
        self.assertEqual({p.relative_to(public).as_posix() for p in public.rglob("*.json")},
                         {"constData.json", "CN/MC/20.json", "CN/quest/1_2.json", "JP/quest/1_2.json"})
        for name in laplace.MAC_PIN:
            with self.subTest(name=name):
                field = self.release / "engine" / name
                write(field, "corrupt")
                with self.assertRaisesRegex(ValueError, "校验失败"):
                    installer.install(None, self.root, mac_source=source)
                write(field, name)

    def test_wrong_revision_and_bad_signature_never_publish(self):
        source = self.mac_source()
        manifest = source / "runtime/laplace/manifest.json"
        original = manifest.read_text("utf8")
        write(manifest, original.replace(laplace.REVISION, "other"))
        with self.assertRaisesRegex(ValueError, "协议 4"):
            installer.install(None, self.root, mac_source=source)
        self.assertFalse(self.release.exists())
        write(manifest, original)
        with (patch.object(subprocess, "run", side_effect=subprocess.CalledProcessError(1, "codesign")),
              self.assertRaises(subprocess.CalledProcessError)):
            installer.install(None, self.root, mac_source=source)
        self.assertFalse(self.release.exists())

    def test_shared_release_keeps_overrides_and_downloads_local(self):
        instances = self.root / "Instances"
        for name in ("one", "two"):
            write(instances / name / ".shared-runtime", "")
        with patch.object(paths, "_INSTALL", self.root):
            first = laplace.PublicData(instances / "one")
            second = laplace.PublicData(instances / "two", offline=True)
        self.assertEqual(first.release, self.release)
        self.assertEqual(second.release, self.release)
        self.assertEqual(first.home, instances / "one/config/Farm")
        self.assertEqual(second.home, instances / "two/config/Farm")
        record = "public/CN/MC/20.json"
        write(self.release / record, '{"id":20,"source":"release"}')
        write(first.home / record, '{"id":20,"source":"one"}')
        self.assertEqual(first.get("MC", 20)["source"], "one")
        self.assertEqual(second.get("MC", 20)["source"], "release")
        with patch.object(laplace, "urlopen", return_value=io.BytesIO(b'{"id":21}')):
            self.assertEqual(first.get("MC", 21), {"id": 21})
        self.assertTrue((first.home / "public/CN/MC/21.json").is_file())
        self.assertFalse((self.release / "public/CN/MC/21.json").exists())
        with self.assertRaises(laplace.Rejected):
            second.get("MC", 21)

    def test_shared_release_refuses_redirects_outside_farm(self):
        self.release.parent.mkdir(parents=True)
        other = self.root / "other"
        other.mkdir()
        try:
            self.release.symlink_to(other, target_is_directory=True)
        except OSError:
            self.skipTest("directory symlinks are unavailable")
        with (patch.object(laplace, "program_root", return_value=self.root),
              self.assertRaises(laplace.EditorError) as error):
            laplace.PublicData(self.root / "one")
        self.assertEqual(error.exception.code, "unsafe_path")

    def test_mac_app_keeps_the_optional_worker_outside_the_signed_bundle(self):
        payload = self.root / "MaaFgo.app/Contents/Resources/MaaFgo"
        second = self.root / "Instances/second"
        write(second / ".shared-runtime", "")
        with patch.object(paths, "_INSTALL", payload), patch.object(paths, "_APP_DATA", self.root):
            self.assertEqual(paths.installation_data_root(), self.root)
            for profile in (self.root, second):
                self.assertEqual(paths.program_root(profile), payload)
                public = laplace.PublicData(profile, offline=True)
                self.assertEqual(public.home, profile / "config/Farm")
                self.assertEqual(public.release, self.release)

    def test_windows_still_requires_both_dll_copies_and_exe(self):
        engine = self.release / "engine"
        self.assertEqual(set(laplace.WINDOWS_PIN), {"flutter_tester.exe", "assets/kernel_blob.bin",
                                                   "cnativeapi.dll", "assets/native_assets/windows/cnativeapi.dll"})
        self.assertEqual(laplace.MAC_PIN["assets/kernel_blob.bin"], laplace.WINDOWS_PIN["assets/kernel_blob.bin"])
        write(self.release / "public/constData.json", "{}")
        with patch.dict(laplace.WINDOWS_PIN, fixture(laplace.WINDOWS_PIN, engine)):
            laplace.verify_runtime(self.release, mac=False)
            for name in laplace.WINDOWS_PIN:
                with self.subTest(name=name):
                    write(engine / name, "changed")
                    with self.assertRaisesRegex(ValueError, "校验失败"):
                        laplace.verify_runtime(self.release, mac=False)
                    write(engine / name, name)

    def test_protocol_and_reply_guards_shared_by_both_workers(self):
        for platform, worker in (("darwin", "flutter_tester"), ("win32", "flutter_tester.exe")):
            with (self.subTest(platform=platform), patch.object(laplace.sys, "platform", platform),
                  patch.object(laplace, "program_root", return_value=self.root),
                  patch.object(laplace, "verify_runtime"), patch.dict(os.environ, {"SECRET_TEST": "private"})):
                instance = self.root / platform
                engine = laplace.Laplace(laplace.PublicData(instance, offline=True))

                def run(args, *, cwd, env, **kwargs):
                    self.assertEqual(args[0], str(engine.engine / worker))
                    self.assertEqual(cwd, self.release / "engine")
                    self.assertNotIn("SECRET_TEST", env)
                    job = Path(env["FGOMAA_LAPLACE_JOB"])
                    self.assertEqual(job.parent.parent, instance / "config/Farm")
                    body = json.loads(job.read_bytes())
                    self.assertEqual(body["request"], {"protocol": 4})
                    if platform == "darwin":
                        self.assertEqual(Path(env["HOME"]), job.parent)
                        self.assertEqual(Path(env["TMPDIR"]), job.parent)
                    if mismatch:
                        body["input_digest"] = "bad"
                    write(job.with_name("result.json"), json.dumps(body))
                    return SimpleNamespace(returncode=0)

                with patch.object(subprocess, "run", side_effect=run):
                    mismatch = False
                    self.assertEqual(engine._execute({"protocol": 4}, {})["data"], {})
                    mismatch = True
                    with self.assertRaisesRegex(laplace.EditorError, "请求不一致"):
                        engine._execute({"protocol": 4}, {})
