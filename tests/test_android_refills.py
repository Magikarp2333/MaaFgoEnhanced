"""MaaFwApp apple limits, using local pipeline data and simulated AP prompts only."""
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

import maa
from maa.agent.agent_server import AgentServer
from maa.define import LoggingLevelEnum
from maa.event_sink import NotificationType
from maa.library import Library
from maa.resource import Resource
from maa.tasker import Tasker

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "agent"), str(ROOT / "agent/custom"), str(ROOT / "tools")]
import prepare_android
from modules.rewards import android_refills as budget
from modules.rewards.refill import PREFIX, RefillUnconfirmed
with patch.object(AgentServer, "custom_action", lambda name: lambda cls: cls), \
        patch.object(AgentServer, "tasker_sink", lambda: lambda cls: cls):
    from apple_refill_action import AppleLimitLifecycle, AppleRefill, RefillWithOtherApples


NODE = PREFIX + "执行"


class AndroidRefillTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, MAAFGO_PLATFORM="android"))
        self.enterContext(patch.dict(budget.ACTIVE, clear=True))
        self.enterContext(patch.dict(budget._JOBS, clear=True))
        self.enterContext(patch("apple_refill_action.mfaalog"))
        self.root = 5001
        self.settings = dict(preferred="custom", android_limited=True, maximize=False,
                             slot1="silver", slot2="copper", slot3="blue", slot4="gold",
                             limit_gold=1, limit_silver=2, limit_blue=1, limit_copper=0)
        self.ctx = NS(tasker=NS(stopping=False, controller=None),
                      get_task_job=lambda: NS(job_id=self.root),
                      get_node_data=lambda node: {"attach": self.settings} if node == NODE else None)
        self.action = RefillWithOtherApples()
        self.log, self.chosen = [], []
        self.interrupted = False

        def simulate(action, name, override=None):
            self.log.append(name)
            if name == "选择道具":
                target = override[PREFIX + name]["action"]["param"]["target"]
                self.chosen.append((target[0], override[PREFIX + "确认文字"]["recognition"]["param"]))
                if self.interrupted:
                    raise RefillUnconfirmed("确认超时")

        self.enterContext(patch.object(AppleRefill, "list_frame", return_value=object()))
        self.enterContext(patch.object(AppleRefill, "stock", lambda _, fruit, *a, **kw: (20, [fruit])))
        self.enterContext(patch.object(AppleRefill, "task", simulate))

    def prompt(self):
        return self.action.run(self.ctx, NS(node_name=NODE)).success

    def test_framework_merges_the_four_integer_inputs_without_changing_existing_routes(self):
        assets = ROOT / "assets"
        source = prepare_android.load_interface(assets)
        original = json.loads((assets / "options/吃苹果.json").read_text("utf-8"))["option"]["吃苹果"]["cases"]
        data = prepare_android.adapt_interface(source, assets)
        options = data["option"]
        self.assertEqual(source["option"]["吃苹果"]["cases"], original)
        self.assertEqual(options["吃苹果"]["cases"][:-1], original)
        self.assertEqual(options["吃苹果"]["default_case"], "none")
        limited = options["吃苹果"]["cases"][-1]
        self.assertEqual(limited["name"], "limited")
        fixed = options["冠位固定队补体"]
        self.assertEqual(fixed["default_case"], "none")
        self.assertEqual(fixed["cases"], [original[0], limited])
        self.assertNotIn("铜苹果一次拉满", limited["option"])
        self.assertNotIn("消耗完后吃其他苹果", limited["option"])
        self.assertEqual(limited["pipeline_override"]["全局-战前吃体力"]["next"], [NODE])
        Library.open(Path(os.environ.get("MAAFW_BINARY_PATH", Path(maa.__file__).parent / "bin")))
        Tasker.set_log_dir("")
        Tasker.set_stdout_level(LoggingLevelEnum.Off)
        resource = Resource()
        resource.use_cpu()
        for layer in ("base", "cn"):
            self.assertTrue(resource.post_bundle(ROOT / "assets/resource" / layer).wait().succeeded)
        self.assertTrue(resource.override_pipeline(limited["pipeline_override"]))
        for key in limited["option"]:
            option = options[key]
            if option["type"] == "input":
                values = {}
                for field in option["inputs"]:
                    self.assertEqual((field["pipeline_type"], field["default"]), ("int", "0"))
                    for text in ("0", "4", "9999"):
                        self.assertRegex(text, field["verify"])
                    for text in ("-1", "1.5", "10000", "3个"):
                        self.assertNotRegex(text, field["verify"])
                    values["{" + field["name"] + "}"] = self.settings[field["name"]]
                override = option["pipeline_override"]
                attach = override[NODE]["attach"]
                override[NODE]["attach"] = {k: values[v] for k, v in attach.items()}
            else:
                default = next(case for case in option["cases"] if case["name"] == option["default_case"])
                override = default["pipeline_override"]
            self.assertTrue(resource.override_pipeline(override))
        self.ctx.get_node_data = resource.get_node_data
        policy = budget.limited_policy(self.ctx)
        self.assertEqual(list(policy.apples.items()), [("blue", 1), ("silver", 2), ("gold", 1)])

    def test_personal_limits_cover_every_prompt_in_order_without_stones_or_bulk(self):
        for _ in range(5):
            self.assertTrue(self.prompt())
        self.assertEqual([x[0] for x in self.chosen], ["silver", "silver", "blue", "gold"])
        self.assertEqual(self.log[-1], "普通苹果耗尽")
        params = self.chosen[0][1]
        self.assertRegex("白銀の果実を1個消費", params["expected"])
        for text in ("白銀の果実を11個消費", "聖晶石を1個消費", "黄金の果実を1個消費"):
            self.assertNotRegex(text, params["expected"])
        self.assertEqual(params["threshold"], .96)

    def test_missing_or_corrupt_authorization_fails_before_any_interaction(self):
        for change in (dict(limit_blue=-1), dict(limit_silver=True), dict(limit_gold=10000),
                       dict(limit_blue="1"), dict(limit_colorful=9), dict(preferred="colorful"),
                       dict(slot3="colorful"), dict(maximize=True), dict(android_limited=False)):
            with self.subTest(change=change), patch.dict(self.settings, change):
                self.assertFalse(self.prompt())
        for key in ("android_limited", "limit_gold", "slot4"):
            with self.subTest(key=key), patch.dict(self.settings):
                del self.settings[key]
                self.assertFalse(self.prompt())
        with patch.object(self, "root", -1):
            self.assertFalse(self.prompt())
        with patch.object(budget, "is_android", return_value=False):
            self.assertFalse(self.prompt())
        self.assertFalse(self.log)

    def test_zero_limits_and_unlisted_fruits_do_not_grant_any_fallback(self):
        self.settings.update(slot1="none", slot2="copper", slot3="copper", slot4="none")
        self.assertTrue(self.prompt())
        self.assertFalse(self.chosen)
        self.assertEqual(self.log, ["普通苹果耗尽"])

    def test_unconfirmed_refill_and_nested_verified_repeats_share_the_parent_budget(self):
        self.interrupted = True
        self.assertFalse(self.prompt())
        self.interrupted = False
        verified = budget.RunPolicy(apples={"silver": 8, "blue": 1, "colorful": 8})
        with patch.dict(budget.ACTIVE, {self.root: verified}):
            self.assertIs(budget.limited_policy(self.ctx), verified)
            self.assertEqual(verified.apples, {"silver": 2, "blue": 1})
            self.assertEqual(verified.spent, {"silver": 1})
            self.assertTrue(self.prompt())
            self.assertTrue(self.prompt())
            self.assertEqual(verified.spent, {"silver": 2, "blue": 1})
        self.assertTrue(self.prompt())
        self.assertEqual(self.log[-1], "普通苹果耗尽")
        self.assertEqual([x[0] for x in self.chosen], ["silver", "silver", "blue"])

    def test_per_job_isolation_and_cleanup_without_reset_on_an_inflight_edit(self):
        self.assertTrue(self.prompt())
        with patch.dict(self.settings, limit_gold=99):
            self.assertFalse(self.prompt())
        one = budget.limited_policy(self.ctx)
        self.root += 1
        self.assertFalse(budget.limited_policy(self.ctx).spent)
        self.root -= 1
        self.assertEqual(budget.limited_policy(self.ctx).spent, {"silver": 1})
        AppleLimitLifecycle().on_tasker_task(None, NotificationType.Failed, NS(task_id=self.root))
        with self.assertRaises(RefillUnconfirmed):
            budget.reserve(self.ctx, one, "silver")
        self.assertFalse(budget.limited_policy(self.ctx).spent)
