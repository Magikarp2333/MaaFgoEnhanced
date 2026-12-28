"""Evidence-only checks. No device, OCR engine, screenshot or registered callback needed."""
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock

from agent.modules.events import finale, guards


class SettlementTests(unittest.TestCase):
    box = (1043, 611, 127, 58)

    def test_roi_and_numeric_evidence_both_required(self):
        self.assertEqual(guards.next_box(self.box, guards.ROI), self.box)
        for bad in ((930, 599, 1, True), (1043, 611, 230, 60), (919, 620, 62, 23)):
            with self.assertRaisesRegex(ValueError, "位置异常"):
                guards.next_box(bad, guards.ROI)
        held = {"value": 100, "confidence": .97, "reason": ""}
        earned = {"value": 30, "confidence": .94, "reason": ""}
        result = dict(qp=held, qpGain=earned)
        reading = guards.loot_reading(result, self.box, confirmed=.97, minimum=.94)
        self.assertEqual(reading, ((100, 30, self.box), .94))
        for bad in (dict(result, qp=dict(held, confidence=.96)), dict(result, qpGain=dict(earned, value=101)),
                    dict(result, qpGain=dict(earned, value=True)), None):
            with self.assertRaises(ValueError):
                guards.loot_reading(bad, self.box, confirmed=.97, minimum=.94)

    def test_recheck_only_for_one_weak_gain_and_same_location(self):
        sample = (12345, 234, self.box)

        def recheck(left, right, other=sample):
            return guards.recheck_index(sample, other, self.box, left, right, confirmed=.97)

        self.assertIsNone(recheck(.97, .99))
        self.assertEqual(recheck(.98, .96), 0)
        self.assertEqual(recheck(.96, .98), 1)
        with self.assertRaisesRegex(ValueError, "均未核实"):
            recheck(.94, .96)
        with self.assertRaisesRegex(ValueError, "位置不一致"):
            recheck(.94, .98, (12345, 235, self.box))
        with self.assertRaisesRegex(ValueError, "置信度不足"):
            guards.verify_extra(sample, sample, .969, confirmed=.97)
        with self.assertRaisesRegex(ValueError, "复核值"):
            guards.verify_extra(sample, (12344, 234, self.box), 1, confirmed=.97)

    def test_overflow_requires_both_switches_and_below_cap_cannot_repeat(self):
        self.assertTrue(guards.overflow_allowed({"raid_qp_guard": True, "raid_qp_overflow": True}))
        for malformed in ({"raid_qp_guard": 1, "raid_qp_overflow": True}, {"raid_qp_overflow": True},
                          {"raid_qp_guard": True, "raid_qp_overflow": "true"}):
            self.assertFalse(guards.overflow_allowed(malformed))
        with self.assertRaisesRegex(ValueError, "未递增"):
            guards.verify_balance(100, 100, limit=guards.LIMIT)
        guards.verify_balance(101, 100, limit=guards.LIMIT)
        guards.verify_balance(guards.LIMIT, guards.LIMIT, limit=guards.LIMIT)


class MerlinTests(unittest.TestCase):
    def test_requires_unique_verified_third_support(self):
        party = [NS(slot=i, status="identified", servant_id="500800", is_support=i == 3) for i in range(1, 7)]
        guards.verify_merlin_party(party)
        party[0].is_support = True
        with self.assertRaisesRegex(ValueError, "唯一助战"):
            guards.verify_merlin_party(party)

    def test_unknown_detail_stops_before_skill_checks(self):
        brightness, row = Mock(return_value=174), Mock()
        self.assertIsNone(guards.merlin_detail(lambda *args: .93, brightness, row))
        brightness.assert_not_called()
        self.assertIsNone(guards.merlin_detail(lambda *args: .99, brightness, row))
        row.assert_not_called()

    def test_all_skill_markers_use_same_shift_and_two_distinct_observations(self):
        scores = Mock(return_value=.99)
        value = guards.merlin_detail(scores, lambda: 180, lambda: (.96, 31, 30))
        self.assertEqual(value, (206, .96))
        self.assertEqual([args.args[-1] for args in scores.call_args_list[4:]], [18] * 4)
        self.assertIsNone(guards.stable_merlin(None, value))
        self.assertIsNone(guards.stable_merlin((203, .97), value))
        self.assertEqual(guards.stable_merlin((204, .97), value), .96)
        weak = guards.merlin_detail(lambda x, *rest: .89 if x == 847 else .99,
                                    lambda: 180, lambda: (.96, 31, 30))
        self.assertIs(weak, False)
        self.assertIsNone(guards.stable_merlin(weak, None))
        self.assertIs(guards.stable_merlin(weak, False), False)


class FinaleTests(unittest.TestCase):
    target = "Lostbelt-No.1"

    def test_fragments_and_invalid_suffixes(self):
        items = [NS(box=[79, 148, 20, 16], text="Ｎｏ.１"), NS(box=[12, 149, 66, 16], text="Lostbelt")]
        self.assertEqual(finale.merge_labels(items), [(self.target, (55, 156), "LostbeltＮｏ.１")])
        for raw in ("No.", "No.0", "No.10", "1"):
            self.assertNotEqual(finale.label_key(raw), self.target)
        self.assertIsNone(finale.local_roi((16, 70), 200, 66))

    def test_projection_requires_distinct_anchors_and_exactly_one_close_label(self):
        labels = [(f"Lostbelt-No.{i}", (x, 210), f"Lostbelt-No.{i}") for i, x in ((2, 100), (3, 300))]
        self.assertEqual(len(finale.projection_anchors(self.target, labels)), 2)
        self.assertIsNone(finale.projection_anchors(self.target, labels + labels))
        read_local = Mock()
        project = Mock(return_value=(600, 250))
        for matches, allowed in (([], False), ([(655, 285)], True), ([(656, 285)], False),
                                 ([(600, 250), (601, 251)], False)):
            read_local.return_value = [(self.target, point, self.target) for point in matches]
            result = finale.find_point(self.target, None, False, read=lambda _: labels,
                                       read_local=read_local, project=project)
            self.assertEqual(result is not None, allowed)
            read_local.assert_called_with((600, 250), 300, 88)

    def test_edge_hint_is_only_a_direction_until_ocr_confirms(self):
        read = Mock(side_effect=AssertionError("no global scan"))
        project = Mock(side_effect=AssertionError("no atlas fit"))
        local = Mock(return_value=[])

        def find(mode):
            return finale.find_point(self.target, mode, False, read=read, read_local=local, project=project)

        self.assertIsNone(find("bottom"))
        self.assertEqual(find("known"), {"box": [0, 0, 1, 1], "detail": "top"})
        local.assert_not_called()
        self.assertIsNone(find("read"))
        local.assert_called_once_with((884, 479), 200, 66)
