"""Integration invariants with synthetic cards. No external templates or controller required."""

from dataclasses import replace
import os
from pathlib import Path
import shutil
import sys
import tempfile
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "agent"), str(ROOT / "agent/custom")]
from battle.core.enums import Scene
from battle.perception import card_fusion as fusion, perception, config
from battle.runtime.runtime import AutoBattleRuntime


FRONT = ("504500", "504500", "205500")
IMG = np.zeros((720, 1280, 3), np.uint8)


def faces():
    card = fusion.Card(FRONT[0], "A", True, None, 0.95, 0.2, 0.9, 0.94)
    return (
        card,
        replace(card, support=False, badge_score=0.11),
        replace(card, servant=FRONT[2], support=False, badge_score=0.15),
        replace(card, color="Q"),
        replace(card, color="B"),
    )


def context():
    def run(node, img, *args):
        hit = node in (
            config.SCENE_NODES["command_selection"],
            config.FACE_BLOCKED_NODE.format(ui_slot=2),
        )
        return NS(hit=hit, best_result=NS(score=0.99))

    return NS(run_recognition=run)


class TestCardFusion(unittest.TestCase):
    def test_bundled_reader_uses_only_own_features_and_portraits_in_both_layouts(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ):
            os.environ.pop("MAAFGO_JOB_CARDS", None)
            root = Path(folder)
            pack = root / config.CARD_FEATURES
            pack.parent.mkdir(parents=True)
            shutil.copyfile(ROOT / config.CARD_FEATURES, pack)
            self.assertFalse(config.fusion_default(root, "card"))
            source = ROOT / "assets/resource/base/image/CommandCards"
            for prefix in ("resource", "assets/resource"):
                portraits = root / prefix / "base/image/CommandCards"
                portraits.mkdir(parents=True)
                shutil.copyfile(source / "manifest", portraits / "manifest")
                shutil.copytree(source / "504500", portraits / "504500")
                self.assertTrue(config.fusion_default(root, "card"))
                fusion.configured_reader.cache_clear()
                with patch.object(fusion.CardReader, "__init__", side_effect=AssertionError("external path")):
                    reader = fusion.configured_reader(root)
                self.assertEqual(reader.roots[1], portraits)
                self.assertTrue(reader.bank("504500"))
                self.assertTrue(reader.bank("300700"))  # Supplemental window without local portraits.
                self.assertFalse(reader.bank("999999999"))
                self.assertEqual(reader.read(IMG, ("504500", "300700", "999999999"), 1).reason,
                                 "missing_art")
                reader.close()
            fusion.configured_reader.cache_clear()
            pack.write_bytes(b"truncated")
            self.assertFalse(config.fusion_default(root, "card"))
            self.assertIsNone(fusion.configured_reader(root, True))

    def test_card_switch_and_external_compatibility(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ):
            os.environ.pop("MAAFGO_JOB_CARDS", None)
            root = Path(folder)
            path = root / "config/card_fusion.json"
            path.parent.mkdir()
            self.addCleanup(fusion.configured_reader.cache_clear)
            for raw in ("[]", "bad", '{"enabled":false}', '{"enabled":1}', '{"bbchannel":"b","mash":"m"}'):
                fusion.configured_reader.cache_clear()
                path.write_text(raw, "utf-8")
                self.assertFalse(config.fusion_default(root, "card"))
                self.assertIsNone(fusion.configured_reader(root))
            path.write_text('{"enabled":true,"bbchannel":"b","mash":"m"}', "utf-8")
            with patch.object(fusion, "CardReader") as reader:
                for value in ("0", "1"):
                    os.environ["MAAFGO_JOB_CARDS"] = value
                    fusion.configured_reader.cache_clear()
                    self.assertIs(fusion.configured_reader(root), None if value == "0" else reader.return_value)
                reader.assert_called_once_with(root / "b", root / "m")

    def test_no_anchor_uses_native_unknown_without_suppressing_real_conflicts(self):
        rec = Mock(regions=("CN",), root=ROOT)
        with patch.object(fusion, "configured_reader") as load:
            reader = load.return_value
            reader.read.return_value = fusion.decide(faces(), FRONT, None)
            self.assertIsNone(fusion.try_read(rec, IMG, FRONT, None))
            for i in (0, 2):
                cards = list(faces())
                cards[i] = replace(cards[i], support=None, badge_score=.60)
                reader.read.return_value = fusion.decide(cards, FRONT, None)
                self.assertEqual(reader.read.return_value.reason, "missing_evidence")
                self.assertIsNone(fusion.try_read(rec, IMG, FRONT, None))
                reader.read.return_value = fusion.decide(cards, FRONT, 1)
                self.assertIsNotNone(fusion.try_read(rec, IMG, FRONT, 1))
                reader.read.return_value = replace(reader.read.return_value, np_support=1)
                self.assertIsNotNone(fusion.try_read(rec, IMG, FRONT, None))
            reader.read.return_value = fusion.decide(faces(), FRONT, 3)
            self.assertEqual(fusion.try_read(rec, IMG, FRONT, 3).action, "resync")
            reader.read.return_value = fusion.Hand(faces(), "resync", "multiple_np_badges")
            self.assertEqual(fusion.try_read(rec, IMG, FRONT, None).reason, "multiple_np_badges")

    def test_duplicate_slot_order_and_unknown(self):
        for slot in (1, 2):
            hand = fusion.decide(faces(), FRONT, slot)
            self.assertEqual(hand.action, "ready")
            self.assertEqual([c.slot for c in hand.cards], [slot, 3 - slot, 3, slot, slot])
        hand = fusion.decide(faces(), FRONT, None)
        self.assertEqual(hand.reason, "support_slot_unknown")
        self.assertEqual([c.slot for c in hand.cards], [None, None, 3, None, None])
        self.assertEqual([c.support for c in hand.cards], [True, False, False, True, True])

    def test_hidden_badge_never_becomes_own(self):
        cards = list(faces())
        cards[0] = replace(cards[0], support=None, badge_score=0.01)
        h = fusion.decide(cards, FRONT, 1)
        self.assertIsNone(h.cards[0].slot)
        self.assertEqual(h.action, "retry")
        self.assertEqual(fusion.decide(cards, FRONT, 1, 2).action, "defer")

    def test_bad_hint_invalidates_the_entire_hand(self):
        h = fusion.decide(faces(), FRONT, 3)
        self.assertEqual(h.action, "resync")
        self.assertFalse(any(c.slot for c in h.cards))

    def test_disabled_incomplete_roster_and_jp_fall_back(self):
        recognizer = Mock(regions=("CN",), root=ROOT)
        with patch.object(fusion, "configured_reader", return_value=None) as load:
            self.assertIsNone(fusion.try_read(recognizer, IMG, (None, *FRONT[1:]), None))
            self.assertIsNone(fusion.try_read(recognizer, IMG, ("../bad", *FRONT[1:]), None))
            self.assertIsNone(fusion.try_read(Mock(regions=("JP",)), IMG, FRONT, 1))
            self.assertIsNone(fusion.try_read(Mock(regions=("JP", "CN")), IMG, FRONT, 1))
            load.assert_not_called()
            self.assertIsNone(fusion.try_read(recognizer, IMG, FRONT, 1))
            load.assert_called_once_with(ROOT)

    def test_build_keeps_np_and_both_seal_detectors(self):
        cards = list(faces())
        cards[0] = replace(cards[0], servant=None, support=None, blocked=True)
        rec = Mock(regions=("CN",), root=ROOT)
        rec.detect_np.return_value = tuple(
            NS(ui_slot=i, authoritative=True, visual_present=False) for i in (1, 2, 3)
        )
        with (
            patch.object(perception.ComposedCardRecognizer, "for_context", return_value=rec),
            patch.object(fusion, "configured_reader") as load,
        ):
            load.return_value.read.return_value = fusion.decide(cards, FRONT, 1)
            state = perception.build(
                context(), IMG, frontline_servant_ids=FRONT, support_slot=1, enemy_slots=()
            )
        rec.detect_all.assert_not_called()
        rec.detect_np.assert_called_once_with(IMG, FRONT)
        self.assertEqual(state.np_cards, ())
        self.assertEqual([c.can_attack for c in state.cards], [False, False, True, True, True])
        self.assertEqual([c.owner_slot for c in state.cards], [None, 2, 3, 1, 1])
        self.assertIs(state.cards[1].owner_is_support, False)
        self.assertIs(state.cards[3].owner_is_support, True)
        self.assertEqual(state.cards[3].confidence.source, "card_fusion")
        self.assertEqual(state.cards[0].confidence.value, cards[0].icon_score)
        self.assertEqual(state.cards[0].owner_confidence.value, 0.0)
        self.assertTrue(state.cards_ready(0.50))

    def test_missing_assets_keeps_original_detect_all(self):
        rec = Mock(regions=("CN",), root=ROOT)
        rec.detect_all.return_value = ((), ())
        with (
            patch.object(perception.ComposedCardRecognizer, "for_context", return_value=rec),
            patch.object(fusion, "configured_reader") as load,
        ):
            load.return_value.read.return_value = fusion.Hand((), "defer", "missing_art")
            perception.build(
                context(), IMG, frontline_servant_ids=FRONT, support_slot=1, enemy_slots=()
            )
        rec.detect_all.assert_called_once_with(IMG, FRONT, support_slot=1)

    def test_runtime_rechecks_only_new_frames_and_stops_after_two(self):
        host = object.__new__(AutoBattleRuntime)
        host.ctx = Mock()
        host.controller = Mock()
        host.ctx.tasker.stopping = False
        host.ctx.run_task.return_value.status.succeeded = True
        fresh = IMG.copy()
        host.controller.post_screencap.return_value.wait.return_value.get.return_value = fresh
        pending = NS(scene=Scene.COMMAND_SELECTION, unknown_fields=("card_fusion:missing_evidence",))
        ready = NS(scene=Scene.COMMAND_SELECTION, unknown_fields=())
        with patch.object(perception, "build", return_value=ready) as build:
            img, result = host._confirm_fusion(IMG, pending, {"support_slot": 1})
            self.assertIs(result, ready)
            self.assertIs(img, fresh)
            self.assertIs(build.call_args.args[1], fresh)
            self.assertEqual(build.call_args.kwargs, {"support_slot": 1})
        with (
            patch.object(perception, "build", return_value=pending) as build,
            patch.object(fusion.mfaalog, "error"),
        ):
            with self.assertRaisesRegex(RuntimeError, "card_fusion:missing_evidence"):
                host._confirm_fusion(IMG, pending, {})
            self.assertEqual(build.call_count, 2)
        self.assertEqual(host.controller.post_screencap.call_count, 3)


if __name__ == "__main__":
    unittest.main()
