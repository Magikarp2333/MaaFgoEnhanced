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
from test_farm_flow import sample_box
from battle_editor.box_accounts import bind
from battle_editor.farm import automation as auto, planner, routes
from battle_editor.bond_optimizer import BondPlanner
from battle_editor.local_runner import NativeRunner
from battle_editor.native_jobs import build_job
from battle_editor.storage import BattleStorage
from mission_solver import live
from mission_solver.data_loader import weekly_entry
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
        for day in ("2026-12-28", "2026-12-29", "2026-12-30", "2026-12-31",
                    "2027-01-01", "2027-01-02", "2027-01-03"):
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


class MemoryTasker:
    def __init__(self, runner, tag, readings, results):
        self.runner, self.tag = runner, tag
        self.readings, self.results = iter(readings), iter(results)
        self.entries, self.lineups, self.policies = [], [], []
        self.mission_requests = []

    def post_task(self, entry, overrides):
        self.entries.append(entry)
        folder = Path(self.runner.temp.name)
        if auto.CHECK in overrides[-1]:
            cmd = overrides[-1][auto.CHECK]["attach"]
            response = {"nonce": cmd["nonce"]}
            if cmd["step"] == "account":
                response["tag"] = self.tag
            if cmd["step"] == "weekly":
                self.mission_requests.append(cmd["missionIds"])
                response["remaining"] = next(self.readings)
            if cmd["step"] == "support":
                select = cmd["select"]
                end, = overrides[-3][select]["next"]
                assert overrides[-2][end]["next"] == [auto.CHECK]
            (folder / "route.json").write_text(json.dumps(response), "utf8")
        elif entry == "原生自动战斗_多次入口":
            policy = json.loads((folder / "policy.json").read_text("utf8"))
            self.policies.append(policy)
            team = BattleStorage(self.runner.root).read_battle(policy["name"])["data"]["team"]
            self.lineups.append([m["svtId"] for m in team["onFieldSvts"]+team["backupSvts"]])
            assert overrides[-1]["执行自动编队"]["attach"]["farm_strict"]
            assert overrides[-1]["结算-羁绊满停止"]["enabled"]
            assert not overrides[-1][entry]["attach"]["bond_flame_enabled"]
            receipt = dict(completed=1, battleResult="victory")
            receipt.update(next(self.results))
            (folder / "progress.json").write_text(json.dumps(receipt), "utf8")
        return SimpleNamespace(wait=lambda: SimpleNamespace(succeeded=True))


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
        self.assertEqual({v["code"] for v in preview["risks"]}, {"ap", "formation"})
        self.assertFalse(tasker.entries)
        self.api.call("start_job", {"planId": preview["planId"]})
        self.runner.thread.join(90)
        self.assertFalse(self.runner.thread.is_alive())
        return tasker, self.runner.status()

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
                kind="farm_rotate", questId=93000002, jpEnemyHashes={"93000002": "1_0501_b174478"},
                attacker=2300500, count=2, maxAP=8, offline=True, maxTrials=1)
        self.assertEqual(status["status"], "completed", status)
        a, b = device.lineups
        self.assertEqual(a[:3], b[:3])
        self.assertNotIn(a[-1], b)
        self.assertEqual(status["progress"]["completed"], 2)
