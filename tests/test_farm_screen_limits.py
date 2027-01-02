"""Read-only checks for the three unrelated AP and team COST counters."""
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np

from agent.modules.farm.screen_limits import (
    read_confirmation_limits, read_current_ap, read_formation_cost, read_home_level, read_limits, read_master_level,
)
from agent.utils.line_ocr import load_reader


ROOT = Path(__file__).resolve().parents[1]


class ScreenLimitTests(unittest.TestCase):
    def test_three_independent_values_and_spent_ap_overflow(self):
        self.assertEqual(read_limits({"lines": ["黑森林", "AP15", "风暴罐"]}), {"apCost": 15})
        self.assertEqual(read_limits(["ＡＰ 消耗：４０", "行动力 222／140", "总消耗 91/113"]),
                         {"apCost": 40, "apCurrent": 222, "apMax": 140, "costUsed": 91, "costMax": 113})
        self.assertEqual(read_limits(["消耗AP0", "AP 0/143", "Total COST 0/117"]),
                         {"apCost": 0, "apCurrent": 0, "apMax": 143, "costUsed": 0, "costMax": 117})

    def test_conflicts_suppress_only_the_affected_counter(self):
        self.assertEqual(read_limits(["AP40", "AP10", "总消耗 34/56", "COST 35/56", "AP 8/134"]),
                         {"apCurrent": 8, "apMax": 134})
        self.assertEqual(read_limits(["AP40", "消耗AP40", "AP 1/145", "行动力 1/146"]), {"apCost": 40})
        self.assertEqual(read_limits(["10/10/10", "91/113", "0/9", "COST 16+12", "COST 4/301",
                                      "AP消耗减半", "AP 40/0", "AP 000", "AP 15/60/90",
                                      "AP 10%", "行动力 10", "AP 1O", "COST 10", "剩余AP 2", None]), {})

    def test_ocr_boxes_must_be_near_the_correct_label(self):
        def word(text, x, y, w, score=.99):
            return dict(text=text, box=[x, y, w, 23], score=score)
        words = [word("总消耗", 957, 649, 63), word("91/113", 924, 676, 143),
                 word("行动力", 174, 663, 60), word("69/145", 237, 663, 77), word("0/9", 349, 664, 36),
                 SimpleNamespace(text="AP40", score=.98), word("AP10", 3, 5, 69, score=.6)]
        self.assertEqual(read_limits(words), {"apCost": 40, "apCurrent": 69, "apMax": 145,
                                              "costUsed": 91, "costMax": 113})
        self.assertEqual(read_limits([words[0], words[2], words[4], words[-1]]), {})

    def test_real_party_cost_crops_and_cn_header_alignment(self):
        reader = load_reader(str(ROOT))
        for path, expected in (("formation_class/Lancer_Grand.png", {"costUsed": 91, "costMax": 113}),
                               ("strengthening/jp_formation_start.png", {"costUsed": 113, "costMax": 117})):
            image = cv2.imdecode(np.fromfile(ROOT / "tests/fixtures" / path, np.uint8), cv2.IMREAD_COLOR)
            for size in ((1280, 720), (1920, 1080), (960, 540)):
                with self.subTest(path=path, size=size):
                    frame = cv2.resize(cv2.resize(image, size), (1280, 720))
                    self.assertEqual(read_formation_cost(reader, frame), expected)

    def test_reject_unrelated_headers_inconsistent_digits_or_weak_recognition(self):
        frame = np.zeros((720, 1280, 4), np.uint8)
        for label, first, second in (("生命", "91/113", "91/113"), ("总消耗", "91/113", "91/117"),
                                     ("总消耗", "9O/113", "9O/113"), ("TOTAL COST", "7/0", "7/0")):
            reader = Mock()
            reader.read.side_effect = [(label, 1), (first, .99), (second, 1)]
            self.assertEqual(read_formation_cost(reader, frame), {})
        reader = Mock()
        reader.read.side_effect = [("总消耗", .98), ("91/113", .89), ("91/113", .99)]
        self.assertEqual(read_formation_cost(reader, frame), {})
        self.assertEqual([c.args[0].shape for c in reader.read.call_args_list],
                         [(28, 128, 3), (37, 156, 3), (39, 150, 3)])
        reader.read.reset_mock()
        self.assertEqual(read_formation_cost(reader, frame[:, :500]), {})
        reader.read.assert_not_called()

    def test_current_ap_uses_existing_two_crop_guard_and_supplied_reader(self):
        reader = Mock()
        frame = np.zeros((720, 1280, 3), np.uint8)
        with patch("agent.modules.farm.storm_stock.load_reader", side_effect=AssertionError("already loaded")):
            for pair, expected in ((("行动力182/140", "182/140"), {"apCurrent": 182, "apMax": 140}),
                                   (("行动力182/140", "12/140"), {}), (("总消耗91/113", "91/113"), {})):
                reader.read.side_effect = [(v, .98) for v in pair]
                self.assertEqual(read_current_ap(reader, frame), expected)

    def test_ap_and_storm_pod_confirmation_only_uses_matching_labelled_fields(self):
        frame = np.zeros((720, 1280, 3), np.uint8)
        reader = Mock()
        reader.read.side_effect = [(s, .99) for s in ("AP 消耗：40", "40", "AP 当前：150/150", "150/150",
                                                      "风暴罐消耗：1", "1", "风暴罐持有：7", "7")]
        self.assertEqual(read_confirmation_limits(reader, frame), dict(apCost=40, apCurrent=150, apMax=150,
                                                                       podsCost=1, podsCurrent=7))
        reader.read.side_effect = [(s, .99) for s in ("AP 消耗：40", "4", "AP 当前：150/150", "150150",
                                                      "风暴罐消耗：1", "7", "风暴罐持有：7", "1")]
        self.assertEqual(read_confirmation_limits(reader, frame), {})
        reader.read.side_effect = [(s, .99) for s in ("", "", "行动力150/150", "150/150")]
        self.assertEqual(read_current_ap(reader, frame), {"apCurrent": 150, "apMax": 150})

    def test_home_requires_same_master_level_from_two_verified_terminal_frames(self):
        tour = SimpleNamespace(root=ROOT, s=Mock(), at_home=Mock())
        tour.s._frame.return_value = np.zeros((720, 1280, 3), np.uint8)
        with patch("agent.modules.farm.screen_limits.load_reader") as load:
            for scenes, second, expected in (((True, True), "158", 158), ((True, False), "158", None),
                                             ((True, True), "168", None)):
                tour.at_home.side_effect = scenes
                load.return_value.read.side_effect = [(v, 1) for level in ("158", second)
                                                       for v in ("等级" + level, level, "190")]
                self.assertEqual(read_home_level(tour), expected)

    def test_confirmation_does_not_guess_pods_from_low_confidence_label_or_stray_marks(self):
        frame = np.zeros((720, 1280, 3), np.uint8)
        reader = Mock()
        for label, digit, expected in ((("风暴罐持有：7", .96), "7", {"podsCurrent": 7}),
                                       (("风暴罐持有：7", .946), "7", {}),
                                       (("风暴罐持有：7", .99), "1", {})):
            reader.read.side_effect = [("AP 消耗：40", .98), (".40", .99), ("", 1), ("", 1),
                                       label, (digit, .99)]
            self.assertEqual(read_confirmation_limits(reader, frame), expected)

    def test_only_current_master_level_from_hud(self):
        frame = np.zeros((720, 1280, 3), np.uint8)
        reader = Mock()
        for line, level, maximum, result in (
                ("等级158", "158", "190", {"masterLevel": 158}), ("等级180", "180", "190", {"masterLevel": 180}),
                ("推荐等级90", "90", "190", {}), ("等级90", "90", "", {}), ("等级180", "190", "190", {}),
                ("等级180", "180", "140", {}), ("等级180/190", "180", "190", {})):
            reader.read.side_effect = [(s, .99) for s in (line, level, maximum)]
            self.assertEqual(read_master_level(reader, frame), result)
        self.assertEqual(read_master_level(reader, None), {})
        self.assertEqual(read_confirmation_limits(reader, frame[:500]), {})
