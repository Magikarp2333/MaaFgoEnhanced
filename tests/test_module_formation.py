"""Offline formation planning and verification contracts. No Maa runtime or assets."""
from copy import deepcopy
from itertools import permutations
from pathlib import Path
import subprocess
import sys
import unittest

from agent.modules import formation as f

ROOT = Path(__file__).resolve().parents[1]


def local(sid):
    return {"kind": "LOCAL", "svt_id": sid}


def support(sid):
    return {"kind": "SUPPORT", "svt_id": sid}


def empty():
    return {"kind": "EMPTY", "svt_id": None}


def catalog(sid):
    return {"id": 11, "class": "rider"} if sid == 110 else None


class FormationTests(unittest.TestCase):
    def test_import_without_site_packages_in_both_layouts(self):
        for root, package in ((ROOT, "agent.modules"), (ROOT / "agent", "modules")):
            with self.subTest(package=package):
                script = f"""
import sys
sys.path.insert(0, sys.argv[1])
from {package} import formation
assert len(formation.build_expected({{"team": {{}}}}, lambda _: None)) == 6
assert not set(sys.modules).intersection(("maa", "cv2", "numpy", "formation_action", "battle_editor"))
"""
                subprocess.run([sys.executable, "-I", "-S", "-B", "-c", script, str(root)], check=True)

    def test_slot_offsets_aliases_copy_spec_and_legacy_equips(self):
        data = {"team": {
            "onFieldSvts": [
                {"svtId": 110, "ceId": "91", "ceLimitBreak": True, "lv": 80, "limitCount": 4,
                 "maaCopyFace": 3, "tdLv": 2, "skillLvs": [7, 8, 9]},
                {"supportType": "friend", "equip1": {"id": 92}},
            ],
            "backupSvts": [
                {"svtId": 22, "grandSvt": True, "maaVerifyGrand": True, "ceId": 10,
                 "equip1": {"id": 1}, "equip2": {"id": 2}, "equip3": {"id": 3}},
            ],
        }}
        original = deepcopy(data)
        slots = f.build_expected(data, catalog)
        self.assertEqual(data, original)
        self.assertEqual([s["slot"] for s in slots], list(range(6)))
        self.assertEqual([s["kind"] for s in slots], ["LOCAL", "SUPPORT", "EMPTY", "LOCAL", "EMPTY", "EMPTY"])
        self.assertEqual(slots[0]["svt_id"], 11)
        self.assertEqual((slots[0]["equip_id"], slots[0]["equip_limit_break"]), (91, True))
        self.assertEqual(slots[0]["copy_spec"], (80, 4, 3))
        self.assertEqual((slots[0]["copy_np"], slots[0]["copy_skills"]), (2, (7, 8, 9)))
        self.assertIsNone(slots[1]["svt_id"])
        self.assertTrue(f.matches(slots[1], support(11)))
        self.assertFalse(f.matches(slots[1], local(11)))
        self.assertEqual((slots[3]["equip_id"], slots[3]["verify_grand"]), (1, (1, 2, 3)))

    def test_invalid_slot_and_empty_equip_remain_distinct_errors(self):
        with self.assertRaisesRegex(f.FormationPlanError, "槽位4"):
            f.build_expected({"team": {"backupSvts": ["unknown"]}}, catalog)
        with self.assertRaisesRegex(ValueError, "空礼装槽") as err:
            f.build_expected({"team": {"onFieldSvts": [{"svtId": 1, "maaEmptyEquip": True, "ceId": 3}]}}, catalog)
        self.assertNotIsInstance(err.exception, f.FormationPlanError)

    def test_every_permutation_converges_without_moving_a_satisfied_member(self):
        expected = [local(1), local(1), support(1), local(2), local(3), local(4)]
        for row in permutations(expected):
            current = list(row)
            for _ in range(6):
                move = f.next_swap(expected, current)
                if move is None:
                    break
                source, target = move
                self.assertFalse(f.matches(expected[source], current[source]))
                self.assertFalse(f.matches(expected[target], current[target]))
                current[source], current[target] = current[target], current[source]
                self.assertTrue(f.matches(expected[target], current[target]))
            self.assertEqual(current, expected)

    def test_unconfigured_slots_release_candidates_and_duplicates_are_not_reused(self):
        expected = [local(1), local(1), local(2), empty(), empty(), empty()]
        current = [local(1), local(3), empty(), local(2), support(1), empty()]
        self.assertEqual(f.first_mismatch(expected, current), 1)
        self.assertEqual(f.next_swap(expected, current), (3, 2))
        current[2], current[3] = current[3], current[2]
        self.assertIsNone(f.next_swap(expected, current))
        self.assertEqual(f.local_coverage(expected, current), f.LocalCoverage(3, 1))
        self.assertFalse(f.local_coverage(expected, current).should_clear)
        self.assertTrue(f.local_coverage(expected[:2], current).should_clear)
        self.assertFalse(f.local_coverage([empty()] * 6, current).should_clear)
        with self.assertRaisesRegex(f.FormationPlanError, "还差1位"):
            f.validate_manual(expected, current, str)

    def test_support_substitution_is_proposed_only_for_allowed_slot(self):
        expected = [local(1), local(1), empty(), empty(), empty(), empty()]
        current = [empty(), support(1), local(1), empty(), empty(), empty()]
        decision = f.support_target(expected, current, 0, substitute=True, servant_name=str)
        self.assertEqual(decision.substitute_index, 1)
        self.assertEqual(expected[1], local(1))
        expected[1]["empty_equip"] = True
        with self.assertRaisesRegex(f.FormationPlanError, "空礼装槽"):
            f.support_target(expected, current, 0, substitute=True, servant_name=str)
        self.assertEqual(f.support_relocation(expected, current), (1, 2))
        with self.assertRaisesRegex(f.FormationPlanError, "无空位"):
            f.support_relocation([local(1)] * 6, current)

    def test_support_preconditions(self):
        expected = [support(1)] + [empty()] * 5
        current = [empty(), support(None)] + [empty()] * 4
        with self.assertRaises(f.FormationPlanError) as err:
            f.support_target(expected, current, 1, substitute=False, servant_name=str)
        self.assertEqual(err.exception.unknown_support, 1)
        current[1] = support(2)
        with self.assertRaisesRegex(f.FormationPlanError, "与方案不符"):
            f.support_target(expected, current, 1, substitute=False, servant_name=str)
        current[0] = support(1)
        with self.assertRaisesRegex(f.FormationPlanError, "均识别到助战"):
            f.support_target(expected, current, 1, substitute=False, servant_name=str)

    def test_verified_slots_use_actual_identities_only(self):
        layout = [
            dict(local(110), score=.98), dict(support(22), score=.99, identity_score=.81),
            {"kind": "OTHER"}, {"kind": "OTHER"}, {"kind": "OTHER", "hidden_servant": True}, empty(),
        ]
        expected = [local(99), support(33), local(22), empty(), empty(), empty()]
        slots = f.verified_slots(layout, expected, catalog)
        self.assertEqual([s.servant_id for s in slots], ["11", "22", None, None, None, None])
        self.assertEqual(slots[0].catalog_class, "rider")
        self.assertEqual(slots[1].identity_confidence.value, .81)
        self.assertEqual(slots[2].reason, "unspecified_identity_not_verified")
        self.assertEqual(slots[3].reason, "unconfigured_reserve")
        self.assertEqual(slots[4].reason, "unspecified_identity_not_verified")
        self.assertEqual(slots[5].status, "empty")
        self.assertEqual(f.merge_formation_frames([slots])[0].consistent_frames, 1)
        with self.assertRaises(ValueError):
            f.verified_slots(layout[:-1], expected, catalog)
        with self.assertRaises(ValueError):
            f.merge_formation_frames([slots[::-1]])

    def test_evidence_required_for_identity_and_class(self):
        ranked = [(.98, "1"), (.75, "2")]
        self.assertFalse(f.FormationCalibration().accepts_identity(ranked))
        settings = dict(verified=True, calibration_id="test", identity_threshold=.9, identity_margin=.2,
                        class_roi=[0, 0, 90, 60], class_threshold=.9, class_margin=.3)
        c = f.FormationCalibration.parse(settings)
        self.assertTrue(c.accepts_identity(ranked))
        self.assertFalse(c.accepts_identity(ranked[:1]))
        self.assertFalse(c.accepts_identity([(.98, "1"), (.95, "2")]))
        self.assertIsNone(c.read_class(ranked)[0])
        self.assertEqual(c.read_class([(.98, "rider"), (.55, "saber")])[0], "rider")
        with self.assertRaisesRegex(ValueError, "relative resource path"):
            f.FormationCalibration.parse(dict(settings, class_templates={"rider": ["../template.png"]}))
