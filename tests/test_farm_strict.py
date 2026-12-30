"""Offline checks for the generated farm plan's native execution contract."""
from copy import deepcopy
from dataclasses import replace
from importlib.util import find_spec
import json
from pathlib import Path
import shutil
import sys
import tempfile
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tests"), str(ROOT / "agent"), str(ROOT / "agent/custom")]

from battle_editor.local_runner import NativeRunner
from battle_editor.native_jobs import build_job
from battle_editor.storage import BattleStorage


class FarmJobTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / "options").mkdir()
        for filename in ("Chaldea导入手动输入.json", "原生自动战斗助战方式.json"):
            shutil.copy2(ROOT / "assets/options" / filename, self.root / "options" / filename)
        members = [{"svtId": i} for i in range(1, 7)]
        members[2]["supportType"] = "friend"
        share = {"_maaFarm": {"questId": 1234, "phase": 1, "region": "CN"},
                 "team": {"onFieldSvts": members[:3], "backupSvts": members[3:]},
                 "actions": [{"type": "attack", "attacks": [{"isTD": True, "svt": 0}]}]}
        self.project = BattleStorage(self.root).save_battle("Test.json", share, create=True)
        self.args = {"kind": "battle", "options": {"count": 2, "automatic": True}}

    def test_strict_repeat_and_zero_additional_resources(self):
        runner = NativeRunner(self.root)
        job = build_job(runner, self.args, self.project)
        self.assertFalse(job.preview(runner, self.args["options"])["canStart"])
        nodes = job.override
        self.assertFalse(nodes["点击关卡"]["enabled"])
        self.assertEqual(nodes["进本流程"]["next"], ["Chaldea助战action"])
        self.assertTrue(nodes[job.entry]["action"]["param"]["custom_action_param"]["farm_strict"])
        self.assertFalse(nodes["Chaldea助战action"]["attach"]["fallback_after_refresh"])
        self.assertTrue(nodes["执行自动编队"]["attach"]["auto_equip"])
        self.assertEqual(nodes["原生战斗-风暴罐配置"]["attach"], {"use_storm_pod": False})
        self.assertFalse(nodes["执行自动编队"]["attach"]["use_support_substitution"])
        self.assertEqual(nodes["执行自动编队"]["next"], ["自动编队完成"])
        self.assertFalse(nodes["进本-编队限制配置"]["attach"]["auto_handle_restrictions"])
        self.assertEqual(job.snapshot["limits"], {"refills": {}, "flameLimits": {}, "seals": 0, "disableRecovery": True})
        self.assertEqual(job.policy["refills"], {})
        # Local permissions for other jobs or defaults cannot loosen this job.
        path = self.root / "config/Tactics/projects/Test.json"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({"sha256": self.project["hash"], "refills": {"gold": 5}, "seals": 1}))
        limited = build_job(runner, self.args, self.project)
        self.assertEqual(limited.policy["refills"], {})
        self.assertEqual(limited.policy["seals"], 0)

    def test_reject_region_manual_and_unverified_schedules(self):
        with self.assertRaisesRegex(ValueError, "国服"):
            build_job(NativeRunner(self.root, layer="jp"), self.args, self.project)
        with self.assertRaisesRegex(ValueError, "自动编队"):
            build_job(NativeRunner(self.root), {"kind": "battle"}, self.project)
        with self.assertRaisesRegex(ValueError, "同关周回"):
            build_job(NativeRunner(self.root), {"kind": "tower"}, self.project)
        for mutate in (
            lambda d: d["_maaFarm"].update(region="JP"),
            lambda d: d["_maaFarm"].update(phase=False),
            lambda d: d["team"]["onFieldSvts"][2].update(svtId=0),
            lambda d: d["team"]["backupSvts"][0].update(grandSvt=True),
            lambda d: d["actions"][0].update(attacks=[]),
            lambda d: d.update(delegate={"maaTactics": {"waves": [1]}}),
        ):
            candidate = deepcopy(self.project)
            mutate(candidate["data"])
            with self.assertRaises(ValueError):
                build_job(NativeRunner(self.root), self.args, candidate)

    def test_regular_projects_unchanged(self):
        self.project["data"].pop("_maaFarm")
        for layer in ("cn", "jp"):
            job = build_job(NativeRunner(self.root, layer=layer), {"kind": "battle"}, self.project)
            self.assertNotIn("farm_strict", job.override["Chaldea助战action"]["attach"])
            self.assertEqual(job.snapshot["limits"], {})

    @unittest.skipUnless(find_spec("maa") and find_spec("cv2"), "requires Maa runtime and OpenCV")
    def test_repeat_propagates_strict_param_through_each_child_action(self):
        from formation_test_support import battle_action as entry, repeat_action as repeat
        from test_mxu_rotation_runtime import MxuRotationRuntimeTests
        from battle.runtime.formation_session import sessions

        helper = MxuRotationRuntimeTests()
        helper.setUp()
        self.addCleanup(helper.doCleanups)
        job = build_job(NativeRunner(self.root), self.args, self.project)
        helper.nodes.update(deepcopy(job.override))
        node = job.override[job.entry]
        slots = [NS(status="identified", servant_id=str(i), is_support=i == 3) for i in range(1, 7)]

        def child(override, active):
            self.assertIsNone(active)
            task = override["原生自动战斗入口"]["action"]["param"]
            self.assertEqual(task["custom_action"], "auto_battle")
            argv = NS(node_name="原生自动战斗入口", custom_action_param=json.dumps(task["custom_action_param"]))
            self.assertTrue(entry.AutoBattleAction().run(helper.ctx, argv).success)
            self.assertTrue(runner.return_value.farm_strict)
            runner.return_value.farm_strict = False

        with patch.object(repeat.run_policy, "load_policy", return_value=None), \
             patch.object(entry, "fetch_share_data", return_value=(self.project["data"], None, None)), \
             patch.object(sessions, "read", return_value=(NS(slots=slots), 1)), \
             patch.object(entry, "inspect_victory_settlement"), patch.object(entry, "AutoBattleRuntime") as runner:
            runner.return_value.run.return_value = NS(ok=True, reason="victory", turns=1)
            helper.run_rounds(node["attach"], node["action"]["param"]["custom_action_param"], child)
            self.assertEqual(runner.call_count, 2)


@unittest.skipUnless(find_spec("maa") and find_spec("cv2"), "requires Maa runtime and OpenCV")
class FarmRuntimeTests(unittest.TestCase):
    def test_entry_disables_extra_skills_and_requires_same_support_slot(self):
        from formation_test_support import battle_action as entry
        from test_support_fallback import Context
        from battle.runtime.formation_session import sessions

        context = Context(enabled=False)
        self.addCleanup(sessions.finish, context.root, context.token)
        ids = (704000, 604200, 604200, 100100, 200100, 500100)
        members = [{"svtId": sid, "supportType": "friend" if i == 2 else "none"}
                   for i, sid in enumerate(ids)]
        share = {"_maaFarm": {"region": "CN"},
                 "team": {"onFieldSvts": members[:3], "backupSvts": members[3:]},
                 "actions": [{"type": "attack", "attacks": [{"isTD": True, "svt": 0}]}]}
        params = {"chaldea_share": share, "farm_strict": True, "skill_policy": {"auto_servant_skills": True}}
        slots = [NS(status="identified", servant_id=str(sid), is_support=i == 2) for i, sid in enumerate(ids)]
        with patch.object(sessions, "read", return_value=(NS(slots=slots), 1)), \
             patch.object(entry, "inspect_victory_settlement"), patch.object(entry, "AutoBattleRuntime") as runner:
            runner.return_value.run.return_value = NS(ok=True, reason="victory", turns=1)
            self.assertTrue(entry.AutoBattleAction().run(context, NS(custom_action_param=params)).success)
            self.assertTrue(runner.return_value.farm_strict)
            self.assertFalse(runner.call_args.args[2].skill_policy.auto_servant_skills)
            slots[1].is_support, slots[2].is_support = True, False
            self.assertFalse(entry.AutoBattleAction().run(context, NS(custom_action_param=params)).success)
            runner.assert_called_once()

    def test_refresh_timeout_stops_without_fallback(self):
        from test_support_fallback import SupportFallbackTests
        helper = SupportFallbackTests()
        helper.setUp()
        self.addCleanup(helper.doCleanups)
        ctx = helper.chaldea_context(enabled=False)
        ctx.attach.update(farm_strict=True, auto_handle_restrictions=True)
        data = {**helper.chaldea_share(), "_maaFarm": {"region": "CN"}}
        with patch("support_action.fetch_share_data", return_value=(data, None, None)), \
                patch("support_action.os.path.isfile", return_value=True):
            result, _ = helper.search(ctx, chaldea=True)
        self.assertFalse(result.success)
        self.assertEqual(ctx.refreshes, 5)
        self.assertNotIn("助战兜底-选择首个助战", ctx.entries)

    def test_missing_or_mlb_equips_never_downgrade(self):
        from formation_test_support import formation
        for outcome in ("not_found", "grand", "selected"):
            with self.subTest(outcome=outcome):
                action = formation.AutoFormationFromChaldea()
                action.farm_strict = True
                action.expected = [{"kind": "LOCAL", "equip_id": 1, "equip_limit_break": True,
                                    "equip_status": "ready"}]
                action._shot = Mock(return_value=object())
                action._fail = Mock(return_value=False)
                equip = {"name": "test"}
                action._get_equip_info = Mock(return_value=equip)
                action._equip_matches_slot_stable = Mock(return_value=(True, (1.,)))
                action._unequip_relocatable_equip = Mock(return_value="released")
                action._release_equip_held_in_other_slot = Mock(return_value=("none", None))
                action._select_equip_for_slot = Mock(return_value=outcome)
                action._wait_for_equip_replace_verify = Mock(return_value=(True, 1.))
                self.assertEqual(action._replace_equips(), outcome == "selected")
                action._unequip_relocatable_equip.assert_called_once_with(0)
                action._select_equip_for_slot.assert_called_once_with(0, equip, True)
                action.expected[0]["equip_status"] = "resource_missing"
                self.assertFalse(action._replace_equips())

    def play(self, states, waves, count):
        from test_battle_opening_hand import runtime_for
        from battle.data.chaldea_converter import convert_chaldea_actions_to_battle_plan
        plan = convert_chaldea_actions_to_battle_plan([
            {"type": "attack", "attacks": [{"isTD": True, "svt": 1}]} for _ in range(count)
        ])
        runtime, events = runtime_for(states, enabled=False, plan=plan)
        runtime.farm_strict = True
        runtime._confirm_wave = Mock(side_effect=waves)
        return runtime.run(), [e for e in events if e[0] == "cards"]

    def test_expected_clear_or_stop_before_using_next_waves_skills(self):
        from test_battle_opening_hand import command, main, victory
        states = [main(), command(), main(), command(), victory()]
        result, cards = self.play(states, [(1, 2), (2, 2)], 2)
        self.assertTrue(result.ok, result.reason)
        self.assertEqual(len(cards), 2)
        for wave in (None, (1, 2), (2, 3)):
            result, cards = self.play(states, [(1, 2), wave], 2)
            self.assertEqual(result.reason, "farm_wave_mismatch")
            self.assertEqual(len(cards), 1)

    def test_np_absent_or_unexpected_victory_stops_repeat(self):
        from test_battle_opening_hand import command, main, victory
        result, cards = self.play([main(), replace(command(), np_cards=())], [(1, 1)], 1)
        self.assertEqual(result.reason, "farm_np_unconfirmed")
        self.assertFalse(cards)
        result, _ = self.play([main(), command(), victory()], [(1, 2)], 2)
        self.assertFalse(result.ok)
        self.assertEqual(result.reason, "farm_unconfirmed_clear:victory")
