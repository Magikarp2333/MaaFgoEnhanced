"""In-memory replays. No adb, online accounts or live battles."""
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, call, patch

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "agent"), str(ROOT / "agent/custom")]
from battle.core.enums import Scene
from battle.perception.battle_settings import speed
from battle.runtime.battle_settings import BattleSettings, BattleSettingsError
from battle.runtime.skill_confirmation_reminder import SkillConfirmationReminders


def fixture(name):
    path = ROOT / "tests/fixtures/battle_preset_fallback_cn" / (name + ".png")
    return cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)


def menu(confirmation, fade):
    image = np.zeros((720, 1280, 3), np.uint8)
    image[92:130, 1157:1195] = 230
    for start, end in ((93, 129), (129, 93)):
        cv2.line(image, (1158, start), (1194, end), (20, 20, 20), 7)
    for y, enabled in ((380, confirmation), (448, fade)):
        if enabled is not None:
            cv2.circle(image, (898, y), 27, (236, 177, 40) if enabled else (99, 111, 112), -1)
            cv2.line(image, (888, y), (908, y), (230, 230, 230), 5)
    return image


def normal_speed(cards):
    frame = cards.copy()
    frame[43:79, 1107:1165] = 20
    frame[46:76, 1122:1146] = cards[46:76, 1112:1136]
    return frame


class BattleSettingsTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("battle.runtime.battle_settings.time.sleep"))
        self.settings = BattleSettings()
        self.main = fixture("main_after_cancel")
        self.cards = fixture("partial_cards")
        self.rt = NS(ctx=NS(tasker=NS(stopping=False), run_recognition=Mock(),
                            get_node_data=lambda key: {"attach": {"loaded_resource_package": "cn"}}),
                     controller=Mock(), _fresh_battle_frame=Mock())
        self.rt.ctx.run_recognition.side_effect = lambda name, image: NS(
            hit=name not in ("战斗_技能返回_覆盖层", "战斗设置-确认弹窗"))
        self.click = self.rt.controller.post_click

    def test_per_root_not_per_battle_or_shared_between_devices(self):
        store = SkillConfirmationReminders()
        store.task_started(1, "a")
        store.task_started(2, "b")
        self.rt._fresh_battle_frame.side_effect = [
            menu(True, False), menu(False, False), menu(False, True), self.main, self.cards,
        ]
        for _ in range(3):
            store.settings(1).prepare(self.rt, Scene.MAIN_BATTLE, self.main)
            store.settings(1).prepare(self.rt, Scene.COMMAND_SELECTION, normal_speed(self.cards))
        self.assertEqual(self.click.call_args_list, [
            call(1195, 207), call(898, 380), call(898, 448), call(1176, 111), call(1136, 61),
        ])
        self.assertEqual(self.rt._fresh_battle_frame.call_count, 5)
        self.assertFalse(store.settings(2).menu_checked)
        self.assertFalse(store.settings(2).speed_checked)
        store.stop_owner("b")
        self.assertTrue(store.settings(1).speed_checked)
        store.finish(1)
        self.assertFalse(store.settings(1).speed_checked)

    def test_already_correct_and_ambiguous_toggles_never_change(self):
        for panel in (menu(False, True), menu(None, None)):
            self.click.reset_mock()
            self.rt._fresh_battle_frame.side_effect = [panel, self.main]
            settings = BattleSettings()
            settings.prepare(self.rt, Scene.MAIN_BATTLE, self.main)
            settings.prepare(self.rt, Scene.COMMAND_SELECTION, self.cards)
            self.assertEqual(self.click.call_args_list, [call(1195, 207), call(1176, 111)])

    def test_first_switch_animation_can_hide_the_second_switch(self):
        self.rt._fresh_battle_frame.side_effect = [
            menu(True, False), menu(False, None), menu(False, True), self.main,
        ]
        self.settings.prepare(self.rt, Scene.MAIN_BATTLE, self.main)
        self.assertEqual(self.click.call_args_list, [
            call(1195, 207), call(898, 380), call(898, 448), call(1176, 111),
        ])

    def test_unknown_controls_are_not_polled_again_until_next_task(self):
        self.rt._fresh_battle_frame.side_effect = [menu(None, None), self.main]
        with patch("battle.runtime.battle_settings.read.speed", return_value=None) as read_speed:
            for _ in range(3):
                self.settings.prepare(self.rt, Scene.MAIN_BATTLE, self.main)
                self.settings.prepare(self.rt, Scene.COMMAND_SELECTION, self.cards)
        read_speed.assert_called_once()
        nodes = [args[0][0] for args in self.rt.ctx.run_recognition.call_args_list]
        self.assertEqual(nodes.count("战斗设置-技能使用确认"), 1)
        self.assertEqual(nodes.count("战斗设置-缩短敌人消失时间"), 1)
        self.assertEqual(self.click.call_args_list, [call(1195, 207), call(1176, 111)])

    def test_wrong_region_hidden_menu_and_overlay_do_not_click(self):
        self.rt.ctx.get_node_data = lambda key: {"attach": {"loaded_resource_package": "base"}}
        self.settings.prepare(self.rt, Scene.MAIN_BATTLE, self.main)
        self.rt.ctx.get_node_data = lambda key: {"attach": {"loaded_resource_package": "cn"}}
        BattleSettings().prepare(self.rt, Scene.MAIN_BATTLE, self.main // 2)
        self.rt.ctx.run_recognition.side_effect = lambda *args: NS(hit=True)
        BattleSettings().prepare(self.rt, Scene.MAIN_BATTLE, self.main)
        self.click.assert_not_called()

    def test_no_second_toggle_on_stale_frame_or_unknown_menu(self):
        for image, clicks in ((self.main, [call(1195, 207)]),
                              (menu(True, True), [call(1195, 207), call(898, 380)])):
            self.click.reset_mock()
            self.rt._fresh_battle_frame.return_value = image
            with self.assertRaises(BattleSettingsError):
                BattleSettings().prepare(self.rt, Scene.MAIN_BATTLE, self.main)
            self.assertEqual(self.click.call_args_list, clicks)

    def test_speed_rejects_half_a_double_arrow_and_unknown_shapes(self):
        self.assertEqual(speed(self.cards), 2)
        self.assertEqual(speed(normal_speed(self.cards)), 1)
        for x in (1110, 1137):
            half = self.cards.copy()
            half[43:79, x:x+26] = 0
            self.assertIsNone(speed(half))
        self.assertIsNone(speed(self.main))
        self.rt._fresh_battle_frame.return_value = normal_speed(self.cards)
        with self.assertRaises(BattleSettingsError):
            self.settings.prepare(self.rt, Scene.COMMAND_SELECTION, normal_speed(self.cards))
        self.click.assert_called_once_with(1136, 61)

    def test_recovery_checks_confirmation_only_and_only_once(self):
        self.rt._fresh_battle_frame.side_effect = [
            self.main, menu(True, False), menu(False, False), self.main,
        ]
        self.assertIs(self.settings.recover_confirmation(self.rt, cancelled=True), self.main)
        self.assertIsNone(self.settings.recover_confirmation(self.rt, cancelled=True))
        self.assertEqual(self.click.call_args_list, [call(1195, 207), call(898, 380), call(1176, 111)])

    def test_timeout_without_confirmation_never_retries(self):
        self.rt._fresh_battle_frame.return_value = self.main
        self.assertIsNone(self.settings.recover_confirmation(self.rt, cancelled=False))
        self.click.assert_not_called()

    def test_missed_popup_only_clicks_verified_cancel_then_changes_setting(self):
        self.rt.ctx.run_recognition.side_effect = lambda key, image: NS(
            hit=key != "战斗_技能返回_覆盖层", box=[410, 395, 60, 30])
        for cancelled in (False, True):
            self.click.reset_mock()
            self.rt._fresh_battle_frame.side_effect = [
                self.main // 2, self.main, menu(True, True), menu(False, True), self.main,
            ]
            self.assertIs(BattleSettings().recover_confirmation(self.rt, cancelled=cancelled), self.main)
            self.assertEqual(self.click.call_args_list,
                             [call(440, 410), call(1195, 207), call(898, 380), call(1176, 111)])

    def test_confirmation_already_off_and_stop_requested_do_not_recast(self):
        self.rt._fresh_battle_frame.side_effect = [self.main, menu(False, False), self.main]
        self.assertIsNone(self.settings.recover_confirmation(self.rt, cancelled=True))
        self.assertEqual(self.click.call_args_list, [call(1195, 207), call(1176, 111)])
        self.rt.ctx.tasker.stopping = True
        self.assertIsNone(BattleSettings().recover_confirmation(self.rt, cancelled=True))
        self.assertEqual(self.rt._fresh_battle_frame.call_count, 3)
