"""用项目的礼装卡面与国服满破星样本复测单槽换装，无需连接设备。"""
import unittest
from unittest.mock import Mock, call, patch

import cv2
import numpy as np

from formation_test_support import ROOT, formation as f


class FastEquipChangeTests(unittest.TestCase):
    equip = dict(id="9408800", name="异星之神", filter_tag="达芬奇工坊", rarity=5)

    def setUp(self):
        self.enterContext(patch.object(f.time, "sleep"))
        a = self.a = f.AutoFormationFromChaldea()
        a.sx = a.sy = 1.
        a._cn_copy_list = a.farm_strict = True
        a.equip_list_view_prepared = False
        a.context = Mock()
        a.context.tasker.stopping = False
        a.controller = Mock()
        a._fail = Mock()
        a._snapshot_mlb = Mock(return_value=True)
        a._enter_equip_select = Mock(return_value=True)
        a._last_equip_entry_state = "select"
        a._run_pipeline = Mock(return_value=True)
        a._wait_for_template_match = Mock(return_value=(.99, (1100, 300)))
        a._wait_for = Mock(return_value=True)
        a._find_and_select_equip = Mock(return_value="selected")

        def marker(name):
            return cv2.imread(str(ROOT / "assets/resource/base/image" / name))

        a.edit_marker = marker("battle/编队决定.png")
        a.select_page_markers = [marker("整理礼物盒/图标缩放按钮大.png")]
        a.equip_confirm_marker = marker("EquipFaces/礼装决定.png")
        self.art = marker("EquipFaces/list/f_94088000.png")
        a.equip_list_templates = {9408800: ("f_94088000.png", self.art)}
        a.equip_team_templates = {9408800: ("f_94088000.png", marker("EquipFaces/team/f_94088000.png"))}
        self.page = np.zeros((720, 1280, 3), np.uint8)
        self.page[640:689, 10:60] = a.select_page_markers[0]
        self.page[414:470, 1048:1195] = self.art
        a._shot = Mock(return_value=self.page)
        self.team = np.zeros_like(self.page)
        self.team[436:522, 870:1022] = a.equip_team_templates[9408800][1]
        sample = cv2.imread(str(ROOT / "tests/fixtures/formation_class/Rider_Grand.png"))
        self.team[492:515, 1019:1039] = sample[492:515, 404:424]

    def test_unique_mlb_uses_two_list_frames_then_two_slot_frames(self):
        a = self.a
        a._shot.side_effect = [self.page, self.page.copy(), self.team, self.team.copy()]
        self.assertEqual(a._select_equip_for_slot(4, self.equip, True), "selected")
        a._snapshot_mlb.assert_called_once_with(9408800)
        self.assertTrue(a._wait_for_equip_replace_verify(4, 9408800)[0])
        self.assertFalse(hasattr(a, "_pending_mlb_check"))
        self.assertEqual(a._shot.call_count, 4)
        self.assertEqual(a.controller.post_click.call_args_list, [call(1121, 442), call(1100, 300)])
        a._run_pipeline.assert_not_called()
        a._find_and_select_equip.assert_not_called()

    def test_unique_snapshot_cannot_replace_live_mlb_or_card_proof(self):
        for y, x in ((slice(492, 515), slice(1019, 1039)), (slice(436, 522), slice(870, 1019))):
            with self.subTest(x=x):
                bad = self.team.copy()
                bad[y, x] = 0
                a = self.a
                a._shot.side_effect = [self.page, self.page.copy(), self.team, bad]
                self.assertEqual(a._select_equip_for_slot(4, self.equip, True), "selected")
                with patch.object(f.time, "monotonic", side_effect=[0, 1, 2, 50]):
                    self.assertFalse(a._wait_for_equip_replace_verify(4, 9408800)[0])
                self.assertFalse(hasattr(a, "_pending_mlb_check"))
                a._run_pipeline.assert_not_called()

    def test_unknown_mlb_requires_filter_before_visible_match(self):
        a = self.a
        a._snapshot_mlb.return_value = False
        a._shot.side_effect = [self.page, self.page.copy()]
        self.assertEqual(a._select_equip_for_slot(4, self.equip, True), "selected")
        a._run_pipeline.assert_called_once_with("自动编队-礼装筛选非满破")
        override = a.context.override_pipeline.call_args.args[0]
        self.assertEqual(override["自动编队-礼装筛选标签"]["next"], ["自动编队-礼装筛找满破"])
        self.assertFalse(a.equip_list_view_prepared)
        self.assertFalse(hasattr(a, "_pending_mlb_check"))
        a._find_and_select_equip.assert_not_called()

    def test_no_mlb_requested_can_use_first_page_without_login(self):
        a = self.a
        self.assertEqual(a._select_equip_for_slot(4, self.equip, False), "selected")
        a._run_pipeline.assert_not_called()
        a._snapshot_mlb.assert_not_called()
        self.assertFalse(hasattr(a, "_pending_mlb_check"))

    def test_pending_mlb_proof_cannot_be_replaced_or_moved_to_another_slot(self):
        a = self.a
        self.assertEqual(a._select_equip_for_slot(4, self.equip, True), "selected")
        self.assertEqual(a._select_equip_for_slot(3, self.equip, False), "failed")
        a._enter_equip_select.assert_called_once_with(4)
        self.assertFalse(a._wait_for_equip_replace_verify(3, 9408800)[0])
        self.assertEqual(a._shot.call_count, 2)

    def test_non_cn_layout_keeps_original_search(self):
        a = self.a
        a._cn_copy_list = False
        self.assertEqual(a._select_equip_for_slot(4, self.equip, True), "selected")
        self.assertEqual(a._run_pipeline.call_args_list,
                         [call("自动编队-礼装筛选非满破"), call("自动编队-准备礼装列表")])
        a._find_and_select_equip.assert_called_once_with(self.equip)
        a._snapshot_mlb.assert_not_called()
        a._shot.assert_not_called()

    def test_motion_obstruction_and_wrong_layout_fall_back_without_click(self):
        moved = self.page.copy()
        moved[414:470, 1048:1195] = 0
        moved[456:512, 1048:1195] = self.art
        covered = self.page.copy()
        covered[442:470, 1048:1195] = 30
        small = self.page.copy()
        small[640:689, 10:60] = 0
        for bad in (moved, covered, small):
            with self.subTest():
                a = self.a
                a._shot.side_effect = [self.page, bad, self.page, bad]
                self.assertEqual(a._select_equip_for_slot(4, self.equip, True), "selected")
                self.assertEqual(a._run_pipeline.call_args_list,
                                 [call("自动编队-礼装筛选非满破"), call("自动编队-准备礼装列表")])
                a._find_and_select_equip.assert_called_once_with(self.equip)
                a.controller.post_click.assert_not_called()
                a.equip_list_view_prepared = False
                a._run_pipeline.reset_mock()
                a._find_and_select_equip.reset_mock()

    def test_stop_or_missing_decision_never_retries_input(self):
        a = self.a
        a._wait_for_template_match.return_value = None
        self.assertEqual(a._select_equip_for_slot(4, self.equip, True), "failed")
        a.controller.post_click.assert_called_once_with(1121, 442)
        a._run_pipeline.assert_not_called()
        a.context.tasker.stopping = True
        self.assertEqual(a._select_equip_for_slot(4, self.equip, True), "failed")
        a.controller.post_click.assert_called_once_with(1121, 442)
        a._find_and_select_equip.assert_not_called()
