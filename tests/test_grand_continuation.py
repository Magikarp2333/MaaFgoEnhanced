"""冠位连续出击保留当前职介，仍用本轮画面确认助战。全程离线。"""
from dataclasses import replace
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, call, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_farm_grand_formation import Context, frame, job, support
from battle.core.models import FormationSlot
from battle.runtime.formation_session import CONTINUE_NODE, session_override, sessions


def first_page(tab="枪兵", top=174):
    image, boxes = frame("normal", "grand")
    x, y = support.CLASS_TABS[tab]
    image[y-30:y+31, x-30:x+31] = (255, 135, 5)
    image[top:top+50, 1249:1261] = 255
    return image, boxes


class GrandContinuationTests(unittest.TestCase):
    def setUp(self):
        self.ctx = Context(enabled=False)
        self.ctx.attach.update(farm_grand=True, farm_strict=True, chaldea_enabled=True, chaldea_import_source="test")
        self.key = self.ctx.root, self.ctx.token
        self.addCleanup(sessions.finish, *self.key)
        self.sleep = self.enterContext(patch.object(support.time, "sleep"))
        self.enterContext(patch.object(support, "fetch_share_data", return_value=(job(), 1, None)))
        self.enterContext(patch.object(support, "_resolve_resource_package", return_value="cn"))
        for key in ("error", "warning", "info", "diagnostic"):
            self.enterContext(patch.object(support.mfaalog, key))

        self.a = a = support.SupportAction()
        self.page = first_page()
        a._init_scale = Mock()
        a._get_detector = Mock()
        a._get_detector.return_value.detect.return_value = self.page[1]
        a._shot_base = Mock(return_value=self.page[0])
        a._tap = Mock(return_value=True)
        a._swipe = Mock(return_value=True)
        a._match_servant = Mock(return_value=True)
        a._match_level = Mock(return_value=True)
        a._match_np = Mock(return_value=True)
        a._ensure_skill_view = Mock(side_effect=lambda *args: args[-1])
        a._match_view = Mock(return_value="active")
        a._check_active_skills = Mock(return_value=True)

    def repeat(self, previous="304800", unknown=False):
        slots = tuple(FormationSlot(i, "identified", previous if i == 2 else "304800", is_support=i == 2)
                      for i in range(1, 7))
        if unknown:
            slots = slots[:-1] + (replace(slots[-1], status="unknown", servant_id=None),)
        original = sessions.publish_verified(*self.key, sessions.begin_update(*self.key), slots)
        self.assertTrue(sessions.prepare_continuation(*self.key))
        sessions.battle_started(*self.key, 2)
        return original

    def search(self):
        result = self.a.run(self.ctx, NS(node_name="Chaldea助战action", custom_action_param='{"source_mode":"chaldea"}'))
        self.assertTrue(result.success, support.mfaalog.error.call_args)

    def assert_switched(self):
        self.assertEqual(self.a._tap.call_args_list[:3], [call(self.ctx.tasker.controller, 296, 130)] * 3)
        self.assertEqual(self.sleep.call_args_list[-4:], [call(.5)] * 3 + [call(support.DETECT_RECHECK_DELAY)])

    def test_repeat_uses_current_pair_then_rechecks_grand_row_before_tap(self):
        original = self.repeat()
        self.search()
        self.assertEqual(self.a._tap.call_count, 1)
        self.sleep.assert_called_once_with(support.DETECT_RECHECK_DELAY)
        self.assertEqual(self.a._shot_base.call_count, 3)
        self.assertEqual(self.a._match_servant.call_count, 3)
        self.assertEqual(self.a._match_level.call_count, 3)
        self.assertEqual(self.a._match_np.call_count, 3)
        self.assertEqual(self.a._check_active_skills.call_count, 2)
        selected, battle = sessions.read(*self.key)
        self.assertEqual(battle, 2)
        self.assertIsNot(selected.slots[1], original.slots[1])
        self.assertEqual(selected.slots[1].servant_id, "304800")
        for i in (0, 2, 3, 4, 5):
            self.assertIs(selected.slots[i], original.slots[i])

    def test_changed_grand_row_before_tap_searches_a_new_page(self):
        self.repeat()
        image = self.page[0]
        normal, _ = frame("normal", "normal")
        self.a._shot_base.side_effect = [image, image, normal, image, image, image]
        self.search()
        self.a._swipe.assert_called_once()
        self.assertEqual(self.a._shot_base.call_count, 6)
        self.assertEqual(self.a._tap.call_count, 1)

    def test_wrong_tab_on_one_frame_discards_both_and_runs_standard_search(self):
        self.repeat()
        image = self.page[0]
        self.a._shot_base.side_effect = [image, first_page("剑士")[0], image, image, image]
        self.search()
        self.assert_switched()
        self.assertEqual(self.a._shot_base.call_count, 5)
        self.assertEqual(self.a._match_servant.call_count, 3)

    def test_uncertain_first_frame_avoids_unnecessary_detection_and_wait(self):
        self.repeat()
        image = self.page[0]
        self.a._shot_base.side_effect = [first_page(top=228)[0], image, image, image]
        self.search()
        self.assert_switched()
        self.assertEqual(self.a._get_detector.return_value.detect.call_count, 3)
        self.assertEqual(self.sleep.call_count, 4)

    def test_missing_second_frame_never_enters_matching(self):
        self.repeat()
        image = self.page[0]
        self.a._shot_base.side_effect = [image, None, image, image, image]
        self.search()
        self.assert_switched()
        self.assertEqual(self.a._match_servant.call_count, 3)

    def test_new_task_or_missing_continuation_uses_standard_search(self):
        self.search()
        self.assert_switched()
        self.assertEqual(self.a._shot_base.call_count, 3)

    def test_same_task_number_cannot_reuse_previous_token_or_battle(self):
        self.repeat()
        self.assertTrue(sessions.same_continuous_support(*self.key, 2, "304800"))
        self.assertFalse(sessions.same_continuous_support(*self.key, 3, "304800"))
        self.ctx.token = sessions.begin(self.ctx.root, repeat=True)
        self.addCleanup(sessions.finish, self.ctx.root, self.ctx.token)
        with self.assertRaisesRegex(ValueError, "expired"):
            sessions.same_continuous_support(*self.key, 2, "304800")
        self.search()
        self.assert_switched()

    def test_changed_support_uses_standard_search(self):
        self.repeat(previous="301200")
        self.search()
        self.assert_switched()

    def test_unresolved_member_uses_standard_search(self):
        self.repeat(unknown=True)
        self.search()
        self.assert_switched()

    def test_formation_edit_revokes_hint(self):
        self.repeat()
        sessions.begin_update(*self.key)
        self.search()
        self.assert_switched()
        with self.assertRaisesRegex(ValueError, "formation_update_pending"):
            sessions.read(*self.key)

    def test_marker_only_removes_delays_from_the_in_memory_operation(self):
        self.ctx.get_node_data = lambda name: {
            CONTINUE_NODE: {"max_hit": 1},
            "连续出击_继续": {"post_delay": 2000, "next": ["[JumpBack]全局-战前吃体力", "全局空节点"]},
        }.get(name, {})
        override = session_override(self.ctx.token, self.ctx)
        self.assertEqual(override[CONTINUE_NODE], {"pre_delay": 0, "post_delay": 0})
        self.assertEqual(override["连续出击_继续"], {
            "next": [f"[JumpBack]{CONTINUE_NODE}", "[JumpBack]全局-战前吃体力", "全局空节点"]})


if __name__ == "__main__":
    unittest.main()
