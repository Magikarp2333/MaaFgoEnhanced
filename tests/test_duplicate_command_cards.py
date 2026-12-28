"""同名普通指令卡的角标、重拍、发牌约束。使用仓库画稿和离线控制器。"""
from dataclasses import replace
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "agent"), str(ROOT / "agent/custom"), str(ROOT)]
from battle.core.decider import RuleDecider
from battle.core.enums import CardColor, PrimitiveKind, Scene
from battle.core.models import BattlePlan, BattleState, CommandCard, Confidence, PlannedCard, TurnPlan
from battle.perception import card_fusion, composed_card, perception
from battle.runtime.command_deck import CommandDeck
from test_battle_identities import runtime
from test_composed_card_recognition import canvas, place


FRONT = ("704700", "704700", "300500")
ORDER = (0, 1, 3, 2, 4, 5)


def hand(owners, colors="AQBAA", ids=FRONT):
    score = Confidence(.91, "composed_card")
    return tuple(CommandCard(i, CardColor(color), slot, score, owner_confidence=score,
                             owner_servant_id=ids[(slot or 1) - 1], owner_margin=.22,
                             owner_reason="identified" if slot else "duplicate_owner_badge_unconfirmed")
                 for i, (color, slot) in enumerate(zip(colors, owners), 1))


class DuplicateVisualTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reader = composed_card.ComposedCardRecognizer(region="CN")
        cls.badge = cv2.imdecode(np.fromfile(
            ROOT / "tests/fixtures/battle_frontline/cn_command_support_buff.png", np.uint8
        ), cv2.IMREAD_COLOR)

    def render(self, owners):
        frame = canvas()
        for i, (color, owner) in enumerate(zip("AQBAA", owners)):
            card = self.reader.composer.compose(FRONT[0], CardColor(color).name.lower(),
                                                portrait_variant=3, region="CN")
            place(frame, card, i + 1)
            x = 256 * i
            if owner == 2:
                frame[417:443, x+141:x+231] = self.badge
            else:
                # 右侧圆形图标盖住旧核验区，标签内缘仍有纹理。
                cv2.circle(frame, (x+205, 417), 25, (180, 160, 100), -1)
        return frame

    def test_same_color_hand_does_not_always_assign_the_same_three_cards(self):
        for owners in ((1, 2, 1, 1, 2), (2, 2, 1, 1, 2), (1, 2, 2, 2, 2)):
            with self.subTest(owners=owners):
                cards = self.reader.detect(self.render(owners), FRONT, support_slot=2)
                self.assertEqual(tuple(c.owner_slot for c in cards), owners)
                self.assertEqual(tuple(c.owner_is_support for c in cards), tuple(i == 2 for i in owners))
                self.assertEqual("".join(c.color.value for c in cards), "AQBAA")

    def test_remaining_character_verifies_support_but_opaque_label_stays_unknown(self):
        image = self.render((1, 2, 1, 1, 2))
        image[417:443, 256+141:256+200] = (42, 50, 61)
        image[416:444, 140:232] = 220
        first, second = self.reader.detect(image, FRONT, support_slot=2)[:2]
        self.assertIsNone(first.owner_slot)
        self.assertIsNone(first.owner_is_support)
        self.assertEqual(first.reason, "duplicate_owner_badge_unconfirmed")
        self.assertLess(second.badge_score, .75)
        self.assertTrue(second.owner_is_support)
        self.assertEqual(second.owner_slot, 2)

    def test_same_name_cards_reach_identity_and_exact_crit_selection(self):
        rt = runtime(roster=(*FRONT, "2800900", "504300", "500700"), support=2)
        image = self.render((1, 2, 1, 1, 2))
        with patch.object(perception, "_detect_scene", return_value=(Scene.COMMAND_SELECTION, .99)), \
                patch.object(perception, "_reco", return_value=None), \
                patch.object(perception, "_detect_crit_percent", side_effect=[0, 30]):
            state = perception.build(rt.ctx, image, frontline_servant_ids=FRONT,
                                     composed_recognizer=self.reader, support_slot=2, enemy_slots=())
        self.assertEqual([c.owner_is_support for c in state.cards], [False, True, False, False, True])
        snapshot = rt.identity_snapshot(state)
        self.assertEqual([c["memberId"] for c in snapshot["faceCards"]],
                         [snapshot["members"][i]["memberId"] for i in (0, 1, 0, 0, 1)])
        kind = PrimitiveKind.SELECT_CARD
        turn = TurnPlan(card_sequence=(PlannedCard(kind, 1, CardColor.ARTS),
                                       PlannedCard(kind, 2, CardColor.ARTS),
                                       PlannedCard(kind, 1, CardColor.BUSTER)))
        action = RuleDecider(plan=BattlePlan((turn,))).decide(state, turn_index=0)
        self.assertEqual([p.slot for p in action.picks], [4, 5, 3])

    def test_partial_badge_rejects_red_effect_with_wrong_brightness(self):
        labels = composed_card._command_badge_templates(self.reader.composer.roots, "CN")
        roi = np.zeros((23, 33, 3), dtype=np.uint8)
        right = labels[0][:, -11:]
        roi[4:4+len(right), 16:27] = right
        self.assertTrue(composed_card._partial_support_label(roi, labels))
        roi[4:4+len(right), 16:27] = cv2.subtract(right, (55, 55, 30, 0))
        self.assertFalse(composed_card._partial_support_label(roi, labels))

    def test_buff_over_top_requires_actual_lower_art_and_refuses_full_cover(self):
        image = canvas()
        for i, color in enumerate(("arts", "quick", "buster", "quick", "arts")):
            card = self.reader.composer.compose(FRONT[0], color, portrait_variant=3, region="CN")
            place(image, card, i+1)
            x = i*256
            image[412:434, x+132:x+215] = (25, 115, 242)
        self.assertEqual([c.owner_slot for c in self.reader.detect(image, FRONT, support_slot=2)], [1]*5)
        for i in range(5):
            image[410:448, i*256+139:i*256+232] = 185
        self.assertEqual([c.owner_slot for c in self.reader.detect(image, FRONT, support_slot=2)], [None]*5)

    def test_optional_reader_requires_explicit_visual_role(self):
        img = self.render((1, 2, 1, 1, 2))
        img[416:444, 140:232] = 220
        cards = [card_fusion.Card(FRONT[0], color, None, None, .9, .1, .25, .95)
                 for color in "AQBAA"]
        card_fusion.CardReader._review(self.reader.detect, img, FRONT, 2, cards, list(range(5)))
        self.assertEqual([c.support for c in cards], [None, True, False, False, True])


class DuplicateRetryTests(unittest.TestCase):
    def setUp(self):
        self.rt = runtime(roster=(*FRONT, "2800900", "504300", "500700"), support=2)
        self.rt.ctx.run_task = Mock()
        self.rt.ctx.run_task.return_value.status.succeeded = True
        self.img = canvas()
        self.rt.controller.post_screencap.return_value.wait.return_value.get.return_value = self.img
        self.args = dict(frontline_servant_ids=FRONT, support_slot=2)
        self.pending = BattleState(Scene.COMMAND_SELECTION, Confidence(.99), hand((None, 2, None, None, 2)), (), ())

    def test_current_frame_is_required_including_seals_and_crit(self):
        cards = list(hand((1, 2, 1, 1, 2)))
        cards[0] = replace(cards[0], can_attack=False, crit_percent=30)
        ready = replace(self.pending, cards=tuple(cards))
        with patch("battle.runtime.runtime.perception.build", return_value=ready):
            _, current = self.rt._confirm_fusion(self.img, self.pending, self.args)
        self.assertIs(current, ready)
        self.assertFalse(current.cards[0].can_attack)
        self.assertEqual(current.cards[0].crit_percent, 30)
        self.rt.controller.post_screencap.assert_called_once()
        self.assertEqual(self.rt.ctx.run_task.call_count, 1)

    def test_persistent_ambiguity_stays_unknown_no_slot_inference(self):
        ambiguous = replace(self.pending, cards=hand((2, 2, 1, None, 2)))
        with patch("battle.runtime.runtime.perception.build", return_value=ambiguous):
            _, current = self.rt._confirm_fusion(self.img, ambiguous, self.args)
        self.assertIsNone(current.cards[3].owner_slot)
        self.assertEqual(self.rt.controller.post_screencap.call_count, 2)
        self.assertFalse(self.rt.executor.mock_calls)

    def test_resolved_hand_needs_no_capture_and_cancellation_cannot_click(self):
        state = replace(self.pending, cards=hand((1, 2, 1, 1, 2)))
        self.rt._confirm_fusion(self.img, state, self.args)
        self.rt.controller.post_screencap.assert_not_called()
        self.rt.ctx.tasker.stopping = True
        with self.assertRaisesRegex(RuntimeError, "stopped"):
            self.rt._confirm_fusion(self.img, self.pending, self.args)
        self.rt.controller.post_screencap.assert_not_called()

    def test_recheck_when_deck_and_new_frame_disagree(self):
        self.rt._command_deck.settle(hand((1, 2, 1, 1, 2)), FRONT, ORDER, 0)
        self.rt._member_order = list(ORDER)
        self.rt._settled_count = 1
        pending = replace(self.pending, cards=hand((None, 2, 3, 3, 3), "ABQAB"))
        different = replace(pending, cards=hand((1, 2, 3, 3, 3), "ABQAB"))
        with patch("battle.runtime.runtime.perception.build", return_value=different):
            _, current = self.rt._confirm_fusion(self.img, pending, self.args)
        self.assertEqual(self.rt.controller.post_screencap.call_count, 2)
        self.assertIs(current, different)


class CommandDeckTests(unittest.TestCase):
    def test_one_hand_and_three_turn_window(self):
        deck = CommandDeck()
        self.assertEqual(deck.hints(hand((None, 2, None, None, 2)), FRONT, ORDER, 0), {})
        self.assertEqual(deck.hints(hand((2, 2, 1, None, 2)), FRONT, ORDER, 0), {4: 1})
        deck.settle(hand((1, 2, 1, 1, 2)), FRONT, ORDER, 0)
        second = hand((None, 2, 3, 3, 3), "ABQAB")
        for _ in range(2):  # observing twice cannot consume two hands
            self.assertEqual(deck.hints(second, FRONT, ORDER, 1), {1: 2})
        deck.settle(hand((2, 2, 3, 3, 3), "ABQAB"), FRONT, ORDER, 1)
        self.assertEqual(deck.hints(hand((None, 1, 2, 3, 3), "QBBQB"), FRONT, ORDER, 2), {1: 1})
        deck.settle(hand((1, 1, 2, 3, 3), "QBBQB"), FRONT, ORDER, 2)
        self.assertEqual(deck.hints(second, FRONT, ORDER, 3), {})

    def test_changed_lineup_impossible_colors_and_reset_discard_history(self):
        for changed in ("swap", "repaint", "skill"):
            with self.subTest(changed=changed):
                deck = CommandDeck()
                deck.settle(hand((1, 2, 1, 1, 2)), FRONT, ORDER, 0)
                if changed == "skill":
                    deck.reset()
                elif changed == "repaint":
                    self.assertEqual(deck.hints(hand((1, 1, 1, 1, None), "AAAAA"), FRONT, ORDER, 1), {})
                order = (1, 0, 3, 2, 4, 5) if changed == "swap" else ORDER
                self.assertEqual(deck.hints(hand((None, 2, 3, 3, 3), "ABQAB"), FRONT, order, 1), {})


if __name__ == "__main__":
    unittest.main()
