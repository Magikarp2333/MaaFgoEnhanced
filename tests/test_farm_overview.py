"""已配好的国服队伍只读复用，局部变更只检查受影响的槽位。"""
from copy import deepcopy
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, call, patch

import numpy as np

from formation_test_support import formation as f
from battle.perception.formation_training import level_proves_ascension
from battle_editor.farm.laplace import PublicData
from test_farm_grand_formation import job


LIMITS = [dict(limitCount=i, lvMax=50 + 10*i) for i in range(5)]


class FarmOverviewTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(f.time, "sleep"))
        self.public = self.enterContext(patch.object(PublicData, "get", return_value={"limits": LIMITS}))
        self.data = job()
        self.enterContext(patch.object(f, "fetch_share_data", return_value=(self.data, None, None)))
        self.frame = np.full((720, 1280, 3), 200, np.uint8)
        self.frame[410:425] = (80, 190, 220)
        self.attach = dict(farm_strict=True, farm_grand=True, chaldea_import_source="test")
        self.ctx = Mock()
        self.ctx.tasker.stopping = False
        self.ctx.get_node_data.return_value = {"attach": self.attach}
        self.ctx.run_recognition.return_value = NS(hit=True)
        a = self.a = f.AutoFormationFromChaldea()
        a.farm_strict = a.farm_grand = a.auto_equip = a._cn_copy_list = True
        a.sx = a.sy = 1.
        a.use_support_substitution = a.trial_grand_slot_repair_enabled = False
        a.context = self.ctx
        a.expected = a._build_expected(self.data)
        a.expected[0]["farm_grand"] = self.data["_maaFarm"]["grand"]
        a.expected[0]["equip_status"] = "ready"
        self.layout = [dict(kind=t["kind"], svt_id=t["svt_id"], score=.97, template=str(i))
                       for i, t in enumerate(a.expected)]
        a._shot = Mock(return_value=self.frame)
        a._detect_slots = Mock(return_value=self.layout)
        a._detect_slots_stable = Mock(return_value=self.layout)
        a._is_empty_equip_slot = Mock(return_value=True)
        a._formation_ocr_line = Mock(side_effect=self.read)
        a._open_initial_configuration = Mock(return_value="edit")
        a._verify_farm_grand_popup = Mock()
        a._formation_page_state = Mock(return_value="confirm")
        a._publish_verified_layout = Mock()
        a._ensure_mystic_code = Mock(return_value=True)
        a._enter_servant_select = Mock(return_value=False)
        a._unequip_relocatable_equip = Mock(return_value="failed")
        a._run_pipeline = Mock(side_effect=lambda name: name in ("自动编队-打开配置", "自动编队-关闭冠位礼装弹窗"))
        a._begin_verified_formation_update = a._discard_unpublished_formation = Mock()
        a._init_paths = a._load_equip_database = Mock()
        a._prepare_target_templates = Mock(side_effect=lambda: a.expected[0].update(equip_status="ready"))
        a._wait_initial_load = Mock(return_value=True)
        a._initial_formation = Mock(return_value=(self.layout, None))
        self.enterContext(patch.object(f.mfaalog, "error"))

    @staticmethod
    def read(image, roi):
        return {(406, 102): "10/10/10", (406, 22): "2", (520, 52): "100",
                (650, 120): "取消"}.get(roi[1:3], "")

    def run_action(self):
        return self.a.run(self.ctx, NS(node_name="test")).success

    def test_grand_only_reads_popup_once_and_returns_without_saving(self):
        self.assertTrue(self.run_action())
        a = self.a
        a._verify_farm_grand_popup.assert_called_once_with(0, a.expected[0], overview=self.layout)
        self.ctx.tasker.controller.post_click.assert_called_once_with(140, 677)
        a._run_pipeline.assert_called_once_with("自动编队-打开配置")
        a._enter_servant_select.assert_not_called()
        a._unequip_relocatable_equip.assert_not_called()
        a._ensure_mystic_code.assert_called_once()
        a._publish_verified_layout.assert_called_once_with(self.layout)
        self.assertFalse(hasattr(a, "_overview_members"))

    def test_grand_review_reuses_only_consecutive_frames_between_clicks(self):
        a = self.a
        del a._initial_formation, a._detect_slots_stable, a._verify_farm_grand_popup
        # 总览 2、编辑 2、弹窗 4（含关闭前再确认）、返回编辑 2、取消前 1、返回队伍 2。
        frames = [self.frame.copy() for _ in range(13)]
        a._shot.side_effect = frames
        a._init_scale = a._shot
        a._formation_page_state.side_effect = ["edit", "edit", "confirm", "confirm"]
        a._in_formation_edit = Mock(side_effect=lambda: a._shot() is not None)

        def entry_state(image=None):
            image = a._shot() if image is None else image
            return "grand" if any(image is frame for frame in frames[4:8]) else None

        a._equip_entry_state = Mock(side_effect=entry_state)
        a._verify_farm_grand_frame = Mock()
        self.assertTrue(self.run_action())
        self.assertEqual(a._shot.call_count, 13)
        self.assertEqual(a._detect_slots.call_count, 5)
        self.assertEqual([id(c.args[0]) for c in a._verify_farm_grand_frame.call_args_list],
                         [id(frames[5]), id(frames[6])])
        self.assertIs(a._ensure_mystic_code.call_args.kwargs["confirmed_frame"], frames[-1])
        self.assertEqual(a._run_pipeline.call_args_list, [
            call("自动编队-打开配置"), call("自动编队-关闭冠位礼装弹窗")])
        self.assertEqual(self.ctx.tasker.controller.post_click.call_args_list,
                         [call(*a._equip_slot_center(0)), call(140, 677)])

    def test_changed_edit_frame_or_existing_popup_blocks_owner_click(self):
        a = self.a
        del a._verify_farm_grand_popup
        a._formation_page_state.return_value = "edit"
        altered = deepcopy(self.layout)
        altered[3]["template"] = "other"
        for change in ("face", "popup"):
            with self.subTest(change=change):
                a._detect_slots.side_effect = [self.layout, self.layout, self.layout, altered]
                a._equip_entry_state = Mock(side_effect=[None, "grand" if change == "popup" else None])
                self.assertFalse(self.run_action())
                self.assertEqual(a._equip_entry_state.call_count, 2)
                self.ctx.tasker.controller.post_click.assert_not_called()
                a._publish_verified_layout.assert_not_called()

    def test_unspecified_reserve_must_still_match_overview(self):
        self.a.expected[5] = dict(kind="EMPTY", svt_id=None)
        self.a._overview_members = {0: "0"}
        altered = deepcopy(self.layout)
        altered[5]["svt_id"] = 1
        self.assertIsNone(self.a._first_mismatch(altered))
        self.assertFalse(self.a._same_grand_layout(self.layout, altered))

    def test_ordinary_match_stays_on_confirmation(self):
        self.attach["farm_grand"] = False
        self.data["_maaFarm"] = {"region": "CN"}
        self.data["team"]["onFieldSvts"][0] = dict(svtId=304800, lv=100, limitCount=4,
                                                    tdLv=2, skillLvs=[10]*3)
        self.assertTrue(self.run_action())
        self.a._open_initial_configuration.assert_not_called()
        self.ctx.tasker.controller.post_click.assert_not_called()
        self.a._publish_verified_layout.assert_called_once_with(self.layout)

    def test_quick_check_rejects_changed_support_or_member_and_ambiguous_cancel(self):
        for change in ("support", "face", "cancel", "popup"):
            with self.subTest(change=change):
                self.a._publish_verified_layout.reset_mock()
                altered = deepcopy(self.layout)
                if change == "support":
                    altered[1]["svt_id"] = 0
                if change == "face":
                    altered[3]["template"] = "other"
                self.a._detect_slots.side_effect = [self.layout, self.layout, altered]
                self.a._formation_ocr_line.side_effect = (
                    lambda im, roi: "" if change == "cancel" and roi[1] == 650 else self.read(im, roi))
                self.a._verify_farm_grand_popup.side_effect = ValueError("效果不符") if change == "popup" else None
                self.assertFalse(self.run_action())
                self.a._publish_verified_layout.assert_not_called()
                self.assertEqual(self.a._run_pipeline.call_args, call("自动编队-打开配置"))

    def test_bad_frame_or_explicit_review_only_excludes_that_position(self):
        a = self.a
        a._suspect_ids = (a.expected[3]["svt_id"],)
        a.expected[4]["copy_spec"] = (100, 4, "exact.png")
        a._shot.side_effect = [self.frame, self.frame.copy()]
        left = f.EQUIP_TEAM_ROIS[5][0]
        a._formation_ocr_line.side_effect = lambda image, roi: (
            "1" if image is not self.frame and roi[0] == left + 152 else self.read(image, roi))
        verified, frame = a._farm_overview(self.layout)
        self.assertEqual(verified, {0: "0", 2: "2"})
        self.assertIsNone(frame)
        a._overview_members = verified
        self.assertTrue(a._replace_local_servants(indices=[0, 2]))
        a._enter_servant_select.assert_not_called()

    def test_changed_reserve_only_opens_its_own_slot(self):
        a = self.a
        self.layout[5].update(kind="OTHER", svt_id=None)
        verified, frame = a._farm_overview(self.layout)
        self.assertIsNone(frame)
        self.assertEqual(set(verified), {0, 2, 3, 4})
        a._overview_members = verified
        self.assertFalse(a._replace_local_servants())
        a._enter_servant_select.assert_called_once_with(5)

    def test_only_native_farm_can_use_bundled_level_without_atlas(self):
        self.public.side_effect = ValueError("offline")
        self.a.farm_grand = False
        self.assertIsNone(self.a._ascension_limits(2300500))
        self.a._native_farm = True
        limits = self.a._ascension_limits(2300500)
        self.assertTrue(level_proves_ascension(limits, 90, 4))
        self.assertFalse(level_proves_ascension(limits, 80, 4))
        self.assertIsNone(self.a._ascension_limits(800100))

    def test_missing_limits_or_unproven_ascension_fall_back(self):
        self.assertFalse(level_proves_ascension(LIMITS, 80, 4))
        self.assertTrue(level_proves_ascension(LIMITS, 81, 4))
        for bad in ([], LIMITS[:-1], LIMITS + LIMITS[:1], None):
            self.assertFalse(level_proves_ascension(bad, 100, 4))
        self.public.side_effect = ValueError("offline")
        self.assertEqual(self.a._farm_overview(self.layout), ({}, None))
        self.a._shot.assert_not_called()

    def test_append_view_cannot_confirm_even_with_correct_numbers(self):
        self.frame[410:425] = (230, 179, 50)
        self.assertEqual(self.a._farm_overview(self.layout), ({}, None))
        self.a._formation_ocr_line.assert_not_called()

    def _partial_skill_transition(self):
        # 骑冠Ⅰ实机轮播时，1、6 号位比其他自有从者晚一帧显示主动技能。
        mixed = self.frame.copy()
        for index in (0, 5):
            x = f.EQUIP_TEAM_ROIS[index][0]
            mixed[410:425, x:x+20] = (230, 179, 50)
        return mixed

    def test_partial_skill_transition_waits_for_two_complete_frames(self):
        last = self.frame.copy()
        self.a._shot.side_effect = [self._partial_skill_transition(), self.frame, last]
        verified, frame = self.a._farm_overview(self.layout)
        self.assertEqual(set(verified), {0, 2, 3, 4, 5})
        self.assertIs(frame, last)
        self.assertEqual(self.a._shot.call_count, 3)

    def test_partial_skill_transition_still_requires_consecutive_matches_per_slot(self):
        mixed = self._partial_skill_transition()
        self.a._shot.side_effect = [mixed, self.frame] + [self.frame.copy() for _ in range(8)]
        left = f.EQUIP_TEAM_ROIS[5][0]
        self.a._formation_ocr_line.side_effect = lambda image, roi: (
            "1" if image is not self.frame and roi[0] == left + 152 else self.read(image, roi))
        verified, frame = self.a._farm_overview(self.layout)
        self.assertEqual(set(verified), {0, 2, 3, 4})
        self.assertIsNone(frame)

    def test_mlb_card_needs_matching_face_and_star_in_both_frames(self):
        a = self.a
        a.expected[3].update(equip_id=1, equip_status="ready", equip_limit_break=True)
        a._match_equip = Mock(return_value=(.98,))
        with patch("battle.perception.formation_mlb.has_mlb_star", side_effect=[True, False]):
            verified, frame = a._farm_overview(self.layout)
        self.assertEqual(len(verified), 5)
        self.assertIsNone(frame)
        a._overview_members = verified
        with patch("battle.perception.formation_mlb.has_mlb_star", return_value=True):
            self.assertTrue(a._replace_equips())
            a._unequip_relocatable_equip.assert_not_called()
            a._match_equip.return_value = (.30,)
            self.assertFalse(a._farm_equip_matches(self.frame, 3))
