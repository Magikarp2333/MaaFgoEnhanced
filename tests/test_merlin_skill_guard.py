"""Synthetic skill rows and a fake task context. No screenshot or device needed."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

import numpy as np

import formation_test_support  # noqa: F401
from maa.agent.agent_server import AgentServer
with patch.object(AgentServer, "custom_action", lambda *a: lambda cls: cls):
    import merlin_skill_guard as guard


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
        self.ref = np.random.default_rng(1450).integers(0, 256, (720, 1280), dtype=np.uint8)
        self.ctx = Mock()
        self.ctx.tasker.stopping = False
        self.ctx.get_node_data.return_value = {"attach": {"resource_package": "cn"}}
        self.ctx.run_task.return_value = NS(status=NS(succeeded=True))
        self.ctx.run_recognition.return_value = None
        self.reader = Mock()
        self.rows = [NS(slot=i, is_support=i == 3, servant_id="500800", status="identified") for i in range(1, 7)]
        self.reader.read_frame.return_value = self.rows
        self.enterContext(patch.object(guard, "_reader", return_value=self.reader))
        self.enterContext(patch.object(guard.time, "sleep"))
        self.enterContext(patch.object(guard.mfaalog, "progress"))

    def test_movable_row_requires_name_skill_number_plus_level_and_upgrade_mark(self):
        shifted = self.ref.copy()
        shifted[188:] = np.roll(shifted[188:], 121, axis=0)
        self.assertEqual(guard._detail(shifted, self.ref)[0], 309)
        for x, y, width, height in [(1142, 5, 108, 55), (4, 5, 67, 71), (1183, 62, 68, 25),
                                     (535, 191, 76, 28), (847, 189, 27, 29),
                                     (927, 189, 41, 30), (968, 188, 34, 31)]:
            with self.subTest(x=x):
                bad = self.ref.copy()
                bad[y:y+height, x:x+width] = 0
                self.assertFalse(guard._detail(bad, self.ref))

    def test_reference_is_local_and_reviewed(self):
        with TemporaryDirectory() as folder, patch.object(guard, "ROOT", Path(folder).resolve()):
            with self.assertRaises(ValueError):
                guard.execute(self.ctx)
            path = guard.ROOT / "config/Tactics/support/merlinplus.jpg"
            path.parent.mkdir(parents=True)
            path.write_bytes(b"unverified")
            with self.assertRaises(ValueError):
                guard.execute(self.ctx)
        self.ctx.run_task.assert_not_called()

    def run_frames(self, frames):
        with (patch.object(guard, "_reference", return_value=self.ref),
              patch.object(guard, "_shot", side_effect=[np.repeat(f[:, :, None], 3, 2) for f in frames])):
            guard.execute(self.ctx)

    def tasks(self):
        return [c.args[0] for c in self.ctx.run_task.call_args_list]

    def test_adb_shell_holds_one_point_and_still_verifies_the_skill(self):
        self.ctx.tasker.controller.info = {"type": "adb", "input_methods": 1}
        self.run_frames([self.ref] * 6)
        press = self.ctx.run_task.call_args_list[1].kwargs["pipeline_override"]["梅林强化检查-Swipe"]
        self.assertEqual(press["action"], {"type": "Swipe", "param": {
            "begin": [538, 277, 1, 1], "end": [538, 277, 1, 1], "duration": 1450}})
        self.assertIn("梅林强化检查-关闭入口", self.tasks())

    def test_success_requires_new_checks_each_time(self):
        initial = self.ref.copy()
        initial[176:] = 0
        self.run_frames([self.ref]*2 + [initial]*2 + [self.ref]*4)
        self.assertEqual(self.tasks(), ["羁绊换人-等待队伍确认", "梅林强化检查-LongPress",
                                        "梅林强化检查-Swipe", "梅林强化检查-关闭入口", "羁绊换人-等待队伍确认"])
        self.assertEqual(self.reader.read_frame.call_count, 4)
        close = self.ctx.run_task.call_args_list[3].kwargs["pipeline_override"]["梅林强化检查-确认关闭"]
        self.assertEqual(close["recognition"]["type"], "TemplateMatch")
        self.assertEqual(close["on_error"], [])
        self.rows[2].is_support = False
        self.rows[1].is_support = True
        with self.assertRaisesRegex(ValueError, "三号位"):
            self.run_frames([self.ref])
        self.assertEqual(self.tasks().count("梅林强化检查-LongPress"), 1)

    def test_stopped_or_wrong_identity_never_long_presses(self):
        for key, value in (("servant_id", "501900"), ("status", "unknown"), ("is_support", None)):
            previous = getattr(self.rows[2], key)
            setattr(self.rows[2], key, value)
            with self.subTest(field=key), self.assertRaises(ValueError):
                self.run_frames([self.ref])
            setattr(self.rows[2], key, previous)
        self.ctx.tasker.stopping = True
        with self.assertRaises(RuntimeError):
            self.run_frames([])
        self.assertNotIn("梅林强化检查-LongPress", self.tasks())

    def test_unknown_page_and_disappearing_header_never_blind_close(self):
        with self.assertRaisesRegex(ValueError, "保留现场"):
            self.run_frames([self.ref]*3 + [np.zeros_like(self.ref)]*13)
        self.assertNotIn("梅林强化检查-关闭入口", self.tasks())
        self.assertNotIn("梅林强化检查-Swipe", self.tasks())

    def test_five_swipes_max_and_no_escape_on_missing_upgrade(self):
        weak = self.ref.copy()
        weak[188:219, 968:1002] = 0
        with self.assertRaisesRegex(ValueError, "未识别到强化"):
            self.run_frames([self.ref]*2 + [weak]*12)
        self.assertEqual(self.tasks().count("梅林强化检查-Swipe"), 5)
        self.assertNotIn("梅林强化检查-关闭入口", self.tasks())

    def test_failed_close_does_not_pass(self):
        self.ctx.run_task.side_effect = [NS(status=NS(succeeded=True))]*2 + [None]
        with self.assertRaisesRegex(ValueError, "禁止盲退"):
            self.run_frames([self.ref]*4)
        self.assertEqual(self.tasks()[-1], "梅林强化检查-关闭入口")
