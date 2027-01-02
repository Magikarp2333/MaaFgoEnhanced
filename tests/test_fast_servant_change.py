"""国服自动配队满绊轮换的单槽换人，覆盖选卡、练度复核和登录快照约束。"""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, call, patch

import numpy as np

from formation_test_support import formation as f
from battle_editor.farm import planner
from test_farm_grand_formation import job
from test_farm_overview import LIMITS


CARD = dict(lv=100, limitCount=4, tdLv=2, skillLvs=[10]*3)
FACE = "f_3032000.png"
HIT = (.984, (738, 485), FACE, .31)


class FastServantChangeTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(f.time, "sleep"))
        self.unique = self.enterContext(patch.object(planner, "unique_login_card", return_value=CARD))
        self.enterContext(patch.object(planner.PublicData, "get", return_value={"limits": LIMITS}))
        self.match = self.enterContext(patch.object(f, "_match_servant_list_cards", return_value=HIT))
        a = self.a = f.AutoFormationFromChaldea()
        a.farm_strict = a.farm_grand = a._cn_copy_list = a.auto_equip = True
        a.sx = a.sy = 1.
        a.trial_grand_slot_repair_enabled = a.list_view_prepared = False
        a._farm_meta = dict(region="CN", boxDigest="test")
        a._overview_members = {}
        a.context = Mock()
        a.context.tasker.stopping = False
        a.context.run_recognition.return_value = NS(hit=True)
        a.controller = Mock()
        a.expected = a._build_expected(job())
        a.face_dirs = []
        a._load_servant_templates = Mock(return_value=[(FACE, object())])
        a._get_servant_info = Mock(return_value={"id": 303200, "name": "目标", "class": "lancer", "rarity": 5})
        self.layout = [dict(kind=t["kind"], svt_id=t["svt_id"], score=.99, template=str(i))
                       for i, t in enumerate(a.expected)]
        self.layout[2]["template"] = FACE
        self.before = deepcopy(self.layout)
        self.before[2].update(svt_id=303300, template="f_3033000.png")
        a._detect_slots_stable = Mock(return_value=self.before)
        a._detect_slots = Mock(return_value=self.layout)
        image = np.full((720, 1280, 3), 200, np.uint8)
        image[410:425] = (80, 190, 220)
        a._shot = Mock(return_value=image)
        self.text = {(0, 220): "从者选择", (404, 75): "100/100", (650, 120): "取消",
                     (406, 102): "10/10/10", (406, 22): "2", (520, 52): "100"}
        a._formation_ocr_line = Mock(side_effect=lambda image, roi: self.text.get(roi[1:3], ""))
        a._enter_servant_select = Mock(return_value=True)
        a._run_pipeline = Mock(return_value=True)
        a._wait_for_selected_servant_return = Mock(return_value=True)

    def test_three_digit_list_level_checks_whole_label_before_accepting_suffix(self):
        from battle.perception.formation_training import list_level
        for narrow, full, digits, expected in (
            ("20/120", "等级120/120", "120/120", (120, 120)),
            ("00/100", "等级100/100", "100/100", (100, 100)),
            ("", "等级110/110", "110/110", (110, 110)),
            ("20/120", "等级20/120", "", (20, 120)),
            ("20/120", "等级120/120", "110/120", None),
            ("20/120", "等级119/120", "119/120", None),
            ("20/120", "", "120/120", None),
            ("20/120", "等级120/120", "", None),
        ):
            with self.subTest(narrow=narrow, label=full, digits=digits):
                values = {180: narrow, 131: full, 163: digits}
                self.assertEqual(list_level(None, (176, 285), lambda _, roi: values.get(roi[0])), expected)

    def test_unique_page_and_training_confirm_without_details(self):
        a = self.a
        self.assertTrue(a._replace_local_servants(indices=[2]))
        self.assertEqual(a._shot.call_count, 4)
        a.controller.post_click.assert_called_once_with(738, 485)
        a._run_pipeline.assert_not_called()
        a.controller.post_swipe.assert_not_called()
        self.assertEqual(a._overview_members, {2: FACE})
        self.layout[2]["template"] = "f_3032001.png"
        with self.assertRaisesRegex(ValueError, "头像"):
            a._verify_copy_layout(self.layout)

    def test_unique_owner_can_use_distinct_list_and_team_artwork(self):
        a = self.a
        self.layout[2]["template"] = "f_3032001.png"
        # This member has no CE. A flat-colour frame is deliberately rejected
        # as unreadable, so model the empty slot's low-contrast grey gradient.
        x, y, w, h = f.EQUIP_TEAM_ROIS[2]
        a._shot.return_value[y:y+h, x:x+w] = np.linspace(190, 210, w, dtype=np.uint8)[:, None]
        self.assertTrue(a._replace_local_servants(indices=[2]))
        self.assertEqual(a._overview_members, {2: "f_3032001.png"})
        a._verify_copy_layout(self.layout)
        self.layout[2]["template"] = FACE
        with self.assertRaisesRegex(ValueError, "头像"):
            a._verify_copy_layout(self.layout)

    def test_editor_portrait_change_cannot_be_confirmed_as_stable(self):
        changing = deepcopy(self.layout)
        changing[2]["template"] = "f_3032001.png"
        self.a._detect_slots.side_effect = [self.layout, changing] * 5
        with self.assertRaisesRegex(ValueError, "身份"):
            self.a._replace_local_servants(indices=[2])
        self.assertFalse(self.a._overview_members)

    def test_filter_before_preparing_or_resetting_list(self):
        self.match.side_effect = [None, HIT, HIT]
        self.assertTrue(self.a._replace_local_servants(indices=[2]))
        self.a._run_pipeline.assert_called_once_with("自动编队-筛选准备")
        self.a.controller.post_click.assert_called_once_with(738, 485)
        self.assertFalse(self.a.list_view_prepared)

    def test_search_still_resets_and_checks_new_position_if_not_visible_after_filter(self):
        a = self.a
        self.match.side_effect = [None, None, HIT, HIT]
        a._find_servant_in_still_list = Mock(return_value=HIT)
        self.assertTrue(a._replace_local_servants(indices=[2]))
        self.assertEqual(a._run_pipeline.call_args_list, [
            call("自动编队-筛选准备"), call("自动编队-准备从者列表"), call("自动编队-从者列表复位顶部")])
        a.controller.post_click.assert_called_once_with(738, 485)
        a.controller.post_swipe.assert_not_called()

    def test_unsafe_targets_require_original_selection(self):
        a = self.a
        target = a.expected[2]
        for changes in (dict(grand_svt=True), dict(copy_spec=(100, 4, FACE)),
                        dict(copy_skills=(10, 0, 10)), dict(copy_np=1)):
            self.assertIsNone(a._replacement_limits({**target, **changes}, self.before))
        self.assertIsNone(a._replacement_limits(target, self.layout))
        for key, value in (("_suspect_ids", [303200]), ("require_bond_room", True),
                           ("_cn_copy_list", False), ("trial_grand_slot_repair_enabled", True)):
            with patch.object(a, key, value):
                self.assertIsNone(a._replacement_limits(target, self.before))
        self.unique.return_value = None
        self.assertIsNone(a._replacement_limits(target, self.before))

    def test_unstable_or_unreadable_candidate_is_never_tapped(self):
        a = self.a
        servant = dict(copy_spec=(100, 4, None), replacement_limits=LIMITS)
        for roi, text in (((0, 220), ""), ((404, 75), "90/100"), ((404, 75), "100/90"),
                          ((534, 114), "卸除")):
            with patch.dict(self.text, {roi: text}):
                self.assertFalse(a._try_visible_servant(servant, []))
        self.match.side_effect = [HIT, (.98, (739, 485), FACE, .3)]
        self.assertFalse(a._try_visible_servant(servant, []))
        a.controller.post_click.assert_not_called()

    def test_duplicate_seen_before_filter_disables_shortcut_for_this_selection(self):
        a = self.a
        self.match.return_value = (.98, HIT[1], FACE, .002)
        a._find_servant_in_still_list = Mock(return_value=HIT)
        with patch.object(f.servant_copy, "choose", side_effect=ValueError("重卡")) as choose:
            self.assertFalse(a._replace_local_servants(indices=[2]))
        choose.assert_called_once()
        self.assertEqual(self.match.call_count, 1)
        a.controller.post_click.assert_not_called()

    def test_wrong_or_missing_member_after_click_never_retries(self):
        a = self.a
        a._detect_slots.return_value = self.before
        with self.assertRaisesRegex(ValueError, "身份"):
            a._replace_local_servants(indices=[2])
        a.controller.post_click.assert_called_once_with(738, 485)
        a._run_pipeline.assert_not_called()
        a.controller.post_swipe.assert_not_called()

    def test_insufficient_skills_stop_in_editor(self):
        a = self.a
        self.text[406, 102] = "10/10/1"
        with self.assertRaisesRegex(ValueError, "技能"):
            a._replace_local_servants(indices=[2])
        a.controller.post_click.assert_called_once_with(738, 485)
        a._run_pipeline.assert_not_called()
        a.context.run_task.assert_not_called()
        self.assertFalse(a._overview_members)

    def test_filtered_pick_waits_for_active_skills_on_editor_without_clicking_again(self):
        a = self.a
        self.match.side_effect = [None, HIT, HIT]
        obscured = a._shot.return_value.copy()
        obscured[410:425] = (230, 179, 50)
        a._shot.side_effect = [a._shot.return_value]*3 + [obscured] + [a._shot.return_value]*2
        self.assertTrue(a._replace_local_servants(indices=[2]))
        a._run_pipeline.assert_called_once_with("自动编队-筛选准备")
        a.controller.post_click.assert_called_once_with(738, 485)
        self.assertEqual(a._overview_members, {2: FACE})
        a.context.run_task.assert_not_called()

    def test_unconfirmed_click_or_return_never_starts_a_new_search(self):
        a = self.a
        for click_ok in (False, True):
            a.controller.post_click.reset_mock()
            a.controller.post_click.return_value.wait.return_value.succeeded = click_ok
            a._wait_for_selected_servant_return.return_value = False
            with self.assertRaisesRegex(ValueError, "未确认"):
                a._replace_local_servants(indices=[2])
            a.controller.post_click.assert_called_once_with(738, 485)
            a._run_pipeline.assert_not_called()

    def test_no_snapshot_checks_training_on_edit_page_after_list_selection(self):
        a = self.a
        self.unique.return_value = None
        a._find_servant_in_still_list = Mock(return_value=HIT)
        a._wait_for = Mock(return_value=True)
        a._wait_for_servant_replace_verify = Mock(return_value=(True, self.layout))
        with patch.object(f, "_rank_servant_list_cards", return_value=[HIT[:3]]):
            self.assertTrue(a._replace_local_servants(indices=[2]))
        a.controller.post_click.assert_called_once_with(738, 485)
        a.context.run_task.assert_not_called()
        self.assertEqual(a._overview_members, {2: FACE})
        self.assertFalse(a._selected_copies)


class LoginCardTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory()))
        self.account = {"tag": "test"}
        self.roster = {"servants": {"303200": 1}, "equips": {"9408800": 1}}
        self.box = {"accountTag": "test", "servants": {303200: deepcopy(CARD)},
                    "equips": {9408800: {"limitBreak": True}}}
        self.rows = {k: {str(i): {**v, "_observed": {key: ["login", 1] for key in v}}
                         for i, v in self.box[k].items()} for k in self.roster}
        self.caps = set()
        self.enterContext(patch("battle_editor.box_accounts.current", return_value=(self.home, self.account)))
        self.enterContext(patch("battle_editor.stat_import.read_details", return_value={"roster": self.roster}))
        self.enterContext(patch("battle_editor.box_scan.load", return_value=self.rows))
        self.enterContext(patch("battle_editor.weekly_progress.live_caps", return_value=self.caps))
        self.enterContext(patch.object(planner, "_account", return_value=self.box))

    def lookup(self, kind="servants", identity=303200, digest=None):
        meta = dict(region="CN", boxDigest=digest or planner.fingerprint(self.box))
        return planner.unique_login_card(self.home, meta, kind, identity)

    def test_missing_login_roster_cannot_prove_uniqueness(self):
        for details in (None, {}, {"roster": None}, {"roster": {"servants": []}}):
            with patch("battle_editor.stat_import.read_details", return_value=details):
                self.assertIsNone(self.lookup())

    def test_only_unique_matching_login_evidence_can_skip_filter(self):
        for kind, identity in (("servants", 303200), ("equips", 9408800)):
            self.assertEqual(self.lookup(kind, identity), self.box[kind][identity])
            for count in (0, 2, True, None):
                with patch.dict(self.roster[kind], {str(identity): count}):
                    self.assertIsNone(self.lookup(kind, identity))
            row = self.rows[kind][str(identity)]
            field = next(iter(row["_observed"]))
            with patch.dict(row["_observed"], {field: ["ocr", 2]}):
                self.assertIsNone(self.lookup(kind, identity))
            with patch.dict(row, {field: None}):
                self.assertIsNone(self.lookup(kind, identity))

    def test_account_changes_and_known_bond_caps_disable_shortcut(self):
        self.assertIsNone(self.lookup(digest="old"))
        with patch.dict(self.account, tag="other"):
            self.assertIsNone(self.lookup())
        for values in (dict(remaining=0), dict(bond_level=10, bond_limit=10)):
            with patch.dict(self.box["servants"][303200], values):
                self.assertIsNone(self.lookup())
        self.caps.add(303200)
        self.assertIsNone(self.lookup())
