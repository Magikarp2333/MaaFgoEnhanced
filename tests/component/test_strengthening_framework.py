"""国日服强化列表真实OCR回放；无设备、无触控。"""
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np
from maa.custom_action import CustomAction
from maa.tasker import Tasker

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "agent"), str(ROOT / "agent/custom")]
from strengthening_recognition import StrengtheningEntry, StrengtheningScan
from strengthening_action import StrengtheningRunner, bond_stops
from main_story_action import StoryStopped
from test_main_story_framework import FrameworkResources, ScreenController


class StrengtheningFrameworkTests(FrameworkResources, unittest.TestCase):
    def probe(self, image, callback, server="cn"):
        resource = self.resource(server)
        resource.register_custom_recognition("strengthening_entry", StrengtheningEntry())
        resource.register_custom_recognition("strengthening_scan", StrengtheningScan())
        outcomes, errors = [], []

        class Probe(CustomAction):
            def run(self, context, argv):
                try:
                    outcomes.append(callback(context))
                    return True
                except Exception as exc:
                    errors.append(repr(exc))
                    return False

        resource.register_custom_action("strengthening_probe", Probe())
        controller = ScreenController(image)
        self.assertTrue(controller.post_connection().wait().succeeded)
        tasker = Tasker()
        self.assertTrue(tasker.bind(resource, controller))
        try:
            status = tasker.post_task("strengthening_probe", {
                "strengthening_probe": {"action": {"type": "Custom", "param": {
                    "custom_action": "strengthening_probe"}}, "on_error": []}
            }).wait()
            self.assertTrue(status.succeeded, errors)
            self.assertEqual(controller.clicks, [])
            self.assertEqual(controller.swipes, [])
            return outcomes[0]
        finally:
            tasker.post_stop().wait()

    def fixture(self, name="cn_list.png"):
        return cv2.imdecode(np.fromfile(ROOT / "tests/fixtures/strengthening" / name, np.uint8), 1)

    def test_lists_and_download_dialog_are_not_terminal(self):
        def check(ctx):
            runner = StrengtheningRunner(ctx)
            for name in ("cn_list.png", "jp_list.png", "cn_download_error.png", "jp_formation_start.png"):
                self.assertFalse(runner.reco("强化-结算终端", self.fixture(name)), name)
        self.probe(self.fixture(), check)

    @unittest.skipUnless(os.environ.get("MAAFGO_RANK_SETTLEMENT_FRAMES"), "需本机强化关结算截图")
    def test_recorded_terminal_return_and_incomplete_rewards(self):
        """指向本机 natural-dual-1227。a3 没留下一步原图，借用 a2 的同类画面。"""
        import auto_battle_action as combat
        folder = Path(os.environ["MAAFGO_RANK_SETTLEMENT_FRAMES"])

        def frame(name):
            image = cv2.imdecode(np.fromfile(folder / name, np.uint8), 1)
            return cv2.resize(image, (1280, 720), interpolation=cv2.INTER_LINEAR)

        pre, loot, home, post, gate, panel, xp = map(frame, (
            "a3-1/pre.png", "r2loot-1.png", "r3done-1.png", "a3-1/post.png",
            "endgate-1.png", "n3-1.png", "r2xp-1.png",
        ))

        def check(ctx):
            root = ctx.get_task_job().job_id
            for label, sequence, won, limit, expected in (
                ("终端", [loot, home, post], True, 3, 1),
                ("列表", [loot, panel, panel], True, 1, 1),
                ("无奖励证据", [home, post], True, 3, 0),
                ("未胜利", [loot, home, post], False, 3, 0),
                ("断线", [loot, home, self.fixture("cn_download_error.png")], True, 3, 0),
                ("迦门", [loot, gate, gate], True, 3, 0),
                ("单帧终端", [loot, home], True, 3, 0),
                ("结算中", [loot, xp], True, 3, 0),
            ):
                bond_stops.begin(root)
                try:
                    runner = StrengtheningRunner(ctx)
                    runner.frame = Mock(side_effect=[pre, *sequence])
                    runner.clock = lambda: float(runner.frame.call_count)
                    runner.limit, runner.timeout = limit, len(sequence)
                    runner.pause, runner.action = Mock(), Mock()
                    runner.enter = Mock(side_effect=AssertionError("unexpected enter"))
                    runner.locate = Mock(side_effect=AssertionError("unexpected scan"))

                    def fight():
                        with patch.object(combat, "AutoBattleRuntime") as runtime, \
                                patch.object(combat, "inspect_victory_settlement"):
                            runtime.return_value.run.return_value = NS(
                                ok=True, reason="victory" if won else "defeat", turns=3)
                            result = combat.AutoBattleAction().run(
                                runner.ctx, NS(custom_action_param="{}", node_name="原生自动战斗入口"))
                            self.assertTrue(result.success)

                    runner.fight = Mock(side_effect=fight)
                    with patch("main_story_action.check_settlement_bond_stop"), \
                            patch("strengthening_action.publish") as progress:
                        if expected:
                            runner.run()
                        else:
                            with self.assertRaises(StoryStopped, msg=label):
                                runner.run()
                    self.assertEqual((runner.completed, runner.battles), (expected, expected), label)
                    self.assertEqual(progress.call_args.kwargs["completed"], expected, label)
                    runner.fight.assert_called_once()
                    actions = [c.args[0] for c in runner.action.call_args_list]
                    if label != "结算中":
                        self.assertEqual(actions, [] if label == "无奖励证据" else ["作战成功_结束战斗"], label)
                finally:
                    bond_stops.finish(root)

        self.probe(pre, check)

    def test_jp_list_reads_discounted_and_regular_ap_without_defaulting_to_zero(self):
        image = self.fixture("jp_list.png")
        def check(ctx):
            runner = StrengtheningRunner(ctx)
            self.assertTrue(runner.panel(image))
            self.assertEqual(runner.list_label, "強化クエスト")
            result = ctx.run_recognition("强化-条目扫描", image)
            raw = result.best_result.detail
            report = json.loads(raw) if isinstance(raw, str) else raw
            self.assertEqual([e["ap_cost"] for e in report["entries"]], [11, 23, 23], report)
            self.assertEqual(report["uncertain_count"], 0, report)
            self.assertIn("沖田", report["entries"][0]["title"])
        self.probe(image, check, "jp")

    def test_cn_and_jp_list_titles_do_not_cross_match(self):
        for server, name in (("cn", "jp_list.png"), ("jp", "cn_list.png")):
            image = self.fixture(name)
            self.probe(image, lambda ctx: self.assertFalse(StrengtheningRunner(ctx).panel(image)), server)

    def test_jp_completed_servant_disappears_and_next_entries_keep_their_ap_costs(self):
        image = self.fixture("jp_list_after_completion.png")
        def check(ctx):
            self.assertTrue(StrengtheningRunner(ctx).panel(image))
            result = ctx.run_recognition("强化-条目扫描", image)
            raw = result.best_result.detail
            report = json.loads(raw) if isinstance(raw, str) else raw
            self.assertEqual([e["ap_cost"] for e in report["entries"]], [23, 23, 21], report)
            self.assertIn("玉藻", report["entries"][0]["title"])
            self.assertTrue(all("沖田" not in e["title"] for e in report["entries"]))
            self.assertEqual(report["uncertain_count"], 0, report)
        self.probe(image, check, "jp")

    def test_real_list_selects_first_unfinished_small_quest(self):
        def check(ctx):
            runner = StrengtheningRunner(ctx)
            self.assertTrue(runner.panel(self.fixture()))
            self.assertFalse(runner.on_map(self.fixture()))
            result = ctx.run_recognition("强化-条目扫描", self.fixture())
            raw = result.best_result.detail
            detail = json.loads(raw) if isinstance(raw, str) else raw
            self.assertEqual(len(detail["entries"]), 3, detail)
            self.assertEqual(detail["uncertain_count"], 0, detail)
            self.assertIn("织田信长", detail["entries"][0]["title"])
            self.assertEqual(detail["entries"][0]["box"][0], 950)
        self.probe(self.fixture(), check)

    def test_cn_list_title_with_ocr_noise_still_requires_visible_header_and_close(self):
        # 2026-11-21 打包版误停截图，仅保留两处识别区域，OCR 会读成「.强化任务」。
        header = self.fixture("cn_list_title_ocr_noise.png")
        image = np.zeros((720, 1280, 3), np.uint8)
        image[:header.shape[0]] = header
        dimmed = (image * .55).astype(np.uint8)
        no_close = image.copy()
        no_close[:90, :175] = 0

        def check(ctx):
            runner = StrengtheningRunner(ctx)
            self.assertTrue(runner.panel(image))
            self.assertFalse(runner.panel(dimmed))
            self.assertFalse(runner.panel(no_close))
            self.assertFalse(runner.reco("幕间-列表界面", image))
            self.assertFalse(runner.reco("结算-已返回幕间列表", image))

        self.probe(image, check)

    def test_wrong_page_preserves_screen_and_stops(self):
        def check(ctx):
            with self.assertRaisesRegex(StoryStopped, "强化任务"):
                StrengtheningRunner(ctx).run()
        self.probe(np.zeros((720, 1280, 3), np.uint8), check)

    def test_real_jp_support_and_formation_start_resume_current_quest(self):
        for name in ("jp_support_start.png", "jp_formation_start.png"):
            with self.subTest(page=name):
                image = self.fixture(name)
                def check(ctx):
                    runner = StrengtheningRunner(ctx)
                    runner.limit = 1
                    runner.fight = Mock()
                    runner.settle = Mock()
                    runner.locate = Mock()
                    runner.enter = Mock()
                    with patch("strengthening_action.bond_stops.battle_started"):
                        self.assertIn("完成 1", runner.run())
                    runner.fight.assert_called_once()
                    runner.settle.assert_called_once()
                    runner.locate.assert_not_called()
                    runner.enter.assert_not_called()
                    self.assertEqual(runner.completed, 1)
                self.probe(image, check, "jp")

    def test_battle_and_download_dialog_are_not_mistaken_for_supported_start_pages(self):
        frames = (self.fixture("cn_download_error.png"),
                  cv2.imdecode(np.fromfile(ROOT / "tests/fixtures/battle_preset_fallback_cn/main_after_cancel.png", np.uint8), 1))
        for image in frames:
            def check(ctx):
                runner = StrengtheningRunner(ctx)
                runner.fight = Mock()
                with self.assertRaisesRegex(StoryStopped, "助战选择或编队确认"):
                    runner.run()
                runner.fight.assert_not_called()
            self.probe(image, check)

    def test_quest_limit_is_isolated_and_validated(self):
        def check(ctx):
            ctx.override_pipeline({"强化-配置": {"attach": {"quest_limit": 2}},
                                   "主线-配置": {"attach": {"use_spirit_stone": True}}})
            runner = StrengtheningRunner(ctx)
            self.assertEqual(runner.limit, 2)
            self.assertFalse(runner.use_spirit_stone)
            self.assertTrue(ctx.get_node_data("主线-配置")["attach"]["use_spirit_stone"])
            ctx.override_pipeline({"强化-配置": {"attach": {"quest_limit": 0}}})
            with self.assertRaisesRegex(ValueError, "挑战次数上限"):
                StrengtheningRunner(ctx)
        self.probe(self.fixture(), check)

    def test_download_error_uses_existing_retry_button_with_limit(self):
        image = cv2.imdecode(np.fromfile(ROOT / "tests/fixtures/strengthening/cn_download_error.png", np.uint8), 1)
        def check(ctx):
            runner = StrengtheningRunner(ctx)
            runner.action = Mock()
            for _ in range(3):
                self.assertTrue(runner.interrupt(image, entering=True))
            self.assertEqual(runner.action.call_count, 3)
            self.assertEqual(runner.action.call_args.args[0], "进本-断网重连")
            with self.assertRaisesRegex(StoryStopped, "重试连接3次"):
                runner.interrupt(image, entering=True)
            self.assertEqual(runner.action.call_count, 3)
            self.assertFalse(runner.panel(image))
        self.probe(image, check)
