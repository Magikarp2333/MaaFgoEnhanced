"""编队决定后的等待只在连续确认返回队伍页时提前结束。"""
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, call, patch

import numpy as np

from formation_test_support import formation as f


class FastFormationSaveTests(unittest.TestCase):
    def setUp(self):
        self.elapsed = 0.
        self.enterContext(patch.object(f.time, "monotonic", lambda: self.elapsed))
        self.enterContext(patch.object(f.time, "sleep", self.advance))
        a = self.action = f.AutoFormationFromChaldea()
        a.sx = a.sy = 1.
        a.context = NS(tasker=NS(stopping=False), run_recognition=Mock(return_value=NS(hit=True)))
        a.controller = Mock()
        a._check_formation_cost = Mock()
        a._wait_for_template_match = Mock(wraps=a._wait_for_template_match)
        self.page = np.full((720, 1280, 3), 230, np.uint8)
        self.popup = self.page.copy()
        marker = np.random.default_rng(17).integers(0, 256, (20, 40, 3), np.uint8)
        self.popup[605:625, 804:844] = a.formation_confirm_marker = marker
        a._shot = Mock(return_value=self.page)

    def advance(self, seconds):
        self.elapsed += seconds

    def test_two_clear_frames_skip_timeout_not_cost_or_animation_guard(self):
        a = self.action
        a._confirm_formation_change_if_present()
        self.assertEqual(a._shot.call_count, 2)
        self.assertEqual(a.context.run_recognition.call_args_list,
                         [call("进本-队伍确认页可开始", self.page)] * 2)
        self.assertGreaterEqual(self.elapsed, f.FORMATION_CONFIRM_DELAY_SECONDS)
        self.assertLess(self.elapsed, f.FORMATION_CONFIRM_APPEAR_TIMEOUT_SECONDS)
        a._wait_for_template_match.assert_not_called()
        a._check_formation_cost.assert_called_once_with(after_save=True)
        a.controller.post_click.assert_not_called()

    def test_one_clear_frame_does_not_hide_late_popup(self):
        a = self.action
        a._shot.side_effect = [self.page, self.popup, self.popup, self.popup]
        a._confirm_formation_change_if_present()
        a._wait_for_template_match.assert_called_once()
        self.assertEqual(a._shot.call_count, 4)
        a.controller.post_click.assert_called_once_with(824, 615)
        self.assertEqual(a._check_formation_cost.call_args_list, [call(after_save=True)] * 2)

    def test_dimmed_page_or_unconfirmed_controls_still_wait_for_popup(self):
        a = self.action
        for brightness, hit in ((100, True), (230, False)):
            with self.subTest(brightness=brightness, hit=hit):
                self.elapsed = 0.
                self.page[:] = brightness
                a.context.run_recognition.return_value = NS(hit=hit)
                a._confirm_formation_change_if_present()
                self.assertGreaterEqual(self.elapsed,
                                        f.FORMATION_CONFIRM_DELAY_SECONDS + f.FORMATION_CONFIRM_APPEAR_TIMEOUT_SECONDS)
                a.controller.post_click.assert_not_called()

    def test_cost_rejection_still_stops_on_either_path(self):
        a = self.action
        a._check_formation_cost.side_effect = ValueError("formation_cost_exceeded")
        for frame in (self.page, self.popup):
            a._shot.return_value = frame
            with self.assertRaisesRegex(ValueError, "formation_cost_exceeded"):
                a._confirm_formation_change_if_present()
            a.controller.post_click.assert_not_called()
