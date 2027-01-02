"""Offline automation through the real job builder, solver, optimizer and native runner."""
from contextlib import nullcontext
from datetime import date
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "agent"), str(ROOT / "tools"), str(ROOT / "tests")]
from test_farm_flow import grand_rider_box, sample_box
from battle_editor.box_accounts import bind
from battle_editor.farm import automation as auto, planner, routes
from battle_editor.bond_optimizer import BondPlanner
from battle_editor.local_runner import NativeRunner
from battle_editor.native_jobs import build_job
from battle_editor.storage import BattleStorage
from mission_solver import live
from mission_solver.data_loader import weekly_entry
from modules.farm import quest_match
from project_mcp import Backend


DAY = "2026-12-29"
WEEK = weekly_entry("CN", date.fromisoformat(DAY))
GOALS = [dict(g, id=str(g["id"])) for g in WEEK[1]["missions"]]


def left(*counts):
    return dict(zip([g["id"] for g in GOALS], counts, strict=True))


class Readings(unittest.TestCase):
    def test_two_similar_goals_and_wrapped_text(self):
        def word(text, y, x=100):
            return dict(text=text, box=[x, y, 280, 22], score=.97)
        words = [word(GOALS[2]["description"], 150), word("１8／２０", 176, 800),
                 word(GOALS[3]["description"], 275), word("18/40", 300, 800),
                 word(GOALS[4]["description"][:18], 410), word(GOALS[4]["description"][18:], 445),
                 word("已领取", 438, 870), word("领取", 590)]
        self.assertEqual(live.read_rows(GOALS, words), {"2003433": 2, "2003434": 22, "2003435": 0})
        with self.assertRaises(ValueError):
            live.read_rows(GOALS, [words[0], word("18/40", 176)])

    def test_never_invent_a_missing_or_regressed_value(self):
        self.assertFalse(live.read_rows(GOALS, [dict(text="15/15", box=[800, 200, 88, 20], score=.97)]))
        for invalid in ({}, left(0, 1, 2, 0, 0, 0), left(0, True, 0, 0, 0, 0)):
            with self.assertRaises(ValueError):
                live.validate_reading(GOALS, invalid, left(0, 1, 1, 0, 0, 0))

    def test_navigation_templates_all_week_and_restrictions(self):
        index = {r["questId"]: r for r in quest_match.read_index(quest_match.BUNDLED)["quests"]}
        for day in ("2026-12-28", "2026-12-29", "2026-12-30", "2026-12-31",
                    "2027-01-01", "2027-01-02", "2027-01-03"):
            stages = routes.daily_stages(ROOT, day)
            self.assertEqual(len(stages), 11)
            for qid, stage in stages.items():
                self.assertEqual(stage["ap"], index[qid]["ap"])
                self.assertEqual(stage["name"][-2:], index[qid]["name"][-2:])
                _, overrides, select = routes.navigation(ROOT, stage)
                self.assertEqual(overrides[-1][select]["next"], ["迦门-副本选择完毕"])
            for kind in ("ember", "training"):
                stage = live.daily(day, kind)
                _, overrides, select = routes.navigation(ROOT, stage)
                self.assertEqual(overrides[-1][select]["next"], ["迦门-副本选择完毕"])
        stages = routes.available(ROOT, DAY, [93000003, 93000109], 100)
        self.assertEqual(list(stages), [93000003])
        with self.assertRaises(ValueError):
            live.next_battle(DAY, GOALS, left(0, 0, 0, 0, 5, 7), stages)
        self.assertEqual(live.daily(DAY, "ember")["questId"], 94061606)
        self.assertEqual(live.daily(DAY, "training")["questId"], 94006809)

    def test_auto_catalog_only_lists_known_routes(self):
        with patch.object(routes, "cn_day", return_value=DAY):
            catalog = routes.auto_catalog(ROOT)
        self.assertEqual(catalog["day"], DAY)
        stages = {r["questId"]: r for r in catalog["stages"]}
        self.assertEqual(len(stages), len(catalog["stages"]))
        self.assertEqual(stages[93000002]["kind"], "free")
        self.assertEqual(stages[94061640]["kind"], "daily")
        self.assertTrue(all(r["ap"] > 0 for r in stages.values()))

    def test_all_free_routes_have_a_single_selection_exit(self):
        stages = routes.available(ROOT, DAY)
        self.assertGreater(len(stages), 250)
        for stage in stages.values():
            if "daily" not in stage:
                entry, overrides, select = routes.navigation(ROOT, stage)
                self.assertEqual(entry, "章节导航")
                self.assertEqual(overrides[-1][select]["next"], ["关卡选择-确认进入助战界面"])

    def test_bordeaux_punctuation_alias_requires_exact_id_target_and_unique_title(self):
        qid = 93000110
        index = dict(id=qid, warId=101, name="美酒，干杯", phase=3, ap=7,
                     openedAt=0, closedAt=2147483647)
        case = dict(name="美酒干杯", pipeline_override={
            "地图坐标导航": {"attach": {"quests": "波尔多"}},
            "关卡选择": {"template": "map/Orleans/美酒干杯.png"}})
        cases = [case]
        rows = [index]
        with patch.object(routes, "_load_json", return_value=rows), patch.object(
                routes.json, "loads", return_value={"option": {
                    title: {"cases": cases} for title in ("冬木", "奥尔良")}}):
            def available():
                return routes.available(ROOT, DAY, [qid], max_war=101)

            stage = available()[qid]
            self.assertEqual(stage["name"], "美酒，干杯")
            self.assertEqual(stage["optionName"], "美酒干杯")
            cases.append(dict(case, name=index["name"]))
            self.assertNotIn(qid, available())
            cases.pop()
            rows.append(dict(index, id=93000111, name=case["name"]))
            self.assertNotIn(qid, available())
            rows.pop()
            with patch.dict(case["pipeline_override"]["关卡选择"], template="map/Orleans/其他.png"):
                self.assertNotIn(qid, available())
            with patch.dict(case["pipeline_override"]["地图坐标导航"]["attach"], quests="马赛"):
                self.assertNotIn(qid, available())
            qid = index["id"] = 93000111
            self.assertNotIn(qid, available())

    def test_ambiguous_support_and_mismatched_evidence_block_rotation(self):
        own = [dict(svtId=i, supportType="none") for i in (1, 2, 4, 5, 6)]
        data = dict(team=dict(onFieldSvts=own[:2]+[dict(svtId=3, supportType="friend")], backupSvts=own[2:]))
        for slots, columns in (([], []), ([3], [3]), ([5], [3]), ([6, 6], [5, 5]), ([True], [1])):
            with self.assertRaises(ValueError):
                auto.capped(data, dict(stopReason="bond_max", bondSlots=slots, bondColumns=columns))
        self.assertEqual(auto.capped(data, dict(stopReason="bond_max", bondSlots=[4, 6], bondColumns=[3, 5])), {4, 6})


REJECTED = dict(failed=True, stopReason="support_unavailable", battle=1, requested=1,
                completed=0, settledTurns=0, state=None, battleResult=None)


class MemoryTasker:
    def __init__(self, runner, tag, readings, results):
        self.runner, self.tag = runner, tag
        self.readings, self.results = iter(readings), iter(results)
        self.entries, self.lineups, self.policies = [], [], []
        self.mission_requests = []
        self.steps = []

    def post_task(self, entry, overrides):
        failed = False
        self.entries.append(entry)
        folder = Path(self.runner.temp.name)
        if auto.CHECK in overrides[-1]:
            cmd = overrides[-1][auto.CHECK]["attach"]
            self.steps.append(cmd["step"])
            response = {"nonce": cmd["nonce"]}
            if cmd["step"] == "account":
                response["tag"] = (getattr(self.runner, "test_relogin_tag", self.tag)
                                   if "relogin" in self.steps else self.tag)
            if cmd.get("readPods"):
                response.update(podsCurrent=getattr(self.runner, "test_pods", 7),
                                apCurrent=getattr(self.runner, "test_ap", 150))
            if cmd["step"] == "home" and "relogin" in self.steps:
                response.update(getattr(self.runner, "test_after", {}))
            if cmd["step"] == "weekly":
                self.mission_requests.append(cmd["missionIds"])
                response["remaining"] = next(self.readings)
            if cmd["step"] == "support":
                select = cmd["select"]
                if isinstance(select, dict):
                    assert entry == "冠位戴冠战-开始"
                    end = "戴冠战-先下滑到最下面"
                    response["grandStage"] = select
                else:
                    end, = overrides[-3][select]["next"]
                assert overrides[-2][end]["next"] == [auto.CHECK]
            (folder / "route.json").write_text(json.dumps(response), "utf8")
        elif entry == "原生自动战斗_多次入口":
            policy = json.loads((folder / "policy.json").read_text("utf8"))
            self.policies.append(policy)
            data = BattleStorage(self.runner.root).read_battle(policy["name"])["data"]
            team = data["team"]
            self.lineups.append([m["svtId"] for m in team["onFieldSvts"]+team["backupSvts"]])
            assert overrides[-1]["执行自动编队"]["attach"]["farm_strict"]
            pod = overrides[-1]["原生战斗-风暴罐配置"]["attach"]
            assert pod["use_storm_pod"] is False
            meta = data.get("_maaWeekly") or data["_maaFarm"]
            assert pod.get("ordeal_entry_pod", False) is (meta["questId"] == 94137201)
            if any(row.get("grandSvt") for row in team["onFieldSvts"]+team["backupSvts"]):
                for node in ("执行自动编队", "Chaldea助战action"):
                    assert overrides[-1][node]["attach"]["farm_grand"]
                assert pod.get("grand_entry_pod", False) is (data["_maaFarm"]["grandStage"]["stormPods"] == 1)
            assert overrides[-1]["结算-羁绊满停止"]["enabled"]
            assert not overrides[-1][entry]["attach"]["bond_flame_enabled"]
            receipt = dict(completed=1, battleResult="victory")
            receipt.update(next(self.results))
            failed = receipt.pop("failed", False)
            (folder / "progress.json").write_text(json.dumps(receipt), "utf8")
        return SimpleNamespace(wait=lambda: SimpleNamespace(succeeded=not failed, failed=failed))


class AutomationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = planner.build_catalog(ROOT)

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        shutil.copytree(ROOT / "assets/options", self.root / "options")
        home, binding = bind(self.root, "123456789012")
        self.tag = binding["tag"]
        self.box = home / "config/Farm/CN/box.json"
        self.box.parent.mkdir(parents=True)
        self.box.write_text(json.dumps(sample_box()), "utf8")
        self.runner = NativeRunner(self.root, "fake-adb", "no-controller")
        self.addCleanup(self.runner.close)
        self.api = Backend(self.root, self.runner)
        self.enterContext(patch.object(auto, "cn_day", return_value=DAY))
        self.enterContext(patch.object(auto, "weekly_entry", return_value=WEEK))
        self.enterContext(patch.object(planner, "build_catalog", return_value=self.catalog))
        self.enterContext(patch.object(planner, "BondPlanner", side_effect=lambda r, c: BondPlanner(ROOT, c)))

    def simulate(self, readings, results, *, kind="weekly", tag=None, **opts):
        tasker = MemoryTasker(self.runner, tag or self.tag, readings, results)
        self.enterContext(patch.object(auto, "_session", return_value=nullcontext(tasker)))
        preview = self.api.call("preview_job", dict(kind=kind, options={"count": 8, "maxAP": 90, **opts}))
        self.assertTrue(preview["canStart"], preview)
        expected = {"ap", "formation"}
        if preview["policy"].get("stormPodsRequired"):
            expected.add("storm")
        self.assertEqual({v["code"] for v in preview["risks"]}, expected)
        self.assertFalse(tasker.entries)
        self.api.call("start_job", {"planId": preview["planId"]})
        self.runner.thread.join(90)
        self.assertFalse(self.runner.thread.is_alive())
        return tasker, self.runner.status()

    def test_ordeal_from_confirmation_and_formation_uses_ocr_without_replacing_quest(self):
        from battle_editor import current_quest_screen as ocr
        card = dict(screen="confirm", lines=["赏金猎人数光年", "AP40", "风暴罐"],
                    screenLimits=dict(apCurrent=150, apMax=150, apCost=40, podsCost=1, podsCurrent=7))
        team = dict(screen="formation", lines=[], message="队伍确认", screenLimits=dict(costUsed=91, costMax=113))
        with patch.object(ocr, "capture_quest_screen", side_effect=[card, team]):
            found = self.api.call("capture_quest", {})
            self.assertEqual((found["questId"], found["phase"], found["stormPods"]), (94137201, 1, 1))
            self.assertEqual(self.api.call("capture_quest", {})["screenLimits"]["costMax"], 113)
        opts = dict(questId=94137201, phase=1, autoStrategy="native", count=3)
        def preview(**edits):
            return self.api.call("preview_job", dict(kind="farm_rotate", options={**opts, **edits}))
        self.assertFalse(preview()["canStart"])
        plan = preview(maxStormPods=3)
        self.assertTrue(plan["canStart"], plan["blockers"])
        self.assertEqual((plan["policy"]["maxAP"], plan["policy"]["stormPodsRequired"]), (120, 3))
        for key, value in dict(costLimit=113, apCurrent=150, costSource="screen", apSource="screen").items():
            self.assertEqual(plan["validation"][key], value)
        self.assertEqual(preview(maxStormPods=3, costLimit=95)["validation"]["costLimit"], 95)
        self.assertFalse(preview(maxStormPods=3, maxAP=119)["canStart"])
        self.assertNotIn("apCost", ocr.recent_limits(self.runner, {**plan["validation"]["stage"], "phase": 2}))
        with patch.object(ocr, "monotonic", return_value=ocr.monotonic()+601):
            self.assertEqual(ocr.recent_limits(self.runner, plan["validation"]["stage"]), {})
        bind(self.root, "123456789013")
        self.assertEqual(ocr.recent_limits(self.runner, plan["validation"]["stage"]), {})

    def test_ordeal_inventory_and_current_ap_bound_each_battle(self):
        opts = dict(kind="farm_rotate", questId=94137201, count=1, maxStormPods=1, autoStrategy="native")
        for energy, pods, expected in ((150, 7, 1), (39, 7, 0), (150, 0, 0), (150, None, 0)):
            with self.subTest(energy=energy, pods=pods):
                self.runner.test_ap, self.runner.test_pods = energy, pods
                device, status = self.simulate([], [{}], **opts)
                self.assertEqual(len(device.lineups), expected, status)
                self.assertEqual(device.entries.count("章节导航"), expected)
                self.assertEqual(status["status"], "completed" if expected else "failed", status)

    def rejected(self, *results):
        return self.simulate([], list(results), kind="farm_rotate", questId=94137201, count=1,
                             maxStormPods=1, autoStrategy="native")

    def test_support_rejection_rechecks_account_resources_and_same_quest_once(self):
        self.runner.test_ap = 88
        self.runner.test_after = dict(apCurrent=89)
        device, status = self.rejected(REJECTED, {})
        self.assertEqual(status["status"], "completed", status)
        self.assertEqual(device.steps, ["account", "home", "support", "relogin", "account", "home", "support", "home"])
        self.assertEqual(device.entries.count("章节导航"), 2)
        self.assertEqual(device.lineups[0], device.lineups[1])
        progress = status["progress"]
        self.assertEqual((progress["completed"], progress["apReserved"], progress["stormPodsReserved"]), (1, 40, 1))

    def test_support_rejection_does_not_replay_after_payment_or_uncertain_ocr(self):
        for changes in (dict(apCurrent=110), dict(podsCurrent=6), dict(apCurrent=None), dict(podsCurrent=None)):
            with self.subTest(changes=changes):
                self.runner.test_after = changes
                device, status = self.rejected(REJECTED)
                self.assertEqual(status["status"], "failed", status)
                self.assertEqual(device.steps[-3:], ["relogin", "account", "home"])
                self.assertEqual(len(device.lineups), 1)
        self.runner.test_relogin_tag = "other"
        device, status = self.rejected(REJECTED)
        self.assertEqual(device.steps[-2:], ["relogin", "account"])
        self.assertIn("账号", status["reason"])

    def test_repeated_refusal_stops_and_other_failures_never_relogin(self):
        device, status = self.rejected(REJECTED, REJECTED)
        self.assertIn("再次失效", status["reason"])
        self.assertEqual(device.steps.count("relogin"), 1)
        for changes in (dict(stopReason=None), dict(battleResult="defeat"), dict(completed=1),
                        dict(settledTurns=1), dict(state={"scene": "battle"}), dict(failed=False)):
            with self.subTest(changes=changes):
                device, status = self.rejected(dict(REJECTED, **changes))
                self.assertEqual(status["status"], "failed", status)
                self.assertNotIn("relogin", device.steps)
                self.assertEqual(len(device.lineups), 1)

    def test_auto_budget_follows_unique_half_price_read_on_current_card(self):
        from battle_editor import current_quest_screen as ocr
        card = dict(screen="detail", lines=["爆炸中心地", "AP2"])
        with patch.object(ocr, "capture_quest_screen", return_value=card):
            found = self.api.call("capture_quest", {})
        self.assertEqual(found["ap"], 2)
        self.assertEqual(found["catalogAP"], 4)
        opts = dict(questId=93000002, count=3, autoStrategy="native")
        plan = self.api.call("preview_job", dict(kind="farm_rotate", options=opts))
        self.assertEqual(plan["policy"]["maxAP"], 6)
        self.assertEqual(plan["validation"]["apSource"], "screen")
        weekly = self.api.call("preview_job", dict(kind="weekly", options={"count": 3}))
        self.assertGreater(weekly["policy"]["maxAP"], 0)
        self.assertEqual(weekly["validation"]["apSource"], "weekly")

    def test_grand_route_preview_requires_budget_available_owner_and_complete_preset(self):
        self.enterContext(patch.object(auto, "cn_day", side_effect=routes.cn_day))
        quest = dict(id=94149831, phase=1, warId=8404, name="冠位钻研战〔骑兵〕 Ⅰ",
                     type="event", afterClear="repeatLast", recommendLv="100", extraDetail={"isUseGrandBoard": 1},
                     openedAt=0, closedAt=4102444800, consume=40, consumeType="apAndItem",
                     consumeItem=[{"item": {"id": 49, "type": "stormpod"}, "amount": 1}])
        public = self.enterContext(patch.object(planner, "PublicData")).return_value
        public.quest.return_value = quest, "CN"
        engine = self.enterContext(patch.object(planner, "GrandLaplace"))
        def preview(**opts):
            return self.api.call("preview_job", dict(kind="farm_rotate", options=dict(
                questId=94149831, count=2, maxAP=80, offline=True, **opts)))
        box = grand_rider_box()
        self.box.write_text(json.dumps(box), "utf8")
        denied = preview()
        self.assertEqual(denied["policy"]["maxStormPods"], 0)
        self.assertIn("风暴罐", str(denied["blockers"]))
        self.assertNotIn("planId", denied)
        full = preview(maxStormPods=2, exclude=[400300])
        self.assertFalse(full["canStart"])
        self.assertIn("本人冠位", str(full["blockers"]))
        del box["servants"][1]["grand"]["equip2"]
        self.box.write_text(json.dumps(box), "utf8")
        missing = preview(maxStormPods=2)
        self.assertIn("三槽礼装", str(missing["blockers"]))
        self.assertNotIn("planId", missing)
        engine.assert_not_called()

    def grand_options(self):
        self.box.write_text(json.dumps(grand_rider_box()), "utf8")
        public = planner.PublicData(ROOT, offline=True)
        public.home = Path(os.environ["MAAFGO_TEST_GRAND_PUBLIC"]).resolve().parent
        self.enterContext(patch.object(planner, "PublicData", return_value=public))
        self.enterContext(patch.object(auto, "cn_day", side_effect=routes.cn_day))
        return dict(questId=94149831, phase=1, jpEnemyHashes={"94149831": "1_0613_f3050c0"},
                    attacker=400300, count=2, maxAP=80, offline=True, maxTrials=1, maxStormPods=2)

    @unittest.skipUnless(os.environ.get("MAAFGO_TEST_GRAND_PUBLIC"), "local Grand Laplace and public cache")
    def test_grand_rejected_support_reenters_same_difficulty_once(self):
        opts = dict(self.grand_options(), count=1, maxAP=40, maxStormPods=1)
        self.runner.test_ap, self.runner.test_pods = 88, 5
        self.runner.test_after = dict(apCurrent=90)
        with patch.object(auto, "monotonic", side_effect=[0, 370]):
            device, status = self.simulate([], [REJECTED, {}], kind="farm_rotate", **opts)
        self.assertEqual(status["status"], "completed", status)
        self.assertEqual(device.entries.count("冠位戴冠战-开始"), 2)
        self.assertEqual(device.lineups[0], device.lineups[1])
        self.assertEqual(status["progress"]["stormPodsReserved"], 1)

    @unittest.skipUnless(os.environ.get("MAAFGO_TEST_GRAND_PUBLIC"), "local Grand Laplace and public cache")
    def test_grand_rotation_replays_new_reserve_preserves_owner_and_support(self):
        device, status = self.simulate([], [dict(stopReason="bond_max", bondSlots=[6], bondColumns=[5]), {}],
                                       kind="farm_rotate", **self.grand_options())
        self.assertEqual(status["status"], "completed", status)
        first, second = device.lineups
        self.assertEqual(first[:3], second[:3])
        self.assertIn(400300, first[:3])
        self.assertNotIn(first[-1], second)
        self.assertEqual(status["progress"]["stormPodsReserved"], 2)
        self.assertEqual(status["progress"]["apReserved"], 80)
        saved = self.api.call("job_history", {"runId": status["runId"]})["progress"]
        self.assertEqual((saved["stormPodsReserved"], saved["apReserved"]), (2, 80))

    @unittest.skipUnless(os.environ.get("MAAFGO_TEST_GRAND_PUBLIC"), "local Grand Laplace and public cache")
    def test_grand_replan_cannot_replace_capped_owner_with_support(self):
        device, status = self.simulate([], [dict(stopReason="bond_max", bondSlots=[1], bondColumns=[1])],
                                       kind="farm_rotate", rotation="replan", **self.grand_options())
        self.assertEqual(status["status"], "failed", status)
        self.assertIn("本人冠位", status["reason"])
        self.assertEqual(len(device.lineups), 1)
        self.assertEqual(status["progress"]["stormPodsReserved"], 1)

    def test_auto_qp_checks_budget_and_only_runs_requested_battles(self):
        opts = dict(autoStrategy="native", questId=94061640, count=2, maxAP=80)
        def preview(**changes):
            return self.api.call("preview_job", dict(kind="farm_rotate", options={**opts, **changes}))
        self.assertFalse(preview(maxAP=79)["canStart"])
        self.assertEqual(preview()["validation"]["boxSource"], "standalone")
        for changes in [dict(autoStrategy="bond"), dict(autoStrategy="bad"), dict(phase=2), dict(questId=1)]:
            with self.assertRaises(ValueError):
                preview(**changes)
        device, status = self.simulate([], [{}, {}], kind="farm_rotate", **opts)
        self.assertEqual(status["status"], "completed", status)
        self.assertFalse(device.mission_requests)
        self.assertEqual(device.entries.count("迦勒底之门-开始"), 2)
        self.assertEqual(status["progress"]["apReserved"], 80)

    def test_daily_to_free_then_replan_and_finish(self):
        readings = [left(4, 3, 8, 12, 5, 8), left(4, 3, 0, 3, 0, 0),
                    left(0, 3, 0, 0, 0, 0), left(0, 0, 0, 0, 0, 0)]
        device, status = self.simulate(readings, [{}, {}, {}])
        self.assertEqual(status["status"], "completed", status)
        self.assertEqual(status["progress"]["remaining"], readings[-1])
        self.assertEqual(status["progress"]["completed"], 3)
        self.assertIn("迦勒底之门-开始", device.entries)
        self.assertEqual(device.entries.count("章节导航"), 2)
        self.assertEqual(len(device.lineups), 3)
        for policy in device.policies:
            self.assertEqual(policy["limits"], dict(refills={}, flameLimits={}, seals=0, disableRecovery=True))

    def test_max_replacement_preserves_core_and_rechecks(self):
        device, status = self.simulate([left(0, 0, 0, 0, 0, n) for n in (12, 4, 0)],
                                       [dict(stopReason="bond_max", bondSlots=[5, 6], bondColumns=[4, 5]), {}])
        self.assertEqual(status["status"], "completed", status)
        a, b = device.lineups
        self.assertEqual(a[:3], b[:3])
        # The borrowed third slot may be the same servant as a capped owned copy.
        self.assertFalse(set(a[4:]).intersection(b[:2]+b[3:]))
        self.assertEqual(set(status["progress"]["rotatedOut"]), set(a[4:]))
        self.assertEqual(status["progress"]["apReserved"], 20)
        self.assertEqual(device.entries.count("结束战斗_不回主界面"), 1)

    def test_rotation_replans_a_capped_attacker_only_when_selected(self):
        device, status = self.simulate([left(0, 0, 0, 0, 0, n) for n in (12, 4, 0)],
                                       [dict(stopReason="bond_max", bondSlots=[1], bondColumns=[1]), {}],
                                       rotation="replan")
        self.assertEqual(status["status"], "completed", status)
        self.assertNotIn(device.lineups[0][0], device.lineups[1])

    def test_reserve_stops_on_core_and_skips_box_caps(self):
        box = sample_box()
        box["servants"][2].update(bond_level=10, bond_limit=10)
        self.box.write_text(json.dumps(box), "utf8")
        device, status = self.simulate([left(0, 0, 0, 0, 0, n) for n in (12, 4)],
                                       [dict(stopReason="bond_max", bondSlots=[1], bondColumns=[1])])
        self.assertEqual(status["status"], "failed")
        self.assertIn("核心", status["reason"])
        self.assertEqual(len(device.lineups), 1)
        self.assertNotIn(box["servants"][2]["svtId"], device.lineups[0])

    def test_no_spending_on_completed_or_wrong_account(self):
        device, status = self.simulate([left(0, 0, 0, 0, 0, 0)], [])
        self.assertEqual(status["status"], "completed", status)
        self.assertFalse(device.lineups)
        device, status = self.simulate([], [], tag="wrong")
        self.assertEqual(status["status"], "failed")
        self.assertFalse(device.lineups)

    def test_stale_preview_and_invalid_scope(self):
        args = dict(kind="weekly", options=dict(count=2, maxAP=50))
        for invalid in (dict(maxAP=True), dict(count=0), dict(questIds=[-2]), dict(questIds=None),
                        dict(limits={}), dict(date=DAY)):
            with self.assertRaises(ValueError):
                build_job(self.runner, dict(kind="weekly", options={**args["options"], **invalid}))
        plan = self.api.call("preview_job", args)
        box = sample_box()
        box["servants"][0]["lv"] -= 1
        self.box.write_text(json.dumps(box), "utf8")
        with self.assertRaisesRegex(ValueError, "预览"):
            self.api.call("start_job", {"planId": plan["planId"]})

    def test_stop_after_search_never_navigates_or_saves(self):
        original = planner.weekly_team

        def interrupt(*args, **kwargs):
            plan = original(*args, **kwargs)
            self.runner.control("stop")
            return plan

        with patch.object(planner, "weekly_team", side_effect=interrupt):
            device, status = self.simulate([left(0, 0, 0, 0, 0, 1)], [])
        self.assertEqual(status["status"], "stopped")
        self.assertEqual(status["progress"]["apReserved"], 0)
        self.assertNotIn("迦勒底之门-开始", device.entries)
        self.assertFalse(list((self.root / "config/Battle").glob("*.json")))

    def test_new_failure_is_not_hidden_by_previous_max(self):
        device, status = self.simulate([left(0, 0, 0, 0, 0, n) for n in (12, 4)],
                                       [dict(stopReason="bond_max", bondSlots=[6], bondColumns=[5]),
                                        dict(stopReason="bond_cap_review")])
        self.assertEqual(status["status"], "failed")
        self.assertEqual(status["progress"]["stopReason"], "bond_cap_review")
        self.assertEqual(len(device.lineups), 2)
        self.assertEqual(status["progress"]["completed"], 1)

    def test_no_retry_on_missing_victory_or_no_progress_or_budget(self):
        first = left(0, 0, 0, 0, 0, 12)
        for result, second, reason in ((dict(battleResult="defeat"), first, "胜利"),
                                       ({}, first, "进度未增加"),
                                       ({}, left(0, 0, 0, 0, 0, 8), "预算不足"),
                                       (dict(stopReason="bond_max"), first, "号位")):
            device, status = self.simulate([first, second], [result], maxAP=10)
            self.assertEqual(status["status"], "failed")
            self.assertIn(reason, status["reason"])
            self.assertEqual(len(device.lineups), 1)

    @unittest.skipUnless(os.environ.get("MAAFGO_TEST_LAPLACE") == "1", "local Laplace")
    def test_real_replay_rotate_and_replay_again(self):
        self.box.write_text(json.dumps(sample_box(20)), "utf8")
        public = planner.PublicData(ROOT, offline=True)
        with patch.object(planner, "PublicData", return_value=public):
            device, status = self.simulate([], [dict(stopReason="bond_max", bondSlots=[6], bondColumns=[5]), {}],
                kind="farm_rotate", autoStrategy="speed", questId=93000002, jpEnemyHashes={"93000002": "1_0501_b174478"},
                attacker=2300500, count=2, maxAP=8, offline=True, maxTrials=1)
        self.assertEqual(status["status"], "completed", status)
        a, b = device.lineups
        self.assertEqual(a[:3], b[:3])
        self.assertNotIn(a[-1], b)
        self.assertEqual(status["progress"]["completed"], 2)
