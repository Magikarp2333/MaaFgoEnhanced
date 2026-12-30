"""Offline current-party handoff including a new support, multiple caps and stale evidence."""
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

import numpy as np

from formation_test_support import formation
import bond_rotation_action as rotation
import bond_rotation_planner as planner
import bond_stop_action as guard
import main_story_action as story
import story_bond as party
from battle.runtime.bond_stop_state import bond_stops
from battle.runtime.formation_session import SESSION_NODE, sessions
from battle_editor.native_jobs import build_job


def team(ids=(200600, 704000, 2300300, 2500700, 201200, 505100), support=2):
    return tuple(NS(slot=i, status="identified" if sid else "empty", servant_id=str(sid) if sid else None,
                    is_support=i == support) for i, sid in enumerate(ids, 1))


class GuardedEntryTests(unittest.TestCase):
    def test_quest_keeps_strict_review_through_settlement_without_altering_outer_context(self):
        from test_main_story import MAP
        from test_main_story_restricted_formation import runner, merge
        from strengthening_action import StrengtheningRunner
        for kind, cls in (("story", story.StoryRunner), ("strengthening", StrengtheningRunner)):
            _, ctx = runner()
            stub = NS(root=party.ROOT, layer="cn", configured=True, device="mock", status=lambda: {"status": "idle"})
            job = build_job(stub, {"kind": kind, "options": {"count": 3}})
            self.assertEqual(job.preview(stub, {})["options"], {"count": 3, "bondHandling": "box"})
            merge(ctx.nodes, job.override)
            ctx.nodes["资源包配置"]["attach"]["loaded_resource_package"] = "cn"
            runtime = cls(ctx, sleep=lambda _: None)
            runtime.reach_formation = Mock()
            runtime._start_formation_battle = Mock(return_value=True)
            runtime.frame = Mock(return_value=MAP if kind == "story" else {"强化-列表界面"})
            runtime.fight()
            self.assertEqual(ctx.executions[-1][1][guard.CONFIG_NODE]["attach"]["native_bond_stop_mode"], "all")
            with patch.object(story, "check_settlement_bond_stop") as check:
                runtime.settle()
                self.assertEqual([guard._strict_cap_check(c.args[0]) for c in check.call_args_list], [True, True])
            self.assertFalse(guard._strict_cap_check(ctx))

    def test_guarded_start_does_not_resubmit_a_delayed_entry(self):
        from test_main_story_restricted_formation import runner
        runtime, _ = runner([{"进本-队伍确认"}] * 60, {"bond_preflight": "box"})
        runtime.task = Mock()
        with patch.object(party, "check_party") as check:
            with self.assertRaisesRegex(story.StoryStopped, "未重复"):
                runtime._start_formation_battle()
            check.assert_called_once()
            runtime.task.assert_called_once()

    def test_both_native_jobs_have_independent_zero_spend_policies(self):
        with tempfile.TemporaryDirectory() as folder:
            runner = NS(root=Path(folder), layer="cn")
            for kind in ("story", "strengthening"):
                job = build_job(runner, {"kind": kind, "options": {"count": 3}})
                self.assertEqual(job.count, 3)
                self.assertEqual(job.override["全局-战前吃体力"]["next"], ["全局-体力不足"])
                for node, name in (("主线-配置", "use_spirit_stone"), ("主线-配置", "retry_without_spirit_stone"),
                                   ("原生战斗-茶壶配置", "use_teapot"), ("原生战斗-风暴罐配置", "use_storm_pod")):
                    self.assertIs(job.override[node]["attach"][name], False)
                for name in ("强化-配置", "主线-配置"):
                    self.assertEqual(job.override[name]["attach"]["bond_preflight"], "box")
                    self.assertFalse(job.override[name]["attach"]["auto_handle_restrictions"])
                for invalid in ({"count": True}, {"count": 0}, {"bondHandling": "on"},
                                {"limits": {"refills": {"gold": 1}}}, {"automatic": True}):
                    with self.assertRaises(ValueError):
                        build_job(runner, {"kind": kind, "options": invalid})
                with self.assertRaises(ValueError):
                    build_job(NS(root=Path(folder), layer="jp"), {"kind": kind})

    def test_mxu_policies_are_distinct_from_the_legacy_stop_switch(self):
        root = Path(__file__).resolve().parents[1] / "assets"
        options = json.loads((root / "options/自动推主线.json").read_bytes())["option"]
        self.assertIn("关前满绊处理", options["主线-战斗方式"]["cases"][0]["option"])
        rank = json.loads((root / "tasks/挑战强化本.json").read_bytes())
        self.assertIn("关前满绊处理", rank["task"][0]["option"])
        modes = options["关前满绊处理"]
        self.assertEqual(modes["default_case"], "off")
        self.assertEqual({r["name"] for r in modes["cases"]}, {"off", "check", "reserve", "box"})
        for row in modes["cases"]:
            for node in ("主线-配置", "强化-配置"):
                self.assertEqual(row["pipeline_override"][node]["attach"]["bond_preflight"], row["name"])

    def test_reject_inconsistent_hidden_or_unmarked_members(self):
        a = team()
        for b in (team(support=1), team(support=0), team(ids=(200600, 704000, 2300300, 2500700, 201200, None))):
            with self.assertRaises(ValueError):
                party._party_from_frames(a, b)
        hidden = team()
        hidden[0].status = "unknown"
        for broken in (team(support=0), team()[:5], hidden):
            with self.assertRaises(ValueError):
                party._party_from_frames(broken, broken)

    def test_inventory_prioritizes_trained_owned_members_but_excludes_caps_and_used(self):
        rows = {"100100": {"lv": 70}, "100200": {"lv": 100, "bond_level": 10, "bond_limit": 10},
                "100300": {"lv": 90, "skillLvs": [9, 9, 9]}, "100400": {"lv": 90},
                "100500": {"lv": 100}, "100600": {"cap": 120}}
        with patch.object(party, "load_box", return_value={"servants": rows}), \
             patch.object(party, "data_root", return_value="A") as binding:
            self.assertEqual(list(party.candidates("x", {100500})[1]), [100300, 100400, 100100])
            binding.side_effect = ["A", "B"]
            with self.assertRaisesRegex(ValueError, "账号"):
                party.candidates("x", set())


class StoryPartyTests(unittest.TestCase):
    root = 171824

    def setUp(self):
        self.token = bond_stops.begin(self.root)
        self.signal = bond_stops.battle_started(self.root, 1)
        self.session = sessions.begin(self.root)
        self.addCleanup(bond_stops.finish, self.root)
        self.addCleanup(sessions.finish, self.root)
        self.nodes = {
            SESSION_NODE: {"attach": {"session_id": self.session}},
            "资源包配置": {"attach": {"loaded_resource_package": "cn", "resource_package": "cn"}},
            "编队身份-采集": {"attach": {"calibration": {}}},
            guard.CONFIG_NODE: {"attach": {"native_bond_stop_mode": "all", "review_obscured_bond_cap": True}},
        }
        self.ctx = Mock(tasker=NS(stopping=False, controller=Mock()))
        self.ctx.get_task_job.return_value = NS(job_id=self.root)
        self.ctx.get_node_data.side_effect = lambda k: self.nodes.get(k, {})
        self.runner = NS(ctx=self.ctx, mode="native", current_restricted=False, controller=Mock())
        self.runner.frame = Mock(return_value=object())
        self.runner.reco = lambda node, image: node == "进本-队伍确认"
        self.r = party._PartyEdit("box", set())
        self.image = np.zeros((720, 1280, 3), np.uint8)
        self.r._shot = Mock(return_value=self.image)
        self.r._wait_initial_load = self.r._confirmed_now = Mock(return_value=True)
        self.r._wait_for_formation_page = Mock(return_value="confirm")
        self.r._open_initial_configuration = Mock(return_value="edit")
        self.r._run_pipeline = Mock(return_value=True)
        self.r._confirm_formation_change_if_present = Mock()
        self.r._read_cost_consistent = Mock(side_effect=[(113,117)] * 3 + [(109,117)] * 3)
        self.r._detect_slots_stable = Mock(side_effect=lambda: [dict(m, score=.99, identity_score=.99)
                                                                for m in self.r.expected])
        self.r._replace_local_servants = Mock(return_value=True)
        self.enterContext(patch.object(party, "_PartyEdit", return_value=self.r))
        self.enterContext(patch.object(party, "_hidden_servant_slots", return_value=()))
        self.enterContext(patch.object(party.FormationCalibration, "parse"))
        self.reader = self.enterContext(patch.object(party.FormationIdentityReader, "acquire")).return_value
        self.reader.read_frame.return_value = team()
        self.lookup = self.enterContext(patch.object(party, "candidates",
                                       return_value=("A", {100100: 90, 201300: 70})))
        self.enterContext(patch.object(party, "data_root", return_value="A"))
        self.enterContext(patch.object(planner, "_inventory", return_value=(None, set())))
        self.blank = {i: (7, False) for i in (1,3,4,5,6)}
        self.capped = {**self.blank, 3: (10, True), 6: (11, True)}
        self.read = self.enterContext(patch.object(party, "inspect_bonds", side_effect=[self.capped, self.blank]))
        self.enterContext(patch.object(rotation, "_blocked_candidates", return_value=set()))
        self.after = self.enterContext(patch.object(rotation, "inspect_bonds",
                                      side_effect=[{6: (5, False)}, {3: (4, False)}]))
        self.flame = self.enterContext(patch.object(rotation, "use_flame", side_effect=AssertionError))

    def test_two_capped_members_keep_support_and_confirm_again_after_save(self):
        party.check_party(self.runner, "box")
        self.assertEqual(self.read.call_count, 2)
        self.assertTrue(all(c.args[1] == [1,3,4,5,6] and list(c.kwargs["own"]) == [1,3,4,5,6]
                            and c.kwargs["confirm"] for c in self.read.call_args_list))
        self.assertEqual([c.kwargs["indices"] for c in self.r._replace_local_servants.call_args_list], [[5], [2]])
        self.assertEqual([s.servant_id for s in sessions.verified_snapshot(self.root, self.session).slots],
                         ["200600", "704000", "100100", "2500700", "201200", "201300"])
        self.assertEqual(self.lookup.call_args.args[1], {200600,704000,2300300,2500700,201200,505100})
        self.flame.assert_not_called()
        self.assertFalse(bond_stops.prechecked_max(self.root))
        self.assertFalse(bond_stops.remember_max(self.root, self.token, (6,)))
        self.signal.set()
        with patch.object(guard, "read_any_bond_max", return_value=True), \
             patch.object(guard, "read_bond_max", return_value=(2,5)), patch.object(guard, "_save_evidence"):
            self.assertIsNone(guard._inspect_max(self.ctx, self.token, self.image, "all", 0, ()))
        self.assertEqual(bond_stops.reached_ids(self.root), {100100,201300})
        self.assertIsNone(bond_stops.get(self.root))
        self.assertTrue(bond_stops.prechecked_max(self.root))
        bond_stops.battle_started(self.root, 2)
        self.assertFalse(bond_stops.prechecked_max(self.root))
        self.assertFalse(bond_stops.remember_max(self.root, self.token, (6,)))

    def test_no_cap_does_not_enter_editor_or_load_box(self):
        self.read.side_effect = [self.blank]
        party.check_party(self.runner, "box")
        self.r._open_initial_configuration.assert_not_called()
        self.lookup.assert_not_called()
        self.flame.assert_not_called()

    def test_check_only_rechecks_ordinary_upgrade_and_still_stops_on_max(self):
        self.read.side_effect = [self.blank]
        self.r.mode = "check"
        party.check_party(self.runner, "check")
        self.signal.set()
        with patch.object(guard, "read_bond_upgrade", return_value=True), \
             patch.object(guard, "read_upgrade_panel", return_value=(None, (7, 8))):
            self.assertEqual(guard._inspect_upgrade(self.ctx, self.token, self.image, ("all", 0, False)),
                             (True, None))
        self.assertIsNotNone(bond_stops.upgrade_continuation(self.root))
        self.assertFalse(bond_stops.remember_max(self.root, self.token, (3,)))
        self.assertEqual(guard._stop(self.ctx, self.token, self.image, "bond_max", "MAX").reason, "bond_max")

    def test_missing_slot_or_incomplete_box_stops_before_any_edit(self):
        self.read.side_effect = [{1: (8, False)}, self.capped]
        self.lookup.return_value = ("A", {})
        for reason in ("所有自有", "Box"):
            with self.assertRaisesRegex(ValueError, reason):
                party.check_party(self.runner, "box")
        self.r._open_initial_configuration.assert_not_called()

    def test_forbid_fixed_teams_fallback_and_formation_restrictions(self):
        for marker in party.RESTRICTIONS:
            self.runner.reco = lambda node, image: node in ("进本-队伍确认", marker)
            with self.assertRaisesRegex(ValueError, "限制"):
                party.check_party(self.runner, "box")
        self.runner.reco = lambda node, image: node == "进本-队伍确认"
        self.nodes["原生自动战斗入口"] = {"action": {"param": {"custom_action_param": {"plan": {"turns": [1]}}}}}
        with self.assertRaisesRegex(ValueError, "固定作业"):
            party.check_party(self.runner, "box")
        self.runner.current_restricted = True
        with self.assertRaisesRegex(ValueError, "编队限制"):
            party.check_party(self.runner, "box")
        self.read.assert_not_called()

    def test_prechecked_upgrade_then_max_completes_before_the_experience_page(self):
        self.read.side_effect = [self.blank]
        party.check_party(self.runner, "box")
        self.signal.set()
        with patch.object(guard, "read_bond_upgrade", return_value=True), \
             patch.object(guard, "read_upgrade_panel", return_value=(None, (7, 8))):
            self.assertEqual(guard._inspect_upgrade(self.ctx, self.token, self.image, ("all", 0, False)),
                             (True, None))
        pending = bond_stops.upgrade_continuation(self.root)
        self.assertIsNotNone(pending)
        with patch.object(guard, "read_bond_upgrade", return_value=False), \
             patch.object(guard, "read_bond_page", return_value=True), \
             patch.object(guard, "read_any_bond_max", return_value=True), \
             patch.object(guard, "read_bond_max", return_value=(2,)), \
             patch.object(guard, "_save_evidence"), patch.object(guard, "capture", side_effect=AssertionError):
            self.assertIsNone(guard._after_upgrade(self.ctx, self.token, self.image, ("all", 0, False), pending,
                                                   self.runner.controller))
        self.assertEqual(bond_stops.reached_ids(self.root), {2300300})
        self.assertIsNone(bond_stops.upgrade_continuation(self.root))

    def test_protected_front_and_check_only_never_open_editor_or_feed(self):
        self.read.side_effect = [self.capped, self.capped]
        for mode in ("reserve","check"):
            self.r.mode = mode
            with self.assertRaisesRegex(ValueError, "允许换人"):
                party.check_party(self.runner, mode)
        self.r._open_initial_configuration.assert_not_called()
        self.flame.assert_not_called()

    def test_capped_candidate_replans_without_saving_it(self):
        self.lookup.return_value = ("A", {100100:90, 201300:70, 103800:65})
        self.after.side_effect = [{6:(12, True)}, {3:(4, False)}, {6:(3, False)}]
        self.r._read_cost_consistent.side_effect = [(113,117)] * 3 + [(109,117)] * 4
        party.check_party(self.runner, "box")
        self.assertEqual(sessions.verified_snapshot(self.root, self.session).slots[5].servant_id, "103800")
        self.r._run_pipeline.assert_called_once_with("自动编队-编队决定")

    def test_capped_copies_require_a_confirmed_return_before_retry(self):
        self.r.context = self.ctx
        self.r._leave_servant_select = Mock(side_effect=[True, False])
        with patch.object(formation.AutoFormationFromChaldea, "_find_and_select_servant",
                          side_effect=rotation.NoAvailableCopy("已满")):
            with self.assertRaises(rotation.NoAvailableCopy):
                self.r._find_and_select_servant({})
            with self.assertRaisesRegex(ValueError, "未能返回编队页"):
                self.r._find_and_select_servant({})
        self.r._run_pipeline.assert_not_called()

    def test_all_copies_capped_report_why_no_candidate_was_saved(self):
        self.read.side_effect = [{**self.blank, 3: (10, True)}]
        self.r._replace_local_servants.side_effect = rotation.NoAvailableCopy("已满")
        with self.assertRaisesRegex(ValueError, "已排除 2 名满绊候选"):
            party.check_party(self.runner, "box")
        self.r._run_pipeline.assert_not_called()
        self.assertEqual(self.r._replace_local_servants.call_count, 2)

    def test_wrong_slot_evidence_does_not_save(self):
        self.after.side_effect = [{3:(5, False)}]
        with self.assertRaisesRegex(ValueError, "错误位置"):
            party.check_party(self.runner, "box")
        self.r._run_pipeline.assert_not_called()

    def test_post_save_max_or_changed_equip_prevents_publish(self):
        self.read.side_effect = [self.capped, self.capped]
        with self.assertRaisesRegex(ValueError, "保存后仍有满绊"):
            party.check_party(self.runner, "box")
        self.assertIsNone(sessions.verified_snapshot(self.root, self.session))
        with self.assertRaisesRegex(ValueError, "礼装"):
            self.r._check_equipment({3:np.full_like(self.r._equipment([3])[3], 220)})

    def test_unconfirmed_party_never_reaches_start_task(self):
        runner = story.StoryRunner(self.ctx)
        runner.config.update(bond_preflight="box")
        runner.task = Mock()
        with patch.object(party, "check_party", side_effect=ValueError("模拟核验失败")):
            with self.assertRaisesRegex(story.StoryStopped, "未点击开始"):
                runner._start_formation_battle()
        runner.task.assert_not_called()
