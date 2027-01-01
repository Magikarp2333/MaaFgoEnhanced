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


class QuestRefreshTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.public = laplace.PublicData(self.root, offline=True)
        self.cn = self.public.home / "public/CN/quest/94999377_1.json"
        self.jp = self.public.home / "public/JP/quest/94999377_1.json"
        self.meta = dict(id=94999377, phase=1, type="event", name="新活动", bond=50,
                         afterClear="repeatLast", stages=[dict(wave=1, enemies=[])])
        enemy = dict(deck="enemy", svt={"className": "saber"}, hp=321)
        self.full = dict(self.meta, stages=[dict(wave=1, enemies=[enemy])], enemyHash="sample")
        self.fetch = self.enterContext(patch.object(laplace, "urlopen", side_effect=AssertionError("unexpected")))
        self.clock = self.enterContext(patch.object(laplace.time, "monotonic", return_value=1000))

    def online(self):
        return laplace.PublicData(self.root)

    def test_shipped_metadata_refreshes_to_profile_only_and_invalidates_jp_confirmation(self):
        bundled = self.public.release / "public/CN/quest/94999377_1.json"
        write(bundled, json.dumps(self.meta))
        write(self.jp, json.dumps(dict(self.full, closedAt=1)))
        self.assertEqual(self.public.quest(94999377, 1, "sample")[1], "JP")
        self.fetch.side_effect = [io.BytesIO(json.dumps(self.full).encode())]
        with self.assertRaisesRegex(laplace.Rejected, "移除 jpEnemyHash"):
            self.online().quest(94999377, 1, "sample")
        self.assertEqual(self.online().quest(94999377, 1), (self.full, "CN"))
        self.assertEqual(laplace.PublicData(self.root, offline=True).quest(94999377, 1), (self.full, "CN"))
        self.assertEqual(json.loads(bundled.read_bytes()), self.meta)
        self.assertEqual(json.loads(self.cn.read_bytes()), self.full)
        self.assertEqual(self.fetch.call_count, 1)
        self.assertTrue(self.fetch.call_args.args[0].endswith("/nice/CN/quest/94999377/1"))

    def test_failed_refresh_preserves_cache_and_checks_only_explicit_pins(self):
        write(self.cn, json.dumps(self.meta))
        write(self.jp, json.dumps(dict(self.full, closedAt=1)))
        original = self.cn.read_bytes()
        self.fetch.side_effect = [TimeoutError(), io.BytesIO(b"bad"),
                                  io.BytesIO(json.dumps(dict(self.full, phase=2)).encode()),
                                  io.BytesIO(json.dumps(dict(self.full, id=4)).encode())]
        for step in range(4):
            self.clock.return_value += laplace.EVENT_CACHE_SECONDS
            self.assertFalse(self.online().describe(94999377, 1)["needsJpEnemyHash"])
            self.assertEqual(self.online().quest(94999377, 1)[1], "JP")
            with self.assertRaisesRegex(laplace.Rejected, "jpEnemyHash"):
                self.online().quest(94999377, 1, "wrong")
            self.assertEqual(self.online().quest(94999377, 1, "sample")[1], "JP")
            self.assertEqual(self.fetch.call_count, step + 1)
            self.assertEqual(self.cn.read_bytes(), original)

    def test_lancer_grand_vii_uses_matching_jp_enemies_without_copying_quest_rules(self):
        rules = [dict(restriction=dict(type=t, rangeType="equal", targetVals=[101], targetVals2=[]))
                 for t in ("myGrandSvt", "individuality")]
        cn = dict(self.meta, id=94146837, name="冠位钻研战〔枪兵〕 Ⅶ", warId=8399, spotId=839901,
                  recommendLv="100★★★", bond=4748, restrictions=rules, extraDetail={"isUseGrandBoard": 1},
                  consume=40, consumeType="apAndItem", openedAt=1, closedAt=4102444800,
                  consumeItem=[dict(item={"id": 49, "type": "stormpod"}, amount=1)])
        sample = "1_0318_381b9c5"
        enemies = [dict(deck="enemy", svt={"className": "lancer"}, hp=hp)
                   for hp in (577061, 570635, 2383588)]
        jp = dict(cn, name="冠位研鑽戦〔ランサー〕 Ⅶ", consume=20, consumeType="ap", consumeItem=[],
                  closedAt=5, enemyHash=sample, availableEnemyHashes=[sample], stages=[dict(wave=1, enemies=enemies)])
        write(self.cn.with_name("94146837_1.json"), json.dumps(cn))
        write(self.jp.with_name("94146837_1.json"), json.dumps(jp))
        selected = self.public.quest(94146837, 1, allow_preview=True)
        self.assertEqual(selected, self.public.quest(94146837, 1, sample, allow_preview=True))
        self.assertEqual(selected[0]["stages"][0]["enemies"], enemies)
        self.assertEqual(self.public.get("quest", 94146837, 1), cn)
        info = self.public.describe(94146837, 1)
        self.assertEqual((info["enemySource"], info["enemyHash"], info["needsJpEnemyHash"]), ("JP", sample, False))
        self.assertEqual((info["name"], info["ap"], info["stormPods"], info["bondBase"]), (cn["name"], 40, 1, 4748))
        self.fetch.assert_not_called()

    def test_an_ambiguous_sample_is_accepted_only_if_identified_by_cn(self):
        write(self.cn, json.dumps(self.meta))
        write(self.jp, json.dumps(dict(self.full, availableEnemyHashes=["other", "sample"])))
        with self.assertRaisesRegex(laplace.Rejected, "多个敌方样本"):
            self.public.quest(94999377, 1)
        for anchor in (dict(enemyHash="sample"), dict(availableEnemyHashes=["sample"])):
            write(self.cn, json.dumps(dict(self.meta, **anchor)))
            self.assertEqual(laplace.PublicData(self.root, offline=True).quest(94999377, 1)[1], "JP")
        write(self.cn, json.dumps(dict(self.meta, enemyHash="other")))
        with self.assertRaisesRegex(laplace.Rejected, "不匹配"):
            laplace.PublicData(self.root, offline=True).quest(94999377, 1)

    def test_only_trusted_cn_ap_consumption_is_advertised(self):
        write(self.jp, json.dumps(dict(self.full, consumeType="ap", consume=40)))
        write(self.cn, json.dumps(dict(self.meta, consumeType="ap", consume=20)))
        self.assertEqual(self.public.describe(94999377, 1)["ap"], 20)
        for change in (dict(consumeType="apAndItem"), dict(consumeItem=[{}]), dict(consume=True), dict(consume=0)):
            write(self.cn, json.dumps({**self.meta, "consumeType": "ap", "consume": 20, **change}))
            self.assertNotIn("ap", laplace.PublicData(self.root, offline=True).describe(94999377, 1))

    def test_no_fallback_on_wrong_phase_id_or_wave_or_partial_local_enemies(self):
        write(self.cn, json.dumps(self.meta))
        for change in (dict(id=94999378), dict(phase=2), dict(warId=2), dict(bond=51),
                       dict(stages=[dict(self.full["stages"][0], wave=2)]), dict(enemyHash=None)):
            with self.subTest(change=change), self.assertRaises(laplace.Rejected):
                write(self.jp, json.dumps(dict(self.full, **change)))
                laplace.PublicData(self.root, offline=True).quest(94999377, 1)
        write(self.cn, json.dumps(dict(self.meta, stages=[*self.full["stages"], dict(wave=2, enemies=[])])))
        write(self.jp, json.dumps(dict(self.full, stages=[*self.full["stages"], dict(self.full["stages"][0], wave=2)])))
        with self.assertRaisesRegex(laplace.Rejected, "不匹配"):
            self.public.quest(94999377, 1)

    def test_new_metadata_does_not_trigger_a_second_request_until_cache_window_passes(self):
        self.fetch.side_effect = [io.BytesIO(json.dumps(q).encode()) for q in (self.meta, self.full)]
        for _ in range(3):
            self.assertEqual(self.online().get("quest", 94999377, 1), self.meta)
        self.assertEqual(self.fetch.call_count, 1)
        self.clock.return_value += laplace.EVENT_CACHE_SECONDS
        self.assertEqual(self.online().quest(94999377, 1), (self.full, "CN"))
        self.assertEqual(self.fetch.call_count, 2)

    def test_closed_event_requires_valid_reopening_before_replacing_enemies(self):
        old = dict(self.full, name="上期", closedAt=100)
        write(self.cn, json.dumps(old))
        reopened = dict(self.full, openedAt=150, closedAt=300)
        self.fetch.side_effect = [io.BytesIO(json.dumps(q).encode()) for q in
                                  (old, dict(self.meta, closedAt=300), dict(reopened, openedAt=210), reopened)]
        with patch.object(laplace.time, "time", return_value=200):
            for _ in range(3):
                with self.assertRaisesRegex(laplace.Rejected, "已关闭"):
                    self.online().quest(94999377, 1)
                self.assertEqual(json.loads(self.cn.read_bytes()), old)
                self.clock.return_value += laplace.EVENT_CACHE_SECONDS
            self.assertEqual(self.online().quest(94999377, 1), (reopened, "CN"))
        self.assertEqual(json.loads(self.cn.read_bytes()), reopened)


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
