"""同名个体的自动编队、练度排序及安全停止。无设备输入。"""
from dataclasses import replace
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from formation_test_support import formation as formation
import bond_completion_action as completion
import bond_rotation_action as rotation
import servant_copy as selection
from modules.formation import copies

HIGH = copies.CopyInfo(65, 65, 4, 10, 11)
LOW = copies.CopyInfo(1, 25, 0, 10, 11)
LEFT, RIGHT = (363, 285), (551, 285)
ROWS = [(.991, RIGHT, "f_5044000.png"), (.977, LEFT, "f_5044003.png")]


class CopyPriorityTests(unittest.TestCase):
    def setUp(self):
        self.a = formation.AutoFormationFromChaldea()
        self.a.sx = self.a.sy = 1.
        self.a.context = Mock()
        self.a.context.tasker.stopping = False
        self.a._in_servant_select = Mock(return_value=True)
        self.frame = np.full((720, 1280, 3), 200, np.uint8)
        self.frame[410:425] = (80, 190, 220)
        self.a._shot = Mock(return_value=self.frame)
        self.ocr = {(1060, 0): "从者选择", (367, 204): "65/65", (555, 204): "1/25",
                    (80, 650): "取消"}
        self.a._formation_ocr_line = Mock(side_effect=lambda image, roi: self.ocr.get(roi[:2], ""))
        self.a._cn_copy_list = True
        self.a.context.run_recognition.return_value = NS(hit=True)
        self.enterContext(patch.object(formation.time, "sleep"))
        self.a._wait_for = Mock(return_value=True)
        self.a._fail = Mock(return_value=False)
        self.a._run_pipeline = Mock(return_value=True)
        self.a._wait_for_selected_servant_return = Mock(return_value=True)
        self.a.controller = Mock()
        self.a.face_dirs = []
        self.a._load_servant_templates = Mock(return_value=[("face", object())])
        self.a._find_servant_in_still_list = Mock(return_value=(*ROWS[0], .014))
        self.servant = dict(id=504400, name="陈宫", copy_slot=5)
        self.rank = self.enterContext(patch.object(formation, "_rank_servant_list_cards", return_value=ROWS))
        self.details = Mock()
        self.enterContext(patch.object(formation.mfaalog, "diagnostic"))

    def choose(self, infos, spec=None, **kwargs):
        # 已有的离线个体记录仍可用于纯数据排序，组队动作不调用详情读取。
        self.details.side_effect = infos
        rows = copies.candidates(ROWS, .88)
        point, info, _ = copies.choose(spec, lambda: rows, self.details, **kwargs)
        return point, info

    def test_default_and_explicit_low_level_ignore_portrait_confidence(self):
        self.assertEqual(self.choose([HIGH, LOW]), (LEFT, HIGH))
        self.assertEqual(self.choose([HIGH, LOW], (1, 0, None)), (RIGHT, LOW))
        self.assertEqual(self.choose([HIGH, LOW], (None, 0, None)), (RIGHT, LOW))
        with self.assertRaisesRegex(ValueError, "没有符合"):
            self.choose([HIGH, LOW], (60, None, None))
        self.a.controller.post_click.assert_not_called()

    def test_bond_room_is_separate_from_normal_combat(self):
        full = replace(HIGH, bond=11)
        low_full = replace(LOW, bond=11)
        self.assertEqual(self.choose([full, low_full], require_unmaxed=False), (LEFT, full))
        self.assertEqual(self.choose([full, low_full], (1, 0, None), require_unmaxed=False), (RIGHT, low_full))
        for first in (full, low_full):
            self.details.reset_mock()
            with self.assertRaisesRegex(copies.NoAvailableCopy, "共享羁绊已满"):
                self.choose([first], require_unmaxed=True)
            self.details.assert_called_once()
        for required in (True, False):
            with self.assertRaisesRegex(ValueError, "共享羁绊读数不一致"):
                self.choose([HIGH, low_full], require_unmaxed=required)
        self.a.controller.post_click.assert_not_called()
        self.assertTrue(rotation._RotationEdit.require_bond_room)
        self.assertFalse(self.a.require_bond_room)

    def test_np_and_skills_break_ties_only_from_confirmed_details(self):
        three = replace(HIGH, np_level=3, skills=(10, 10, 10))
        five = replace(HIGH, np_level=5, skills=(9, 9, 10))
        self.assertEqual(self.choose([HIGH, HIGH, three, five]), (RIGHT, five))
        one_np = replace(LOW, np_level=1)
        two_np = replace(LOW, np_level=2)
        self.assertEqual(self.choose([LOW, LOW, one_np, two_np]), (RIGHT, two_np))
        self.assertEqual(self.choose([HIGH, HIGH, three, five], skills=(10, 0, 0)), (LEFT, three))
        self.assertEqual(self.choose([HIGH, HIGH, replace(three, np_level=5), five])[0], LEFT)
        with self.assertRaisesRegex(ValueError, "并列"):
            self.choose([HIGH, HIGH, five, five])
        with self.assertRaisesRegex(ValueError, "未能确认"):
            self.choose([HIGH, HIGH, HIGH])
        with self.assertRaisesRegex(ValueError, "变化"):
            self.choose([HIGH, HIGH, replace(three, level=64)])

    def test_skill_or_np_floor_filters_before_the_final_choice(self):
        trained = replace(HIGH, np_level=5, skills=(10, 10, 10))
        weak = replace(HIGH, np_level=1, skills=(1, 1, 1))
        self.assertEqual(self.choose([HIGH, LOW, trained], skills=(10, 0, 0)), (LEFT, trained))
        other = replace(LOW, np_level=5, skills=(None, None, None))
        self.assertEqual(self.choose([HIGH, LOW, weak, other], np_level=5), (RIGHT, other))
        with self.assertRaisesRegex(ValueError, "没有满足"):
            self.choose([HIGH, LOW, weak], spec=(65, None, None), np_level=5)

    def test_replacement_uses_list_level_and_face_not_score(self):
        self.assertTrue(self.a._find_and_select_servant(self.servant))
        self.a.controller.post_click.assert_called_once_with(*LEFT)
        self.assertEqual(self.a._selected_copies[5], selection.SelectedCopy(65, 65, "f_5044003.png"))
        self.a.context.run_task.assert_not_called()

    def test_strict_single_candidate_requires_edit_page_skill_and_np_floors(self):
        a = self.a
        a.farm_strict = True
        self.rank.return_value = [ROWS[1]]
        a._find_servant_in_still_list.return_value = (*ROWS[1], .30)
        a.expected = a._build_expected({"team": {"backupSvts": [None, None, {
            "svtId": 504400, "lv": 65, "tdLv": 5, "skillLvs": [10, 0, 10]}]}})
        target = {**self.servant, "copy_spec": (65, None, None), "copy_np": 5, "copy_skills": (10, 0, 10)}
        layout = list(a.expected)
        layout[5] = dict(layout[5], template="f_5044003.png", score=.99)
        a._detect_slots = Mock(return_value=layout)
        left = formation.EQUIP_TEAM_ROIS[5][0]
        def read(image, roi):
            return {(520, 52): "65", (406, 92): "10/1/10", (406, 22): "5" if good else "1"}.get(
                roi[1:3], self.ocr.get(roi[:2], ""))
        a._formation_ocr_line.side_effect = read
        for good in (False, True):
            a.controller.post_click.reset_mock()
            self.assertTrue(a._find_and_select_servant(target))
            if good:
                a._verify_selected_copy(5)
                self.assertEqual(a._overview_members, {5: "f_5044003.png"})
            else:
                with self.assertRaisesRegex(ValueError, "宝具"):
                    a._verify_selected_copy(5)
                with self.assertRaisesRegex(ValueError, "未经编队页"):
                    a._verify_copy_layout(layout)
            a.controller.post_click.assert_called_once_with(*LEFT)
        self.assertIn((left + 141, 406, 22, 30), [c.args[1] for c in a._formation_ocr_line.call_args_list])
        a.context.run_task.assert_not_called()

    def test_strict_already_deployed_cannot_skip_required_training(self):
        a = self.a
        a.farm_strict = True
        a.expected = a._build_expected({"team": {"backupSvts": [None, None, {
            "svtId": 504400, "lv": 65, "tdLv": 5, "skillLvs": [10, 10, 10]}]}})
        a._init_scale = Mock(return_value=object())
        a._cn_copy_list = False
        with self.assertRaisesRegex(ValueError, "无法核实"):
            a._initial_formation()
        a._cn_copy_list = True
        layout = list(a.expected)
        layout[5] = dict(layout[5], template="f_5044003.png", score=.99)
        a._detect_slots_stable = a._detect_slots = Mock(return_value=layout)
        a._enter_servant_select = Mock()
        self.ocr[formation.EQUIP_TEAM_ROIS[5][0], 520] = "65"
        with self.assertRaisesRegex(ValueError, "技能"):
            a._replace_local_servants(indices=[5])
        a._enter_servant_select.assert_not_called()
        a.controller.post_click.assert_not_called()
        a.context.run_task.assert_not_called()

    def test_matching_unconstrained_member_does_not_open_list(self):
        data = {"team": {"backupSvts": [None, None, {"svtId": 504400, "skillLvs": [0, 0, 0]}]}}
        self.a.expected = self.a._build_expected(data)
        self.a._detect_slots_stable = Mock(return_value=self.a.expected)
        self.a._enter_servant_select = Mock()
        self.assertFalse(self.a._needs_copy_review(self.a.expected[5]))
        self.assertTrue(self.a._replace_local_servants())
        self.a._enter_servant_select.assert_not_called()
        self.details.assert_not_called()

    def test_only_explicit_constraints_or_targeted_anomalies_need_review(self):
        target = {"kind": "LOCAL", "svt_id": 504400, "copy_spec": (None, None, None)}
        for args in (dict(copy_spec=(1, None, None)), dict(copy_spec=(None, 0, None)),
                     dict(copy_spec=(65, 4, "f_5044003.png")), dict(copy_skills=(0, 10, 0)),
                     dict(copy_np=1)):
            with self.subTest(args=args):
                self.assertTrue(self.a._needs_copy_review({**target, **args}))
        self.a._suspect_ids = (504400,)
        self.assertTrue(self.a._needs_copy_review(target))
        for args in (dict(kind="SUPPORT"), dict(svt_id=100100), dict(grand_svt=True)):
            self.assertFalse(self.a._needs_copy_review({**target, **args}))
        self.a.require_bond_room = True
        self.assertFalse(self.a._needs_copy_review(target))
        self.a._release_run_images()
        self.assertEqual(self.a._suspect_ids, ())

    def test_one_deployed_skill_requirement_only_reads_that_position(self):
        a = self.a
        a.expected = a._build_expected({"team": {"onFieldSvts": [
            {"svtId": 100100}, {"svtId": 504400, "skillLvs": [10, 0, 0]}, {"svtId": 100600}]}})
        layout = list(a.expected)
        layout[1] = dict(layout[1], template="f_5044003.png", score=.99)
        a._detect_slots_stable = a._detect_slots = Mock(return_value=layout)
        a._enter_servant_select = Mock()
        left = formation.EQUIP_TEAM_ROIS[1][0]
        self.ocr.update({(left, 520): "65", (left+21, 406): "10/1/2"})
        self.assertTrue(a._replace_local_servants())
        self.assertEqual(a._overview_members, {1: "f_5044003.png"})
        a._enter_servant_select.assert_not_called()
        a.controller.post_click.assert_not_called()

    def test_suspect_member_only_checks_the_editor(self):
        a = self.a
        a._suspect_ids = (504400,)
        a.expected = a._build_expected({"team": {"backupSvts": [None, None, {"svtId": 504400}]}})
        layout = list(a.expected)
        layout[5] = dict(layout[5], template="f_5044003.png", score=.99)
        a._detect_slots_stable = a._detect_slots = Mock(return_value=layout)
        a._enter_servant_select = Mock()
        self.ocr[formation.EQUIP_TEAM_ROIS[5][0], 520] = "65"
        self.assertTrue(a._replace_local_servants(indices=[5]))
        a._enter_servant_select.assert_not_called()
        a.controller.post_click.assert_not_called()

    def test_explicit_copy_only_opens_list_when_wrong_level_or_face_is_proven(self):
        a = self.a
        a.expected = a._build_expected({"team": {"backupSvts": [None, None, {
            "svtId": 504400, "lv": 65, "maaCopyFace": "f_5044003.png"}]}})
        layout = list(a.expected)
        layout[5] = dict(layout[5], template="f_5044000.png", score=.99)
        a._detect_slots_stable = a._detect_slots = Mock(return_value=layout)
        a._enter_servant_select = Mock(return_value=False)
        with self.assertRaisesRegex(ValueError, "编队页"):
            a._replace_local_servants(indices=[5])
        a._enter_servant_select.assert_not_called()
        self.ocr[formation.EQUIP_TEAM_ROIS[5][0], 520] = "1"
        self.assertFalse(a._replace_local_servants(indices=[5]))
        a._enter_servant_select.assert_called_once_with(5)
        self.assertGreaterEqual(a._detect_slots.call_count, 2)

    def test_absent_moving_or_matching_unload_marker_cannot_authorize_a_tap(self):
        target = {**self.servant, "already_deployed": True}
        for markers in ({}, {(306, 334): "卸除"}, {(306, 334): "卸除", (494, 334): "卸下"}):
            with patch.dict(self.ocr, markers):
                self.assertFalse(self.a._find_and_select_servant(target))
        self.a.controller.post_click.assert_not_called()
        with patch.dict(self.ocr, {(494, 334): "卸除"}):
            self.assertTrue(self.a._find_and_select_servant(target))
        self.a.controller.post_click.assert_called_once_with(*LEFT)

    def test_completion_uses_the_same_read_only_list_choice(self):
        fill = completion.CompleteBondFormation()
        fill.sx = fill.sy = 1.
        fill.context, fill.controller = self.a.context, self.a.controller
        fill._run_pipeline = Mock(return_value=True)
        fill._wait_for = Mock(return_value=True)
        fill._shot, fill._formation_ocr_line = self.a._shot, self.a._formation_ocr_line
        fill._stable_servant_hits = Mock(return_value=({"504400": ROWS[0]}, self.frame))
        fill._fast_servant_hits = Mock(return_value={"504400": ROWS})
        self.assertEqual(fill._select_scanned_servant(self.servant, [self.servant]), "selected")
        fill.controller.post_click.assert_called_once_with(*LEFT)
        self.assertEqual(fill._pending_bond_copy, selection.SelectedCopy(65, 65, "f_5044003.png"))
        fill.context.run_task.assert_not_called()


if __name__ == "__main__":
    unittest.main()
