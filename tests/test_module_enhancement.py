"""Offline contracts for servant selection and craft essence enhancement."""
from dataclasses import replace
from pathlib import Path
import re
import subprocess
import sys
import unittest

from agent.modules.enhancement import expball, servant


ROOT = Path(__file__).resolve().parents[1]


class ServantRulesTests(unittest.TestCase):
    def test_current_servant_cannot_be_reselected_or_consume_giftbox_sale_settings(self):
        request = servant.ServantRequest.parse({"target_level": "80", "use_current_servant": True,
                                                "tidy_giftbox": True})
        self.assertTrue(request.needs_unauthorized_reselection)
        self.assertTrue(request.successful("dogfood_empty"))
        self.assertFalse(request.successful("giftbox_empty"))
        self.assertFalse(request.successful("stopped"))
        named = replace(request, servant_id="100100", use_current_servant=False)
        self.assertFalse(named.needs_unauthorized_reselection)
        self.assertTrue(named.successful("giftbox_empty"))
        attach = {"sell3": True, "sell5": True, "keep": 1}
        self.assertEqual(servant.giftbox_options(attach), {"sell3": False, "sell4": False, "sell5": False, "keep": 1})
        self.assertEqual(attach, {"sell3": True, "sell5": True, "keep": 1})

    def test_canonical_and_alternate_portraits_are_in_catalog_order(self):
        row = {"id": "505600", "aliases": ["505700"], "images": ["first.png"]}
        self.assertIs(servant.resolve_servant([row], "505700"), row)
        self.assertIsNone(servant.resolve_servant([row], ""))
        faces = list(servant.portrait_paths(row, "face"))
        self.assertEqual(faces[:2], ["face/first.png", "face/f_5056000.png"])
        self.assertEqual(faces[-1], "face/f_5057994d.png")
        self.assertFalse(servant.has_multiple_candidates([(30, 40, 50, 50), (50, 20, 50, 50)]))
        self.assertTrue(servant.has_multiple_candidates([(30, 40, 50, 50), (51, 40, 50, 50)]))

    def test_servant_and_expball_name_rules_keep_different_tolerances(self):
        row = {"id": "100100", "name": "Ａ·乙"}
        flexible, = servant.servant_name_patterns(row, olga_id=4000100)
        exact, = servant.exact_name_patterns(row)
        self.assertRegex("A乙", flexible)
        self.assertIsNone(re.search(flexible, "A乙丙"))
        self.assertIsNone(re.search(exact, "A乙"))
        self.assertRegex("Ａ·乙", exact)
        olga = servant.servant_name_patterns({"id": "4000100"}, olga_id=4000100)
        self.assertRegex("Ｕ－奥尔加玛丽", olga[0])
        self.assertRegex("オルガマリー", olga[1])

    def test_special_rarity_filters_and_level_read_budget(self):
        self.assertEqual(servant.selection_filters({"class": "shielder", "id": "800100"}), ("盾兵", "skip"))
        self.assertEqual(servant.selection_filters({"class": "avenger", "id": "1", "rarity": 0}),
                         ("复仇者", "zero"))
        self.assertEqual(servant.selection_filters({"class": "unknown"}), (None, None))
        watch = servant.LevelWatch(80, 2)
        self.assertEqual([watch.observe(value) for value in (None, 79, None, None)],
                         ["retry", "enhance", "retry", "failed"])
        self.assertEqual(servant.LevelWatch(80, 2).observe(80), "target_reached")


class ExpballRulesTests(unittest.TestCase):
    def test_legacy_import_without_site_packages_editor_or_device(self):
        code = """
import sys
sys.path.insert(0, sys.argv[1])
import expball_policy
from modules.enhancement import expball, servant
assert expball_policy.CardObservation is expball.CardObservation
assert expball_policy.ExpballConfig is expball.ExpballConfig
assert expball_policy.ExpballConfigError is expball.ExpballConfigError
assert not {'maa', 'battle_editor', 'cv2', 'numpy', 'mfaalog'} & sys.modules.keys()
"""
        subprocess.run([sys.executable, "-I", "-S", "-B", "-c", code, str(ROOT / "agent/custom")],
                       check=True, timeout=20)

    def test_exact_qp_boundary_and_batch_budget_are_independent(self):
        config = expball.ExpballConfig.parse({"max_material_batches": 2, "max_ce_qp": 120})
        before = expball.CeBudget()
        first = before.reserve(config, 60)
        self.assertEqual(first.stop_reason(config, 61), "ce_qp_limit")
        self.assertIsNone(first.stop_reason(config, 60))
        for cost in (True, 0, -1, 61):
            with self.subTest(cost=cost), self.assertRaises(expball.ExpballFailure):
                first.reserve(config, cost)
        final = first.reserve(config, 60)
        self.assertEqual(final.stop_reason(config), "ce_batch_limit")
        self.assertEqual(first, expball.CeBudget(1, 60))
        self.assertEqual(before, expball.CeBudget())

    def test_friend_draw_keeps_reserve_and_rejects_ambiguous_balances(self):
        config = expball.ExpballConfig.parse({"draw_fp": True, "friend_points_reserve": 500})
        self.assertEqual(expball.FriendDraw.plan(["2,500", "2500"], config).remaining, 500)
        self.assertIsNone(expball.FriendDraw.plan(["2,499"], config))
        for texts in ([], ["?"], ["2,500", "2,501"]):
            with self.subTest(texts=texts), self.assertRaises(expball.ExpballFailure):
                expball.FriendDraw.plan(texts, config)

    def test_base_protection_material_selection_and_progress_require_consistent_identity(self):
        config = expball.ExpballConfig.parse({})
        base = expball.CardObservation("11", 1, 1, 30, False, False)
        self.assertTrue(expball.base_allowed(base, config))
        self.assertFalse(expball.base_allowed(base, config, {"11"}))
        self.assertFalse(expball.base_allowed(replace(base, locked=True), config))
        self.assertEqual(expball.material_limit(base, True), 2)
        self.assertEqual(expball.material_limit(base, False), 20)
        other = replace(base, identity="12")
        self.assertFalse(expball.material_allowed(other, base, config))
        self.assertTrue(expball.material_allowed(other, replace(base, maximum=50), config))
        with self.assertRaises(expball.ExpballFailure):
            expball.level_progress(base, other)
        self.assertEqual(expball.level_progress(base, base), "check_exp")
        self.assertEqual(expball.level_progress(base, replace(base, maximum=40)), "grew")
        self.assertEqual(expball.level_progress(base, replace(base, current=2, maximum=20)), "regressed")
        with self.assertRaises(expball.ExpballFailure):
            expball.match_equip([{"name": "同·名"}, {"name": "同名"}], ["同名"], "底卡")
