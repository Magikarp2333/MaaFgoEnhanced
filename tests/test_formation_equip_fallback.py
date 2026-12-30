"""礼装放宽满破条件后也要复核目标槽，未选中时恢复原来占用的礼装。"""
import unittest
from unittest.mock import Mock, call

from formation_test_support import formation


class EquipFallbackTests(unittest.TestCase):
    def setUp(self):
        a = self.action = formation.AutoFormationFromChaldea()
        a.farm_strict = False
        a.equip_missing_policy = "allow_non_limit_break"
        a.expected = [dict(kind="LOCAL", equip_status="ready", equip_id=1, equip_limit_break=True)]
        a._shot = Mock(return_value=object())
        a._fail = Mock(return_value=False)
        self.equip = {"id": 1, "name": "test"}
        a._get_equip_info = Mock(return_value=self.equip)
        a._equip_matches_slot_stable = Mock(return_value=(False, None))
        a._release_equip_held_in_other_slot = Mock(return_value=("released", 2))
        a._restore_relocated_equip = Mock(return_value=True)
        a._wait_for_equip_replace_verify = Mock(return_value=(True, .99))

    def test_fallback_still_requires_live_verification(self):
        a = self.action
        a._select_equip_for_slot = Mock(side_effect=["not_found", "selected"])
        a._wait_for_equip_replace_verify.return_value = (False, 0.)
        self.assertFalse(a._replace_equips())
        self.assertEqual(a._select_equip_for_slot.call_args_list,
                         [call(0, self.equip, True), call(0, self.equip, False)])
        a._wait_for_equip_replace_verify.assert_called_once_with(0, 1)
        a._restore_relocated_equip.assert_not_called()

    def test_unselected_equip_is_restored_once(self):
        a = self.action
        for outcome, accepted in (("failed", False), ("not_found", True), ("grand", True)):
            with self.subTest(outcome=outcome):
                a.expected[0].pop("grand_svt", None)
                a._restore_relocated_equip.reset_mock()
                a._select_equip_for_slot = Mock(side_effect=["not_found", outcome])
                self.assertEqual(a._replace_equips(), accepted)
                self.assertEqual(a._select_equip_for_slot.call_count, 2)
                a._restore_relocated_equip.assert_called_once_with(2, 0, self.equip)
                a._wait_for_equip_replace_verify.assert_not_called()
                self.assertEqual(bool(a.expected[0].get("grand_svt")), outcome == "grand")

    def test_failed_selection_never_relaxes_the_filter(self):
        a = self.action
        a._select_equip_for_slot = Mock(return_value="failed")
        self.assertFalse(a._replace_equips())
        a._select_equip_for_slot.assert_called_once_with(0, self.equip, True)
        a._restore_relocated_equip.assert_called_once_with(2, 0, self.equip)

    def test_restore_failure_stops_before_accepting_grand(self):
        a = self.action
        a._select_equip_for_slot = Mock(side_effect=["not_found", "grand"])
        a._restore_relocated_equip.return_value = False
        self.assertFalse(a._replace_equips())
        self.assertFalse(a.expected[0].get("grand_svt"))
