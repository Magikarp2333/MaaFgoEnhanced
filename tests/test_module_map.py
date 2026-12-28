"""Map matching and navigation limits without a device, framework or image library."""
from pathlib import Path
import subprocess
import sys
import unittest

from agent.modules.navigation import map as map_rules


class MapRulesTests(unittest.TestCase):
    def test_native_entry_imports_without_runtime_dependencies(self):
        script = """
import sys
sys.path.insert(0, sys.argv[1])
from modules.navigation import map
assert not {'maa', 'numpy', 'cv2', 'battle_editor', 'mfaalog'} & sys.modules.keys()
"""
        subprocess.run([sys.executable, "-I", "-S", "-B", "-c", script,
                        str(Path(__file__).resolve().parents[1] / "agent")], check=True, timeout=20)

    def test_unique_template_and_box_assignment_with_deterministic_ties(self):
        scores = [[.9, .9, .1], [.9, .5, .7], [.2, .8, .8]]
        self.assertEqual(map_rules.exclusive_matches(scores, .8), [(0, 0, .9), (2, 1, .8)])
        self.assertTrue(map_rules.paired(0, 0, 100, 30, 40, 12, 10, 10))
        self.assertFalse(map_rules.paired(0, 0, 100, 30, 40, 30, 10, 10))
        self.assertEqual(map_rules.iou((0, 1, 20, 15), (22, 1, 40, 15)), 0)

    def test_fresh_median_translation_and_no_stale_prediction(self):
        state = map_rules.NavigationState(2, 3, 3)
        coords = {"A": (10, 20), "B": (12, 13)}
        known = [("A", 80, 50, .9), ("B", 88, 46, .99)]
        unknown = [("C", 1000, 90, 1)]
        self.assertEqual(state.translation(known + unknown, coords, 2), ((62., 15.), 2))
        self.assertEqual(state.translation(unknown, coords, 2), (None, 0))
        self.assertFalse(state.empty_exhausted)
        self.assertEqual(state.translation([], coords, 2), (None, 0))
        self.assertTrue(state.empty_exhausted)
        state.translation(known, coords, 2)
        self.assertEqual(state.empty_count, 0)

    def test_sliding_and_wait_budgets_are_independent(self):
        state = map_rules.NavigationState(8, 2, 3)
        center = (640, 360)
        direction = state.direction(center, (643, 364), 5)
        self.assertEqual(map_rules.swipe_points(center, direction, 100, 1), ((700, 440), center))
        self.assertIsNone(state.direction(center, center, 0))
        self.assertEqual(state.last_dir, direction)
        self.assertTrue(state.retry_location())
        for distance in (100, 97, 94, 90, 89, 89):
            self.assertTrue(state.track_distance(distance))
        self.assertFalse(state.track_distance(86))
        self.assertFalse(state.retry_location())

    def test_wait_threshold_does_not_reset_after_a_successful_swipe(self):
        state = map_rules.NavigationState(3, 2, 2)
        self.assertTrue(state.retry_location())
        for distance in (150, 100, 50):
            self.assertTrue(state.track_distance(distance))
        self.assertFalse(state.retry_location())
        self.assertEqual(state.no_progress, 0)
