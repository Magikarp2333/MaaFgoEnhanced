"""CN Box import and OCR rules without an account, device or vision dependencies."""
from pathlib import Path
import subprocess
import sys
import unittest

from agent.modules.box import readings, tour


class BoxTourRulesTests(unittest.TestCase):
    def test_native_path_is_standard_library_only(self):
        code = """
import sys
sys.path.insert(0, sys.argv[1])
from modules.box import readings, tour
assert readings.skills('10/1/-', 3) == [10, 1, 0]
assert tour.scan_queue('import_levels', True) == ['levels']
assert not {'maa', 'cv2', 'numpy', 'battle_editor', 'box_vision'} & sys.modules.keys()
"""
        subprocess.run([sys.executable, "-I", "-S", "-B", "-c", code,
                        str(Path(__file__).resolve().parents[1] / "agent")], check=True, timeout=20)

    def test_batch_scope_has_no_implicit_details_or_retries(self):
        stats = tour.scan_queue("import_stats", True)
        self.assertEqual(stats, ["np_list", "atkFou", "hpFou"])
        self.assertEqual(tour.gap_stages(stats, True), tuple(stats))
        self.assertEqual(tour.scan_queue("full", False)[-4:],
                         ["retry:skills", "retry:append", "retry:equips", "details"])
        self.assertEqual(tour.step_fields("append", "import_append", True), ("append", False, ("appendLvs",)))
        self.assertEqual(tour.step_fields("retry:skills", "full", False), ("skills", True, None))

    def test_only_incomplete_unambiguous_instances_need_retry(self):
        base = {"servants": [{"id": 1}, {"id": 2, "copies": 2}, {"id": 3}],
                "equips": [{"id": 4}, {"id": 5}]}
        scan = {"1": {"lv": 1, "limitCount": 0}, "3": {"lv": 4}, "4": {"lv": 1, "limitBreak": False}}
        self.assertEqual(tour.missing_ids(base, scan, "levels"), {"3"})
        self.assertEqual(tour.missing_ids(base, scan, "equips"), {"5"})

    def test_resume_checks_status_and_scope(self):
        old = dict(mode="import_stats", status="interrupted", done=["np_list"])
        self.assertEqual(tour.resume("import_resume", old), ("import_stats", old))
        for bad in (None, dict(old, done=["levels"]), dict(old, status="partial"), dict(old, mode="resume")):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                tour.resume("import_resume", bad)

    def test_retired_steps_removed_and_partial_scan_repaired(self):
        old = dict(mode="full", status="running", done=["rank", "levels"], issues={"interlude": "x"})
        self.assertEqual(tour.resume("resume", old)[1], dict(old, done=["levels"], issues={}))
        mode, state = tour.resume("resume", dict(old, status="partial"))
        self.assertEqual((mode, state["done"], state["issues"]), ("repair", [], {}))


class BoxReadingTests(unittest.TestCase):
    def test_id_requires_two_readings_and_no_conflict(self):
        self.assertEqual(readings.agreed_code([None, "a", "a"]), "a")
        for codes in (["a", "b", "a"], ["a", None, None], ["a", "a"]):
            self.assertIsNone(readings.agreed_code(codes))

    def test_same_servant_portraits_do_not_count_as_competitors(self):
        self.assertTrue(readings.distinct_face([.8, .79, .6], [4, 4, 5], 0, range(3)))
        self.assertFalse(readings.distinct_face([.8, .79, .6], [4, 5, 5], 0, range(3)))
        self.assertFalse(readings.distinct_face([.54], [4], 0, [0]))

    def test_label_and_value_must_agree(self):
        self.assertEqual(readings.level("Ｌｖ．９０／９０"), {"lv": 90, "cap": 90})
        self.assertEqual(readings.level("101/101", 100), {})
        self.assertFalse(readings.shows_level(["羁绊等级顺序"]))
        self.assertIsNone(readings.skills("10/-/9", 3))
        self.assertEqual(readings.skills("-/1/-/2/-", 5), [0, 1, 0, 2, 0])
        self.assertIsNone(readings.np_card(["1/5", "宝具等级2"]))
        self.assertEqual(readings.mystic_level(["Lv.9", "10/10"]), {})
        self.assertEqual(readings.detail(["HP 1000/2000 ATK 20/1000", "HP 12000"]),
                         {"hpFou": 1000, "atkFou": 20})

    def test_duplicate_quest_is_ambiguous_and_clipped_row_is_skipped(self):
        row = {"row_box": (0, 0, 400, 100), "ocr": [
            {"box": (0, 1, 8, 5), "text": "discard", "score": .77},
            {"box": (8, 2, 8, 5), "text": "B", "score": .78},
            {"box": (0, 3, 8, 5), "text": "A", "score": .95}]}
        report = {"rows": [row, row, {"clipped": True}]}
        matches = readings.quest_rows(report, "rank", lambda y: True, None,
                                      lambda title, *args: (title, {"rank": 1}))
        self.assertEqual(matches, {"A B": {}})
