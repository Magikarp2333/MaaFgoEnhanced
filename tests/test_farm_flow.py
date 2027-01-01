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
from battle_editor.farm.laplace import PublicData, Rejected, _inspect_effects, check_quest
from battle_editor.bond_optimizer import BondPlanner
from battle_editor.box_accounts import bind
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


def grand_rider_box():
    def rider(sid):
        return dict(svtId=sid, lv=120 if sid == 400300 else 90, tdLv=5, skillLvs=[10]*3,
                    atkFou=2000, hpFou=2000, limitCount=4, appendLvs=[0, 10, 0, 0, 0])
    def ce(eid, lv=100):
        return dict(id=eid, lv=lv, limitBreak=True)
    team = [rider(i) for i in (400100, 400300, 403200, 403500, 403800, 403900, 404200, 404300)]
    equips = [ce(9400480), ce(9300320, 80), ce(9401970)]
    team[1]["grand"] = dict(grandGraphId=10004, equip1=equips[0], equip2=equips[1], equip3=equips[2],
                            grandBondEquipSkillChange=True)
    return dict(region="CN", servants=team, supports=[rider(403200)], equips=equips, mysticCodes={"20": 10})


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

    def test_cli_rotation_only_previews_and_preserves_budget_and_sample(self):
        self.args.update(questId=94149831, phase=1)
        self.args["options"].update(attacker=400300, jpEnemyHash="1_0613_f3050c0")
        with patch.object(self.api, "call", return_value={"canStart": True}) as invoke:
            self.assertEqual(run(self.api, self.args, rotation="reserve", max_ap=80, emit=lambda _: None), 0)
            invoke.assert_called_once_with("preview_job", {
                "kind": "farm_rotate", "options": dict(questId=94149831, phase=1, maxAP=80, count=2,
                    rotation="reserve", attacker=400300, maxTrials=1, maxStormPods=0, offline=True,
                    jpEnemyHashes={"94149831": "1_0613_f3050c0"})})
            with self.assertRaisesRegex(ValueError, "预设"):
                self.args["options"]["grandBondMode"] = "auto"
                run(self.api, self.args, rotation="replan", max_ap=80, execute=True)
            self.assertEqual(invoke.call_count, 1)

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

    def test_bound_fixed_party_tolerates_only_unrelated_box_changes(self):
        self.mock_engine()
        home, _ = bind(self.root, "123456789012", adopt=True)
        path = home / "config/Farm/CN/box.json"
        key, state = self.search()
        self.assertEqual(state["status"], "ready", state.get("message"))
        data = state["result"]["data"]
        self.assertIn("partyDigest", data["_maaFarm"])
        # This is what a previously saved full-BOX-only project would contain.
        legacy = deepcopy(data)
        meta = legacy["_maaFarm"]
        for k in ("partyDigest", "bondAliases", "planDigest"):
            meta.pop(k)
        meta["planDigest"] = planner.fingerprint(legacy)
        planner.check_saved(self.root, "cn", legacy, 1)
        changed = sample_box()
        owned = planner._owned_ids(data["team"])
        next(m for m in changed["servants"] if m["svtId"] not in owned)["tdLv"] = 2
        changed["equips"].append(dict(id=9400480, lv=1, limitBreak=False))
        changed["mysticCodes"]["20"] = 5
        changed["supports"].append(dict(changed["supports"][0], svtId=504500))
        path.write_text(json.dumps(changed))
        with self.assertRaisesRegex(EditorError, "BOX"):
            planner.check_saved(self.root, "cn", legacy, 1)
        request = self.api.call("farm_prepare", key)["request"]
        preview = self.api.call("preview_job", request)
        self.assertTrue(preview["canStart"], preview.get("blockers"))

        reserve = data["team"]["backupSvts"][0]["svtId"]
        with patch("battle_editor.weekly_progress.live_caps", return_value={reserve}):
            with self.assertRaisesRegex(EditorError, "满绊"):
                planner.check_saved(self.root, "cn", data, 1)
        for field in ("support", "code", "reserve", "board", "stats", "attacker"):
            with self.subTest(field=field):
                stale = deepcopy(changed)
                members = {m["svtId"]: m for m in stale["servants"]}
                if field == "support":
                    stale["supports"][0]["skillLvs"][0] = 9
                elif field == "code":
                    stale["mysticCodes"]["210"] = 9
                elif field == "reserve":
                    members[reserve]["remaining"] = 0
                elif field == "board":
                    stale["classBoards"] = {"1": {"enhancedSquares": [1]}}
                elif field == "stats":
                    stale["classStatistics"] = [dict(classId=1, type=1, typeVal=1)]
                else:
                    members[2300500]["lv"] = 70
                path.write_text(json.dumps(stale))
                with self.assertRaisesRegex(EditorError, "BOX"):
                    planner.check_saved(self.root, "cn", data, 1)
        with self.assertRaisesRegex(EditorError, "BOX"):
            self.api.call("start_job", {"planId": preview["planId"]})
        self.launch.assert_not_called()
        other, _ = bind(self.root, "210987654321")
        (other / "config/Farm/CN").mkdir(parents=True)
        (other / "config/Farm/CN/box.json").write_text(json.dumps(sample_box()))
        with self.assertRaisesRegex(EditorError, "BOX"):
            planner.check_saved(self.root, "cn", data, 1)

    def test_party_digest_covers_grand_slots_and_shared_bond(self):
        box = planner.normalize_box(grand_rider_box())
        owner = box["servants"][400300]
        team = dict(onFieldSvts=[dict(owner["grand"], svtId=400300, supportType="none")],
                    backupSvts=[], mysticCode=dict(mysticCodeId=20))
        expected = planner._party_digest(box, team, [400301])
        for slot in ("equip1", "equip2", "equip3"):
            changed = deepcopy(box)
            changed["equips"][owner["grand"][slot]["id"]]["lv"] -= 1
            self.assertNotEqual(planner._party_digest(changed, team, [400301]), expected)
        box["servants"][400301] = dict(owner, svtId=400301, remaining=0)
        self.assertNotEqual(planner._party_digest(box, team, [400301]), expected)

    def test_workshop_uses_recent_formation_limit(self):
        from battle_editor import current_quest_screen as ocr
        self.mock_engine()
        team = dict(screen="formation", lines=[], message="队伍确认", screenLimits=dict(costUsed=91, costMax=113))
        with patch.object(ocr, "capture_quest_screen", return_value=team):
            self.api.call("capture_quest", {})
        with patch.object(planner, "resolve_cost", wraps=planner.resolve_cost) as resolve:
            _, result = self.search()
        self.assertEqual(result["status"], "ready", result.get("message"))
        resolve.assert_called_once_with(self.root.resolve(), None, 113)

    def test_cancellation_before_any_save(self):
        import threading
        ready, release = threading.Event(), threading.Event()
        def work(*args, notify, observed_cost=None):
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
            self.assertEqual(public.quest(93000002, 3), public.quest(93000002, 3, "abc"))
            self.assertFalse(public.describe(93000002, 3)["needsJpEnemyHash"])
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

    def lancer_box(self):
        box = sample_box()
        del box["supports"]
        for sid in (300400, 303000, 303500, 304000, 304700, 304800):
            box["servants"].append(dict(box["servants"][0], svtId=sid))
        return box

    def test_manual_class_applies_to_both_replays_and_saved_plan(self):
        engine = self.mock_engine()
        sample = self.root / "config/Farm/public/CN/quest/93000002_3.json"
        quest = json.loads(sample.read_text())
        sample.write_text(json.dumps(dict(quest, stages=quest["stages"][:1])))
        box = self.lancer_box()
        self.path.write_text(json.dumps(box))
        self.args["options"].update(grandClass="lancer", attacker=300400, exclude=[300100])
        key, state = self.search()
        self.assertEqual(state["status"], "ready", state)
        self.assertEqual(engine.verify.call_count, 2)
        for call in engine.verify.call_args_list:
            members = call.args[1]
            self.assertEqual(len(members), 6)
            self.assertTrue(all(m["svtId"] in {300400, 303000, 303500, 304000, 304700, 304800}
                                for m in members))
        self.assertEqual(state["result"]["data"]["_maaFarm"]["grandClass"], "lancer")
        self.api.call("farm_prepare", key)
        # A class filter must not silently change what the BOX digest covers.
        box["servants"][0]["lv"] -= 1
        self.path.write_text(json.dumps(box))
        with self.assertRaisesRegex(EditorError, "BOX"):
            self.api.call("farm_prepare", key)

    def test_grand_quest_preview_requires_matching_sample_and_cannot_execute(self):
        box = self.lancer_box()
        box["equips"] = []  # No ordinary NP solution. Do not invent Grand CE charge.
        self.path.write_text(json.dumps(box))
        self.args.update(questId=94146801, phase=1)
        self.args["options"].update(attacker=300400, maxTrials=2)
        rules = [dict(restriction=dict(type=t, rangeType="equal", targetVals=[101], targetVals2=[]))
                 for t in ("myGrandSvt", "individuality")]
        wave = dict(wave=1, fieldAis=[{"id": 1}], originalScript={"startBattleSkip": 1}, enemies=[])
        q = dict(id=94146801, phase=1, type="event", name="枪冠", afterClear="repeatLast", bond=3164,
                 restrictions=rules, stages=[wave])
        enemy = dict(deck="enemy", name="目标", hp=5000, svt={"className": "lancer"},
                     enemyScript={"deathType": "stand", "appear": True})
        jp = dict(q, enemyHash="sample", stages=[dict(wave, enemies=[enemy] * 3)])
        for region, document in (("CN", q), ("JP", jp)):
            sample = self.root / f"config/Farm/public/{region}/quest/94146801_1.json"
            sample.parent.mkdir(parents=True)
            sample.write_text(json.dumps(document))
        info = self.api.call("farm_quest", {"questId": 94146801, "phase": 1, "offline": True})
        self.assertEqual(info["grandClass"], "lancer")
        self.assertTrue(info["previewOnly"])
        self.assertFalse(info["needsJpEnemyHash"])
        with self.assertRaisesRegex(Rejected, "jpEnemyHash"):
            PublicData(self.root, offline=True).quest(94146801, 1, "wrong", allow_preview=True)
        with self.assertRaises(Rejected):
            PublicData(self.root, offline=True).quest(94146801, 1, "sample")
        with patch.object(planner, "Laplace") as engine:
            key, state = self.search()
            engine.assert_not_called()
        self.assertEqual(state["status"], "ready", state)
        result = state["result"]
        self.assertTrue(result["previewOnly"])
        self.assertEqual(result["stats"]["passed"], 0)
        self.assertGreater(result["stats"]["candidates"], 0)
        self.assertEqual(result["turns"], [])
        self.assertEqual(result["replay"], [])
        self.assertNotIn("_maaFarm", result["data"])
        team = result["data"]["team"]
        lineup = team["onFieldSvts"] + team["backupSvts"]
        self.assertEqual(len(lineup), 6)
        self.assertTrue(all(m["svtId"] // 100000 == 3 for m in lineup))
        with self.assertRaisesRegex(EditorError, "冠位"):
            self.api.call("farm_prepare", key)
        self.assertFalse(list((self.root / "config/Battle").glob("*.json")))
        self.launch.assert_not_called()

        for change in (dict(targetVals=[104]), dict(type="svtNum"), dict(rangeType="notEqual")):
            wrong = deepcopy(jp)
            wrong["restrictions"][1]["restriction"].update(change)
            sample.write_text(json.dumps(wrong))
            with self.assertRaisesRegex(Rejected, "出战限制"):
                PublicData(self.root, offline=True).describe(94146801, 1)

    def mock_grand_lancer(self, *, active=False):
        box = self.lancer_box()
        owner = next(s for s in box["servants"] if s["svtId"] == 300400)
        def ce(eid):
            return dict(id=eid, lv=80, limitBreak=True)
        owner.update(lv=100, grand=dict(grandGraphId=10003, equip1=ce(9400480), equip2=ce(9300630),
                                       equip3=ce(9401970), grandBondEquipSkillChange=active))
        box["equips"].extend(ce(eid) for eid in (9400480, 9300630, 9401970))
        box["supports"] = [dict(owner, lv=100)]
        self.path.write_text(json.dumps(box))
        self.args.update(questId=94146801, phase=1)
        self.args["options"].update(grandBondMode="np50", attacker=300400)
        wave = dict(wave=1, enemies=[dict(deck="enemy", hp=500, svt={"className": "lancer"})])
        quest = dict(id=94146801, phase=1, type="event", afterClear="repeatLast", name="枪冠", bond=3164,
                     extraDetail=dict(isUseGrandBoard=1), stages=[wave])
        if active:
            from battle_editor.farm.routes import _grand_identity
            stage = _grand_identity(94146801, 1)
            quest.update(name=stage["name"], warId=stage["warId"], recommendLv=stage["difficulty"],
                         openedAt=1, closedAt=4102444800, consume=40, consumeType="apAndItem",
                         consumeItem=[dict(item=dict(id=49, type="stormpod"), amount=1)])
        graph = dict(id=10003, condSvtLv=100, condSkillLv=10,
                     details=[dict(baseClassId=3, grandClassId=10003)])
        public = self.enterContext(patch.object(planner, "PublicData")).return_value
        public.quest.return_value = (quest, "CN")
        def get(kind, identity=None):
            if kind == "grand_graph":
                return [graph]
            if kind == "servant":
                return dict(classId=3, bondEquip=9300630)
            self.assertEqual((kind, identity), ("equip", 9401970))
            return dict(collectionNo=1, skills=[dict(functions=[dict(funcType="servantFriendshipUp")])])
        public.get.side_effect = get
        factory = self.enterContext(patch.object(planner, "GrandLaplace"))
        fake = factory.return_value
        fake.public = public
        def engine(source, grand, q):
            fake.grand = grand
            return fake
        factory.side_effect = engine
        fake.verify.return_value = [dict(damage=[dict(hp=500, damage=1234)])]
        return fake, ce

    def test_grand_fixed_party_rechecks_longer_batch_without_rewriting_plan(self):
        self.mock_grand_lancer(active=True)
        self.args["options"]["count"] = 3
        key, state = self.search()
        self.assertEqual(state["status"], "ready", state)
        request = self.api.call("farm_prepare", key)["request"]
        before = self.api.storage.read_battle(request["name"])
        self.assertEqual(before["data"]["_maaFarm"]["count"], 3)
        path = self.root / "config/Tactics/projects" / request["name"]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(dict(sha256=request["hash"], refills={"blue": 8})))
        request["options"].update(count=12, maxStormPods=3, limits={"refills": {"blue": 6}})
        blocked = self.api.call("preview_job", request)
        self.assertFalse(blocked["canStart"])
        self.assertIn("风暴罐", str(blocked["blockers"]))
        request["options"]["maxStormPods"] = 12
        preview = self.api.call("preview_job", request)
        self.assertTrue(preview["canStart"], preview)
        self.assertEqual(preview["validation"]["grandBondForecast"]["runs"], 12)
        self.assertEqual(preview["policy"]["apRequired"], 480)
        self.assertEqual(preview["policy"]["stormPodsRequired"], 12)
        self.assertEqual(preview["policy"]["refills"], {"blue": 6})
        self.assertEqual(self.api.storage.read_battle(request["name"])["data"], before["data"])
        for invalid in (True, 0, 1000):
            with self.assertRaises(EditorError):
                planner.check_saved(self.root, "cn", before["data"], invalid)
        tampered = deepcopy(before["data"])
        tampered["_maaFarm"]["count"] = 12
        with self.assertRaisesRegex(EditorError, "作业内容已变化"):
            planner.check_saved(self.root, "cn", tampered, 12)
        self.path.write_text(json.dumps(sample_box()))
        with self.assertRaisesRegex(EditorError, "BOX"):
            self.api.call("start_job", {"planId": preview["planId"]})
        self.launch.assert_not_called()

    def test_exchange_requires_bound_account_and_exact_explicit_single_use_budget(self):
        self.mock_grand_lancer(active=True)
        key, state = self.search()
        self.assertEqual(state["status"], "ready", state)
        request = self.api.call("farm_prepare", key)["request"]
        options = request["options"]
        options.update(count=49, maxStormPods=49)
        ordinary = self.api._plan(request)
        self.assertNotIn("stormExchange", ordinary.snapshot)
        self.assertNotIn("storm_exchange", ordinary.override[ordinary.entry]["attach"])
        for amount in (0, True, 1.5, "40", 41, 30):
            options["stormPodExchange"] = amount
            with self.assertRaises(ValueError):
                self.api.call("preview_job", request)
        options["stormPodExchange"] = 40
        blocked = self.api.call("preview_job", request)
        self.assertFalse(blocked["canStart"])
        self.assertIn("绑定", str(blocked["blockers"]))
        _, info = bind(self.root, "123456789012", adopt=True)
        key, state = self.search()
        self.assertEqual(state["status"], "ready", state)
        request = self.api.call("farm_prepare", key)["request"]
        request["options"].update(count=49, maxStormPods=49, stormPodExchange=40)
        preview = self.api.call("preview_job", request)
        self.assertTrue(preview["canStart"], preview)
        self.assertEqual(preview["policy"]["maxManaPrisms"], 400)
        self.assertEqual(preview["policy"]["stormPodExchange"], 40)
        self.assertIn("mana_prisms", [item["code"] for item in preview["risks"]])
        self.api.call("start_job", {"planId": preview["planId"]})
        job = self.launch.call_args.args[0]
        self.assertEqual(job.override[job.entry]["attach"]["storm_exchange"], 40)
        self.assertEqual(job.snapshot["stormExchange"]["tag"], info["tag"])
        self.assertEqual(job.snapshot["stormExchange"]["stage"]["stormPods"], 1)
        self.assertNotIn("stormPodExchange", job.battle_options)
        self.assertTrue(job.battle_options["stopOnBondMax"])
        self.assertEqual(job.policy["refills"], {})
        from battle_editor.local_runner import write_policy
        from battle.runtime.run_policy import load_policy
        write_policy(self.root, job.snapshot)
        with patch.dict(os.environ, MAAFGO_PROGRESS_DIR=str(self.root)):
            saved = load_policy(dict(chaldea_import_source=job.name, farm_strict=True), self.root.resolve())
            self.assertEqual(saved.storm_exchange, job.snapshot["stormExchange"])
            with patch.object(sys, "path", [str(ROOT / "agent/custom"), *sys.path]):
                self.check_exchange_worker(job, saved)
        second = self.api.call("preview_job", request)
        bind(self.root, "210987654321")
        with self.assertRaises((EditorError, ValueError)):
            self.api.call("start_job", {"planId": second["planId"]})
        self.launch.assert_called_once()

    def check_exchange_worker(self, job, policy):
        from unittest.mock import Mock
        import storm_exchange as worker
        from modules.farm.storm_pods import Offer

        ctx = Mock()
        ctx.tasker.stopping = False
        ctx.get_task_job.return_value.job_id = 314
        args = job.override[job.entry]["action"]["param"]["custom_action_param"]
        (self.root / "run.id").write_text("mock")
        with (patch.object(worker, "instance_root", return_value=self.root.resolve()),
              patch.object(worker, "resolve_resource_package", return_value="cn"),
              patch.dict(worker.run_policy.ACTIVE, {314: policy}),
              patch.object(worker, "FarmCheckpoint") as scanner):
            scanner.return_value.sx = scanner.return_value.sy = 1.0
            for limit, count in ((None, 49), (39, 49), (40, 50)):
                with self.assertRaisesRegex(ValueError, "授权"):
                    worker.start_exchange(ctx, args, policy, limit, count)
            screen = worker.start_exchange(ctx, args, policy, 40, 49).screen
            with self.assertRaises(FileExistsError):
                worker.start_exchange(ctx, args, policy, 40, 49)
            screen.shop = Mock()
            with patch.object(worker, "cn_day", return_value="2099-01-01"), self.assertRaises(ValueError):
                screen.open_shop()
            screen.shop.open.assert_not_called()
            progress = self.root / "progress.json"
            progress.write_text(json.dumps(dict(battle=1, battleResult="defeat")))
            with self.assertRaises(ValueError):
                screen.victory(1)
            progress.write_text(json.dumps(dict(battle=1, battleResult="victory")))
            screen.victory(1)
            with self.assertRaises(ValueError):
                screen.confirm(Offer(40, 400), 9)
            screen.shop.confirm.assert_not_called()
            progress.write_text(json.dumps(dict(stormPending=9, stormPodsBought=0)))
            screen.confirm(Offer(40, 400), 9)
            screen.shop.confirm.assert_called_once()
            (self.root / "policy.json").write_text("{}")
            with self.assertRaises(ValueError):
                screen.confirm(Offer(40, 400), 9)
            screen.shop.confirm.assert_called_once()

    def test_registered_grand_must_survive_both_replays_and_cost_optimization(self):
        fake, ce = self.mock_grand_lancer()
        key, state = self.search()
        self.assertEqual(state["status"], "ready", state)
        self.assertEqual(fake.verify.call_count, 2)
        result = state["result"]
        self.assertTrue(result["grand"]["verified"] and result["grand"]["switchRequired"])
        self.assertEqual(result["stats"]["passed"], 1)
        self.assertTrue(result["previewOnly"])
        self.assertNotIn("_maaFarm", result["data"])
        for call in fake.verify.call_args_list:
            team = call.args[1]
            self.assertEqual(len(team), 6)
            own, = [s for s in team if s.get("grandSvt") and s["supportType"] == "none"]
            support, = [s for s in team if s["supportType"] == "friend"]
            self.assertTrue(own["classBoardData"]["grandBondEquipSkillChange"])
            self.assertFalse(support["classBoardData"]["grandBondEquipSkillChange"])
            self.assertEqual(own["equip3"], ce(9401970))
        data = result["data"]["team"]
        members = data["onFieldSvts"] + data["backupSvts"]
        row = members[result["grand"]["slot"] - 1]
        self.assertEqual([row[k] for k in ("equip1", "equip2", "equip3")],
                         [ce(i) for i in (9400480, 9300630, 9401970)])
        costs = {x["id"]: x["cost"] for x in self.catalog["servants"] + self.catalog["equips"]}
        self.assertEqual(result["cost"], sum(costs[m["svtId"]] + (costs[m["equip1"]["id"]] if m.get("equip1") else 0)
                                             for m in members if m["supportType"] == "none"))
        with self.assertRaisesRegex(EditorError, "冠位"):
            self.api.call("farm_prepare", key)
        fake.verify.side_effect = Rejected("开场效果缺失")
        _, failed = self.search()
        self.assertEqual(failed["status"], "failed")
        self.assertIn("开场效果缺失", failed["details"]["rejections"])
        self.launch.assert_not_called()

    def test_invalid_grand_class_and_empty_pools_do_not_widen_search(self):
        for value in (False, None, [], "unknown", "archer"):
            with self.subTest(value=value), self.assertRaisesRegex(EditorError, "冠位职阶"):
                planner.settings("cn", 94146801, 1, {"grandClass": value})
        self.mock_engine()
        self.args["options"].update(grandClass="lancer", attacker=300400)
        box = self.lancer_box()
        box["supports"] = sample_box()["supports"]
        self.path.write_text(json.dumps(box))
        self.assertIn("助战池", self.search()[1]["message"])
        self.path.write_text(json.dumps(self.lancer_box()))
        self.args["options"]["exclude"] = [300100, 303000, 304000]
        self.assertIn("至少五名", self.search()[1]["message"])
        self.args["options"]["attacker"] = 2300500
        self.assertIn("指定打手", self.search()[1]["message"])

    def test_six_enemy_field_only_for_grand_preview(self):
        enemy = dict(deck="enemy", hp=100, enemyScript={"leader": True, "deathType": "stand"})
        wave = dict(wave=1, enemyFieldPosCount=6, enemies=[enemy] * 6, fieldAis=[{"id": 1}])
        quest = dict(type="event", afterClear="repeatLast", stages=[wave])
        check_quest(quest, grand_preview="rider")
        with self.assertRaises(Rejected):
            check_quest(quest)
        for change in (dict(afterClear="close"), dict(isNpcOnly=True),
                       dict(stages=[dict(wave, enemyFieldPosCount=3)]),
                       dict(restrictions=[{"restriction": {"type": "svtNum"}}])):
            with self.assertRaises(Rejected):
                check_quest({**quest, **change}, grand_preview="rider")

    @unittest.skipUnless(os.environ.get("MAAFGO_TEST_GRAND_PUBLIC"), "local Grand Laplace and public cache")
    def test_active_grand_prepare_requires_pod_budget_and_unchanged_preset(self):
        self.path.write_text(json.dumps(grand_rider_box()), "utf8")
        public = PublicData(ROOT, offline=True)
        public.home = Path(os.environ["MAAFGO_TEST_GRAND_PUBLIC"]).resolve().parent
        self.enterContext(patch.object(planner, "PublicData", return_value=public))
        self.args.update(questId=94149831, phase=1)
        self.args["options"].update(attacker=400300)
        key, state = self.search()
        self.assertEqual(state["status"], "ready", state.get("message"))
        result = state["result"]
        self.assertTrue(result["grand"]["verified"])
        self.assertFalse(result["previewOnly"])
        request = self.api.call("farm_prepare", key)["request"]
        self.assertTrue(request["options"]["stopOnBondMax"])
        for extra in ({}, {"maxStormPods": 1}):
            preview = self.api.call("preview_job", {**request, "options": {**request["options"], **extra}})
            self.assertFalse(preview["canStart"])
            self.assertNotIn("planId", preview)
            self.assertIn("风暴罐", str(preview["blockers"]))
        request["options"].update(maxStormPods=2, stopOnBondMax=False)
        preview = self.api.call("preview_job", request)
        self.assertTrue(preview["canStart"], preview)
        self.assertTrue(preview["options"]["stopOnBondMax"])
        self.assertEqual(preview["policy"]["stormPodsRequired"], 2)
        self.assertEqual(preview["policy"]["apRequired"], 80)
        self.assertEqual({r["code"] for r in preview["risks"]}, {"ap", "formation", "storm"})
        request["options"].update(count=6, maxStormPods=6)
        preview = self.api.call("preview_job", request)
        self.assertTrue(preview["canStart"], preview)
        self.assertEqual(preview["validation"]["grandBondForecast"]["runs"], 6)
        self.assertEqual(preview["policy"]["apRequired"], 240)
        preset = grand_rider_box()
        preset["servants"][1]["grand"]["grandBondEquipSkillChange"] = False
        self.path.write_text(json.dumps(preset), "utf8")
        with self.assertRaisesRegex(EditorError, "BOX"):
            self.api.call("start_job", {"planId": preview["planId"]})
        self.launch.assert_not_called()

    @unittest.skipUnless(os.environ.get("MAAFGO_TEST_GRAND_PUBLIC"), "local Grand Laplace and public cache")
    def test_real_grand_rider_three_ce_six_enemies(self):
        """Use a separate public cache. No live account, network or device."""
        public = PublicData(ROOT, offline=True)
        public.home = Path(os.environ["MAAFGO_TEST_GRAND_PUBLIC"]).resolve().parent
        self.path.write_text(json.dumps(grand_rider_box()))
        self.args.update(questId=94149801, phase=1)
        self.args["options"].update(attacker=400300, jpEnemyHash="1_0613_f3050c0")
        with patch.object(planner, "PublicData", return_value=public):
            _, state = self.search()
        self.assertEqual(state["status"], "ready", state.get("details") or state.get("message"))
        result = state["result"]
        self.assertTrue(result["grand"]["verified"])
        self.assertTrue(result["previewOnly"])
        step, = result["replay"]
        self.assertEqual(len(step["damage"]), 6)
        self.assertEqual(step["grand"]["field_skills"], [94149800, 94149805])
        actor = step["grand"]["players"][result["grand"]["slot"] - 1]
        self.assertEqual((actor["battle_class_id"], actor["np"], actor["ce2_id"], actor["ce3_id"]),
                         (10004, 70, 9300320, 9401970))
        self.assertGreaterEqual(step["npBefore"][0]["np"], 100)
        self.assertTrue(all(r["damage"] >= r["hp"] for r in step["damage"]))
        self.launch.assert_not_called()

    @unittest.skipUnless(os.environ.get("MAAFGO_TEST_LAPLACE") == "1", "local Laplace")
    def test_two_run_real_replay_and_simulated_launch(self):
        # Chaldea Combat Uniform is in the bundled public data, no Atlas cache required.
        self.path.write_text(json.dumps(sample_box(20)), encoding="utf-8")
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
