"""Portable NP detection checks. No controller or game data required."""

from pathlib import Path
import os
import sys
import tempfile
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "agent"), str(ROOT / "agent/custom")]
from battle.perception import np_fusion as fast, perception
from battle.perception.composed_card import ComposedCardDetection, ComposedCardRecognizer
from battle.core.enums import CardColor


class NpFusionTests(unittest.TestCase):
    def test_exact_score_agrees_with_opencv(self):
        rng = np.random.default_rng(42)
        for shape in [(96, 108, 3), (96, 108)]:
            a = rng.integers(0, 256, shape, dtype=np.uint8)
            b = cv2.addWeighted(a, 0.5, rng.integers(0, 256, shape, dtype=np.uint8), 0.5, 0)
            mask = rng.integers(0, 2, shape[:2], dtype=np.uint8) * 255
            orig = cv2.matchTemplate(a, b, cv2.TM_CCOEFF_NORMED, mask=mask.copy())[0, 0]
            self.assertAlmostEqual(fast._corr(a, b, mask), float(orig), places=5)
            self.assertLess(fast._corr(np.zeros_like(a), b, mask), 0)
            self.assertLess(fast._corr(a, b, np.zeros_like(mask)), 0)

    def test_default_and_explicit_settings_are_cn_only(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ):
            os.environ.pop("MAAFGO_JOB_NP", None)
            path = Path(folder) / "config/np_fusion.json"
            for region in ("JP", "auto", "CN"):
                self.assertEqual(ComposedCardRecognizer(folder, region=region).fast_np, region == "CN")
            self.assertFalse(path.parent.exists())
            path.parent.mkdir()
            for raw, expected in (("{}", True), ('{"enabled":true}', True), ('{"enabled":false}', False),
                                  ('{"enabled":1}', False), ('{"enabled":"false"}', False),
                                  ("null", False), ("[]", False), ("not valid JSON", False)):
                with self.subTest(raw=raw):
                    path.write_text(raw, encoding="utf-8-sig")
                    self.assertEqual(fast.enabled(Path(folder)), expected)
            with patch.object(Path, "read_text", side_effect=PermissionError):
                self.assertFalse(fast.enabled(Path(folder)))
            for override in ("1", "0"):
                path.write_text('{"enabled":false}' if override == "1" else '{"enabled":true}', encoding="utf8")
                os.environ["MAAFGO_JOB_NP"] = override
                for region in ("JP", "auto", "CN"):
                    self.assertEqual(ComposedCardRecognizer(folder, region=region).fast_np,
                                     region == "CN" and override == "1")

    def test_default_np_paths_use_the_same_full_size_pixels_for_wrapped_frames(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ):
            os.environ.pop("MAAFGO_JOB_NP", None)
            rec = ComposedCardRecognizer(folder, region="CN")
            frame = np.zeros((720, 1280, 3), np.uint8)
            for detect in (rec.detect_np, rec.detect_all):
                wrapped = NS(to_numpy=Mock(return_value=frame))
                with patch.object(fast, "detect", wraps=fast.detect) as read:
                    detect(wrapped, ("100100", "200100", "300100"))
                wrapped.to_numpy.assert_called_once_with()
                self.assertIs(read.call_args.args[0], frame)
                self.assertEqual(read.call_args.args[1].shape, (360, 640, 3))

    def test_blank_requires_complete_candidates_and_valid_roster(self):
        frame = np.zeros((720, 1280, 3), np.uint8)
        small = ComposedCardRecognizer._image(frame)
        banks = {"1": NS(complete=True), "2": NS(complete=False)}
        reader = NS(min_np_score=0.8, min_margin=0.07)

        def run(image, team):
            return fast.detect(image, small, team, banks, reader, ComposedCardDetection)

        self.assertEqual(run(frame, ("1", "2", None)), {})
        self.assertEqual(run(small, ("1", "2", "1")), {})
        out = run(frame, ("1", "2", "1"))
        self.assertEqual(set(out), {1, 3})
        self.assertTrue(all(c.authoritative and not c.visual_present for c in out.values()))

    def test_glow_or_background_cannot_authorize_an_np(self):
        for value in (75, 255):
            crop = np.full((150, 146, 3), value, np.uint8)
            result = fast._slot(crop, None, 0, NS(templates=()), 0.80, 0.07)
            self.assertFalse(result)
        noise = np.random.default_rng(10).integers(0, 256, (150, 146, 3), dtype=np.uint8)
        self.assertIsNone(fast._slot(noise, None, 0, NS(templates=()), 0.80, 0.07))

    def test_colours_need_distinct_evidence_and_correct_column(self):
        rng = np.random.default_rng(4)

        def template(color):
            pixels = rng.integers(50, 256, (124, 108, 3), dtype=np.uint8)
            return NS(color=color, pixels=pixels, mask=np.ones((124, 108), np.uint8), name=str(color))

        ts = [template(c) for c in (CardColor.ARTS, CardColor.BUSTER, CardColor.QUICK)]
        small = np.zeros((360, 640, 3), np.uint8)
        small[48:172, 268:376] = ts[0].pixels
        frame = cv2.resize(small, (1280, 720), interpolation=cv2.INTER_NEAREST)

        def read():
            return fast.detect(
                frame,
                small,
                ("1", "1", "2"),
                {"1": NS(complete=True, templates=ts), "2": NS(complete=False)},
                NS(min_np_score=0.8, min_margin=0.07),
                ComposedCardDetection,
            )

        result = read()
        self.assertEqual(result[2].owner_slot, 2)
        self.assertEqual(result[2].color, CardColor.ARTS)
        self.assertFalse(result[1].visual_present)
        ts[1].pixels = ts[0].pixels
        self.assertNotIn(2, read())

    def test_cross_only_vetoes_and_never_suppresses_original_block(self):
        frame = np.zeros((720, 1280, 3), np.uint8)
        self.assertFalse(fast.seal_mark(frame, 2))
        frame[190:229, 545:584, 2] = fast._cross()
        self.assertTrue(fast.seal_mark(frame, 2))
        self.assertFalse(fast.seal_mark(frame, 1))
        for stock, cross in ((True, False), (False, True), (False, False)):
            ctx = NS(run_recognition=Mock(return_value=NS(hit=stock)))
            owner = ComposedCardDetection(
                2,
                2,
                "1",
                CardColor.ARTS,
                0.90,
                0.25,
                visual_present=True,
                authoritative=True,
                np_cross=cross,
            )
            card = perception._detect_np(ctx, frame, 2, owner)
            self.assertEqual(card.available, not (stock or cross))
            ctx.run_recognition.assert_called_once()
        absent = ComposedCardDetection(2, authoritative=True, np_cross=True)
        self.assertIsNone(perception._detect_np(ctx, frame, 2, absent))

    def test_no_shortcut_for_unknown_roster_or_wrong_server(self):
        frame = np.zeros((720, 1280, 3), np.uint8)
        with patch.object(fast, "detect", side_effect=AssertionError("must not accelerate")):
            rec = ComposedCardRecognizer(ROOT, region="JP")
            self.assertEqual(len(rec.detect_np(frame, (None, None, None))), 3)


if __name__ == "__main__":
    unittest.main()
