"""Offline selection from servant detail records and mystic-code match evidence."""
from dataclasses import replace
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from agent.modules.formation import copies, mystic


class CopyRulesTests(unittest.TestCase):
    def setUp(self):
        self.rows = [((20, 40), "f_1001000.png"), ((150, 40), "f_1001001.png")]
        self.high = copies.CopyInfo(90, 90, 4, 10, 11)
        self.low = copies.CopyInfo(20, 40, 1, 10, 11)

    def test_native_modules_load_without_device_or_vision_dependencies(self):
        program = """
import sys
sys.path.insert(0, sys.argv[1])
from modules.formation import copies, mystic
assert copies.parse_detail("10/40", 1, (4, 10)).level == 10
assert mystic.extract_mystic_code_id({"mysticCode": {"id": 20}}) == 20
assert not {'maa', 'mfaalog', 'cv2', 'numpy', 'battle_editor'} & sys.modules.keys()
"""
        subprocess.run([sys.executable, "-I", "-S", "-B", "-c", program,
                        str(Path(__file__).resolve().parents[1] / "agent")], check=True, timeout=20)

    def test_invalid_spec_stops_before_any_detail_and_moving_list_stops_after_first(self):
        page = Mock(return_value=self.rows)
        read = Mock(return_value=self.high)
        with self.assertRaisesRegex(ValueError, "头像"):
            copies.choose((None, None, "f_1001000.png"), page, read)
        page.assert_not_called()
        read.assert_not_called()
        page.side_effect = [self.rows, self.rows, self.rows[::-1]]
        with self.assertRaisesRegex(ValueError, "列表位置"):
            copies.choose(None, page, read)
        self.assertEqual(read.call_count, 1)

    def test_titles_and_shared_bond_must_be_consistent(self):
        self.assertEqual(copies.parse_detail("９０／９０", 4, (10, 11)), self.high)
        self.assertIsNone(copies.parse_detail("91/90", 4, (10, 11)))
        full = replace(self.high, bond_limit=10)
        with self.assertRaises(copies.NoAvailableCopy):
            copies.choose(None, lambda: self.rows, Mock(side_effect=[full]))
        with self.assertRaisesRegex(ValueError, "共享羁绊读数"):
            copies.choose(None, lambda: self.rows, Mock(side_effect=[full, self.low]), require_unmaxed=False)

    def test_prioritize_training_only_after_level_and_ascension_tie(self):
        trained = replace(self.high, np_level=4)
        read = Mock(side_effect=[self.high, self.low, trained])
        point, info, count = copies.choose(None, lambda: self.rows, read, np_level=3)
        self.assertEqual((point, info, count), (self.rows[0][0], trained, 2))
        self.assertEqual(read.call_count, 3)
        self.assertEqual(read.call_args.args[1], {"np"})
        equal = replace(trained, skills=(10, 10, 10))
        with self.assertRaisesRegex(ValueError, "并列"):
            copies.choose(None, lambda: self.rows, Mock(side_effect=[equal, equal]))

    def test_confirmed_fields_ignore_weak_ocr_and_reject_conflicting_updates(self):
        def word(text, x, y, score=1):
            return SimpleNamespace(text=text, box=(x, y, 60, 20), score=score)
        hits = [word("宝具等级", 750, 210), word("４／５", 910, 212),
                word("技能1", 530, 400), word("充能时间", 530, 430),
                word("技能等级10", 770, 400), word("技能等级9", 770, 400, .89)]
        observed = copies.training_fields(hits)
        self.assertEqual(observed, {"np": 4, "1": 10})
        confirmed = {}
        copies.merge_training(confirmed, (observed, {"1": 10}), {"1", "np"})
        self.assertEqual(confirmed, {"1": 10})
        with self.assertRaisesRegex(ValueError, "读数冲突"):
            copies.merge_training(confirmed, ({"1": 9}, {"1": 9}), {"1"})


class MysticRulesTests(unittest.TestCase):
    def test_id_priority_and_duplicate_render_sizes(self):
        request = {"team": {"mysticCode": {"mysticCodeId": 0}}, "mysticCode": {"id": 210}}
        self.assertIsNone(mystic.extract_mystic_code_id(request))
        request["team"]["mysticCode"]["mysticCodeId"] = True
        with self.assertRaises(ValueError):
            mystic.extract_mystic_code_id(request)
        self.assertEqual(mystic.icon_sizes(100, 100, 1, 1, (.379, .38), (38, 38)), {(38, 38): False})

    def test_primary_outranks_inner_and_coverage_requires_independent_recheck(self):
        best = mystic.IconMatch(.91, (40, 50), "primary")
        inner = mystic.IconMatch(.98, (40, 50), "inner", .89)
        area = mystic.IconMatch(.93, (40, 50), "area", area_resampled=True)
        covered = mystic.IconMatch(.99, (40, 50), "covered", .71, True)
        self.assertIs(mystic.select_match(best, inner, area, covered, threshold=.9), area)
        self.assertIs(mystic.select_match(replace(best, score=.89), inner, area, covered, threshold=.9), inner)
        self.assertIs(mystic.select_match(None, None, None, covered, threshold=.9), covered)
        self.assertFalse(mystic.confirmed_frame_match(covered, .95))
        self.assertTrue(mystic.confirmed_frame_match(replace(best, score=.95), .95))

    def test_two_consecutive_frames_required_after_weak_or_shifted_reading(self):
        watch = mystic.StableMatch(.9)
        first = mystic.IconMatch(.97, (20, 40), "A")
        second = replace(first, center=(27, 40))
        near = replace(first, center=(33, 46))
        for result in (first, second, replace(near, score=.89), second, None, second):
            self.assertIsNone(watch.observe(result))
        self.assertIs(watch.observe(near), near)
