"""Synthetic recognition and bounded action tests, without an emulator."""
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "agent"), str(ROOT / "agent/custom")]
from event_tools import Event, Step, cell
from battle.runtime.recovery import recover
from battle.runtime.run_policy import count_icons


def controller(frames):
    control = Mock()
    control.post_screencap.return_value.wait.return_value.get.side_effect = frames
    for fn in (control.post_start_app, control.post_stop_app, control.post_click):
        fn.return_value.wait.return_value.succeeded = True
    return SimpleNamespace(tasker=SimpleNamespace(controller=control, stopping=False))


class EventTests(unittest.TestCase):
    def setUp(self):
        self.rng = np.random.default_rng(112)
        self.icons = {}

    def icon(self, key):
        if key not in self.icons:
            self.icons[key] = self.rng.integers(0, 255, (18, 18, 3), dtype=np.uint8)
        return self.icons[key]

    def frame(self, *names):
        img = np.zeros((720, 1280, 3), dtype=np.uint8)
        for i, name in enumerate(names):
            img[40:58, 50+70*i:68+70*i] = self.icon(name)
        return img

    def event(self, mode, **config):
        event = Event(mode, {"limit": 1, **config})
        event.lookup = self.icon
        return event

    def test_filtered_mining_confirms_both_frames_and_only_one_dig(self):
        event = self.event("mine", items=["bone"])
        board = self.frame("board")
        x, y = cell(1, 3)
        board[y-9:y+9, x-9:x+9] = self.icon("bone")
        result = self.frame("result")
        ctx = controller([board, self.frame(), board, board, result, result])
        with patch("event_tools.time.sleep"):
            self.assertEqual(event.run(ctx), "limit")
        clicks = ctx.tasker.controller.post_click.call_args_list
        self.assertEqual([c.args for c in clicks], [(x, y), (59, 49)])
        self.assertEqual(event.completed, 1)

    def test_mining_no_targets_or_tools(self):
        event = self.event("mine", items=["bone"])
        self.assertEqual(event.scan(self.frame("board")), Step("no_targets", terminal=True))
        self.assertTrue(event.scan(self.frame("insufficient", "board")).terminal)
        with self.assertRaises(ValueError):
            self.event("mine", oneClick=True, items=["bone"])

    def test_chocolate_side_ten_story_and_warehouse(self):
        event = self.event("chocolate", side="male", ten=True, skip=True)
        self.assertTrue(event.scan(self.frame("full", "male")).terminal)
        for expected, image in (("male", ("male",)), ("random", ("maleSelected", "random")),
                                ("ten", ("ten", "exchange")), ("exchange", ("exchange", "tenSelected")),
                                ("skip", ("skip",)), ("skipConfirm", ("skipConfirm",)),
                                ("result", ("result",)), ("received", ("maleSelected", "random"))):
            step = event.scan(self.frame(*image))
            self.assertEqual(step.name, expected)
            event.advance(step)
        self.assertEqual(event.completed, 1)

    def test_tower_and_ooku(self):
        for mode, screens in (("tower", ("floor", "autoParty", "accept", "go")), ("ooku", ("path", "next", "go"))):
            event = self.event(mode)
            self.assertIsNone(event.scan(self.frame("battle")))
            for name in screens:
                step = event.scan(self.frame(name))
                self.assertEqual(step.name, name)
                event.advance(step)
            self.assertEqual(event.scan(self.frame("battle")), Step("fight"))
            ctx = controller([])
            ctx.clear_hit_count = Mock()
            ctx.run_task = Mock()
            event.fight(ctx)
            self.assertEqual([c.args[0] for c in ctx.run_task.call_args_list], ["原生自动战斗入口", "结束战斗_不回主界面"])
        self.assertTrue(self.event("ooku").scan(self.frame("repeat", "next")).terminal)

    def test_recovery_requires_positive_evidence_and_stops_on_movement(self):
        with patch("battle.runtime.recovery.template", side_effect=lambda group, name: self.icon(name)), \
             patch("battle.runtime.recovery.time.sleep"):
            ctx = controller([self.frame("cn-launcher")]*2)
            self.assertTrue(recover(ctx, {"layer": "cn", "launcher": True}))
            ctx.tasker.controller.post_start_app.assert_called_once_with("com.bilibili.fatego")
            ctx.tasker.controller.post_stop_app.assert_not_called()
            ctx = controller([self.frame("jp-frozen"), self.frame()])
            self.assertFalse(recover(ctx, {"layer": "jp", "frozenSeconds": 60}))
            ctx.tasker.controller.post_stop_app.assert_not_called()
            ctx = controller([self.frame("jp-frozen")]*46)
            self.assertTrue(recover(ctx, {"layer": "jp", "frozenSeconds": 45}))
            ctx.tasker.controller.post_stop_app.assert_called_once_with("com.aniplex.fategrandorder")

    def test_ce_only_first_two_rows(self):
        icon = self.icon("ce")
        image = self.frame()
        image[126:144, 220:238] = image[490:508, 220:238] = icon
        self.assertEqual(count_icons(image, {"ce5": icon, "item": icon}), {"ce5": 1, "item": 2})
