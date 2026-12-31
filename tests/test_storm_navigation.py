"""Offline CN Grand return route. No controller, account or network."""
from collections import Counter
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, call, patch

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tests"), str(ROOT / "agent"), str(ROOT / "agent/custom")]
from test_farm_grand_route import CARD, TITLE, quest, word
from farm_route_action import LogTour
import storm_navigation as nav


class StormNavigation(unittest.TestCase):
    def setUp(self):
        self.day = nav.routes.cn_day()
        self.stage = nav.routes.grand_stage(quest(), self.day)
        self.policy = nav.run_policy.RunPolicy(storm_exchange=dict(stage=self.stage, day=self.day))
        self.scanner = scanner = Mock()
        self.tour = LogTour(scanner, ROOT, "identify")
        self.tour.tap = Mock()
        self.tour._grand_words = Mock(side_effect=lambda im, _, line=False: CARD[:1 if line else 2])
        self.ctx = scanner.context
        self.ctx.get_task_job.return_value.job_id = 123
        self.ctx.tasker.stopping = False
        self.hits = Counter()
        self.ctx.clear_hit_count.side_effect = lambda n: self.hits.pop(n)
        self.ctx.get_hit_count.side_effect = self.hits.__getitem__
        self.ctx.run_task.side_effect = self.run_child
        self.ctx.run_recognition.side_effect = lambda n, im: Mock(
            hit=(n, im) in (("戴冠战-体力不足", "prompt"), ("进本-点击任务开始", "dialog")),
            box=[780, 550, 120, 30])
        scanner._marker.side_effect = lambda n, im: n in {
            "home": ("幕间-主界面确认", "个人库存-打开菜单"),
            "dialog": ("戴冠战-确定弹窗有打开",),
            "support": ("冠位戴冠战-助战确认",),
            "list": ("全局-苹果接续-列表", "冠位戴冠战-助战确认"),
            "empty": ("OrdealCall-风暴罐不足", "全局-苹果接续-列表"),
        }.get(im, ())
        self.enterContext(patch.dict(nav.run_policy.ACTIVE, {123: self.policy}))
        self.enterContext(patch("battle_editor.farm.laplace.PublicData.get", return_value=quest()))
        self.enterContext(patch("box_tour.time.sleep"))
        self.enterContext(patch("battle.runtime.progress.publish"))
        self.refills = []

    def run_child(self, name, pipeline_override):
        if name == "冠位戴冠战-开始":
            self.assertEqual(pipeline_override["冠位戴冠战-职介"]["template"], ["grand/grand_lancer.png"])
            self.assertFalse(any(self.hits[n] for n in nav._ROUTE_HITS))
            self.hits.update(nav._ROUTE_HITS)
        else:
            self.assertEqual(name, "全局-苹果接续-执行")
            self.assertEqual(pipeline_override[name]["attach"]["preferred"], "custom")
            self.assertEqual(pipeline_override["全局-苹果接续-普通苹果耗尽"]["action"]["type"], "DoNothing")
            active = nav.run_policy.ACTIVE[123]
            self.assertIs(active, self.policy)
            apple = nav.budget_order({}, active)[0]
            self.refills.append(apple)
            active.reserve(apple, active.apples[apple])
        return Mock(status=Mock(succeeded=True))

    def enter(self, *after_card):
        self.scanner._frame.side_effect = [im for im in ("home", "card", *after_card) for _ in range(2)]
        with patch.object(nav, "_dialog", return_value=True):
            return nav.enter(self.tour, self.stage, self.day, self.policy)

    def test_two_batches_same_root_reset_only_route_counts_and_share_apples(self):
        self.policy.apples.update(gold=1, silver=1, copper=1, blue=1)
        self.policy.spent.update(gold=1)
        self.hits["连续出击_继续"] = 2
        self.assertEqual(self.enter("prompt", "list", "dialog", "support"), self.stage)
        self.assertEqual(self.enter("dialog", "list", "list", "dialog", "support"), self.stage)
        self.assertEqual(self.refills, ["silver", "copper", "blue"])
        self.assertEqual(self.policy.spent, self.policy.apples)
        self.assertEqual(self.hits["连续出击_继续"], 2)
        self.assertEqual(self.tour.tap.call_args_list, [call(910, 137), call(840, 565), call(840, 565)] * 2)
        with self.assertRaisesRegex(nav.RefillUnconfirmed, "用尽"):
            self.enter("list")
        self.assertEqual(len(self.refills), 3)

    def test_prompt_cannot_spend_without_authority_or_bypass_dialog(self):
        for state in ("prompt", "list", "empty", "support"):
            error = nav.RefillUnconfirmed if state in ("prompt", "list") else ValueError
            with self.subTest(state=state), self.assertRaises(error):
                self.enter(state)
            self.tour.tap.assert_called_once_with(910, 137)
            self.tour.tap.reset_mock()
        self.policy.apples["gold"] = 1
        with self.assertRaisesRegex(ValueError, "风暴罐不足"):
            self.enter("empty")
        self.assertFalse(self.refills)
        with self.assertRaisesRegex(ValueError, "未确认目标"):
            self.enter("list", "support")
        self.assertEqual(self.refills, ["gold"])

    def test_unchanged_start_button_is_not_tapped_twice_before_refill(self):
        self.policy.apples["gold"] = 1
        self.assertEqual(self.enter("dialog", "dialog", "list", "support"), self.stage)
        self.assertEqual(self.refills, ["gold"])
        self.assertEqual(self.tour.tap.call_args_list, [call(910, 137), call(840, 565)])

    def test_bad_stock_and_repeated_ap_popup_stop_without_resetting_spent(self):
        for stock in (True, 0, 10, 1.0):
            with self.subTest(stock=stock), self.assertRaisesRegex(ValueError, "库存"):
                nav.enter(self.tour, self.stage, self.day, self.policy, expected_stock=stock)
        self.ctx.run_task.assert_not_called()
        self.policy.apples["copper"] = 9
        with self.assertRaisesRegex(nav.RefillUnconfirmed, "仍显示"):
            self.enter(*(["list"] * 5))
        self.assertEqual(self.policy.spent["copper"], 4)

    def test_foreign_budget_stone_wrong_stage_or_stale_day_never_navigate(self):
        for change in (dict(apples={"colorful": 1}), dict(storm_exchange=None),
                       dict(storm_exchange=dict(day="2000-01-01", stage=self.stage)),
                       dict(storm_exchange=dict(day=self.day, stage=dict(self.stage, stormPods=0)))):
            with self.subTest(change=change), patch.multiple(self.policy, **change), self.assertRaises(ValueError):
                self.enter("dialog", "support")
        with patch.dict(nav.run_policy.ACTIVE, {}, clear=True), self.assertRaises(ValueError):
            self.enter("dialog", "support")
        self.ctx.run_task.assert_not_called()

    def test_missing_entrance_or_uncleared_hit_cannot_select_a_card(self):
        self.ctx.run_task.side_effect = None
        self.ctx.run_task.return_value.status.succeeded = True
        with self.assertRaisesRegex(ValueError, "入口"):
            self.enter("dialog", "support")
        self.ctx.clear_hit_count.side_effect = lambda _: False
        self.hits["冠位戴冠战列表"] = 1
        with self.assertRaisesRegex(RuntimeError, "重置"):
            self.enter("dialog", "support")
        self.tour.tap.assert_not_called()

    def test_child_success_without_exact_one_or_with_stop_node_is_rejected(self):
        self.policy.apples.update(copper=3)
        self.ctx.run_task.side_effect = None
        self.ctx.run_task.return_value.status.succeeded = True
        for amount, stop in ((0, False), (2, False), (1, True)):
            def consume(*args, **kwargs):
                self.policy.spent["copper"] = amount
                self.hits["全局-苹果接续-普通苹果耗尽"] = int(stop)
                return self.ctx.run_task.return_value
            self.policy.spent.clear()
            self.ctx.run_task.side_effect = consume
            with self.subTest(amount=amount, stop=stop), self.assertRaisesRegex(nav.RefillUnconfirmed, "补体"):
                nav._refill(self.ctx, self.policy, ["copper"])
            self.assertEqual(self.policy.spent["copper"], amount)

    def test_isolated_strokes_never_infer_difficulty_from_target(self):
        for width, count, expected in ((2, 1, "Ⅰ"), (2, 2, "Ⅱ"), (2, 3, "Ⅲ"), (2, 4, ""), (5, 1, ""), (1, 0, "")):
            image = np.zeros((720, 1280, 3), np.uint8)
            image[130:145, 790:948] = 255
            for i in range(count):
                image[131:144, 968+i*4:968+i*4+width] = 255
            items = nav._card_words(image, [word(TITLE[:-1])])
            self.assertEqual(items[0]["text"], TITLE[:-1] + expected)

    def test_dialog_requires_exact_title_ap_consumption_and_positive_stock(self):
        image = np.zeros((720, 1280, 3), np.uint8)
        with patch.object(nav, "inspect_quest_frame") as read, patch.object(nav, "load_reader") as reader:
            for name, ap, cost, stock, valid in (
                    (TITLE, 40, 1, 2, True), (TITLE+"I", 40, 1, 2, False),
                    (TITLE, 20, 1, 2, False), (TITLE, 40, 2, 2, False), (TITLE, 40, 1, 0, False),
                    (TITLE, 40, 1, 1, False)):
                read.return_value = dict(screen="confirm", lines=[name, f"AP{ap}", "风暴罐"])
                reader.return_value.read.side_effect = [(f"风暴罐消耗：{cost}", .99), (f"风暴罐持有：{stock}", .99)]
                self.assertEqual(nav._dialog(image, ROOT, self.stage, 2), valid)
