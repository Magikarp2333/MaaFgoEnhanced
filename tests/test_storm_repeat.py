"""Replay the real CN Grand repeat loop without a device, account, shop or files."""
from collections import Counter
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, call, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "agent"), str(ROOT / "agent/custom")]

import auto_battle_repeat_action as repeat
from modules.rewards.refill import budget_order


FIRST, NEXT, LAST = repeat._NODE_FIRST_BATTLE, repeat._NODE_NEXT_BATTLE, repeat._NODE_LAST_BATTLE
SINGLE = "原生自动战斗调度"
ROOT_JOB = 29407


class FakeContext:
    def __init__(self):
        self.tasker = NS(stopping=False)
        self.attach = dict(storm_exchange=4, battle_count=13, support_refresh_enabled=True,
                           support_refresh_interval=2)
        self.hits = Counter()
        self.entries, self.refreshes, self.last, self.carry_tea = [], [], [], []
        self.fail = self.stop = self.miss_continue = self.miss_refresh = None
        self.refill = set()
        self.override_pipeline = Mock(return_value=True)

    def get_task_job(self):
        return NS(job_id=ROOT_JOB)

    def get_node_data(self, node):
        return {
            repeat._NODE_REPEAT: {"attach": self.attach},
            "进本流程": {"next": ["[JumpBack]全局-战前吃体力", "Chaldea助战action"]},
            repeat._NODE_CONTINUOUS_ENTRY: {"next": ["连续出击-助战界面"]},
        }.get(node, {})

    def clear_hit_count(self, node):
        self.hits.pop(node, None)

    def get_hit_count(self, node):
        return self.hits[node]

    def run_task(self, entry, pipeline_override):
        self.entries.append(entry)
        current = len(self.entries)
        self.last.append(repeat.bond_stops.is_last_battle(ROOT_JOB))
        self.carry_tea.append(repeat.sessions.teapot_confirmed(ROOT_JOB, self.token, False))
        repeat.sessions.confirm_teapot(ROOT_JOB, self.token, False)
        for node in ("进本流程", repeat._NODE_CONTINUOUS_ENTRY):
            if "[JumpBack]" + repeat._REFRESH_BEFORE_SUPPORT in pipeline_override.get(node, {}).get("next", []):
                self.refreshes.append((current, node))
                self.hits[repeat._REFRESH_BEFORE_SUPPORT] += 1
                if current != self.miss_refresh:
                    self.hits[repeat._REFRESH_COMPLETE] += 1
        if current in self.refill:
            policy = repeat.run_policy.ACTIVE[ROOT_JOB]
            if budget_order({}, policy):
                policy.reserve("gold", policy.apples["gold"])
            else:
                self.hits["全局-苹果接续-普通苹果耗尽"] += 1
        if current == self.stop:
            self.tasker.stopping = True
        if entry in (FIRST, NEXT) and current != self.miss_continue:
            self.hits["连续出击_继续"] += 1
        return NS(entry=entry, status=NS(succeeded=current != self.fail, failed=current == self.fail))


class StormRepeatTests(unittest.TestCase):
    def setUp(self):
        self.ctx = FakeContext()
        self.argv = NS(node_name=repeat._NODE_REPEAT, custom_action_param={"farm_strict": True})
        repeat.bond_stops.begin(ROOT_JOB)
        self.addCleanup(repeat.bond_stops.finish, ROOT_JOB)
        self.ctx.token = repeat.sessions.begin(ROOT_JOB, repeat=True)
        self.addCleanup(repeat.sessions.finish, ROOT_JOB, self.ctx.token)
        self.policy = repeat.run_policy._shared.RunPolicy(apples={"gold": 1}, storm_exchange={"limit": 4})
        self.enterContext(patch.dict(repeat.run_policy.ACTIVE))
        self.load = self.enterContext(patch.object(repeat.run_policy, "load_policy", return_value=self.policy))
        self.enterContext(patch.object(repeat, "_configure_rotation", return_value=False))
        self.enterContext(patch.object(repeat, "mfaalog"))
        self.publish = self.enterContext(patch.object(repeat, "publish"))
        self.start = self.enterContext(patch("storm_exchange.start_exchange"))
        self.storm = self.start.return_value

    def replay(self, *batches):
        self.storm.next_batch.side_effect = batches
        return repeat.AutoBattleRepeatAction()._run_session(
            self.ctx, self.argv, ROOT_JOB, self.ctx.token).success

    def test_each_batch_exits_then_reenters_with_global_refresh_and_battle_numbers(self):
        self.assertTrue(self.replay(2, 3, 1, 0))
        self.start.assert_called_once_with(self.ctx, {"farm_strict": True}, self.policy, 4, 13)
        self.assertEqual(self.storm.next_batch.call_args_list, [call(0), call(2), call(5), call(6)])
        self.assertEqual(self.ctx.entries, [FIRST, LAST, FIRST, NEXT, LAST, SINGLE])
        self.assertEqual(self.ctx.last, [False, True, False, False, True, True])
        self.assertEqual(self.ctx.carry_tea, [False, True, False, True, True, False])
        self.assertEqual(self.ctx.refreshes, [(3, "进本流程"), (5, repeat._NODE_CONTINUOUS_ENTRY)])
        self.assertEqual(self.storm.screen.victory.call_args_list, [call(i) for i in range(1, 7)])
        self.assertEqual([c.kwargs["stormPodsRemaining"] for c in self.publish.call_args_list
                          if "stormPodsRemaining" in c.kwargs], [1, 0, 2, 1, 0, 0])

    def test_exact_preflight_limit_still_requires_final_home_check(self):
        self.assertTrue(self.replay(9, 4, 0))
        self.assertEqual(self.storm.next_batch.call_args_list, [call(0), call(9), call(13)])
        self.assertEqual(self.ctx.entries[8:10], [LAST, FIRST])
        self.assertEqual(self.storm.screen.victory.call_count, 13)

    def test_empty_or_unaffordable_first_batch_never_enters_a_battle(self):
        self.assertTrue(self.replay(0))
        self.storm.next_batch.assert_called_once_with(0)
        self.assertEqual(self.ctx.entries, [])
        self.storm.screen.victory.assert_not_called()

    @patch.object(repeat, "is_android", return_value=True)
    def test_android_rejects_desktop_exchange_before_dispatch(self, _android):
        with patch.dict(sys.modules, {"storm_exchange": None}):
            for source in ("attach", "policy"):
                with self.subTest(source=source):
                    self.load.return_value = self.policy if source == "policy" else None
                    if source == "policy":
                        self.ctx.attach.pop("storm_exchange")
                    with self.assertRaisesRegex(ValueError, "安卓固定冠位任务缺少"):
                        self.replay(1)
        self.start.assert_not_called()
        self.assertEqual(self.ctx.entries, [])
        self.assertNotIn(ROOT_JOB, repeat.run_policy.ACTIVE)

    def test_unverified_ordinary_repeat_cannot_start_exchange(self):
        self.argv.custom_action_param = {}
        with self.assertRaisesRegex(ValueError, "固定冠位周回"):
            self.replay(1)
        self.start.assert_not_called()
        self.assertEqual(self.ctx.entries, [])

    def test_apple_authorization_remains_spent_after_returning_to_terminal(self):
        self.ctx.refill = {1, 2}
        self.assertFalse(self.replay(1, 1))
        self.load.assert_called_once()
        self.assertEqual(self.policy.spent, {"gold": 1})
        self.assertEqual(self.ctx.entries, [SINGLE, SINGLE])
        self.storm.screen.victory.assert_called_once_with(1)
        stops = [c.kwargs for c in self.publish.call_args_list if c.kwargs.get("stopReason") == "refill_stopped"]
        self.assertEqual([(s["completed"], s["refillStopNode"]) for s in stops],
                         [(1, "全局-苹果接续-普通苹果耗尽")])

    def test_an_old_continue_hit_cannot_authorize_another_battle(self):
        self.ctx.miss_continue = 3
        self.assertFalse(self.replay(2, 2))
        self.assertEqual(self.ctx.entries, [FIRST, LAST, FIRST])
        self.publish.assert_any_call(stopReason="current_quest_ended")
        self.assertEqual(self.storm.screen.victory.call_count, 3)

    def test_unconfirmed_refresh_after_terminal_stops_before_next_battle(self):
        self.ctx.miss_refresh = 3
        self.assertFalse(self.replay(2, 2))
        self.assertEqual(self.ctx.refreshes, [(3, "进本流程")])
        self.assertEqual(self.storm.screen.victory.call_count, 2)

    def test_pipeline_failure_does_not_trigger_next_purchase(self):
        self.ctx.fail = 2
        self.assertFalse(self.replay(2))
        self.storm.next_batch.assert_called_once_with(0)
        self.storm.screen.victory.assert_called_once_with(1)

    def test_stop_during_successful_pipeline_cannot_reenter_shop(self):
        self.ctx.stop = 1
        self.assertFalse(self.replay(1))
        self.storm.next_batch.assert_called_once_with(0)
        self.storm.screen.victory.assert_not_called()

    def test_unverified_victory_aborts_before_returning_to_shop(self):
        self.storm.screen.victory.side_effect = ValueError("未核实胜利")
        with self.assertRaisesRegex(ValueError, "未核实胜利"):
            self.replay(1)
        self.storm.next_batch.assert_called_once_with(0)
        self.assertFalse(any(c.kwargs.get("completed") == 1 for c in self.publish.call_args_list))

    def test_lost_exchange_reply_is_not_retried(self):
        with self.assertRaisesRegex(ValueError, "未核实兑换"):
            self.replay(1, ValueError("未核实兑换"))
        self.assertEqual(self.storm.next_batch.call_args_list, [call(0), call(1)])
        self.assertEqual(self.ctx.entries, [SINGLE])


if __name__ == "__main__":
    unittest.main()
