"""Offline support configuration, row filtering, and refresh decisions."""
from dataclasses import fields, replace
from pathlib import Path
import subprocess
import sys
import unittest

from agent.modules.support import (
    CandidateChecks, SearchPolicy, SearchStep, SupportCriteria, matches_fen, parse_fen_text, support_tab, swipe_limit,
)


ROOT = Path(__file__).resolve().parents[1]


def any_servant():
    return {
        "class_name": "any", "class_all": "all", "礼装状态": "满破",
        "普通助战-礼装-满破": ["目标.png", " 目标.png "],
        "star_map_level": "58", "grand_star_map_level": "旧配置",
    }


class SupportModuleTests(unittest.TestCase):
    def test_isolated_import_in_agent_and_package_layouts(self):
        code = """
import importlib, sys
sys.path.insert(0, sys.argv[1])
original = sys.path.copy()
support = importlib.import_module(sys.argv[2])
assert support.support_tab({}, "剑士", "def") == "剑士"
assert sys.path == original
for name in sys.modules:
    assert not set(name.split(".")).intersection({
        "maa", "numpy", "cv2", "onnxruntime", "custom", "battle_editor", "runtime", "chaldea",
    }), name
"""
        for path, package in [(ROOT, "agent.modules.support"), (ROOT / "agent", "modules.support")]:
            with self.subTest(package=package):
                result = subprocess.run([sys.executable, "-I", "-S", "-B", "-X", "utf8", "-c",
                                         code, str(path), package], capture_output=True, timeout=20)
                self.assertEqual(result.returncode, 0, result.stderr.decode("utf8", errors="replace"))

    def test_any_servant_keeps_active_star_map_and_skips_old_grand_values(self):
        request = SupportCriteria.custom(any_servant())
        self.assertTrue(request.skip_servant)
        self.assertEqual(request.fen_expect, (58, None))
        self.assertEqual(request.equips[0].choices, [("目标.png", "满破")])
        self.assertIsNone(support_tab({"search_all_support_slots": True}, "any", "all"))
        self.assertEqual(support_tab({"search_all_support_slots": True}, "剑士", "all"), "MIX")
        self.assertEqual(support_tab({}, "剑士", "all"), "ALL")
        self.assertTrue(matches_fen(parse_fen_text("10+58/+16"), 58, 16))
        self.assertFalse(matches_fen(parse_fen_text("+58"), 58, 16))
        with self.assertRaisesRegex(ValueError, "冠位星图等级"):
            SupportCriteria.custom(any_servant(), "grand")

    def test_same_name_equips_keep_distinct_ids_and_slot_specific_status(self):
        common = {"support_type": "grand", "class_name": "any", "servant_id": "", "ce_bond": "any",
                  "active": [0] * 3, "passive": [0] * 5, "level": 0, "np_level": 0}
        first = {"slot": 1, "name": "同名.png", "status": "满破", "id": 111}
        second = {"slot": 2, "name": "同名.png", "status": "非满破", "id": 222}
        request = SupportCriteria.from_chaldea({
            **common, "swap_ce": True,
            "ce_groups": [{"slot": 1, "candidates": [first]}, {"slot": 2, "candidates": [second]}],
        })
        self.assertEqual(request.ce_ids, {"support-ce:111": 111, "support-ce:222": 222})
        self.assertTrue(request.swap_ce)
        self.assertEqual([(cell.slot, cell.choices) for cell in request.equips],
                         [(1, [("support-ce:111", "满破")]), (2, [("support-ce:222", "非满破")])])
        legacy = SupportCriteria.from_chaldea({**common, "ce_specs": [second]})
        self.assertEqual(legacy.equips[0].slot, 2)
        self.assertEqual(legacy.ce_ids, {"同名.png": 222})

    def test_expensive_probes_only_run_for_surviving_candidates(self):
        calls = []

        def check(name):
            def read(x, y):
                calls.append((name, x, y))
                return name != "equips"
            return read

        checks = CandidateChecks(**{field.name: check(field.name) for field in fields(CandidateChecks)})
        request = SupportCriteria.custom(any_servant())
        self.assertEqual(checks.rejection(request, 9, 20), "礼装未通过")
        self.assertEqual(calls, [("friend_and_tags", 9, 20), ("equips", 9, 20)])
        calls.clear()
        specific = replace(request, class_name="剑士", level=90, np_level=1, support_type="grand")
        self.assertIsNone(replace(checks, equips=lambda x, y: True).rejection(specific, 3, 12))
        self.assertEqual([name for name, _, _ in calls], ["servant", "friend_and_tags", "bond", "level", "star_map", "np"])

    def test_rejected_template_checks_skip_level_and_star_ocr(self):
        request = replace(SupportCriteria.custom(any_servant()), class_name="剑士", level=100, support_type="grand")
        checks = {field.name: lambda x, y: True for field in fields(CandidateChecks)}
        checks["level"] = checks["star_map"] = lambda x, y: self.fail("不应读取淘汰行的数值")
        for rejection in ("friend_and_tags", "equips", "bond"):
            with self.subTest(rejection=rejection):
                probes = CandidateChecks(**{**checks, rejection: lambda x, y: False})
                self.assertIsNotNone(probes.rejection(request, 9, 20))
        checks["level"] = lambda x, y: False
        self.assertEqual(CandidateChecks(**checks).rejection(request, 9, 20), "等级未通过")

    def test_refresh_budget_only_applies_at_end_of_round_or_confirmed_normal_page(self):
        defaults = SearchPolicy.from_options({})
        self.assertEqual((defaults.max_swipes, defaults.refresh_limit), (15, 5))
        for options, expected in [({}, SearchStep.REFRESH), ({"fallback_after_refresh": True}, SearchStep.FALLBACK),
                                  ({"farm_strict": True}, SearchStep.STOP)]:
            with self.subTest(options=options):
                policy = SearchPolicy.from_options(options, "chaldea", max_swipes=2, refresh_limit=5)
                self.assertIs(policy.after_miss(swipes=1, refreshes=5, normal_only=False), SearchStep.SWIPE)
                self.assertIs(policy.after_miss(swipes=2, refreshes=4, normal_only=False), SearchStep.REFRESH)
                self.assertIs(policy.after_miss(swipes=2, refreshes=5, normal_only=False), expected)
                self.assertIs(policy.after_miss(swipes=0, refreshes=5, normal_only=True), expected)
                self.assertEqual(policy.requires_session, bool(options))

    def test_strict_and_cn_friend_modes_cannot_request_random_support(self):
        for key in ("farm_strict", "cn_grand_friend_only"):
            with self.subTest(key=key):
                policy = SearchPolicy.from_options({key: True}, "chaldea", max_swipes=15, refresh_limit=5)
                self.assertFalse(policy.allow_npc_scan)
                with self.assertRaises(ValueError):
                    SearchPolicy.from_options({key: True, "fallback_after_refresh": True}, "chaldea",
                                              max_swipes=15, refresh_limit=5)
        for value in (True, 0, 81, "15"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                swipe_limit({"max_swipes_before_refresh": value})
