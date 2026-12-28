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
import servant_copy as copies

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
        self.a._shot = Mock()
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
        self.details = self.enterContext(patch.object(copies, "inspect_at"))
        self.enterContext(patch.object(copies.mfaalog, "diagnostic"))

    def choose(self, infos, spec=None, **kwargs):
        self.details.side_effect = infos
        return copies.choose(self.a, (), spec, self.rank, .88, **kwargs)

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

    def test_default_action_selects_strongest_even_at_bond_cap(self):
        self.details.side_effect = [replace(HIGH, bond=11), replace(LOW, bond=11)]
        self.assertTrue(self.a._find_and_select_servant(self.servant))
        self.a.controller.post_click.assert_called_once_with(*LEFT)
        self.assertEqual(self.a._selected_copies[5].level, 65)

    def test_strict_single_candidate_must_meet_skill_and_np_floors_before_tap(self):
        self.a.farm_strict = True
        self.rank.return_value = [ROWS[1]]
        self.a._find_servant_in_still_list.return_value = (*ROWS[1], .30)
        target = {**self.servant, "copy_spec": (65, 4, None), "copy_np": 5, "copy_skills": (10, 0, 10)}
        for np, skills, success in ((None, (10, 1, 10), False), (5, (None, 1, 10), False),
                                      (1, (10, 1, 10), False), (5, (1, 1, 1), False),
                                    (5, (10, None, 10), True)):
            self.details.side_effect = [HIGH, replace(HIGH, np_level=np, skills=skills)]
            self.a.controller.post_click.reset_mock()
            self.assertEqual(self.a._find_and_select_servant(target), success)
            self.assertEqual(self.a.controller.post_click.call_count, int(success))
        self.a.farm_strict = False
        self.details.side_effect = [HIGH]
        self.assertTrue(self.a._find_and_select_servant(target))

    def test_strict_already_deployed_cannot_skip_required_training(self):
        self.a.farm_strict = True
        self.a.expected = self.a._build_expected({"team": {"backupSvts": [None, None, {
            "svtId": 504400, "lv": 65, "limitCount": 4, "tdLv": 5, "skillLvs": [10, 10, 10]}]}})
        self.a._init_scale = Mock(return_value=object())
        self.a._confirmation_slots = Mock()
        self.a._cn_copy_list = False
        with self.assertRaisesRegex(ValueError, "无法核实"):
            self.a._initial_formation()
        self.a._confirmation_slots.assert_not_called()
        self.a._cn_copy_list = True
        self.a._detect_slots_stable = Mock(return_value=self.a.expected)
        self.a._enter_servant_select = Mock(return_value=True)
        self.a._filter_servant_list = Mock(return_value=True)
        self.rank.return_value = [ROWS[1]]
        self.a._find_servant_in_still_list.return_value = (*ROWS[1], .30)
        self.details.side_effect = [HIGH, replace(HIGH, np_level=1, skills=(1, 1, 1))]
        self.assertFalse(self.a._replace_local_servants(indices=[5]))
        self.assertEqual(self.details.call_args.kwargs["required"], {"np", "1", "2", "3"})
        self.a.controller.post_click.assert_not_called()

    def test_matching_unconstrained_member_does_not_open_list(self):
        data = {"team": {"backupSvts": [None, None, {"svtId": 504400, "skillLvs": [0, 0, 0]}]}}
        self.a.expected = self.a._build_expected(data)
        self.a._detect_slots_stable = Mock(return_value=self.a.expected)
        self.a._enter_servant_select = Mock()
        self.assertFalse(self.a._needs_copy_review(self.a.expected[5]))
        self.assertTrue(self.a._replace_local_servants())
        self.a._enter_servant_select.assert_not_called()
        self.details.assert_not_called()

    def test_only_explicit_constraints_or_targeted_anomalies_open_the_list(self):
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

    def test_one_deployed_skill_requirement_only_reviews_that_position(self):
        self.a.expected = self.a._build_expected({"team": {"onFieldSvts": [
            {"svtId": 100100}, {"svtId": 504400, "skillLvs": [10, 0, 0]}, {"svtId": 100600}]}})
        self.a._detect_slots_stable = Mock(return_value=self.a.expected)
        self.a._enter_servant_select = Mock(return_value=True)
        self.a._filter_servant_list = Mock(return_value=True)
        self.rank.return_value = [ROWS[1]]
        self.a._find_servant_in_still_list.return_value = (*ROWS[1], .30)
        self.details.side_effect = [HIGH, replace(HIGH, skills=(1, None, None))]
        self.assertFalse(self.a._replace_local_servants())
        self.a._enter_servant_select.assert_called_once_with(1)
        self.assertEqual(self.details.call_args.kwargs["required"], {"1"})
        self.a.controller.post_click.assert_not_called()

    def test_same_id_with_review_does_not_bypass_copy_selection_and_never_deselects_best(self):
        data = {"team": {"backupSvts": [None, None, {"svtId": 504400}]}}
        self.a._suspect_ids = (504400,)
        self.a.expected = self.a._build_expected(data)
        self.a._detect_slots_stable = Mock(return_value=self.a.expected)
        self.a._enter_servant_select = Mock(return_value=True)
        self.a._filter_servant_list = Mock(return_value=True)
        self.a._wait_for_servant_replace_verify = Mock(return_value=(True, self.a.expected))
        self.a._confirmed_now = Mock(return_value=True)
        self.assertTrue(self.a._needs_copy_review(self.a.expected[5]))
        self.assertFalse(self.a._needs_copy_review(dict(kind="SUPPORT")))
        for current in (LEFT, RIGHT):
            self.a.controller.post_click.reset_mock()
            self.details.side_effect = [HIGH, LOW, HIGH]
            with patch.object(copies, "deployed_point", return_value=current):
                self.assertTrue(self.a._replace_local_servants(indices=[5]))
            if current == LEFT:
                self.a.controller.post_click.assert_not_called()
                self.a._run_pipeline.assert_called_with("羁绊补齐-从者选择返回")
            else:
                self.a.controller.post_click.assert_called_once_with(*LEFT)

    def test_absent_or_moving_deployed_marker_cannot_authorize_a_tap(self):
        yes, no = NS(hit=True, best_result=NS(text="卸除")), NS(hit=False)
        for reads in ([no, no], [yes, yes], [yes, no, no, yes]):
            self.a.context.run_recognition_direct.side_effect = reads
            self.details.side_effect = [HIGH, LOW]
            self.assertFalse(self.a._find_and_select_servant({**self.servant, "already_deployed": True}))
        self.a.controller.post_click.assert_not_called()

    def test_completion_keeps_separate_candidates_and_checks_bond_room(self):
        fill = completion.CompleteBondFormation()
        fill.sx = fill.sy = 1.
        fill.context, fill.controller = self.a.context, self.a.controller
        fill._run_pipeline = Mock(return_value=True)
        fill._wait_for = Mock(return_value=True)
        fill._in_servant_select = Mock(return_value=True)
        fill._shot = Mock()
        fill._stable_servant_hits = Mock(return_value=({"504400": ROWS[0]}, object()))
        fill._fast_servant_hits = Mock(return_value={"504400": ROWS})
        self.details.side_effect = [HIGH, LOW]
        self.assertEqual(fill._select_scanned_servant(self.servant, [self.servant]), "selected")
        fill.controller.post_click.assert_called_once_with(*LEFT)
        self.assertEqual(fill._pending_bond_copy, HIGH)
        self.details.side_effect = [replace(HIGH, bond=11), replace(LOW, bond=11)]
        self.assertEqual(fill._select_scanned_servant(self.servant, [self.servant]), "full")
        fill.controller.post_click.assert_called_once()

    def test_training_requires_active_skill_labels_and_aligned_np(self):
        def h(text, x, y):
            return NS(text=text, score=.99, box=(x, y, 70, 24))
        words = [h("技能 1", 533, 376), h("充能时间", 533, 409), h("替罪羊 E 等级10", 762, 372),
                 h("技能2", 533, 514), h("魔力装填 等级10", 762, 511),
                 h("宝具等级", 762, 230), h("5/5", 910, 225), h("1/5", 910, 280)]
        self.assertEqual(copies.training_fields(words), {"1": 10, "np": 5})
        ref = np.zeros((720, 1280, 3), np.uint8)
        self.a._shot.return_value = ref
        self.a.context.run_recognition.return_value = NS(hit=True)
        self.a.context.run_recognition_direct.side_effect = [
            NS(all_results=words), NS(all_results=[*words[:5], h("4/5", 910, 225), words[5]])]
        with self.assertRaisesRegex(ValueError, "冲突"):
            copies._training(self.a, ref, {"np"})


if __name__ == "__main__":
    unittest.main()
