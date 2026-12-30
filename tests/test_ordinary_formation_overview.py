"""普通 Chaldea 与自动周常在确认页复核练度和礼装，无需连接设备。"""
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

import numpy as np

from formation_test_support import formation as f
from battle.perception.formation_training import read_training


class OrdinaryOverviewTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(f.time, "sleep"))
        self.members = [dict(svtId=sid) for sid in (304800, 304800, 303200, 301200, 302100, 303800)]
        self.members[1]["supportType"] = "friend"
        self.data = dict(team=dict(onFieldSvts=self.members[:3], backupSvts=self.members[3:]))
        self.enterContext(patch.object(f, "fetch_share_data", return_value=(self.data, None, None)))
        self.attach = dict(chaldea_import_source="test")
        self.ctx = Mock()
        self.ctx.tasker.stopping = False
        self.ctx.get_node_data.return_value = {"attach": self.attach}
        self.ctx.run_recognition.return_value = NS(hit=True)
        self.frame = np.full((720, 1280, 3), 200, np.uint8)
        self.frame[410:425] = (80, 190, 220)
        a = self.a = f.AutoFormationFromChaldea()
        a.sx = a.sy = 1.
        a._cn_copy_list = a.auto_equip = True
        a.farm_strict = a.farm_grand = a.trial_grand_slot_repair_enabled = False
        a.use_support_substitution = False
        a.context = self.ctx
        a._init_paths = a._load_equip_database = Mock()
        a._begin_verified_formation_update = a._discard_unpublished_formation = Mock()
        a._wait_initial_load = Mock(return_value=True)
        a._prepare_target_templates = Mock(side_effect=lambda: a.expected[0].update(equip_status="ready"))
        a._init_scale = Mock(return_value=self.frame)
        a._shot = Mock(side_effect=self.frame.copy)
        a.expected = a._build_expected(self.data)
        self.layout = [dict(kind=t["kind"], svt_id=t["svt_id"], template=str(i), score=.98)
                       for i, t in enumerate(a.expected)]
        a._detect_slots = Mock(return_value=self.layout)
        a._open_initial_configuration = Mock(return_value="failed")
        a._enter_servant_select = Mock(return_value=False)
        a._publish_verified_layout = Mock()
        a._is_empty_equip_slot = Mock(return_value=True)
        a._match_equip = Mock(return_value=(.98,))
        a._formation_ocr_line = Mock(return_value="100")

    def check_read_only(self):
        a = self.a
        self.assertTrue(a.run(self.ctx, NS(node_name="test")).success)
        a._open_initial_configuration.assert_not_called()
        a._enter_servant_select.assert_not_called()
        self.ctx.tasker.controller.post_click.assert_not_called()
        a._publish_verified_layout.assert_called_once_with(self.layout)
        self.assertEqual(a._detect_slots.call_count, 2)
        a._shot.assert_called_once()
        self.assertFalse(hasattr(a, "_overview_pair"))

    def test_level_only_does_not_wait_for_skill_animation_or_check_unrequested_equips(self):
        self.frame[410:425] = (230, 179, 50)
        self.members[0].update(lv=100)
        self.data["team"]["backupSvts"] = []
        self.check_read_only()
        self.assertEqual(self.a._formation_ocr_line.call_count, 2)
        self.a._is_empty_equip_slot.assert_not_called()
        self.a._match_equip.assert_not_called()

    def test_single_unspecified_support_stays_in_an_unassigned_slot(self):
        self.members[0].update(lv=100)
        self.data["team"]["onFieldSvts"][1] = None
        self.layout[1]["svt_id"] = None
        self.check_read_only()

    def test_disabled_equip_check_preserves_existing_card(self):
        self.attach["auto_equip"] = False
        self.members[0].update(lv=100, ceId=1)
        self.check_read_only()
        self.a._match_equip.assert_not_called()

    def test_exact_face_and_equip_card_do_not_require_reading_equip_level(self):
        self.members[0].update(lv=100, maaCopyFace="f_3048003.png",
                               equip1={"id": 9401970, "lv": 100})
        self.layout[0]["template"] = "f_3048003.png"
        self.check_read_only()
        self.assertEqual(self.a._match_equip.call_count, 2)
        servant_level = (f.EQUIP_TEAM_ROIS[0][0], 520, 52, 34)
        self.assertEqual([call.args[1] for call in self.a._formation_ocr_line.call_args_list],
                         [servant_level, servant_level])
        self.ctx.run_task.assert_not_called()

    def test_ordinary_max_level_needs_no_download_or_detail(self):
        self.members[0].update(lv=100, limitCount=4)
        with patch("battle_editor.farm.laplace.PublicData.get", side_effect=ValueError("offline")):
            self.check_read_only()

    def test_missing_ascension_table_cannot_prove_intermediate_stage(self):
        from battle.perception.formation_training import level_proves_ascension
        self.assertFalse(level_proves_ascension({"lvMax": 90}, 70, 3))
        self.assertFalse(level_proves_ascension({"lvMax": 90}, 80, 4))

    def test_empty_slot_already_seen_twice_needs_no_extra_frames(self):
        self.members[0].update(lv=100, maaEmptyEquip=True)
        self.check_read_only()
        self.assertEqual(self.a._is_empty_equip_slot.call_count, 2)

    def test_swap_reads_levels_at_actual_positions_and_rechecks_faces_after_move(self):
        a = self.a
        a.expected[0]["copy_spec"] = (100, None, None)
        a.expected[2]["copy_spec"] = (80, None, None)
        after = list(self.layout)
        self.layout[0], self.layout[2] = self.layout[2], self.layout[0]
        a._formation_ocr_line.side_effect = lambda image, roi: (
            "80" if roi[0] == f.EQUIP_TEAM_ROIS[0][0] else "100")
        current, initial = a._initial_formation()
        self.assertIsNone(initial)
        a._overview_members, frame = a._farm_overview(current)
        self.assertIsNone(frame)
        self.assertEqual(a._overview_members, {0: "0", 2: "2"})
        a._shot.assert_called_once()
        a._detect_slots_stable = Mock(return_value=after)
        self.assertTrue(a._replace_local_servants())
        a._enter_servant_select.assert_not_called()
        after[2] = dict(after[2], template="changed")
        self.assertFalse(a._replace_local_servants())
        a._enter_servant_select.assert_not_called()

    def test_duplicate_own_identity_cannot_be_inferred_from_position(self):
        self.a.expected[0]["copy_spec"] = (100, None, None)
        self.layout[5] = dict(self.layout[0])
        self.assertEqual(self.a._farm_overview(self.layout), ({}, None))
        self.a._formation_ocr_line.assert_not_called()

    def test_weekly_reuses_both_layout_frames_and_checks_required_card(self):
        self.attach.update(weekly_native=True, farm_strict=True)
        self.data["_maaWeekly"] = {"questId": 1}
        for member in self.members:
            member.update(lv=100, skillLvs=[9, 0, 10], tdLv=2)
        self.members[0].update(ceId=1, ceLimitBreak=True)
        self.a._formation_ocr_line.side_effect = lambda image, roi: {
            (406, 92): "10／6／10", (406, 22): "3", (520, 52): "100"}.get(roi[1:3], "")
        with patch("battle.perception.formation_mlb.has_mlb_star", return_value=True) as star:
            self.check_read_only()
            self.assertEqual(star.call_count, 2)
        self.assertEqual(self.a._match_equip.call_count, 2)
        np_x = [roi[0] for (_, roi), _ in self.a._formation_ocr_line.call_args_list if roi[2] == 22]
        self.assertEqual(np_x, [f.EQUIP_TEAM_ROIS[i][0] + 141 for i in (0, 2, 3, 4, 5)] * 2)

    def test_two_different_valid_np_levels_do_not_prove_same_copy(self):
        self.a.expected[0]["copy_np"] = 1
        self.a.expected[2]["copy_spec"] = (100, None, None)
        self.a._formation_ocr_line.side_effect = ["9/8/7", "2", "100", "9/8/7", "3", "100"]
        self.assertEqual(self.a._farm_overview(self.layout), ({2: "2"}, None))

    def test_clipped_final_ten_is_distinguished_from_one_before_locating_np(self):
        target = dict(copy_spec=(None, None, None), copy_skills=(9, 9, 0), copy_np=1)
        for wider, last, offset in (("9/9/10", 10, 130), ("9/9/1", 1, 119)):
            with self.subTest(wider=wider):
                read = Mock(side_effect=["9/9/1", wider, "5"])
                result = read_training(self.frame, 654, target, read)
                self.assertEqual(result, (None, (9, 9, last), 5))
                self.assertEqual(read.call_args.args[1], (654+offset, 406, 22, 30))

    def test_unconfirmed_card_or_required_empty_slot_preserves_member_proof(self):
        self.a.expected[0].update(copy_spec=(100, None, None), equip_id=1, equip_status="ready")
        self.a._match_equip.return_value = (.1,)
        self.assertEqual(self.a._farm_overview(self.layout), ({0: "0"}, None))
        self.a.expected[0].update(equip_id=None, empty_equip=True)
        self.a._is_empty_equip_slot.return_value = False
        self.assertEqual(self.a._farm_overview(self.layout), ({0: "0"}, None))

    def test_one_obscured_star_does_not_force_removal_or_recheck_other_slots(self):
        a = self.a
        a.farm_strict = True
        a._overview_members = {0: "0"}
        a.expected[0].update(equip_id=1, equip_status="ready", equip_limit_break=True)
        a._unequip_relocatable_equip = Mock(return_value="failed")
        a._equip_matches_slot_stable = Mock(side_effect=AssertionError("不应逐槽截图"))
        with patch("battle.perception.formation_mlb.has_mlb_star", side_effect=[True, False, True, True]):
            self.assertTrue(a._replace_equips())
        self.assertEqual(a._shot.call_count, 4)
        self.assertEqual(a._is_empty_equip_slot.call_count, 8)
        a._unequip_relocatable_equip.assert_not_called()

    def test_correct_ordinary_equips_share_two_frames_after_member_change(self):
        a = self.a
        a._overview_members = {0: "0"}
        for i in (0, 2, 3):
            a.expected[i].update(equip_id=i+1, equip_status="ready")
        self.assertTrue(a._replace_equips())
        self.assertEqual(a._shot.call_count, 2)
        self.assertEqual(a._match_equip.call_count, 6)
        a._is_empty_equip_slot.assert_not_called()

    def test_below_minimum_malformed_or_explicit_copy_always_needs_review(self):
        for spec, skills, np, text in (
                ((90, None, None), (), None, "100"),
                ((100, None, "f_1.png"), (), None, "100"),
                ((None, None, None), (9, 9, 9), None, "9/8/9"),
                ((None, None, None), (9, 9, 9), None, "9/9/99"),
                ((None, None, None), (), 3, "9/9/9")):
            with self.subTest(spec=spec, text=text):
                target = dict(copy_spec=spec, copy_skills=skills, copy_np=np)
                read = lambda image, roi: "2" if roi[2] == 22 else text
                self.assertIsNone(read_training(self.frame, 20, target, read))
