"""原生连续战斗遇到可恢复的参数错误时记录告警并继续。"""
from collections import Counter
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "agent"), str(ROOT / "agent/custom")]

import auto_battle_repeat_action as repeat


class RepeatWarningTests(unittest.TestCase):
    def test_support_refresh_interval_ignores_stale_input_when_disabled(self):
        self.assertEqual(repeat._support_refresh_interval({}), 0)
        self.assertEqual(repeat._support_refresh_interval({
            "support_refresh_enabled": False, "support_refresh_interval": "bad",
        }), 0)

    def test_support_refresh_interval_accepts_only_positive_whole_battle_counts(self):
        enabled = {"support_refresh_enabled": True}
        self.assertEqual(repeat._support_refresh_interval(enabled), 5)
        for value in (1, "5", 999):
            self.assertEqual(repeat._support_refresh_interval({**enabled, "support_refresh_interval": value}), int(value))
        for value in (True, 0, -1, 1000, 1.5, "", "bad"):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "连续X场战斗后刷新助战.*场次数"):
                repeat._support_refresh_interval({**enabled, "support_refresh_interval": value})

    @patch.object(repeat.mfaalog, "warning")
    def test_invalid_reset_nodes_type_logs_warning(self, warning):
        nodes = repeat._parse_reset_hit_nodes({"reset_hit_nodes": "bad"})
        self.assertEqual(nodes, repeat._DEFAULT_RESET_HIT_NODES)
        warning.assert_called_once()

    @patch.object(repeat.mfaalog, "warning")
    def test_non_string_reset_nodes_are_filtered_with_warning(self, warning):
        nodes = repeat._parse_reset_hit_nodes({"reset_hit_nodes": ["a", 1, ""]})
        self.assertEqual(nodes, ["a"])
        warning.assert_called_once()

    @patch.object(repeat.mfaalog, "warning")
    def test_attach_read_failure_logs_warning_and_continues(self, warning):
        class ReachedBattleCount(Exception):
            pass

        context = Mock()
        context.get_node_data.side_effect = RuntimeError("读取失败")
        argv = SimpleNamespace(custom_action_param="{}")
        with patch.object(repeat, "_parse_battle_count", side_effect=ReachedBattleCount):
            with self.assertRaises(ReachedBattleCount):
                repeat.AutoBattleRepeatAction()._run_session(context, argv, 1, 1)
        warning.assert_called_once()
        self.assertIn("读取节点 attach 失败", warning.call_args.args[0])


class SupportUnavailableTests(unittest.TestCase):
    node = "全局-支援不存在"

    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict("os.environ", MAAFGO_PROGRESS_DIR=directory))
        self.path = Path(directory) / "progress.json"
        self.enterContext(patch.object(repeat, "_configure_rotation", return_value=False))
        self.enterContext(patch.object(repeat, "mfaalog"))
        self.policy = repeat.run_policy._shared.RunPolicy()
        self.enterContext(patch.object(repeat.run_policy, "load_policy", return_value=self.policy))
        self.ctx = Mock()
        self.ctx.tasker.stopping = False
        self.ctx.get_task_job.return_value.job_id = 90317
        self.addCleanup(repeat.bond_stops.finish, 90317)
        self.ctx.get_node_data.return_value = {}
        self.hits = Counter({self.node: 3})
        self.ctx.get_hit_count.side_effect = self.hits.__getitem__

    def replay(self, *names, fresh=True, clicked=True):
        def run(entry, pipeline_override):
            if fresh:
                self.hits[self.node] += 1
            nodes = [SimpleNamespace(name=n, completed=n != self.node or clicked) for n in (entry, *names)]
            return SimpleNamespace(entry=entry, nodes=nodes, status=SimpleNamespace(failed=True, succeeded=False))

        self.ctx.run_task.side_effect = run
        args = SimpleNamespace(node_name=repeat._NODE_REPEAT, custom_action_param={"battle_count": 1})
        self.assertFalse(repeat.AutoBattleRepeatAction().run(self.ctx, args).success)
        return json.loads(self.path.read_bytes())

    def test_exit_click_reports_only_current_battle_and_keeps_the_failure(self):
        self.policy.recovery = {"layer": "cn"}
        with patch("battle.runtime.recovery.recover") as recover:
            receipt = self.replay("进本-实际点击队伍确认", self.node)
            recover.assert_not_called()
        self.assertEqual(receipt["stopReason"], "support_unavailable")
        self.assertIn("该支援角色不存在", receipt["stopMessage"])
        self.assertIn(receipt["stopMessage"], str(self.ctx.override_pipeline.call_args))
        self.assertEqual((receipt["battle"], receipt["completed"]), (1, 0))
        self.assertIsNone(receipt["battleResult"])
        self.ctx.run_task.assert_called_once()

    def test_old_hits_old_receipts_and_other_failures_are_not_support_rejections(self):
        for nodes, options in (
            ((self.node,), {"fresh": False}),
            ((self.node,), {"clicked": False}),
            (("进本-复核重试提示",), {}),
            ((self.node, "执行进本"), {}),
            (("进本-战斗主界面已出现", self.node), {}),
            (("原生自动战斗入口", self.node), {}),
            (("执行战斗结束_不回主界面", self.node), {}),
        ):
            with self.subTest(nodes=nodes, options=options):
                self.path.write_text(json.dumps(dict(stopReason="support_unavailable", stopMessage="old")))
                receipt = self.replay(*nodes, **options)
                self.assertIsNone(receipt.get("stopReason"))
                self.assertIsNone(receipt.get("stopMessage"))
