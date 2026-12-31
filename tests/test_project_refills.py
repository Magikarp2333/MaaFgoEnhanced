"""Offline desktop MCP previews, queue snapshots and PI refill actions."""
from contextlib import nullcontext
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch


ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "agent"), str(ROOT / "agent/custom"), str(ROOT / "console")]
from battle_editor import project_runner
from battle_editor.local_runner import write_policy
from modules.rewards import android_refills as budget
from modules.rewards.refill import LIMIT_GROUP, PREFIX, RefillUnconfirmed
import project_catalog
import project_mcp


TASKS = ("日常战斗", "迦勒底之门", "芥雏子学姐连续代打")
NODE = PREFIX + "执行"


def selection(**extra):
    return {"吃苹果": "limited", "原生自动战斗次数": 17, "原生自动战斗是否使用茶壶": "No",
            "原生自动战斗风暴罐保护": "No", LIMIT_GROUP: {"limit_gold": 1, "limit_silver": 2, "limit_blue": 3},
            "苹果优先级1": "silver", "苹果优先级2": "copper", "苹果优先级3": "gold", "苹果优先级4": "blue", **extra}


class ProjectRefillTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ, HOME=str(self.folder), USERPROFILE=str(self.folder),
                                     MAAFGO_PROGRESS_DIR=str(self.folder), MAAFGO_PROJECT_DEVICE="localhost:22000",
                                     MAAFGO_PLATFORM="desktop"))
        self.enterContext(patch.dict(budget.ACTIVE, clear=True))
        self.enterContext(patch.dict(budget._JOBS, clear=True))
        self.runner = project_mcp.NativeRunner(ROOT, "unused", "localhost:22000")
        self.addCleanup(self.runner.close)
        self.api = project_mcp.Backend(ROOT, self.runner)

    def inspect(self, name, option):
        return self.api.call("inspect_mxu_task", {"task": name, "option": option, "instance_id": "native"})

    def preview(self, name, opts, confirm=False):
        return self.api.call("preview_job", {"kind": "project", "options": {
            "tasks": [{"name": name, "options": opts}], "confirmRisks": ["apples"] if confirm else []}})

    def test_native_catalog_and_desktop_static_projection_share_only_supported_controls(self):
        for name in TASKS:
            row = self.inspect(name, "吃苹果")["items"][-1]
            self.assertEqual(row["name"], "limited")
            self.assertEqual(row["option"], [LIMIT_GROUP] + [f"苹果优先级{i}" for i in range(1, 5)])
            fields = project_catalog.metadata(ROOT, "cn", name)["fields"]
            self.assertEqual(fields["吃苹果"]["items"][-1], row)
            controls = self.inspect(name, LIMIT_GROUP)
            self.assertEqual(controls["option"]["parents"], [["吃苹果", "limited"]])
            self.assertEqual(controls["items"], fields[LIMIT_GROUP]["items"])
            self.assertEqual(controls["option"]["default"], {
                f"limit_{k}": "0" for k in ("gold", "silver", "blue", "copper")})
        self.assertNotIn("limited", {item["name"] for item in self.inspect("挑战强化本", "吃苹果")["items"]})
        self.assertNotIn(LIMIT_GROUP, project_catalog.metadata(ROOT, "cn", "挑战强化本")["fields"])

    def test_each_native_task_requires_confirmation_and_resolves_the_actual_order(self):
        for layer in ("cn", "jp"):
            self.runner.layer = layer
            for task in TASKS:
                with self.subTest(layer=layer, task=task):
                    blocked = self.preview(task, selection())
                    self.assertFalse(blocked["canStart"])
                    self.assertNotIn("planId", blocked)
                    self.assertEqual(blocked["validation"]["requiredConfirmations"], ["apples"])
                    approved = self.preview(task, selection(), confirm=True)
                    self.assertTrue(approved["canStart"], approved["blockers"])
                    step, = approved["validation"]["steps"]
                    risk, = [r for r in step["risks"] if r["code"] == "apples"]
                    self.assertEqual(list(risk["refills"].items()), [("silver", 2), ("gold", 1), ("blue", 3)])
                    self.assertEqual(step["options"][LIMIT_GROUP]["limit_copper"], 0)
                    self.assertEqual(step["options"]["原生自动战斗次数"], 17)

    def test_invalid_fields_rejected_and_zero_or_unlisted_never_authorize_refills(self):
        for limits in ({"limit_gold": v} for v in (10000, -1, "1.2", True, 1.0)):
            with self.assertRaises(ValueError):
                self.preview(TASKS[0], selection(**{LIMIT_GROUP: limits}))
        for changes in ({LIMIT_GROUP: {"limit_colorful": 1}}, {"吃苹果": "gold"}, {"苹果优先级1": "colorful"},
                        {"铜苹果一次拉满": "Yes"}, {"消耗完后吃其他苹果": "Yes"}, {"原生自动战斗使用Chaldea队伍": "Yes"}):
            with self.assertRaises(ValueError):
                self.preview(TASKS[0], selection(**changes))
        for caps in ({}, {"limit_gold": 9999}):
            result = self.preview(TASKS[1], selection(**{LIMIT_GROUP: caps, "苹果优先级3": "none"}))
            self.assertTrue(result["canStart"], result["blockers"])
            self.assertNotIn("apples", result["validation"]["requiredConfirmations"])

    def test_approved_step_publishes_only_its_own_snapshot_and_does_not_change_the_next_task(self):
        request = {"kind": "project", "options": {"tasks": [
            {"name": TASKS[0], "options": selection()}, {"name": "截图"}], "confirmRisks": ["apples"]}}
        result = self.api.call("preview_job", request)
        with patch.object(self.runner, "launch") as launch:
            self.api.call("start_job", {"planId": result["planId"]})
            plan = launch.call_args.args[0]
        folder = self.folder
        tasker = Mock()
        snapshots = []

        def post(entry, overrides):
            file = folder / "policy.json"
            snapshots.append(json.loads(file.read_bytes()) if file.exists() else None)
            return Mock(**{"wait.return_value.succeeded": True})

        tasker.post_task.side_effect = post
        fake = Mock(lock=self.runner.lock, info={}, temp=SimpleNamespace(name=str(self.folder)))
        fake.stop.is_set.return_value = False
        fake.status.return_value = {}
        with patch.object(project_runner, "_session", return_value=nullcontext(tasker)), \
                patch.object(project_runner, "_checkpoint"):
            project_runner.run_queue(fake, plan)
        self.assertEqual(snapshots, [plan.steps[0].policy, None])
        self.assertEqual(set(snapshots[0]), {"projectRefills"})
        self.assertEqual(snapshots[0]["projectRefills"]["slot1"], "silver")

    def test_desktop_limit_is_bound_to_snapshot_even_before_first_battle(self):
        plan = project_mcp.build_job(self.runner, {"kind": "project", "options": {
            "tasks": [{"name": TASKS[0], "options": selection()}], "confirmRisks": ["apples"]}})
        step, = plan.steps
        settings = {}
        for change in step.overrides:
            settings.update(change.get(NODE, {}).get("attach", {}))
        ctx = SimpleNamespace(get_task_job=lambda: SimpleNamespace(job_id=521))
        with self.assertRaises(RefillUnconfirmed):
            budget.limited_policy(ctx, settings)
        write_policy(self.folder, step.policy)
        for change in ({"maximize": True}, {"android_limited": True}, {"preferred": "colorful"}, {"slot2": "blue"},
                       {"limit_copper": 2}, {"limit_gold": True}, {"limit_gold": 0}):
            with self.subTest(change=change), self.assertRaises(RefillUnconfirmed):
                budget.limited_policy(ctx, {**settings, **change})
        with self.assertRaises(RefillUnconfirmed):
            budget.limited_policy(ctx, {"preferred": "custom"})
        with patch.dict(budget.ACTIVE, {521: budget.RunPolicy(apples={"silver": 1})}):
            with self.assertRaises(RefillUnconfirmed):
                budget.limited_policy(ctx, settings)
        with patch.dict(os.environ, MAAFGO_PLATFORM="android"):
            with self.assertRaises(RefillUnconfirmed):
                budget.limited_policy(ctx, settings)
        policy = budget.limited_policy(ctx, settings)
        budget.reserve(ctx, policy, "silver")
        self.assertIs(policy, budget.limited_policy(ctx, settings))
        budget.reserve(ctx, policy, "silver")
        for kind in ("silver", "copper", "colorful"):
            with self.assertRaises(RefillUnconfirmed):
                budget.reserve(ctx, policy, kind)
        self.assertEqual(dict(policy.spent), {"silver": 2})
        (self.folder / "policy.json").unlink()
        with self.assertRaises(RefillUnconfirmed):
            budget.limited_policy(ctx, {"preferred": "custom"})

    def test_real_pipeline_merges_limits_for_individual_confirmations_across_ap_prompts(self):
        try:
            import maa
        except ImportError:
            self.skipTest("requires MaaFramework")
        from maa.agent.agent_server import AgentServer
        from maa.define import LoggingLevelEnum
        from maa.library import Library
        from maa.resource import Resource
        from maa.tasker import Tasker
        with patch.object(AgentServer, "custom_action", lambda name: lambda cls: cls), \
                patch.object(AgentServer, "tasker_sink", lambda: lambda cls: cls):
            from apple_refill_action import AppleRefill, RefillWithOtherApples
        Library.open(Path(os.environ.get("MAAFW_BINARY_PATH", Path(maa.__file__).parent / "bin")))
        Tasker.set_log_dir("")
        Tasker.set_stdout_level(LoggingLevelEnum.Off)
        resource = Resource()
        resource.use_cpu()
        for layer in ("base", "cn"):
            self.assertTrue(resource.post_bundle(ROOT / "assets/resource" / layer).wait().succeeded)
        plan = project_mcp.build_job(self.runner, {"kind": "project", "options": {
            "tasks": [{"name": TASKS[1], "options": selection()}], "confirmRisks": ["apples"]}})
        step, = plan.steps
        write_policy(self.folder, step.policy)
        for change in step.overrides:
            if NODE in change:
                self.assertTrue(resource.override_pipeline(change))
        self.assertEqual([n["name"] for n in resource.get_node_data("全局-战前吃体力")["next"]], [NODE])
        ctx = SimpleNamespace(tasker=SimpleNamespace(stopping=False, controller=None),
                              get_node_data=resource.get_node_data, get_task_job=lambda: SimpleNamespace(job_id=526))
        calls, chosen = [], []

        def simulate(action, name, override=None):
            calls.append(name)
            if name == "选择道具":
                target = override[PREFIX + name]["action"]["param"]["target"][0]
                self.assertNotIn("next", override[PREFIX + name])
                reading = override[PREFIX + "确认文字"]["recognition"]["param"]
                self.assertEqual(reading["threshold"], .96)
                chosen.append(target)

        self.enterContext(patch("apple_refill_action.mfaalog"))
        self.enterContext(patch.object(AppleRefill, "list_frame", return_value=object()))
        self.enterContext(patch.object(AppleRefill, "stock", lambda _, fruit, *a, **kw: (20, [fruit])))
        self.enterContext(patch.object(AppleRefill, "task", simulate))
        for _ in range(7):
            action = RefillWithOtherApples()
            self.assertTrue(action.run(ctx, SimpleNamespace(node_name=NODE)).success)
        self.assertEqual(chosen, ["silver", "silver", "gold", "blue", "blue", "blue"])
        self.assertEqual(calls[-1], "普通苹果耗尽")
        self.assertEqual(json.loads((self.folder / "progress.json").read_bytes())["spent"],
                         {"gold": 1, "silver": 2, "blue": 3})
