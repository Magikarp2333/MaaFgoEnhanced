"""CN weekly list, shared progress and guarded navigation. Synthetic OCR only."""
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, call, patch

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "agent"), str(ROOT / "agent/custom")]
from farm_route_action import LogTour, _weekly_bar_matches
from mission_solver.live import read_rows, shared_progress


GOALS = [
    dict(id="enemies", count=40, detailId=11, description="击败40个敌人(部分首领除外)"),
    dict(id="one", count=15, detailId=12, description="获得战利品「睿智的业火」「睿智的猛火」任意一种15个"),
    dict(id="two", count=30, detailId=12, description="获得战利品「睿智的业火」「睿智的猛火」任意一种30个"),
]
ALL = {g["id"] for g in GOALS}


def word(text, y, x=612):
    return dict(text=text, box=[x, y, 66, 22], score=.99)


class PanelReadings(unittest.TestCase):
    def test_two_rows_reward_column_narrator_and_late_counters(self):
        words = [word("0/7", 194, 870), word("击败40个敌人(部分首领", 259),
                 word("除外)", 281), word("22/40", 342), word("获得战利品「睿智的业火」", 416),
                 word("达成报酬", 420, 1117), word("帮助", 428, 105),
                 word("「睿智的猛火」任意一种15个", 438), word("2/15", 497)]
        direct = read_rows(GOALS, words, weekly_panel=True)
        self.assertEqual(direct, {"enemies": 18, "one": 13})
        self.assertEqual(shared_progress(GOALS, direct, ALL), {**direct, "two": 28})
        self.assertEqual(shared_progress(GOALS, direct, {"two"}), {"two": 28})

    def test_clipped_or_distant_counter_is_not_zero(self):
        words = [word("击败40个敌人", 259), word("/40", 342), word("40/40", 404)]
        self.assertEqual(read_rows(GOALS, words, weekly_panel=True), {})

    def test_completion_is_only_a_lower_bound_and_mismatches_stop(self):
        self.assertEqual(shared_progress(GOALS, {"one": 0}, ALL), {"one": 0})
        self.assertEqual(shared_progress(GOALS, {"two": 9}, ALL), {"one": 0, "two": 9})
        self.assertEqual(shared_progress(GOALS, {"two": 0}, ALL), {"one": 0, "two": 0})
        with self.assertRaisesRegex(ValueError, "冲突"):
            shared_progress(GOALS, {"one": 13, "two": 24}, ALL)

    def test_no_inference_by_text_or_missing_detail(self):
        for detail in (None, 0, "12", 13):
            goals = [*GOALS[:2], dict(GOALS[2], detailId=detail)]
            self.assertEqual(shared_progress(goals, {"one": 15}, ALL), {"one": 15})


class PanelNavigation(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("farm_route_action.time.sleep"))
        self.image = np.zeros((720, 1280, 3), np.uint8)
        self.image[120:158, 728:818] = (240, 189, 136)
        self.scanner = Mock()
        self.scanner._frame.return_value = self.image
        self.tour = LogTour(self.scanner, ROOT, "identify")
        self.tour.tap = Mock()

    def bar(self, cy, width):
        image = self.image.copy()
        image[cy-16:cy-7, 607:963] = (106, 106, 106)
        image[cy-16:cy-7, 607:607+width] = (84, 230, 112)
        return image

    def test_color_is_a_veto_only_and_short_fills_allow_padding(self):
        for n, d, width in [(0, 15, 0), (2, 15, 57), (4, 15, 103), (9, 15, 218),
                            (31, 40, 278), (40, 40, 356)]:
            self.assertTrue(_weekly_bar_matches(self.bar(412, width), 412, n, d))
        self.assertFalse(_weekly_bar_matches(self.bar(412, 45), 412, 31, 40))
        self.assertTrue(_weekly_bar_matches(self.image, 412, 31, 40))
        self.tour._filter = Mock(return_value="全部")
        self.scanner._frame.return_value = self.bar(569, 278)
        self.tour._retry_rows = {}
        with patch("farm_route_action._ocr_items", return_value=[word("击败40个敌人", 475), word("/40", 558)]):
            self.assertEqual(self.tour._page(GOALS, ALL), {})
        self.assertEqual(set(self.tour._retry_rows), {"enemies"})

    def test_covered_leading_digit_needs_two_new_clear_frames(self):
        obscured = self.bar(569, 278)
        obscured[510:650, :630] = (68, 61, 23)
        clear = self.bar(392, 278)
        wrong = [word("击败40个敌人", 475), word("1/40", 558, 625)]
        true = [word("击败40个敌人", 298), word("31/40", 381)]
        self.scanner._frame.side_effect = [obscured, obscured, clear, clear]
        self.tour._filter = Mock(return_value="全部")
        self.tour.guarded = self.tour.wait = self.tour._show_all = Mock()
        with patch("farm_route_action._ocr_items", side_effect=[wrong, wrong, true, true]):
            self.assertEqual(self.tour.weekly(GOALS, ["enemies"]), {"enemies": 9})
        self.scanner._move.assert_called_once_with(655, 520, 655, 362)
        self.assertEqual(self.scanner._frame.call_count, 4)

    def test_persistent_mismatch_never_infers_a_count_or_loops(self):
        self.tour._filter = Mock(return_value="全部")
        self.tour.guarded = self.tour.wait = self.tour._show_all = Mock()
        self.scanner._frame.return_value = self.bar(569, 278)
        wrong = [word("击败40个敌人", 475), word("1/40", 558, 625)]
        with patch("farm_route_action._ocr_items", return_value=wrong), self.assertRaisesRegex(ValueError, "未完整"):
            self.tour.weekly(GOALS, ["enemies"])
        self.assertEqual(self.scanner._move.call_args_list.count(call(655, 520, 655, 362)), 1)
        self.assertLessEqual(self.scanner._move.call_count, 3)

    def test_nonweekly_or_reward_button_cannot_authorize_filter(self):
        header = [word("周常", 130, 742), word("进行中", 201, 983), word("统一领取", 201, 1136)]
        with patch("farm_route_action._ocr_items", return_value=header):
            self.assertEqual(self.tour._filter(self.image), "进行中")
            self.assertIsNone(self.tour._filter(np.zeros_like(self.image)))
            header[1] = word("已达成", 201, 1136)
            self.assertIsNone(self.tour._filter(self.image))
            header[1] = word("全部", 201, 983)
            header.append(word("已达成", 201, 982))
            self.assertIsNone(self.tour._filter(self.image))
        self.tour.tap.assert_not_called()

    def test_only_verified_filter_transitions_and_never_claim(self):
        for states in (["进行中", "已达成", "全部"], ["已达成", "全部"], ["全部"]):
            self.tour.tap.reset_mock()
            self.tour._filter = Mock(side_effect=[s for s in states for _ in range(3)])
            self.tour._show_all()
            self.assertEqual(self.tour.tap.call_args_list, [call(1020, 212)] * (len(states)-1))

    def test_stale_filter_before_or_after_tap_stops(self):
        for labels, taps in [(["进行中", "进行中", "全部"], 0), (["进行中"]*5, 1)]:
            self.tour.tap.reset_mock()
            self.tour._filter = Mock(side_effect=labels)
            with self.assertRaisesRegex(ValueError, "状态已变化"):
                self.tour._show_all()
            self.assertEqual(self.tour.tap.call_count, taps)

    def simulate(self, frames):
        iterator = iter(frames)

        def read(*args):
            position, direct = next(iterator)
            self.tour._panel = np.array([position], dtype="int16")
            return direct

        self.tour.guarded = self.tour.wait = self.tour._show_all = Mock()
        self.tour._page = read
        return self.tour.weekly(GOALS)

    def test_two_frames_then_early_return_when_shared_progress_resolves_all(self):
        page = (0, {"enemies": 18, "one": 13})
        self.assertEqual(self.simulate([page, page]), {"enemies": 18, "one": 13, "two": 28})
        self.scanner._move.assert_not_called()

    def test_stalled_list_reverses_once_then_stops_without_inventing_progress(self):
        with self.assertRaisesRegex(ValueError, "未完整"):
            self.simulate([(0, {"one": 13})] * 6)
        self.assertEqual(self.scanner._move.call_args_list,
                         [call(655, 520, 655, 275), call(655, 275, 655, 520)])

    def test_frame_disagreement_blocks_shared_thresholds_and_scroll(self):
        with self.assertRaisesRegex(ValueError, "不一致"):
            self.simulate([(0, {"one": 13}), (0, {"one": 12})])
        self.scanner._move.assert_not_called()
