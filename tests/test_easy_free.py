"""Confirmed CN free quests only. A bad reading must keep normal battle behavior."""
from dataclasses import replace
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "agent"), str(ROOT / "agent/custom")]
from battle.core.decider import RuleDecider
from battle.core.enums import CardColor, PrimitiveKind, Scene
from battle.core.models import (BattlePlan, BattleState, CommandCard, Confidence, NpCard,
                                ServantState, SkillState, TurnPlan)
from battle.core.policy import StrategyProfile
from battle.core.validator import validate_card_action
from battle.perception import battle_hud as hud
from battle.runtime.easy_free import EasyFree, for_battle, _QUESTS
from battle.runtime.runtime import AutoBattleRuntime
from battle_editor.farm import routes


XF = 93000006
MARSEILLE = 93000109
FIRST = (1, {1: 2937, 2: 1754, 3: 1754})


class EasyFreeTests(unittest.TestCase):
    def setUp(self):
        self.ctx = NS(tasker=NS(stopping=False))
        self.rt = AutoBattleRuntime(self.ctx, NS(), RuleDecider(), StrategyProfile())
        self.rt._settled_count = self.rt._turn_index = 0
        self.rt._hud_ocr = {}
        self.rt._observation_image = np.zeros((720, 1280, 3), np.uint8)
        self.rt.easy_free = EasyFree(XF)
        self.main = BattleState(Scene.MAIN_BATTLE, Confidence(1), (), (), (), tuple(
            ServantState(n, (SkillState(True, Confidence(1)),)*3, Confidence(1)) for n in (1, 2, 3)))
        cards = tuple(CommandCard(i, CardColor.BUSTER, owner, Confidence(1), Confidence(1))
                      for i, owner in enumerate((1, 1, 1, 2, 3), 1))
        self.hand = BattleState(Scene.COMMAND_SELECTION, Confidence(1), cards, (NpCard(1, Confidence(1)),), ())

    def test_daily_requires_matching_title_and_a_single_confirmed_visit(self):
        nodes = {"地图坐标导航": {"attach": {"quests": "马赛"}},
                 "关卡选择": {"recognition": {"param": {"template": [
                     "map/Orleans/毗邻地中海.png", "map/Orleans/small/毗邻地中海.png"]}}}}
        hits = {"关卡选择": 1, "关卡选择-确认进入助战界面": 1}
        ctx = NS(get_node_data=nodes.get, get_hit_count=hits.get)
        self.assertEqual(for_battle({}, None, ctx).quest, MARSEILLE)
        self.assertIsNone(for_battle({"weekly_native": True}, None, ctx))
        self.assertIsNone(for_battle({"easy_free_quest_id": 0}, None, ctx))
        for node in hits:
            for value in (0, 2):
                with patch.dict(hits, {node: value}):
                    self.assertIsNone(for_battle({}, None, ctx))
        nodes["地图坐标导航"]["attach"]["quests"] = "未确认坐标XF"
        self.assertIsNone(for_battle({}, None, ctx))
        titles = nodes["关卡选择"]["recognition"]["param"]["template"]
        titles[:] = ["map/Fuyuki/烧尽崩塌的校舍.png"]
        self.assertEqual(for_battle({}, None, ctx).quest, XF)
        titles.append("map/Fuyuki/其他.png")
        self.assertIsNone(for_battle({}, None, ctx))

    def test_only_explicit_route_or_verified_weekly_phase(self):
        for bad in (None, str(XF), float(XF), True, 94146831, 93000001):
            self.assertIsNone(for_battle(dict(easy_free_quest_id=bad), None))
        self.assertEqual(for_battle(dict(easy_free_quest_id=XF), None).quest, XF)
        weekly = dict(weekly_native=True, easy_free_quest_id=XF)
        for proof in (None, {}, dict(questId=XF, phase=1), dict(questId=94146831, phase=3)):
            self.assertIsNone(for_battle(weekly, {"_maaWeekly": proof}))
        self.assertEqual(for_battle(weekly, {"_maaWeekly": dict(questId=MARSEILLE, phase=3)}).quest,
                         MARSEILLE)

    def test_two_confirmed_routes_and_falling_hp(self):
        for qid, waves in (
            (XF, [FIRST, (2, {1: 3027, 2: 2407, 3: 2407}), (2, {1: 3027}), (3, {2: 8121, 3: 9533})]),
            (MARSEILLE, [(1, {1: 3598, 2: 3598, 3: 3178}), (2, {1: 4058, 2: 2764, 3: 3633}),
                         (3, {1: 19666, 2: 4058, 3: 4058}), (3, {1: 14560})]),
        ):
            gate = EasyFree(qid)
            for index, wave in enumerate(waves):
                self.assertTrue(gate.observe(index, wave))

    def test_daily_and_weekly_agree_with_shipped_cn_templates(self):
        full = {93000003, 93000004, XF, 93000101, 93000103, MARSEILLE, 93000110}
        early = {93000005, 93000008, 93000104, 93000105, 93000106, 93000107}
        self.assertEqual(set(_QUESTS), full | early)
        stages = routes.available(ROOT, "2026-12-29", max_war=101)
        for qid in full | early:
            with self.subTest(quest=qid):
                stage = stages[qid]
                self.assertEqual(stage["phase"], 3)
                _, choices, _ = routes.navigation(ROOT, stage)
                selected = choices[1]
                template = selected["关卡选择"]["template"]
                self.assertTrue((ROOT / "assets/resource/cn/image" / template).is_file())
                nodes = {"地图坐标导航": selected["地图坐标导航"],
                         "关卡选择": {"recognition": {"param": {"template": [template]}}}}
                ctx = NS(get_hit_count=lambda _: 1, get_node_data=nodes.get)
                daily = for_battle({}, None, ctx)
                weekly = for_battle({"weekly_native": True}, {"_maaWeekly": stage})
                self.assertEqual((daily.quest, weekly.quest), (qid, qid))
                self.assertEqual(len(daily.waves), 3 if qid in full else 2)
                for n, values in enumerate(daily.waves, 1):
                    hp = {i: v for i, v in enumerate(values, 1) if v is not None}
                    self.assertIn(len(hp), (2, 3))
                    self.assertTrue(all(0 < v <= 20000 for v in hp.values()))
                    self.assertTrue(daily.observe(n-1, (n, hp)))
                    wrong = dict(hp)
                    wrong[3] += 1
                    self.assertFalse(weekly.observe(n-1, (n, wrong)))
                    self.assertTrue(weekly.observe(n-1, (n, hp)))
                if qid in early:
                    self.assertFalse(daily.observe(2, (3, hp)))
                    self.assertIsNone(daily.turn)
        for qid in (93000001, 93000002, 93000007, 93000102, 93000108, 94146831):
            self.assertIsNone(for_battle({"easy_free_quest_id": qid}, None))

    def test_boss_wave_restores_normal_skills_and_np_even_after_two_fast_waves(self):
        self.rt.easy_free = EasyFree(93000105)
        with patch.object(hud, "easy_free_wave", side_effect=[
            (1, {2: 3808, 3: 3808}), (2, {1: 4018, 2: 3209, 3: 3209}),
            (3, {1: 40150, 2: 8264, 3: 8264})]):
            for turn in (0, 1):
                self.rt._settled_count = self.rt._turn_index = turn
                self.assertFalse(self.rt._decide(self.main).servant_skills)
                self.assertTrue(all(p.kind is PrimitiveKind.SELECT_CARD for p in self.rt._decide(self.hand).picks))
            self.rt._settled_count = self.rt._turn_index = 2
            self.assertEqual(len(self.rt._decide(self.main).servant_skills), 9)
            self.assertEqual(self.rt._decide(self.hand).picks[0].kind, PrimitiveKind.SELECT_NP)

    def test_unsupported_wave_skips_hp_and_target_ocr(self):
        self.enterContext(patch.object(hud.config, "card_region", return_value="CN"))
        wave = self.enterContext(patch.object(hud, "read_battle_wave"))
        count = self.enterContext(patch.object(hud, "_counter"))
        enemies = self.enterContext(patch.object(hud, "_enemies"))
        for reading in ((3, 3), (1, 2), (1, 4)):
            wave.return_value = reading
            self.assertIsNone(hud.easy_free_wave(self.ctx, self.rt._observation_image, None, max_wave=2))
        count.assert_not_called()
        enemies.assert_not_called()

    def test_unknown_wrong_or_stalled_enemy_restores_automatic_actions(self):
        for bad in (None, (1, {1: 2937}), (1, {**FIRST[1], 1: 12937}), (1, {1: 1, 2: 1, 3: 1}),
                    (2, {1: 3027, 2: 2407, 3: 2407})):
            with patch.object(hud, "easy_free_wave", return_value=bad):
                self.assertEqual(len(self.rt._decide(self.main).servant_skills), 9)
                self.assertEqual(self.rt._decide(self.hand).picks[0].kind, PrimitiveKind.SELECT_NP)
        with patch.object(hud, "easy_free_wave", return_value=FIRST):
            self.assertFalse(self.rt._decide(self.main).servant_skills)
            self.rt._settled_count = 1
            self.assertEqual(self.rt._decide(self.hand).picks[0].kind, PrimitiveKind.SELECT_NP)
            self.assertEqual(len(self.rt._decide(self.main).servant_skills), 9)
            self.assertEqual(self.rt._decide(self.hand).picks[0].kind, PrimitiveKind.SELECT_NP)

    def test_real_decider_skips_auto_skills_and_interleaves_attackers(self):
        with patch.object(hud, "easy_free_wave", return_value=FIRST) as read:
            self.assertFalse(self.rt._decide(self.main).servant_skills)
            action = self.rt._decide(self.hand)
            self.assertTrue(validate_card_action(action, self.hand, self.rt.profile).ok)
            self.assertTrue(all(pick.kind is PrimitiveKind.SELECT_CARD for pick in action.picks))
            owners = [self.hand.cards[pick.slot-1].owner_slot for pick in action.picks]
            self.assertNotIn(owners[1], (owners[0], owners[2]))
            read.assert_called_once()

    def test_insufficient_unblocked_faces_keep_normal_np(self):
        with patch.object(hud, "easy_free_wave", return_value=FIRST):
            self.rt._decide(self.main)
            hand = replace(self.hand, cards=tuple(replace(c, can_attack=c.ui_slot <= 2) for c in self.hand.cards))
            self.assertEqual(self.rt._decide(hand).picks[0].kind, PrimitiveKind.SELECT_NP)

    def test_fixed_and_exhausted_plans_do_not_probe_enemies(self):
        self.rt.decider = RuleDecider(plan=BattlePlan((TurnPlan(np_order=(1,)),)))
        with patch.object(hud, "easy_free_wave") as read:
            self.assertEqual(self.rt._decide(self.hand).picks[0].kind, PrimitiveKind.SELECT_NP)
            self.rt._turn_index = 1
            self.assertEqual(len(self.rt._decide(self.main).servant_skills), 9)
            self.rt.decider = RuleDecider()
            self.rt.farm_strict = True
            self.assertEqual(len(self.rt._decide(self.main).servant_skills), 9)
            read.assert_not_called()

    def test_current_frame_requires_corroborated_single_row_and_target(self):
        region = self.enterContext(patch.object(hud.config, "card_region", return_value="CN"))
        self.enterContext(patch.object(hud, "read_battle_wave", return_value=(1, 3)))
        self.enterContext(patch.object(hud, "_counter", return_value=3))
        enemies = self.enterContext(patch.object(hud, "_enemies"))
        good = [dict(layout="single", slot=k, hp=v) for k, v in FIRST[1].items()]
        for bad in ((good[:2], 1), (good, None), ([*good[:2], dict(good[2], hp=None)], 1),
                    ([*good[:2], dict(good[2], layout="double")], 1)):
            enemies.return_value = bad
            self.assertIsNone(hud.easy_free_wave(self.ctx, self.rt._observation_image, None))
        enemies.return_value = good, 1
        self.assertEqual(hud.easy_free_wave(self.ctx, self.rt._observation_image, None), FIRST)
        region.return_value = "JP"
        self.assertIsNone(hud.easy_free_wave(self.ctx, self.rt._observation_image, None))
