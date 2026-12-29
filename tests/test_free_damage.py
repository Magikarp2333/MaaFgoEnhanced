"""Pure, offline checks for free-quest targets, cards and candidate skills."""
from dataclasses import replace
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "agent"))
from battle.core.enums import CardColor, PrimitiveKind, Scene
from battle.core.models import (BattleState, CardPick, CommandCard, Confidence, NpCard,
                                ServantSkillAction, ServantState, SkillState)
from battle.core.policy import SkillPolicy, StrategyProfile
from battle.runtime.free_damage import Forecast, lineup, usable_boosts
from battle.runtime.free_facts import fighter


class FreeDamageTests(unittest.TestCase):
    def setUp(self):
        self.profile = StrategyProfile()
        # Merlin, Archetype: Earth, David, against Fuyuki XF wave 3.
        self.party = {i: fighter(sid) for i, sid in enumerate(("500800", "2300500", "200600"), 1)}
        self.forecast = Forecast(93000006, 3, {2: 8121, 3: 9533}, 2, self.party)
        cards = tuple(CommandCard(i, CardColor(color), slot, Confidence(1), Confidence(1), self.party[slot].sid)
                      for i, (slot, color) in enumerate(zip((1, 1, 2, 3, 3), "BABBA"), 1))
        self.hand = BattleState(Scene.COMMAND_SELECTION, Confidence(1), cards, (), ())
        self.np = NpCard(2, Confidence(1), owner_servant_id="2300500", owner_confidence=Confidence(1),
                         color=CardColor.BUSTER)
        self.ready = SkillState(True, Confidence(1, "template:no_cd"))
        self.main = BattleState(Scene.MAIN_BATTLE, Confidence(1), (), (), (), tuple(
            ServantState(i, (self.ready,) * 3, Confidence(1), actor.sid) for i, actor in self.party.items()))
        self.buff = self.party[1].skills[1]
        self.charge = ((ServantSkillAction(2, 2), self.party[2].skills[0], (2,)),)

    def test_earliest_clear_uses_no_skills_or_np(self):
        forecast = Forecast(93000006, 3, {2: 100, 3: 100}, 2, self.party)
        hand = replace(self.hand, np_cards=(self.np,))
        choice = forecast.choose(hand, self.profile, True, self.charge, {2: 80})
        self.assertEqual(choice.remaining, 0)
        self.assertIsNone(choice.skill)
        self.assertTrue(all(p.kind is PrimitiveKind.SELECT_CARD for p in choice.picks))
        ready = self.forecast.choose(hand, self.profile, True, self.charge, {2: 80})
        self.assertEqual(ready.picks[0], CardPick(PrimitiveKind.SELECT_NP, 2))
        self.assertIsNone(ready.skill)
        self.assertEqual(ready.remaining, 0)

    def test_applied_buster_buff_reorders_actual_cards_only_for_its_target(self):
        action = ServantSkillAction(1, 3, 2)
        proposal = self.forecast.choose(self.hand, self.profile, True, ((action, self.buff, (2,)),))
        self.assertEqual(proposal.skill, action)
        self.assertEqual(proposal.remaining, 1321)
        self.assertEqual(tuple(p.slot for p in proposal.picks), (1, 3, 2))
        boosted = self.forecast.choose(self.hand, self.profile, True, applied=(self.buff, (2,)))
        self.assertEqual(tuple(p.slot for p in boosted.picks), (4, 3, 1))
        self.assertEqual(boosted.remaining, 0)
        # A buff on another servant cannot be counted as Earth's or trigger another preview.
        other = self.forecast.choose(self.hand, self.profile, True, self.charge, {2: 80},
                                     applied=(self.buff, (1,)))
        self.assertEqual(other.remaining, 1321)
        self.assertIsNone(other.skill)

    def test_applied_buff_is_also_used_for_a_confirmed_np(self):
        party = self.party | {2: replace(self.party[2], atk=7200)}
        forecast = Forecast(93000109, 3, {1: 19666, 2: 4058, 3: 4058}, 1, party)
        hand = replace(self.hand, np_cards=(self.np,))
        self.assertGreater(forecast.choose(hand, self.profile, True).remaining, 0)
        boosted = forecast.choose(hand, self.profile, True, applied=(self.buff, (2,)))
        self.assertEqual(boosted.picks[0], CardPick(PrimitiveKind.SELECT_NP, 2))
        self.assertEqual(boosted.remaining, 0)

    def test_charge_only_proposes_a_skill_and_never_submits_an_inferred_np(self):
        choice = self.forecast.choose(self.hand, self.profile, True, self.charge, {2: 50})
        self.assertEqual(choice.skill, ServantSkillAction(2, 2))
        self.assertEqual(choice.charge_slot, 2)
        self.assertTrue(all(p.kind is PrimitiveKind.SELECT_CARD for p in choice.picks))
        for value in (None, -1, 49, 100, 150, "70", 50.0):
            with self.subTest(value=value):
                choice = self.forecast.choose(self.hand, self.profile, True, self.charge, {2: value})
                self.assertIsNone(choice.skill)
        for state in (self.hand, replace(self.hand, np_cards=(self.np,))):
            disabled = self.forecast.choose(state, self.profile, False, self.charge, {2: 50})
            self.assertIsNone(disabled.skill)
            self.assertTrue(all(p.kind is PrimitiveKind.SELECT_CARD for p in disabled.picks))

    def test_glare_conflicting_owner_wrong_color_and_seal_do_not_allow_an_np(self):
        for change in ({"confidence": Confidence(.79, "np_glare_uncertain")},
                       {"owner_confidence": Confidence(.79)}, {"owner_servant_id": "500800"},
                       {"owner_servant_id": None}, {"color": CardColor.ARTS}, {"available": False},
                       {"blocked_reason": "sealed_or_cannot_act"}):
            with self.subTest(change=change):
                hand = replace(self.hand, np_cards=(replace(self.np, **change),))
                choice = self.forecast.choose(hand, self.profile, True, self.charge, {2: 80})
                self.assertTrue(all(p.kind is PrimitiveKind.SELECT_CARD for p in choice.picks))
                self.assertIsNone(choice.skill)
        duplicate = replace(self.hand, np_cards=(self.np, self.np))
        self.assertIsNone(self.forecast.choose(duplicate, self.profile, True))

    def test_incomplete_or_ambiguous_hand_has_no_forecast(self):
        cards = self.hand.cards
        for hand in ((), cards[:4], (cards[1], *cards[1:])):
            self.assertIsNone(self.forecast.choose(replace(self.hand, cards=hand), self.profile, True))
        for change in ({"color": CardColor.UNKNOWN}, {"owner_slot": None}, {"owner_servant_id": "200600"},
                       {"owner_confidence": Confidence(.85)}, {"confidence": Confidence(.79)},
                       {"can_attack": False}):
            with self.subTest(change=change):
                hand = replace(self.hand, cards=(replace(cards[0], **change), *cards[1:]))
                self.assertIsNone(self.forecast.choose(hand, self.profile, True))

    def test_target_and_worst_order_account_for_overkill_and_np_retargeting(self):
        forecast = Forecast(93000109, 3, {1: 100, 2: 100, 3: 100}, 2, self.party)
        self.assertEqual(set(forecast.orders), {(2, 1, 3), (2, 3, 1)})
        hit = {1: 100, 2: 100, 3: 100}
        first = (1, None, hit)
        second = (2, None, {1: 100, 2: 100, 3: 10})
        last = (3, None, hit)
        self.assertEqual(forecast._simulate((first, first, last), (2, 1, 3)), (1, 100))
        self.assertEqual(forecast._simulate((first, second, last), (2, 1, 3)), (0, 0))
        self.assertEqual(forecast._simulate((first, second, last), (2, 3, 1)), (1, 100))
        single = (3, self.party[3].np, hit)
        area = (2, self.party[2].np, hit)
        self.assertEqual(forecast._simulate((first, single, last), (2, 1, 3)), (0, 0))
        self.assertEqual(forecast._simulate((area,), (2, 3, 1)), (0, 0))
        self.assertEqual(forecast.hp, hit)

    def test_allowed_skills_obey_user_filters_and_require_real_cooldown_evidence(self):
        def candidates(state, **policy):
            return [(action, affects) for action, _, affects in
                    usable_boosts(state, self.party, SkillPolicy(**policy), self.profile)]

        self.assertEqual(candidates(self.main, auto_servant_skills=False), [])
        self.assertEqual(candidates(self.main, servant_slots=(2,)), [(ServantSkillAction(2, 2), (2,))])
        self.assertEqual(candidates(self.main, servant_slots=(1,), skip_skill_indexes=(3,)),
                         [(ServantSkillAction(1, 1), (1, 2, 3))])
        self.assertEqual(candidates(self.main, servant_slots=(1,), skip_skill_indexes=(1,)),
                         [(ServantSkillAction(1, 3, i), (i,)) for i in (1, 2, 3)])
        for available, source, confidence in ((True, "plan:skip_cd", 1), (False, "template:cd", 1),
                                              (None, "policy:unread", 0), (True, "template:no_cd", .79)):
            skill = SkillState(available, Confidence(confidence, source))
            main = replace(self.main, servants=tuple(replace(m, skills=(skill,) * 3) for m in self.main.servants))
            self.assertEqual(candidates(main), [])

    def test_lineup_requires_three_confident_distinct_positions(self):
        one, two, three = self.main.servants
        self.assertEqual(lineup(replace(self.main, servants=(two, one, three))), ("500800", "2300500", "200600"))
        for members in ((one, two), (one, one, three), (one, two, replace(three, servant_id=None)),
                        (one, two, replace(three, confidence=Confidence(.79)))):
            self.assertIsNone(lineup(replace(self.main, servants=members)))


if __name__ == "__main__":
    unittest.main()
