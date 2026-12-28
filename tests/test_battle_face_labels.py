"""普通卡副本缺图时只读卡色，不授予从者或宝具身份。"""
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "agent"), str(ROOT / "agent/custom")]

from battle.card_composer import CommandCardComposer
from battle.core.enums import CardColor
from battle.perception import card_ready, config, perception


def context(region="cn"):
    return NS(get_node_data=lambda _: {"attach": {"loaded_resource_package": region}},
              run_recognition=Mock(return_value=NS(hit=True, best_result=NS(text="力击", score=.98))))


def face(slot, color, *, height=88):
    frame = np.full((720, 1280, 3), 80, np.uint8)
    label = CommandCardComposer().face_label(color.name.lower(), "CN")
    width = 155 if color is CardColor.BUSTER else 158
    label = cv2.resize(label, (width, height))
    x = 128 + 256 * (slot - 1) - width // 2 + 4
    cv2.copyTo(label[:, :, :3], label[:, :, 3], frame[528:528+height, x:x+width])
    return frame


class LocalFaceLabelTests(unittest.TestCase):
    def test_full_label_reads_only_color_without_ocr(self):
        for slot, color in enumerate((CardColor.ARTS, CardColor.BUSTER, CardColor.QUICK,
                                      CardColor.BUSTER, CardColor.ARTS), 1):
            with self.subTest(slot=slot):
                ctx = context()
                card = perception._detect_card(ctx, face(slot, color), slot)
                ctx.run_recognition.assert_not_called()
                self.assertIs(card.color, color)
                self.assertEqual(card.confidence.source, "card_label")
                self.assertGreaterEqual(card.confidence.value, config.MIN_CARD_CONFIDENCE)
                self.assertLessEqual(card.confidence.value, 1)
                self.assertIsNone(card.owner_slot)
                self.assertIsNone(card.owner_servant_id)
                self.assertFalse(card.owner_confidence.value)

    def assert_ocr(self, image, region="cn"):
        ctx = context(region)
        card = perception._detect_card(ctx, image, 1)
        ctx.run_recognition.assert_called_once_with("战斗_卡1", image)
        self.assertIs(card.color, CardColor.BUSTER)
        self.assertEqual(card.confidence.source, "ocr")
        self.assertIsNone(card.owner_slot)

    def test_color_change_occlusion_or_animation_must_fall_back(self):
        frame = face(1, CardColor.ARTS)
        self.assert_ocr(cv2.cvtColor(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), cv2.COLOR_GRAY2BGR))
        self.assert_ocr(frame[:, :, ::-1].copy())
        self.assert_ocr((frame * .5).astype(np.uint8))
        self.assert_ocr(face(1, CardColor.ARTS, height=82))
        frame[546:574, :256] = 0
        self.assert_ocr(frame)

    def test_only_cn_720p_and_complete_unambiguous_pack(self):
        frame = face(1, CardColor.QUICK)
        for region in ("base", None):
            self.assert_ocr(frame, region)
        self.assert_ocr(frame[:719])
        self.assert_ocr(np.zeros_like(frame))
        labels = card_ready._cn_face_labels()
        with patch.object(card_ready, "_cn_face_labels", return_value=()):
            self.assert_ocr(frame)
        with patch.object(card_ready, "_cn_face_labels", return_value=(labels[0], labels[2], labels[2])):
            self.assert_ocr(frame)
