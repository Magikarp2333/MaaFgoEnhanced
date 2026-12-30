"""本场助战强化证据与编队页双帧核验，无设备输入。"""
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

import numpy as np

import formation_test_support  # noqa: F401
from maa.agent.agent_server import AgentServer
with patch.object(AgentServer, "custom_action", lambda *a: lambda cls: cls):
    import merlin_skill_guard as guard
from test_support_fallback import Context
from battle.core.models import REQUIRED_FRAME_COUNT


FACE = "f_5008000.png"


class MerlinGuardTests(unittest.TestCase):
    def test_support_prefilter_checks_the_second_skill_position_only(self):
        frame = np.zeros((720, 1280, 3), np.uint8)
        frame[512:519, 911:917] = (80, 50, 23)
        self.assertFalse(guard.upgraded_marker(frame, 39, 350))
        frame[512:519, 911:917] = (25, 159, 243)
        self.assertTrue(guard.upgraded_marker(frame, 39, 350))
        self.assertFalse(guard.upgraded_marker(frame, 84, 350))
        self.assertFalse(guard.upgraded_marker(frame, 39, 552))
        self.assertFalse(guard.upgraded_marker(frame[:380], 39, 350))

    def setUp(self):
        self.ctx = Context(enabled=False)
        self.session = self.ctx.root, self.ctx.token
        self.addCleanup(guard.sessions.finish, *self.session)
        self.ctx.attach["resource_package"] = "cn"
        get = self.ctx.get_node_data
        self.ctx.get_node_data = lambda name: ({"attach": self.ctx.attach}
                                               if name == "资源包配置" else get(name))
        self.ctx.run_recognition = Mock(return_value=None)
        self.ctx.tasker.controller = Mock()
        self.image = np.full((720, 1280, 3), 190, np.uint8)
        self.image[410:425] = (80, 190, 220)
        self.reader = Mock()
        self.rows = [NS(slot=i, is_support=i == 3, servant_id="500800", status="identified",
                        matched_template="NarrowFigures/" + FACE) for i in range(1, 7)]
        self.reader.read_frame.return_value = self.rows
        self.read = Mock(side_effect=lambda image, roi: "10/10/10" if roi == (461, 406, 102, 30) else "")
        self.enterContext(patch.object(guard, "_reader", return_value=(self.reader, self.read)))
        self.enterContext(patch.object(guard.time, "sleep"))
        self.enterContext(patch.object(guard.mfaalog, "progress"))
        self.capture = self.enterContext(patch.object(guard, "capture", return_value=self.image))

    def select(self):
        battle = guard.sessions.begin_support_search(*self.session)
        guard.sessions.support_selected(*self.session, "500800", matched_template=FACE, merlin_plus_battle=battle)

    def test_only_reads_two_confirmation_frames_and_consumes_selection(self):
        self.select()
        guard.execute(self.ctx)
        self.assertEqual(self.reader.read_frame.call_count, 2)
        self.assertEqual(self.capture.call_count, 2)
        self.assertEqual(self.ctx.entries, ["羁绊换人-等待队伍确认"])
        self.assertFalse(self.ctx.tasker.controller.method_calls)
        with self.assertRaisesRegex(ValueError, "缺少本场"):
            guard.execute(self.ctx)

    def test_unverified_support_or_expired_battle_never_passes(self):
        for invalid in (lambda: guard.sessions.begin_support_search(*self.session),
                        lambda: guard.sessions.support_selected(*self.session, "500800", matched_template=FACE),
                        lambda: guard.sessions.set_support_fallback(*self.session, True),
                        lambda: guard.sessions.battle_started(*self.session, 2)):
            self.select()
            invalid()
            with self.assertRaisesRegex(ValueError, "缺少本场"):
                guard.execute(self.ctx)
        guard.sessions.support_selected(*self.session, "500800", matched_template=FACE, merlin_plus_battle=1)
        with self.assertRaisesRegex(ValueError, "缺少本场"):
            guard.execute(self.ctx)
        self.capture.assert_not_called()

    def test_selection_survives_normal_formation_update_and_capture(self):
        self.select()
        revision = guard.sessions.begin_update(*self.session)
        guard.sessions.publish_verified(*self.session, revision, tuple(self.rows))
        revision = guard.sessions.begin_capture(*self.session)
        for _ in range(REQUIRED_FRAME_COUNT):
            guard.sessions.append_frame(*self.session, revision, tuple(self.rows))
        guard.sessions.publish(*self.session, revision, tuple(self.rows), "cn")
        guard.execute(self.ctx)
        self.assertEqual(self.capture.call_count, 2)

    def test_hidden_or_changed_identity_cannot_pass(self):
        for key, bad in (("servant_id", "501900"), ("status", "unknown"), ("is_support", None),
                         ("matched_template", "NarrowFigures/f_5008003.png")):
            self.select()
            with patch.object(self.rows[2], key, bad), self.assertRaises(ValueError):
                guard.execute(self.ctx)
        self.read.assert_not_called()

    def test_rotation_back_to_active_requires_consecutive_frames(self):
        self.select()
        blue = self.image.copy()
        blue[410:425] = (220, 140, 60)
        self.capture.side_effect = [self.image, blue, self.image, self.image]
        guard.execute(self.ctx)
        self.assertEqual(self.capture.call_count, 4)

    def test_battle_change_during_verification_rejects_old_selection(self):
        self.select()

        def advance(*args):
            guard.sessions.battle_started(*self.session, 2)

        guard.time.sleep.side_effect = advance
        with self.assertRaisesRegex(ValueError, "会话"):
            guard.execute(self.ctx)

    def test_low_or_unreadable_skill_blocks_without_opening_any_page(self):
        for value in ("10/9/10", "10/10", ""):
            self.select()
            self.read.side_effect = lambda image, roi: value
            with self.assertRaisesRegex(ValueError, "二技能"):
                guard.execute(self.ctx)
        self.assertEqual(self.ctx.entries, ["羁绊换人-等待队伍确认"] * 3)
        self.assertFalse(self.ctx.tasker.controller.method_calls)

    def test_stopped_task_never_captures_or_presses(self):
        self.select()
        self.ctx.tasker.stopping = True
        with self.assertRaisesRegex(RuntimeError, "停止"):
            guard.execute(self.ctx)
        self.capture.assert_not_called()
        self.assertFalse(self.ctx.tasker.controller.method_calls)
