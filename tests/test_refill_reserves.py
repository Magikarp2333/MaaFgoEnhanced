"""Bound inventory protection. Mock-only list captures, no game interaction."""
from hashlib import sha256
from pathlib import Path
import re
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from maa.agent.agent_server import AgentServer
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "agent"), str(ROOT / "agent/custom")]
from battle.runtime.run_policy import ACTIVE, parse_policy, restrict_policy, overrides
with patch.object(AgentServer, "custom_action", lambda name: lambda cls: cls):
    from apple_refill_action import AppleRefill, PREFIX, RefillUnconfirmed, RefillWithOtherApples


class ReserveTests(unittest.TestCase):
    def setUp(self):
        self.project = Path(__file__).resolve()
        self.sha = sha256(self.project.read_bytes()).hexdigest()
        self.data = {"sha256": self.sha, "refills": {"silver": 2, "gold": 1},
                     "refillReserves": {"gold": 100, "silver": 100}}
        self.policy = parse_policy(self.data, self.project)
        self.enterContext(patch.dict(ACTIVE, {701: self.policy}))
        self.enterContext(patch("apple_refill_action.sleep"))
        ctx = Mock()
        ctx.tasker.stopping = False
        ctx.get_task_job.return_value.job_id = 701
        self.refill = AppleRefill(ctx, 8)
        self.refill.task = Mock()
        self.refill.cn = True
        self.image = np.zeros((720, 1280, 3), np.uint8)
        self.image[582:617, 490:520] = (110, 86, 55)
        for y in (271, 418):
            self.image[y+8:y+36, 620:760] = (218, 234, 241)
            self.image[y+58:y+90, 850:945] = (162, 143, 109)
        self.refill.list_frame = Mock(side_effect=self.image.copy)
        self.refill.recognize = self.read
        self.readings = []
        self.score = .999
        self.positions = []

    def read(self, name, image, **params):
        if name == "道具图标":
            box = {"apple_gold.png": [320, 271, 110, 101],
                   "apple_silver.png": [321, 418, 106, 99]}[params["template"]]
            return SimpleNamespace(box=box)
        self.assertEqual(name, "持有数量")
        self.assertFalse(params["only_rec"])
        self.assertGreaterEqual(params["threshold"], .96)
        self.positions.append(params["roi"])
        value = self.readings.pop(0)
        if value is None:
            return None
        item = SimpleNamespace(text=value, score=self.score)
        return SimpleNamespace(best_result=item, filtered_results=[item])

    def run_list(self):
        self.refill.refill("custom", order=list(self.policy.apples))

    def test_local_binding_and_restricted_request(self):
        limits = {"refills": {"silver": 1, "gold": 1}}
        policy = parse_policy(restrict_policy(self.data, limits, self.sha), self.project)
        self.assertEqual(list(policy.apples), ["gold", "silver"])
        self.assertEqual(policy.refill_reserves, {"gold": 100, "silver": 100})
        self.assertFalse(parse_policy(restrict_policy(self.data, {"refills": {}}, self.sha),
                                      self.project).apples)
        with self.assertRaises(ValueError):
            restrict_policy(self.data, {"refillReserves": {"gold": 0}}, self.sha)
        for bad in (None, True, -1, 1.5, 1000000):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                parse_policy({**self.data, "refillReserves": {"gold": bad, "silver": 100}}, self.project)
        for overrides in ({"refillReserves": {"gold": 100}}, {"refillReserves": {"colorful": 1}},
                          {"refills": {"colorful": 1}}, {"refills": {"blue": 1}}):
            with self.subTest(overrides=overrides), self.assertRaises(ValueError):
                parse_policy({**self.data, **overrides}, self.project)

    def test_missing_binding_does_not_apply_desktop_defaults(self):
        ctx = self.refill.context
        node = overrides(self.policy)[PREFIX+"执行"]
        self.assertTrue(node["attach"]["reserve_required"])
        node["attach"].update(slot1="gold", slot2="silver", slot3="blue", slot4="copper")
        ctx.get_node_data.return_value = node
        ctx.get_task_job.return_value.job_id = 9999
        with patch.object(AppleRefill, "refill") as action:
            result = RefillWithOtherApples().run(ctx, SimpleNamespace(node_name=PREFIX+"执行"))
            self.assertFalse(result.success)
            action.assert_not_called()

    def test_gold_first_at_101_and_exactly_one(self):
        self.readings = ["101个持有"] * 2
        self.run_list()
        self.assertEqual(self.positions, [[775, 263, 214, 59]] * 2)
        self.assertEqual(self.refill.list_frame.call_count, 4)
        self.assertEqual(self.policy.spent, {"gold": 1})
        name, override = self.refill.task.call_args.args
        self.assertEqual(name, "选择道具")
        params = override[PREFIX+"确认文字"]["recognition"]["param"]
        self.assertRegex("消耗1个黄金果实", params["expected"])
        for bad in ("消耗11个黄金果实", "消耗2个黄金果实", "消耗1个圣晶石", "消耗1个白银果实"):
            self.assertFalse(re.search(params["expected"], bad))

    def test_confirmed_floor_moves_to_silver_and_checks_quantity(self):
        self.readings = ["100个持有"] * 2 + ["１０１个持有", "101个持有"]
        self.run_list()
        self.assertEqual(self.policy.spent, {"silver": 1})
        self.assertEqual(self.positions[-2:], [[775, 410, 214, 59]] * 2)
        override = self.refill.task.call_args.args[1]
        pattern = override[PREFIX+"确认文字"]["recognition"]["param"]["expected"]
        self.assertRegex("白银果实的消耗数：1个", pattern)
        self.assertNotRegex("白银果实的消耗数：2个", pattern)
        self.assertNotRegex("白银果实的消耗数：11个", pattern)

    def test_both_protected_stop_without_selecting(self):
        self.readings = ["99个持有"] * 2 + ["100个持有"] * 2
        self.run_list()
        self.assertFalse(self.policy.spent)
        self.assertEqual([c.args[0] for c in self.refill.task.call_args_list], ["列表归顶", "普通苹果耗尽"])

    def test_missing_or_conflicting_stock_never_falls_through(self):
        for values, score in ((["101个持有", "102个持有"], .999), (["101个持有", None], .999),
                              (["持有101"], .999), (["0个持有"], .999), (["101个持有"], .8)):
            self.readings, self.score = values, score
            self.refill.task.reset_mock()
            with self.assertRaises(RefillUnconfirmed):
                self.run_list()
            self.refill.task.assert_called_once_with("列表归顶")
            self.assertFalse(self.policy.spent)

    def test_block_disabled_stone_and_maximize(self):
        with self.assertRaises(RefillUnconfirmed):
            self.refill.consume("colorful", [320, 271, 110, 101])
        with self.assertRaises(RefillUnconfirmed):
            self.refill.refill("custom", order=["gold"], maximize=True)
        self.refill.task.assert_not_called()
        self.image[279:307, 620:760] = (87, 94, 96)
        self.image[329:361, 850:945] = (65, 58, 44)
        with self.assertRaises(RefillUnconfirmed):
            self.run_list()
        self.refill.task.assert_called_once_with("列表归顶")
        self.assertFalse(self.policy.spent)
