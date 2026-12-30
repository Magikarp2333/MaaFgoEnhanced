"""Exercise search through native dispatch. Only the device is always replaced."""
from copy import deepcopy
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "agent"), str(ROOT / "tools")]
from project_mcp import Backend, EditorError, NativeRunner
from battle_editor.farm import planner
from battle_editor.farm.laplace import PublicData, Rejected, _inspect_effects
from battle_editor.bond_optimizer import BondPlanner
from battle_editor.catalog import build_catalog
from farm import run


def sample_box(mystic_code=210):
    def member(sid):
        return dict(svtId=sid, lv=60 if sid in (600100, 603800, 700500) else 90,
                    tdLv=1, atkFou=1000, hpFou=1000, limitCount=4, skillLvs=[10]*3, appendLvs=[0]*5)
    return dict(region="CN", servants=[member(s) for s in
                (2300500, 604200, 100100, 200100, 300100, 600100, 603800, 700500)],
                equips=[dict(id=9400340, lv=20, limitBreak=True)],
                supports=[member(604200)], mysticCodes={str(mystic_code): 10})


class FarmFlowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = build_catalog(ROOT)

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (self.root / "options").mkdir()
        for name in ("Chaldea导入手动输入.json", "原生自动战斗助战方式.json"):
            shutil.copy2(ROOT / "assets/options" / name, self.root / "options")
        self.path = self.root / "config/Farm/CN/box.json"
        self.path.parent.mkdir(parents=True)
        self.path.write_text(json.dumps(sample_box()), encoding="utf-8")
        self.runner = NativeRunner(self.root, "never-adb", "no-device")
        self.launch = self.enterContext(patch.object(self.runner, "launch", return_value={"runId": "demo"}))
        self.api = Backend(self.root, self.runner)
        self.api._catalog = self.catalog
        self.enterContext(patch.object(planner, "build_catalog", return_value=self.catalog))
        self.enterContext(patch.object(planner, "BondPlanner", side_effect=lambda r, c: BondPlanner(ROOT, c)))
        self.args = dict(questId=93000002, phase=3,
                         options=dict(offline=True, attacker=2300500, maxTrials=1, count=2))

    def mock_engine(self):
        waves = [dict(wave=n, enemies=[dict(deck="enemy", hp=1007, svt={"className": "saber"})])
                 for n in (1, 2, 3)]
        q = dict(id=93000002, phase=3, type="free", bond=35, name="测试", afterClear="repeatLast", stages=waves)
        sample = self.root / "config/Farm/public/CN/quest/93000002_3.json"
        sample.parent.mkdir(parents=True)
        sample.write_text(json.dumps(q), encoding="utf-8")
        fake = self.enterContext(patch.object(planner, "Laplace")).return_value
        fake.verify.return_value = [dict(damage=[dict(damage=2000, hp=1007)])] * 3
        return fake

    def search(self):
        work = self.api.call("farm_search", self.args)
        self.api.farm.thread.join(timeout=50)
        key = {"searchId": work["searchId"]}
        return key, self.api.call("farm_status", key)

    def test_verified_flow_and_stale_box(self):
        engine = self.mock_engine()
        key, state = self.search()
        self.assertEqual("ready", state["status"], state)
        self.assertEqual(engine.verify.call_count, 2)
        result = state["result"]
        self.assertEqual(result["data"]["_maaFarm"]["enemySource"], "CN")
        self.assertLessEqual(result["cost"], 117)
        self.assertFalse(list((self.root / "config/Battle").glob("*.json")))
        request = self.api.call("farm_prepare", key)["request"]
        self.assertEqual(self.api.call("farm_prepare", key)["request"], request)
        preview = self.api.call("preview_job", request)
        self.assertTrue(preview["canStart"], preview)
        self.assertEqual(preview["count"], 2)
        self.assertEqual(preview["policy"]["refills"], {})
        changed = sample_box()
        changed["servants"][0]["lv"] = 70
        self.path.write_text(json.dumps(changed), encoding="utf-8")
        with self.assertRaisesRegex(EditorError, "BOX"):
            self.api.call("start_job", {"planId": preview["planId"]})
        self.launch.assert_not_called()

    def test_cancellation_before_any_save(self):
        import threading
        ready, release = threading.Event(), threading.Event()
        def work(*args, notify):
            ready.set()
            release.wait(5)
            notify(trials=1)
        with patch("battle_editor.farm.session.plan", side_effect=work):
            info = self.api.call("farm_search", self.args)
            self.assertTrue(ready.wait(3))
            key = {"searchId": info["searchId"]}
            self.api.call("farm_cancel", key)
            release.set()
            self.api.farm.thread.join(3)
        self.assertEqual("cancelled", self.api.call("farm_status", key)["status"])
        with self.assertRaises(EditorError):
            self.api.call("farm_prepare", key)
        self.launch.assert_not_called()

    def test_bad_proof_or_count_blocked(self):
        self.mock_engine()
        key, state = self.search()
        request = self.api.call("farm_prepare", key)["request"]
        with self.assertRaises(EditorError):
            self.api.call("preview_job", {**request, "options": {"count": 3, "automatic": True}})
        tampered = deepcopy(state["result"]["data"])
        tampered["actions"].pop()
        with self.assertRaises(EditorError):
            planner.check_saved(self.root, "cn", tampered, 1)
        self.launch.assert_not_called()

    def test_final_rejection_cannot_start(self):
        fake = self.mock_engine()
        fake.verify.side_effect = [[], Rejected("最终编队 NP 不足")]
        key, value = self.search()
        self.assertEqual(value["code"], "farm_no_solution")
        self.assertIn("最终编队 NP 不足", value["details"]["rejections"])
        with self.assertRaises(EditorError):
            self.api.call("farm_prepare", key)
        self.launch.assert_not_called()

    def test_region_guards_and_pinned_enemy_sample(self):
        self.runner.layer = "jp"
        with self.assertRaisesRegex(EditorError, "尚未开放"):
            self.api.call("farm_search", self.args)
        self.mock_engine()
        public = PublicData(self.root, offline=True)
        original, _ = public.quest(93000002, 3)
        jp = dict(original, enemyHash="abc")
        cn = dict(original, stages=[dict(wave=n, enemies=[]) for n in (1, 2, 3)])
        with patch.object(public, "get", side_effect=lambda *a, region="CN": cn if region == "CN" else jp):
            with self.assertRaisesRegex(Rejected, "jpEnemyHash"):
                public.quest(93000002, 3)
            self.assertTrue(public.describe(93000002, 3)["needsJpEnemyHash"])
            self.assertEqual(public.quest(93000002, 3, "abc")[1], "JP")
            jp["bond"] += 1
            with self.assertRaisesRegex(Rejected, "不匹配"):
                public.quest(93000002, 3, "abc")

    def test_effects_and_account_limits(self):
        for effect in (dict(funcTargetType="ptRandom"), dict(svals=[dict(ActSetWeight=3)]),
                       dict(svals=[dict(Rate=800)]), dict(funcType="instantDeath")):
            with self.assertRaises(Rejected):
                _inspect_effects([dict(functions=[effect])])
        member = dict(svtId=1, bond_level=2, bond_limit=3, bondValue=28)
        with patch.object(PublicData, "get", return_value=dict(bondGrowth=[10, 20, 30])):
            self.assertEqual(planner._remaining(member, PublicData(self.root)), {"remaining": 2})
            self.assertEqual(planner._remaining(dict(member, bond_level=1), PublicData(self.root)), {})

    def test_effective_points_rank_first(self):
        def record(effective, overflow):
            return dict(forecast={"summary": dict(effective=effective, overflow=overflow)},
                        cost=60, margin=100, turns=[])
        self.assertLess(planner._rank(record(200, 0)), planner._rank(record(100, 900)))

    def test_default_support_pool_is_separate_from_ownership(self):
        raw = sample_box()
        del raw["supports"]
        self.path.write_text(json.dumps(raw), encoding="utf-8")
        box = planner._account(self.root)
        self.assertEqual(len(box["supports"]), 5)
        self.assertNotIn(2800100, box["servants"])
        self.assertIn(2800100, {m["svtId"] for m in box["supports"]})

    @unittest.skipUnless(os.environ.get("MAAFGO_TEST_LAPLACE") == "1", "local Laplace")
    def test_two_run_real_replay_and_simulated_launch(self):
        # Chaldea Combat Uniform is in the bundled public data, no Atlas cache required.
        self.path.write_text(json.dumps(sample_box(20)), encoding="utf-8")
        self.args["options"]["jpEnemyHash"] = "1_0501_b174478"
        public = PublicData(ROOT, offline=True)
        with patch.object(planner, "PublicData", return_value=public), patch.object(
                self.runner, "status", return_value=dict(status="completed", runId="demo", progress={"completed": 2})):
            output = []
            code = run(self.api, self.args, execute=True, emit=output.append)
        self.assertEqual(code, 0, output[-1])
        self.launch.assert_called_once()
        job = self.launch.call_args.args[0]
        self.assertEqual(job.count, 2)
        self.assertTrue(job.override["执行自动编队"]["attach"]["farm_strict"])
        self.assertEqual(job.action, "auto_battle_repeat")
        result = next(item for item in output if "replay" in item)
        self.assertEqual(len(result["replay"]), 3)
        self.assertEqual(result["data"]["_maaFarm"]["enemySource"], "JP")
