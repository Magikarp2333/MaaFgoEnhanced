"""国服冠位自动编队的离线回归，使用真实素材构造弹窗与助战行，不连接设备。"""
from copy import deepcopy
import json
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from formation_test_support import ROOT, formation as f
from modules.farm.team import check_grand
from modules.formation.planner import build_expected
from modules.support.policy import SearchPolicy
from test_support_fallback import Context
from test_support_grand_rows import frame
import support_action as support


def job():
    members = [dict(svtId=sid, supportType="none", lv=100, limitCount=4, tdLv=2, skillLvs=[10]*3)
               for sid in (304800, 304800, 303200, 301200, 302100, 303800)]
    members[1]["supportType"] = "friend"
    equips = {f"equip{i}": dict(id=eid, lv=80, limitBreak=True)
              for i, eid in enumerate((9300010, 9300630, 9401970), 1)}
    members[0].update(grandSvt=True, classBoardData=dict(grandBondEquipSkillChange=True), **equips)
    proof = dict(verified=True, grandGraphId=10003, slot=1, svtId=304800, switchRequired=False,
                 bondMode="np50", **deepcopy(equips))
    quest = dict(questId=1, phase=1, grandClass="lancer")
    return dict(team=dict(onFieldSvts=members[:3], backupSvts=members[3:]),
                _maaFarm=dict(region="CN", grand=proof, grandStage=dict(ap=40, stormPods=1, **quest), **quest))


def paste(image, icon, x, y):
    h, w = icon.shape[:2]
    image[y:y+h, x:x+w] = icon


class FarmGrandFormationTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(f.time, "sleep"))
        self.data = job()
        self.preset = check_grand(self.data)
        action = self.action = f.AutoFormationFromChaldea.__new__(f.AutoFormationFromChaldea)
        action.sx = action.sy = 1.
        action.farm_strict = action.farm_grand = True
        action.auto_equip = True
        action.context = NS(tasker=NS(stopping=False))
        action.expected = build_expected(self.data, lambda _: None)
        self.owner = action.expected[0]
        self.owner["farm_grand"] = self.preset
        action.image_roots = [str(ROOT / "assets/resource" / pkg / "image") for pkg in ("cn", "base")]
        action.equip_team_dirs = [str(Path(path) / "EquipFaces/team") for path in action.image_roots]
        action.grand_empty_marker = action._load_named_template("battle/可选冠位从者.png")
        action.grand_equip_popup_marker = action._load_named_template("battle/冠位助战礼装编辑弹窗.png")
        action._load_farm_grand_templates(self.preset)

    def popup(self, order=(0, 1, 2), effects=("np50",)):
        image = np.zeros((720, 1280, 3), np.uint8)
        paste(image, self.action.grand_equip_popup_marker, 317, 177)
        for i, which in enumerate(order):
            paste(image, self.action._grand_templates[which], 300 + i*240, 244)
        for i, mode in enumerate(effects):
            paste(image, self.action._grand_effects[mode][0], 586 + 50*i, 425)
        return image

    def test_strict_contract_rejects_swaps_missing_ce_or_changed_mode(self):
        self.assertTrue(self.action._needs_copy_review(self.owner))
        self.assertFalse(self.action._needs_copy_review(self.action.expected[1]))
        for change in (dict(slot=2), dict(switchRequired=True), dict(bondMode="bond"), dict(equip3={}),
                       dict(equip1=dict(self.preset["equip1"], lv=1)), dict(verified=False)):
            with self.subTest(change=change), patch.dict(self.preset, change), self.assertRaises(ValueError):
                check_grand(self.data)
        owner, helper, other = self.data["team"]["onFieldSvts"]
        for row, change in ((owner, dict(classBoardData={})), (owner, dict(equip2=None)),
                            (helper, dict(maaSwapCE=True)), (other, dict(grandSvt=True)),
                            (helper, dict(svtId=0)), (helper, dict(equip1={"candidates": [{"id": 1}]}))):
            with self.subTest(change=change), patch.dict(row, change), self.assertRaises(ValueError):
                check_grand(self.data)

    def test_popup_requires_ordered_cards_and_unique_positive_effect(self):
        self.action._verify_farm_grand_frame(self.popup(), self.preset)
        self.action._verify_farm_grand_frame(self.popup(effects=("bond",)), dict(self.preset, bondMode="bond"))
        for image in (self.popup((2, 1, 0)), self.popup((1, 1, 2)), self.popup(effects=()),
                      self.popup(effects=("bond",)), self.popup(effects=("np50", "bond"))):
            with self.assertRaises(ValueError):
                self.action._verify_farm_grand_frame(image, self.preset)

    def test_cn_popup_uses_larger_badge_than_the_support_list(self):
        import cv2
        for key, (icon, mask) in self.action._grand_effects.items():
            image = self.popup(effects=())
            opaque = cv2.resize(mask, (29, 29)) == 255
            image[273:302, 551:580][opaque] = cv2.resize(icon, (29, 29))[opaque]
            self.action._verify_farm_grand_frame(image, dict(self.preset, bondMode=key))
            with self.assertRaisesRegex(ValueError, "羁绊效果"):
                other = "bond" if key == "np50" else "np50"
                self.action._verify_farm_grand_frame(image, dict(self.preset, bondMode=other))

    def test_owner_np_badge_ignores_support_card_border_but_requires_the_emblem(self):
        image = self.popup(effects=())
        icon, mask = self.action._grand_effects["np50"]
        opaque = cv2.resize(mask, (29, 29)) == 255
        badge = cv2.resize(icon, (29, 29), interpolation=cv2.INTER_CUBIC)
        area = image[273:302, 551:580]
        area[:] = (30, 24, 12)
        area[opaque] = badge[opaque]
        area[:, :2] = area[:, -2:] = area[-1, :] = (30, 24, 12)
        self.action._verify_farm_grand_frame(image, self.preset)
        area[:] = (30, 24, 12)
        with self.assertRaisesRegex(ValueError, "羁绊效果"):
            self.action._verify_farm_grand_frame(image, self.preset)

    def test_popup_never_toggles_or_saves_on_second_frame_mismatch(self):
        a = self.action
        a.controller = Mock()
        a._confirmed_now = Mock(return_value=True)
        a._equip_entry_state = Mock(side_effect=[None, "grand", "grand", "grand"])
        a._wait_for_equip_entry_state = Mock(return_value=("grand", self.popup()))
        a._shot = Mock(return_value=self.popup(effects=("bond",)))
        a._close_grand_equip_popup = Mock(return_value=True)
        a._run_pipeline = Mock()
        with self.assertRaisesRegex(ValueError, "羁绊效果"):
            a._verify_farm_grand_popup(0, self.owner)
        a.controller.post_click.assert_called_once_with(*a._equip_slot_center(0))
        a._close_grand_equip_popup.assert_called_once()
        a._run_pipeline.assert_not_called()

    def test_popup_reuses_only_the_last_frame_of_a_stable_pair(self):
        a = self.action
        frames = [object() for _ in range(6)]
        a._shot = Mock(side_effect=frames)
        a._equip_entry_state = Mock(side_effect=["grand", None, "grand", "select", "grand", "grand"])
        self.assertEqual(a._wait_for_equip_entry_state(5.), ("grand", frames[-1]))
        self.assertEqual(a._shot.call_count, len(frames))
        a.context.tasker.stopping = True
        self.assertEqual(a._wait_for_equip_entry_state(5.), (None, None))

    def test_empty_slot_and_occupied_rotation_both_select_through_grand_slot(self):
        a = self.action
        a._confirmed_now = Mock(return_value=True)
        a._get_servant_info = Mock(return_value=dict(id=304800, name="目标冠位"))
        a._filter_servant_list = Mock(return_value=True)
        a._find_and_select_servant = Mock(return_value=True)
        a._review_edit_member = Mock(return_value=True)
        a._wait_for = Mock(return_value=True)
        a._wait_for_servant_replace_verify = Mock(return_value=(True, None))
        for empty in (True, False):
            with self.subTest(empty=empty):
                layout = deepcopy(a.expected)
                layout[0] = dict(kind="OTHER", svt_id=None)
                layout[3] = dict(kind="EMPTY" if empty else "OTHER", svt_id=None)
                a._detect_slots_stable = Mock(return_value=layout)
                image = np.zeros((720, 1280, 3), np.uint8)
                if empty:
                    paste(image, a.grand_empty_marker, 672, 270)
                else:
                    paste(image, a._grand_badges[0], 672, 170)
                    paste(image, a._grand_badges[0], 250, 170)  # 同职阶助战
                a._shot = Mock(return_value=image)
                a._verify_farm_grand_popup = Mock(side_effect=lambda idx, owner=None: idx == 3)
                a._enter_servant_select = Mock(return_value=True)
                a._prepare_farm_grand()
                a._enter_servant_select.assert_called_once_with(3)
                picked = a._find_and_select_servant.call_args.args[0]
                self.assertEqual((picked["id"], picked["copy_slot"], picked["copy_np"]), (304800, 0, 2))
                self.assertTrue(picked["require_copy_check"])
                a._review_edit_member.assert_called_with(3, self.owner, selected=None)
                self.assertNotIn(1, [c.args[0] for c in a._verify_farm_grand_popup.call_args_list])
                self.assertEqual(a._verify_farm_grand_popup.call_args.args, (3, self.owner))

    def test_no_badge_or_unknown_owner_never_probes_ordinary_equips(self):
        a = self.action
        a._confirmed_now = Mock(return_value=True)
        a._shot = Mock(return_value=np.zeros((720, 1280, 3), np.uint8))
        layout = deepcopy(a.expected)
        layout[0] = dict(kind="OTHER", svt_id=None)
        a._detect_slots_stable = Mock(return_value=layout)
        a._verify_farm_grand_popup = Mock()
        a.controller = Mock()
        with self.assertRaisesRegex(ValueError, "未定位"):
            a._prepare_farm_grand()
        a._verify_farm_grand_popup.assert_not_called()
        a.controller.post_click.assert_not_called()

    def test_badge_on_support_is_ignored_in_real_formation_frame(self):
        image = cv2.imread(str(ROOT / "tests/fixtures/formation_class/Rider_Grand.png"))
        layout = [dict(kind="SUPPORT" if i == 0 else "OTHER") for i in range(6)]
        self.assertEqual(self.action._grand_slots(image, layout), ([], [1]))

    def prepare_edit(self):
        a = self.action
        layout = [dict(t, template=str(i), score=.98) for i, t in enumerate(a.expected)]
        a._detect_slots_stable = a._detect_slots = Mock(return_value=layout)
        a._enter_servant_select = Mock(return_value=False)
        a._confirmed_now = Mock(return_value=True)
        a._verify_farm_grand_popup = Mock(return_value=True)
        a.context.run_recognition = Mock(return_value=NS(hit=True))
        a.context.run_task = Mock()
        a._cn_copy_list = True
        a.controller = Mock()
        frame = np.full((720, 1280, 3), 200, np.uint8)
        frame[410:425] = (80, 190, 220)
        a._shot = Mock(return_value=frame)
        self.fields = {(406, 102): "10/10/10", (406, 22): "2", (520, 52): "100", (650, 120): "取消"}
        a._formation_ocr_line = Mock(side_effect=lambda image, roi: self.fields.get(roi[1:3], ""))
        limits = [dict(limitCount=i, lvMax=50+10*i) for i in range(5)]
        self.enterContext(patch("battle_editor.farm.laplace.PublicData.get", return_value={"limits": limits}))
        return a

    def test_grand_existing_reserve_is_verified_in_editor(self):
        a = self.prepare_edit()
        self.assertTrue(a._replace_local_servants(indices=[3]))
        self.assertEqual(a._overview_members, {3: "3"})
        self.fields[406, 22] = "1"
        with self.assertRaisesRegex(ValueError, "宝具"):
            a._replace_local_servants(indices=[4])
        a._enter_servant_select.assert_not_called()
        a.context.run_task.assert_not_called()
        a.controller.post_click.assert_not_called()

    def test_already_selected_grand_requires_correct_copy(self):
        a = self.prepare_edit()
        self.fields[406, 22] = "1"
        with self.assertRaisesRegex(ValueError, "宝具"):
            a._prepare_farm_grand()
        self.fields[406, 22] = "2"
        a._prepare_farm_grand()
        self.assertEqual(a._overview_members, {0: "0"})
        a._enter_servant_select.assert_not_called()
        a.context.run_task.assert_not_called()
        a.controller.post_click.assert_not_called()


class FarmGrandSupportTests(unittest.TestCase):
    def test_grand_policy_disallows_ordinary_or_fallback(self):
        for options in ({}, {"farm_strict": True, "fallback_after_refresh": True}):
            with self.assertRaises(ValueError):
                SearchPolicy.from_options(dict(farm_grand=True, **options), "chaldea")

    def test_unregistered_same_id_helper_still_needs_grand_row_and_fresh_training(self):
        self.addCleanup(support.sessions.stop_owner, "")
        self.enterContext(patch.object(support.time, "sleep"))
        self.enterContext(patch.object(support, "fetch_share_data", return_value=(job(), 1, None)))
        self.enterContext(patch.object(support, "_resolve_resource_package", return_value="cn"))
        for key in ("error", "warning", "info", "diagnostic"):
            self.enterContext(patch.object(support.mfaalog, key))
        ctx = Context(enabled=False)
        ctx.attach.update(farm_grand=True, farm_strict=True, chaldea_enabled=True, chaldea_import_source="test")
        mixed = frame("normal", "grand")
        normal = frame("normal", "normal")
        a = support.SupportAction()
        a._init_scale = Mock()
        a._get_detector = Mock()
        a._get_detector.return_value.detect.return_value = mixed[1]
        a._shot_frames = Mock(side_effect=[[mixed, mixed], [mixed, mixed]])
        a._shot_base = Mock(side_effect=[normal[0], mixed[0]])
        a._tap = Mock(return_value=True)
        a._record_selected_support = Mock(return_value=True)
        a._swipe = Mock(return_value=True)
        a._match_servant = Mock(return_value=True)
        a._match_level = Mock(return_value=True)
        a._match_np = Mock(return_value=True)
        a._ensure_skill_view = Mock(return_value=mixed[0])
        a._match_view = Mock(return_value="active")
        a._check_active_skills = Mock(return_value=True)
        result = a.run(ctx, NS(node_name="助战action", custom_action_param=json.dumps({"source_mode": "chaldea"})))
        self.assertTrue(result.success, support.mfaalog.error.call_args)
        a._swipe.assert_called_once()
        self.assertTrue(all(c.args[3] == 388 for c in a._match_servant.call_args_list))
        self.assertEqual(a._match_np.call_args.args[-1], 2)
        self.assertEqual(a._match_level.call_args.args[-1], 100)
        self.assertEqual(a._check_active_skills.call_args.args[-1], [10, 10, 10])
        self.assertEqual(a._record_selected_support.call_args.args[2], "304800")
