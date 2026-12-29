"""Exercise a complete free-quest preview and the return to normal skill execution."""
from dataclasses import replace
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "agent"), str(ROOT / "agent/custom")]

from battle.core.decider import RuleDecider
from battle.core.enums import CardColor, PrimitiveKind, Scene
from battle.core.models import (BattleState, CommandCard, Confidence, NpCard,
                                ServantState, SkillState, ServantSkillAction)
from battle.core.policy import BattlePolicy, SkillPolicy, StrategyProfile
from battle.perception import battle_hud
from battle.runtime.easy_free import EasyFree, for_battle, _QUESTS
from battle.runtime.free_damage import ENEMIES
from battle.runtime.runtime import AutoBattleRuntime


XF = 93000006
XF_FINAL = (3, {2: 8121, 3: 9533}, 3)
IDS = ("200600", "504500", "2300500")
CONF = Confidence(1)
READY = SkillState(True, Confidence(1, "template:no_cd"))
CHARGE = ServantSkillAction(3, 2)
NP = NpCard(3, CONF, owner_servant_id=IDS[2], owner_confidence=CONF, color=CardColor.BUSTER)


class FreeRuntimeTests(unittest.TestCase):
    def setUp(self):
        ctx = NS(tasker=NS(stopping=False), run_task=Mock(return_value=NS(status=NS(succeeded=True))),
                 run_recognition=Mock(return_value=None))
        self.rt = AutoBattleRuntime(ctx, NS(), RuleDecider(), StrategyProfile())
        self.rt._settled_count = 0
        self.rt._turn_index = 0
        self.rt._observation_image = object()
        self.rt._hud_ocr = {}
        self.rt.easy_free = gate = EasyFree(XF)
        gate.wave = 2
        gate.training = {(3, IDS[2]): dict(svtId=int(IDS[2]), lv=120, atkFou=2000,
                                           limitCount=4, skillLvs=[10, 10, 10])}
        self.wave = self.enterContext(patch.object(battle_hud, "easy_free_wave", return_value=XF_FINAL))
        self.charge = self.enterContext(patch.object(battle_hud, "easy_free_charge", return_value=22))
        members = tuple(ServantState(i, (READY,)*3, CONF, sid, i != 2) for i, sid in enumerate(IDS, 1))
        self.main = BattleState(Scene.MAIN_BATTLE, CONF, (), (), (), members)
        cards = tuple(CommandCard(i, CardColor(c), slot, CONF, CONF, IDS[slot-1])
                      for i, (c, slot) in enumerate(zip("AQBAB", (1, 3, 3, 3, 1)), 1))
        self.hand = BattleState(Scene.COMMAND_SELECTION, CONF, cards, (), (), members)
        self.victory = BattleState(Scene.VICTORY, CONF, (), (), ())

    def test_enemy_profiles_match_each_approved_wave_layout(self):
        self.assertEqual(set(ENEMIES), set(_QUESTS))
        for q, (_, _, waves) in _QUESTS.items():
            for i, hp in enumerate(waves):
                self.assertEqual(tuple(map(bool, hp)), tuple(map(bool, ENEMIES[q][i])))
        self.assertEqual(for_battle(dict(easy_free_quest_id=XF), None).root, ROOT)

    def preview(self):
        self.assertFalse(self.rt._decide(self.main).servant_skills)
        act = self.rt._decide(self.hand)
        self.assertEqual(act.rationale_tag, "easy_free:preview")
        self.assertTrue(all(p.kind == PrimitiveKind.SELECT_CARD for p in act.picks))
        self.assertEqual(self.rt.easy_free.proposal.skill, CHARGE)
        self.rt.easy_free.returned = self.rt._settled_count

    def test_recheck_requires_same_target_and_hp_and_consumes_once(self):
        self.preview()
        self.wave.return_value = (*XF_FINAL[:2], 2)
        self.assertFalse(self.rt._decide(self.main).servant_skills)
        self.wave.return_value = XF_FINAL
        self.assertFalse(self.rt._decide(self.main).servant_skills)

    def test_changed_lineup_denies_cast(self):
        self.preview()
        changed = replace(self.main.servants[2], servant_id="500800")
        self.assertFalse(self.rt._decide(replace(self.main, servants=self.main.servants[:2]+(changed,))).servant_skills)

    def test_new_cd_denies_cast(self):
        self.preview()
        changed = replace(self.main.servants[2], skills=(READY, SkillState(False, CONF), READY))
        self.assertFalse(self.rt._decide(replace(self.main, servants=self.main.servants[:2]+(changed,))).servant_skills)
        self.assertNotEqual(self.rt._decide(self.hand).rationale_tag, "easy_free:preview")

    def test_second_gauge_read_error_does_not_cast(self):
        self.preview()
        self.charge.side_effect = RuntimeError("capture lost")
        self.assertFalse(self.rt._decide(self.main).servant_skills)

    def test_unchanged_gauge_and_real_np_only(self):
        self.preview()
        self.assertEqual(self.rt._decide(self.main).servant_skills, (CHARGE,))
        self.assertTrue(all(p.kind is PrimitiveKind.SELECT_CARD for p in self.rt._decide(self.hand).picks))
        confirmed = self.rt._decide(replace(self.hand, np_cards=(NP,)))
        self.assertEqual(confirmed.picks[0].kind, PrimitiveKind.SELECT_NP)
        self.assertEqual(confirmed.picks[0].slot, 3)

    def test_unconfirmed_owner_uses_existing_face_selection(self):
        self.rt._decide(self.main)
        hand = replace(self.hand, cards=(replace(self.hand.cards[0], owner_confidence=Confidence(.3)),)
                       + self.hand.cards[1:], np_cards=(NP,))
        self.assertEqual(self.rt._decide(hand).rationale_tag, "easy_free:faces")

    def test_no_return_under_auto_skill_ban(self):
        self.rt.decider = RuleDecider(BattlePolicy(skill=SkillPolicy(auto_servant_skills=False)))
        self.rt._decide(self.main)
        self.assertEqual(self.rt._decide(self.hand).rationale_tag, "easy_free:damage")
        self.charge.assert_not_called()

    def test_recheck_rejects_implicit_plan_availability(self):
        self.preview()
        implicit = SkillState(True, Confidence(1, "plan:skip_cd"))
        changed = replace(self.main.servants[2], skills=(READY, implicit, READY))
        self.assertFalse(self.rt._decide(replace(self.main, servants=self.main.servants[:2]+(changed,))).servant_skills)

    def combat(self, last):
        r = self.rt
        r._observe = Mock(side_effect=[self.main, self.hand, self.main, last, self.victory])
        r._wait_turn_settled = Mock(return_value=True)
        r._wait_until = Mock(return_value=True)
        r._open_command_cards = Mock(return_value=True)
        r._execute_skill_cast = Mock(return_value=True)
        r.executor = Mock()
        r._post_attack_returned_to_map = False
        with patch("battle.runtime.runtime.time.sleep"):
            return r.run()

    def test_actual_loop_returns_once_and_never_commits_preview(self):
        result = self.combat(replace(self.hand, np_cards=(NP,)))
        self.assertTrue(result.ok, result.reason)
        self.rt.ctx.run_task.assert_called_once_with("战斗_选卡返回主界面")
        self.rt._execute_skill_cast.assert_called_once()
        self.assertEqual(self.rt._execute_skill_cast.call_args.kwargs["skill"], CHARGE)
        self.rt.executor.select_np.assert_called_once_with(3)
        self.assertEqual(self.rt.executor.select_card.call_count, 2)
        self.rt._wait_turn_settled.assert_called_once()

    def test_np_still_missing_selects_three_faces_without_loop(self):
        result = self.combat(self.hand)
        self.assertTrue(result.ok, result.reason)
        self.rt._execute_skill_cast.assert_called_once()
        self.rt.executor.select_np.assert_not_called()
        self.assertEqual(self.rt.executor.select_card.call_count, 3)
        self.rt.ctx.run_task.assert_called_once()

    def test_failed_return_does_not_tap_or_cast(self):
        self.rt.ctx.run_task.return_value = None
        result = self.combat(self.hand)
        self.assertFalse(result.ok)
        self.assertEqual(result.reason, "easy_free_return_unconfirmed")
        self.rt._execute_skill_cast.assert_not_called()
        self.rt.executor.select_card.assert_not_called()
        self.rt.executor.select_np.assert_not_called()


class LyonFinishTests(unittest.TestCase):
    def setUp(self):
        self.ctx = NS(tasker=NS(stopping=False))
        self.rt = AutoBattleRuntime(self.ctx, NS(), RuleDecider(), StrategyProfile())
        self.rt._settled_count = self.rt._turn_index = 2
        self.rt._observation_image, self.rt._hud_ocr = object(), {}
        self.gate = self.rt.easy_free = EasyFree(93000105)
        self.gate.wave, self.gate.turn = 2, 1
        ids = ("604200", "4000100", "500800")
        self.gate.training = {
            (i, sid): dict(svtId=int(sid), lv=120 if i != 3 else 90, atkFou=2000 if i != 3 else 1000,
                           skillLvs=[10, 10, 10], limitCount=4, tdLv=5)
            for i, sid in enumerate(ids, 1)}
        self.members = tuple(ServantState(i, (READY,)*3, CONF, sid, i != 3) for i, sid in enumerate(ids, 1))
        self.main = BattleState(Scene.MAIN_BATTLE, CONF, (), (), (), self.members)
        cards = tuple(CommandCard(i, CardColor(c), 2, CONF, CONF, ids[1]) for i, c in enumerate("QAABB", 1))
        self.np = replace(NP, servant_slot=1, owner_servant_id=ids[0])
        self.hand = BattleState(Scene.COMMAND_SELECTION, CONF, cards, (self.np,), (), self.members)
        self.wave = self.enterContext(patch.object(battle_hud, "easy_free_wave",
                                                  return_value=(3, {1: 40150, 2: 8264, 3: 8264}, 3)))
        self.gauge = self.enterContext(patch.object(battle_hud, "easy_free_charge", return_value=71))
        self.hp = self.enterContext(patch.object(battle_hud, "easy_free_party_health",
                                                return_value=(19842, 22893, 15659)))

    def test_shortest_sufficient_sequence_is_a_native_subsequence(self):
        normal = self.rt.decider.decide(self.main, turn_index=2).servant_skills
        self.assertEqual(len(normal), 9)
        result = self.rt._decide(self.main)
        self.assertEqual(result.servant_skills, (normal[0], normal[2], normal[8]))
        self.assertFalse(self.rt._decide(self.main).servant_skills)
        self.assertEqual(self.rt._decide(self.hand).picks[0].kind, PrimitiveKind.SELECT_NP)
        for missing in ((), (replace(self.np, available=False),), (replace(self.np, owner_servant_id="500800"),)):
            self.assertTrue(all(p.kind == PrimitiveKind.SELECT_CARD
                                for p in self.rt._decide(replace(self.hand, np_cards=missing)).picks))

    def test_already_charged_removes_charge_and_health_read(self):
        self.gauge.return_value = 100
        action = self.rt._decide(self.main)
        self.assertEqual([(s.servant_slot, s.skill_index) for s in action.servant_skills], [(1, 3), (3, 3)])
        self.hp.assert_not_called()

    def test_no_box_or_wrong_enemy_keeps_original(self):
        self.gate.training.pop((1, "604200"))
        self.assertEqual(len(self.rt._decide(self.main).servant_skills), 9)
        self.gauge.assert_not_called()
        self.gate.turn = 1
        self.wave.return_value = (3, {1: 40151, 2: 8264, 3: 8264}, 3)
        self.assertEqual(len(self.rt._decide(self.main).servant_skills), 9)

    def test_uncertain_gauge_low_health_or_insufficient_damage_preserves_default(self):
        for gauge, hp, td in [(None, 10000, 5), (71, 3900, 5), (71, None, 5), (71, 10000, 1)]:
            with self.subTest(gauge=gauge, hp=hp, td=td):
                self.gate.turn = 1
                self.gate.training[1, "604200"]["tdLv"] = td
                self.gauge.return_value = gauge
                self.hp.return_value = (10000, hp, 10000)
                self.assertEqual(len(self.rt._decide(self.main).servant_skills), 9)

    def test_never_inserts_a_missing_skill_into_the_old_queue(self):
        self.rt.decider = RuleDecider(BattlePolicy(skill=SkillPolicy(skip_skill_indexes=(1,))))
        expected = self.rt.decider.decide(self.main, turn_index=2)
        self.assertEqual(self.rt._decide(self.main), expected)
        self.assertIsNone(self.gate.finishing)
