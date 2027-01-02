"""Standalone Android farming from a synthetic, privacy-projected login."""
from collections import Counter
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / p) for p in ("tests", "tools", "agent", "agent/custom")]

import prepare_android
import android_auto_farm as ui
import android_grand_action as mobile
import auto_battle_repeat_action as repeat
from android_grand import prepare_grand_runtime
from battle.runtime import progress
from battle_editor.farm import android_auto as auto
from battle_editor.farm.routes import navigation
from battle_editor.storage import digest
from box_friend import FriendCheck
from box_scan_action import ScanBox
from core import accounts
from modules.farm.screen_limits import read_home_level
from test_android_fixed_party import Phone, encoded

CODE = "123456789012"
IDS = (2300500, 604200, 100100, 200100, 300100, 600100, 603800, 700500)


def sample():
    return dict(version=1, owner=accounts.identity(CODE), serverTime=1781234567, tables=dict(
        userSvt=[dict(id=n, svtId=sid, lv=90 if n <= 5 else 60, skillLv1=10, skillLv2=10,
                      skillLv3=10, limitCount=4, treasureDeviceLv1=1, adjustAtk=100, adjustHp=100)
                 for n, sid in enumerate(IDS, 1)],
        userSvtCollection=[dict(svtId=sid, friendshipRank=4, friendshipExceedCount=0) for sid in IDS],
        userEquip=[dict(equipId=210, lv=10)]))


class FarmingPhone(Phone):
    def __init__(self, settings):
        self.job = NS(job_id=35136)
        self.tasker = NS(stopping=False, controller=object())
        self.nodes = {ui.ENTRY: {"attach": settings}, repeat._NODE_REPEAT: {"attach": {"battle_count": 2}}}
        self.receipts = []
        self.hits = Counter()
        self.victory = True
        self.rejections = 0

    def run_task(self, entry, pipeline_override=None):
        if entry == "章节导航":
            if self.nodes[ui.ENTRY]["attach"]["target"] == "94137201":
                assert self.nodes["任务开始"]["next"] == ["OrdealCall-已到助战"]
                assert not self.nodes["OrdealCall-已到助战"]["next"]
                for node in ("OrdealCall-滑动", "赏金猎人数光年-2", "任务开始"):
                    assert not self.hits[node]
                    self.hits[node] += 1
            else:
                self.hits["关卡选择"] += 1
        elif entry == "原生自动战斗调度":
            policy = repeat.run_policy.ACTIVE[self.job.job_id]
            assert not policy.apples and not policy.seals and not policy.recovery
            pod = self.nodes["原生战斗-风暴罐配置"]["attach"]
            assert pod["use_storm_pod"] is False
            assert self.nodes["原生战斗-茶壶配置"]["attach"]["use_teapot"] is False
            assert "grand_entry_pod" not in pod
            ordeal = self.nodes[ui.ENTRY]["attach"]["target"] == "94137201"
            assert pod.get("ordeal_entry_pod", False) is ordeal
            for name in ("执行自动编队", "Chaldea助战action"):
                assert self.nodes[name]["attach"]["farm_strict"]
                assert self.nodes[name]["attach"]["weekly_native"]
            self.receipts.append(policy.project)
            if self.rejections:
                self.rejections -= 1
                self.hits["全局-支援不存在"] += 1
                return NS(entry=entry, status=NS(succeeded=False, failed=True),
                          nodes=[NS(name="全局-支援不存在", completed=True)])
            if self.victory:
                progress.publish(battleResult="victory")
        elif entry != "回主界面":
            raise AssertionError(entry)
        return NS(entry=entry, status=NS(succeeded=True, failed=False))


class AndroidAutoFarmTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.file = self.root / "config/Farm/Android"
        self.file.mkdir(parents=True)
        self.settings = dict(target="93000002", stage_label="爆炸中心地 · 4 AP", max_ap=8, cost_limit=117,
                             capture_ref=self.save(sample()))
        self.context = FarmingPhone(self.settings)
        self.enterContext(patch.dict(os.environ, {"MAAFGO_PLATFORM": "android"}))
        self.enterContext(patch("battle_editor.bond_optimizer.program_root", return_value=ROOT))
        self.enterContext(patch("battle_editor.catalog.program_root", return_value=ROOT))
        self.enterContext(patch("battle_editor.local_runner.program_root", return_value=ROOT))
        for mod in (mobile, repeat, progress):
            self.enterContext(patch.object(mod, "instance_root", return_value=self.root))
        self.enterContext(patch("chaldea.CACHE_DIR", str(self.root / "config/Battle")))
        loader = repeat.run_policy.load_policy
        self.enterContext(patch.object(repeat.run_policy, "load_policy", side_effect=lambda p: loader(p, self.root)))
        self.enterContext(patch.object(mobile, "resolve_resource_package", return_value="cn"))
        self.enterContext(patch.object(ScanBox, "_init_scale", self.scale))
        self.enterContext(patch.object(ScanBox, "_frame", return_value=object()))
        self.at_home = self.enterContext(patch.object(FriendCheck, "at_home", return_value=True))
        self.energy = self.enterContext(patch("modules.farm.storm_stock.read_energy", return_value=None))
        self.level = self.enterContext(patch("modules.farm.screen_limits.read_home_level", return_value=None))
        self.enterContext(patch.object(FriendCheck, "wait", return_value=True))
        self.identify = self.enterContext(patch.object(FriendCheck, "identify",
                                          side_effect=lambda **_: accounts.bind(self.root, CODE)))
        self.messages = self.enterContext(patch.object(mobile.mfaalog, "progress"))
        self.errors = self.enterContext(patch.object(repeat.mfaalog, "error"))

    @staticmethod
    def scale(scanner):
        scanner.sx = scanner.sy = 1.
        return True

    def save(self, doc):
        raw = json.dumps(doc).encode()
        key = digest(raw)
        (self.file / (key + ".json")).write_bytes(raw)
        return key

    def execute(self):
        path = self.file / (self.settings["capture_ref"] + ".json")
        if path.is_file():
            self.settings["capture_payload"] = encoded(path.read_bytes())
        return mobile.AndroidAutoFarm().run(self.context, NS(node_name=ui.ENTRY)).success

    def test_native_jobs_from_capture_verify_every_run_and_leave_no_temporary_plans(self):
        self.assertTrue(self.execute(), (self.messages.call_args_list, self.errors.call_args_list))
        self.assertEqual(len(self.context.receipts), 2)
        self.assertEqual(self.identify.call_count, 2)
        self.assertFalse(list((self.root / "config/Battle").glob("*.json")))
        self.assertFalse(accounts.current(self.root)[1])
        self.assertNotIn("MAAFGO_PROGRESS_DIR", os.environ)

    def test_capture_equips_reach_android_battle_project(self):
        capture = sample()
        ids = [9401970, 9403520, 9403990, 9404180, 9404360]
        capture["tables"]["userSvt"].extend(
            dict(id=100 + n, svtId=eid, lv=20, limitCount=4) for n, eid in enumerate(ids))
        self.settings.update(capture_ref=self.save(capture))
        with patch.object(auto, "project", wraps=auto.project) as project:
            self.assertTrue(self.execute(), (self.messages.call_args_list, self.errors.call_args_list))
        team = project.call_args.args[2]["team"]
        equips = [m["equip1"] for m in team["onFieldSvts"] + team["backupSvts"] if m["supportType"] == "none"]
        self.assertCountEqual([e["id"] for e in equips], ids)
        self.assertTrue(all(e["limitBreak"] and e["lv"] == 20 for e in equips))

    def test_automatic_limits_resolve_from_selected_stage_and_master_data(self):
        self.settings.update(max_ap=0, cost_limit=0)
        with patch.object(auto.planner, "weekly_team", wraps=auto.planner.weekly_team) as team:
            for player, limit, expected in (({"lv": 160}, 0, 114), ({"lv": 160, "costMax": 115}, 0, 115),
                                            ({"costMax": 110}, 117, 110), ({"costMax": 118}, 108, 108),
                                            ({}, 0, 117)):
                with self.subTest(player=player, limit=limit):
                    self.settings.update(cost_limit=limit, capture_ref=self.save({**sample(), "userGame": player}))
                    self.assertTrue(self.execute(), self.messages.call_args_list)
                    self.assertEqual(team.call_args.args[2]["costLimit"], expected)
        self.level.assert_called_once()

    def test_verified_terminal_level_is_a_per_job_fallback_and_manual_cost_only_lowers_it(self):
        self.settings.update(max_ap=0)
        self.level.side_effect = read_home_level
        with patch("modules.farm.screen_limits.load_reader"), \
                patch("modules.farm.screen_limits.read_master_level") as read, \
                patch.object(auto.planner, "weekly_team", wraps=auto.planner.weekly_team) as team:
            for levels, manual, expected, source in (
                ((160, 160), 0, 114, "终端御主等级 160"), ((150, 150), 117, 113, "终端御主等级 150"),
                ((160, 160), 108, 108, "手动限制"), ((160, 150), 0, 117, "默认值"), ((None,), 130, 117, "默认值"),
            ):
                with self.subTest(levels=levels, manual=manual):
                    self.settings["cost_limit"] = manual
                    self.context = FarmingPhone(self.settings)
                    self.level.reset_mock()
                    read.reset_mock()
                    read.side_effect = [{"masterLevel": n} for n in levels]
                    self.messages.reset_mock()
                    self.assertTrue(self.execute(), self.messages.call_args_list)
                    self.level.assert_called_once()
                    self.assertEqual(read.call_count, len(levels))
                    self.assertIsInstance(self.level.call_args.args[0], FriendCheck)
                    self.assertEqual(team.call_args.args[2]["costLimit"], expected)
                    self.assertTrue(any(f"COST 上限 {expected}（{source}" in call.args[0]
                                        for call in self.messages.call_args_list))

    def test_auto_ap_cannot_exceed_cap_or_bypass_numeric_validation(self):
        self.settings.update(max_ap=0, cost_limit=0)
        for key in ("max_ap", "cost_limit"):
            for value in (False, -1, None, "0"):
                with self.assertRaises(ValueError):
                    auto.request(self.root, {**self.settings, key: value}, 2)
        stage = {"name": "测试", "ap": 101}
        with patch.object(auto.routes, "available", return_value={93000002: stage}):
            with self.assertRaisesRegex(ValueError, "100899 AP"):
                auto.request(self.root, {**self.settings, "stage_label": "测试 · 101 AP"}, 999)

    def test_old_projection_uses_the_verified_accounts_limit(self):
        self.settings.update(max_ap=0, cost_limit=0)
        with patch("battle_editor.stat_import.account_cost", return_value=112) as local, \
                patch.object(auto.planner, "weekly_team", wraps=auto.planner.weekly_team) as team:
            self.assertTrue(self.execute(), self.messages.call_args_list)
        local.assert_called_once_with(self.root)
        self.level.assert_not_called()
        self.assertEqual(team.call_args.args[2]["costLimit"], 112)

    def test_snapshot_master_projection_only_accepts_picker_fields(self):
        for player in (None, [], {"costMax": 301}, {"lv": True}, {"costMax": "114"}, {"userId": 12}):
            self.settings.update(capture_ref=self.save({**sample(), "userGame": player}))
            self.assertFalse(self.execute(), player)
        self.level.assert_not_called()
        self.assertFalse(self.context.receipts)

    def test_only_confirmed_low_ap_stops_before_the_next_navigation(self):
        self.settings.update(max_ap=0, cost_limit=0)
        self.energy.side_effect = [(4, 140), (4, 140), (0, 140), (0, 140)]
        self.assertFalse(self.execute())
        self.assertEqual(len(self.context.receipts), 1)
        self.assertIn("当前仅剩 0 AP，本关每场需要 4 AP", self.messages.call_args.args[0])
        self.assertFalse(list((self.root / "config/Battle").glob("*.json")))

    def test_inconsistent_ap_or_unconfirmed_home_screen_never_replaces_the_budget(self):
        self.settings.update(max_ap=0, cost_limit=0)
        self.at_home.side_effect = [True, True, False]
        self.energy.side_effect = [(2, 140), (20, 140)]
        self.assertTrue(self.execute(), self.messages.call_args_list)
        self.assertEqual(self.energy.call_count, 2)
        self.assertEqual(len(self.context.receipts), 2)

    def test_support_rejection_recovers_one_attempt_without_counting_it(self):
        self.context.rejections = 1
        self.energy.return_value = (88, 150)
        with patch("farm_relogin.recover_terminal") as login:
            self.assertTrue(self.execute(), (self.messages.call_args_list, self.errors.call_args_list))
            login.assert_called_once()
        self.assertEqual(len(self.context.receipts), 3)
        self.assertEqual(self.identify.call_count, 3)
        self.assertEqual(len(set(self.context.receipts)), 1)

    def test_rejection_with_debit_or_second_refusal_is_not_replayed(self):
        self.settings.update(target="94137201", stage_label="赏金猎人数光年 · 40 AP", max_ap=0,
                             cost_limit=0, storm_pods=1, max_pods=2)
        for ap, pods, attempts in ((48, 5, 1), (88, 4, 1), (88, None, 1), (88, 5, 2)):
            self.context = FarmingPhone(self.settings)
            self.context.rejections = 2
            self.energy.side_effect = [(88, 150)] * 2 + [(ap, 150)] * 2
            with self.subTest(ap=ap, pods=pods), patch("farm_relogin.recover_terminal") as login, \
                    patch("modules.farm.storm_stock.read_stock", side_effect=[5, 5, pods, pods]):
                self.assertFalse(self.execute())
                login.assert_called_once()
                self.assertEqual(len(self.context.receipts), attempts, self.messages.call_args_list)

    def test_recovery_aborts_if_late_combat_evidence_arrives(self):
        self.context.rejections = 1
        self.energy.return_value = (88, 150)
        with patch("farm_relogin.recover_terminal", side_effect=lambda _: progress.publish(battleResult="victory")):
            self.assertFalse(self.execute())
        self.assertEqual(len(self.context.receipts), 1)
        self.assertIn("进度已变化", self.messages.call_args.args[0])

    def test_missing_victory_never_retries_even_if_maa_reports_success(self):
        self.context.victory = False
        self.assertFalse(self.execute())
        self.assertEqual(len(self.context.receipts), 1, self.messages.call_args_list)

    def test_ordeal_requires_explicit_inventory_allowance_matching_the_actual_stage(self):
        with self.assertRaisesRegex(ValueError, "风暴罐"):
            auto.request(self.root, dict(self.settings, storm_pods=1, max_pods=2), 2)
        self.settings.update(target="94137201", stage_label="赏金猎人数光年 · 40 AP", max_ap=0, cost_limit=0)
        for values in ({}, {"storm_pods": 1}, {"storm_pods": True, "max_pods": 2},
                       *({"storm_pods": 1, "max_pods": n} for n in (False, 0, 1, 10, "2"))):
            with self.subTest(values=values), self.assertRaisesRegex(ValueError, "风暴罐"):
                auto.request(self.root, dict(self.settings, **values), 2)

    def test_ordeal_checks_two_terminal_frames_before_every_run_and_never_exchanges(self):
        self.settings.update(target="94137201", stage_label="赏金猎人数光年 · 40 AP", max_ap=0,
                             cost_limit=0, storm_pods=1, max_pods=2)
        for readings, expected, completed in (([None], False, 0), ([2, 1], False, 0),
                                              ([1, 1, 0, 0], False, 1), ([2, 2, 1, 1], True, 2)):
            with self.subTest(readings=readings), patch("modules.farm.storm_stock.read_stock", side_effect=readings) as read:
                self.context = FarmingPhone(self.settings)
                self.assertEqual(self.execute(), expected, self.messages.call_args_list)
                self.assertEqual(read.call_count, len(readings), self.messages.call_args_list)
                self.assertEqual(len(self.context.receipts), completed)
                if not expected:
                    self.assertIn("不会兑换风暴罐", self.messages.call_args.args[0])

    def test_no_fallback_for_changed_snapshot_unknown_account_or_low_ap(self):
        self.settings["max_ap"] = 7
        self.assertFalse(self.execute())
        self.identify.assert_not_called()
        self.settings["max_ap"] = 8
        (self.file / (self.settings["capture_ref"] + ".json")).write_bytes(b"{}")
        self.assertFalse(self.execute())
        self.settings["capture_ref"] = self.save({**sample(), "owner": "a" * 64})
        self.assertFalse(self.execute())
        self.settings["capture_ref"] = "../../name"
        self.assertFalse(self.execute())
        self.assertFalse(self.context.receipts)

    def test_generated_targets_all_resolve_with_the_packaged_navigation_files(self):
        assets = ROOT / "assets"
        phone = prepare_android.adapt_interface(prepare_android.load_interface(assets), assets)
        task = next(t for t in phone["task"] if t["name"] == ui.ENTRY)
        self.assertEqual(task["resource"], ["B服(小米/应用宝服)"])
        self.assertNotIn("吃苹果", task["option"])
        prepare_android.copy_agent(ROOT / "agent", self.root / "agent")
        prepare_grand_runtime(ROOT, self.root)
        for module in ("battle_editor/farm/android_auto.py", "modules/farm/screen_limits.py", "modules/farm/storm_stock.py"):
            self.assertTrue((self.root / "agent" / module).is_file(), module)
        stages = []
        with patch("battle_editor.local_runner.program_root", return_value=self.root):
            for group in phone["option"][ui.TARGET]["cases"]:
                for case in phone["option"][group["option"][0]]["cases"]:
                    values = dict(case["pipeline_override"][ui.ENTRY]["attach"], max_ap=99, cost_limit=117)
                    if values.get("storm_pods") == 1:
                        values["max_pods"] = 1
                    day, stage, _ = auto.request(self.root, values, 1)
                    self.assertTrue(navigation(self.root, stage)[0])
                    stages.append(stage)
        self.assertEqual(sum("daily" in s for s in stages), 11)
        self.assertEqual(sum(s.get("warId") == 401 for s in stages), 19)
        self.assertGreater(len(stages), 100)
