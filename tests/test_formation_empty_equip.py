"""普通导入作业的空礼装槽、超限停止和后续补齐保护。"""
import tempfile
import unittest
from types import SimpleNamespace as NS
from unittest.mock import Mock, call, patch

import numpy as np

from formation_test_support import formation as f
from battle_editor.storage import BattleStorage
from battle_editor.validation import validate_battle
from bond_completion_action import CompleteBondFormation


def team(**third):
    return {"team": {"onFieldSvts": [
        {"svtId": 504600}, {"svtId": 704700, "supportType": "friend"},
        {"svtId": 2800900, **third}],
        "backupSvts": [{"svtId": sid} for sid in (505200, 3300200, 1100100)]},
        "actions": []}


class ExplicitEmptyEquipTests(unittest.TestCase):
    def setUp(self):
        a = self.action = f.AutoFormationFromChaldea()
        a.sx = a.sy = 1.
        a.auto_equip = True
        a._cn_copy_list = False
        a.context = NS(tasker=NS(stopping=False), run_task=Mock())
        a.controller = Mock()
        a.expected = a._build_expected(team(maaEmptyEquip=True))
        self.occupied = np.zeros((720, 1280, 3), dtype=np.uint8)
        self.occupied[436:516, 440:627] = (0, 190, 230)
        self.empty = self.occupied.copy()
        self.empty[436:516, 440:627] = 100
        self.empty[455:495, 530:540] = 140
        a._shot = Mock(return_value=self.occupied)

    def test_colored_background_requires_both_edges_of_empty_diamond(self):
        frame = self.empty.copy()
        slot = frame[436:516, 854:1041]
        slot[:] = (67, 80, 106)
        slot[:12] = (76, 85, 96)
        self.assertFalse(self.action._is_empty_equip_slot(frame, 4))
        for direction in (-1, 1):
            for y in range(50, 68):
                x = 95 + direction * round((68 - y) * .75)
                slot[y, x-1:x+2] = 145
            self.assertEqual(self.action._is_empty_equip_slot(frame, 4), direction == 1)

    def test_local_import_and_validation_preserve_empty_request(self):
        data = team(maaEmptyEquip=True)
        with tempfile.TemporaryDirectory() as tmp:
            store = BattleStorage(tmp)
            saved = store.save_battle("empty.json", data, create=True)
            loaded, _, _ = f.fetch_share_data(str(store.battle_dir / saved["name"]), allow_network=False)
            self.assertEqual(loaded, data)
            report = validate_battle(loaded)
            self.assertTrue(report["valid"], report)
            self.assertFalse(any(i["path"].endswith(".maaEmptyEquip") for i in report["issues"]))
            self.assertTrue(self.action._build_expected(loaded)[2]["empty_equip"])

    def test_conflicts_are_rejected_before_forming_team(self):
        for props in ({"equip1": {"id": 9401970}}, {"ceId": 9401970}, {"grandSvt": True},
                      {"supportType": "friend"}, {"maaEmptyEquip": "true"}, {"maaEmptyEquip": 1}):
            with self.subTest(props=props):
                data = team(**{"maaEmptyEquip": True, **props})
                report = validate_battle(data)
                self.assertIn("invalid_empty_equip", [i["code"] for i in report["issues"]])
                with self.assertRaises(ValueError):
                    self.action._build_expected(data)

    def test_legacy_omission_null_and_false_leave_existing_equipment(self):
        a = self.action
        a._unequip_relocatable_equip = Mock()
        for props in ({}, {"equip1": None}, {"equip1": {"id": None}}, {"maaEmptyEquip": False}):
            a.expected = a._build_expected(team(**props))
            self.assertTrue(a._matches_confirmation_layout(self.occupied, a.expected))
            self.assertTrue(a._replace_equips())
        a._unequip_relocatable_equip.assert_not_called()
        self.assertEqual(a._build_expected(team(equip1=None, ceId=9401970))[2]["equip_id"], 9401970)

    @patch.object(f.time, "sleep")
    def test_only_target_unequipped_and_single_empty_frame_is_not_enough(self, _sleep):
        a = self.action
        self.assertFalse(a._matches_confirmation_layout(self.occupied, a.expected))
        self.assertTrue(a._matches_confirmation_layout(self.empty, a.expected))
        a._enter_equip_select = Mock(return_value=True)
        a._in_formation_edit = Mock(return_value=True)
        a._run_pipeline = Mock(return_value=True)
        a.equip_list_view_prepared = True
        a._shot.side_effect = [self.occupied, self.occupied, self.empty, self.occupied,
                               self.empty, self.empty]
        self.assertTrue(a._replace_equips())
        self.assertEqual(a._shot.call_count, 6)
        a._enter_equip_select.assert_called_once_with(2)
        a._run_pipeline.assert_called_once_with("自动编队-卸下当前礼装")
        a._shot.side_effect = [self.empty, self.occupied]
        with self.assertRaisesRegex(ValueError, "empty_equip_unconfirmed"):
            a._verify_required_equips()

    @patch.object(f.time, "sleep")
    def test_already_empty_or_failed_unequip_never_retries_input(self, _sleep):
        a = self.action
        a._unequip_relocatable_equip = Mock(return_value="failed")
        a._shot.return_value = self.empty
        self.assertTrue(a._replace_equips())
        a._unequip_relocatable_equip.assert_not_called()
        a._shot.return_value = self.occupied
        self.assertFalse(a._replace_equips())
        a._unequip_relocatable_equip.assert_called_once_with(2)

    def test_bond_completion_cannot_refill_or_move_a_protected_empty_slot(self):
        a = CompleteBondFormation()
        a.sx = a.sy = 1.
        a.expected = self.action.expected
        a._grand_fixed_equips = Mock(return_value=[])
        a._unequip_slot = Mock()
        layout = [{"kind": "EMPTY"}, {"kind": "SUPPORT"}, {"kind": "LOCAL"}]
        self.assertIsNone(a._classify_current_equips(self.occupied, layout, report_errors=False)[0])
        self.assertEqual(a._classify_current_equips(self.empty, layout), ([], [], [], {}))
        self.assertEqual(a._last_classified_empty_protected_slots, {2})
        self.assertEqual(a._clear_unspecified_equips(layout, [], [], {}), ([], [], {}))
        a._unequip_slot.assert_not_called()

    def test_over_budget_blocks_save_and_lists_undeclared_slots(self):
        a = self.action
        a.expected = a._build_expected(team())
        a.context.run_recognition_direct = Mock(return_value=NS(
            all_results=[NS(text="124 / 117", score=.999)]))
        with self.assertRaisesRegex(ValueError, "formation_cost_exceeded.*124/117.*maaEmptyEquip"):
            a._run_pipeline("自动编队-编队决定")
        a.context.run_task.assert_not_called()
        a.controller.post_click.assert_not_called()

    @patch.object(f.time, "sleep")
    def test_rejection_after_decision_is_never_clicked(self, _sleep):
        a = self.action
        a.formation_confirm_marker = object()
        a._wait_for_template_match = Mock(return_value=(.95, (800, 610)))
        for cost in ("124/117", ""):
            a._formation_ocr_line = Mock(side_effect=["超过消耗上限", cost])
            with self.assertRaisesRegex(ValueError, "formation_cost_exceeded.*" + (cost or "读数未核实")):
                a._confirm_formation_change_if_present()
            a.controller.post_click.assert_not_called()

    def test_unreadable_red_cost_stops_but_legal_cost_can_save(self):
        a = self.action
        a._formation_ocr_line = Mock(return_value="")
        a._match_template = Mock(return_value=(.99, (1160, 660)))
        self.occupied[680:702, 920:950] = (0, 0, 245)
        with self.assertRaisesRegex(ValueError, "formation_cost_unconfirmed"):
            a._run_pipeline("自动编队-编队决定")
        a._shot.return_value = self.empty
        a._formation_ocr_line.return_value = "112/117"
        a.context.run_task.return_value = NS(status=NS(failed=False, succeeded=True))
        self.assertTrue(a._run_pipeline("自动编队-编队决定"))
        self.assertEqual(a.context.run_task.call_args_list, [call("自动编队-编队决定")])

    def test_other_page_with_red_buttons_and_digits_is_not_a_cost_warning(self):
        a = self.action
        a._match_template = Mock(return_value=(.59, (1160, 660)))
        a._formation_ocr_line = Mock(side_effect=["", "124/117"])
        self.occupied[680:702, 920:950] = (0, 0, 245)
        a._check_formation_cost(after_save=True)
        a._formation_ocr_line.assert_called_once_with(self.occupied, f.FORMATION_COST_ALERT_ROI)

    def test_read_only_equip_mode_refuses_to_save_an_occupied_slot(self):
        a = self.action
        a.auto_equip = False
        a._formation_ocr_line = Mock(return_value="112/117")
        with self.assertRaisesRegex(ValueError, "empty_equip_unconfirmed"):
            a._run_pipeline("自动编队-编队决定")
        a.context.run_task.assert_not_called()
