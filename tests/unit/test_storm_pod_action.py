"""Independent Storm Pod control, including old CN story/rank-up configurations."""
from collections import deque
import json
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

from maa.agent.agent_server import AgentServer

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "agent/custom"))
with patch.object(AgentServer, "custom_action", lambda *args: lambda cls: cls):
    import teapot_action as tea


POD_ON = ("bar", True, None)
POD_OFF = ("bar", False, None)
TEA_ON = ("bar", None, True)
TEA_OFF = ("bar", None, False)
BOTH_OFF = ("popup", False, False)
POD_POPUP = ("popup", True, False)
EMPTY = ("empty", None, None)
UNKNOWN = ("unknown", None, None)
OPEN = "风暴罐-直接设为关闭"
DISABLE = "风暴罐-弹窗设为关闭"
CLOSE = "风暴罐-关闭设定弹窗"


def context(pod=False, desired=False, layer="cn"):
    nodes = {
        tea.CONFIG_NODE: {"attach": {"use_teapot": desired}},
        tea.POD_CONFIG_NODE: {"attach": {"use_storm_pod": pod}},
        "资源包配置": {"attach": {"loaded_resource_package": layer}},
    }
    return NS(tasker=NS(stopping=False, controller=object()), nodes=nodes, get_node_data=nodes.get,
              run_task=Mock(return_value=NS(status=NS(succeeded=True))), override_pipeline=Mock())


class StormPodTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(tea, "mfaalog"))

    def replay(self, frames, expected, actions, *, desired=False, failed=None):
        runner = tea.TeapotRunner(context(desired=desired))
        queue = deque(frames)
        runner._item_frame = Mock(side_effect=lambda _, paced: queue.popleft() if queue else UNKNOWN)
        runner._run_task = Mock(side_effect=lambda name: NS(status=NS(succeeded=name != failed)))
        runner._repeat_session = Mock(side_effect=AssertionError("must not reuse cached tea"))
        self.assertIs(runner.run(), expected)
        self.assertEqual([call.args[0] for call in runner._run_task.call_args_list], actions)
        runner._repeat_session.assert_not_called()
        return runner

    def test_only_cn_story_and_rank_up_inherit_tea_off_unless_explicitly_overridden(self):
        protected = tea.story_item_override(context())
        self.assertIs(protected[tea.POD_CONFIG_NODE]["attach"]["use_storm_pod"], False)
        self.assertEqual(tea.story_item_override(context("auto")), protected)
        for args in (("auto", True), ("auto", "skip"), ("auto", False, "base"), ("skip", False)):
            self.assertEqual(tea.story_item_override(context(*args)), {})
        self.assertEqual(tea.story_item_override(context(False, "skip", "base")), protected)
        # Simulate old resources with the tea setting but no new node.
        old = context()
        del old.nodes[tea.POD_CONFIG_NODE]
        self.assertEqual(tea.story_item_override(old), protected)
        del old.nodes[tea.CONFIG_NODE]
        self.assertEqual(tea.story_item_override(old), {})

    def test_mxu_no_option_guards_both_restricted_shortcuts_and_does_not_change_tea(self):
        opts = json.loads((ROOT / "assets/options/原生自动战斗是否使用茶壶.json").read_bytes())["option"]
        key = "原生自动战斗风暴罐保护"
        for case in opts["原生自动战斗是否使用茶壶"]["cases"]:
            self.assertIn(key, case["option"])
        modes = {case["name"]: case["pipeline_override"] for case in opts[key]["cases"]}
        self.assertEqual(opts[key]["default_case"], "Auto")
        self.assertEqual(modes["No"], tea.story_item_override(context()))
        for name in ("进本-限制编队直接开战", "进本-限制编队确认开始"):
            self.assertEqual(modes["No"][name]["next"], ["风暴罐-限制编队未核实"])
            self.assertNotIn(name, modes["Skip"])
        self.assertNotIn(tea.CONFIG_NODE, modes["No"])

    def test_explicit_skip_preserves_old_no_input_and_bad_config_fails_closed(self):
        for pod in ("skip", "auto", None, True, 0, "false", []):
            runner = tea.TeapotRunner(context(pod, "skip"))
            runner._capture = Mock()
            runner._run_task = Mock()
            self.assertIs(runner.run(), pod in ("skip", "auto"))
            runner._capture.assert_not_called()
            runner._run_task.assert_not_called()

    def test_popup_closes_only_after_confirmed_off_and_both_outer_states_must_reappear(self):
        self.replay([TEA_OFF, POD_ON, POD_POPUP, POD_POPUP, BOTH_OFF, TEA_OFF, POD_OFF],
                    True, [OPEN, DISABLE, CLOSE])
        self.replay([POD_POPUP, BOTH_OFF, TEA_OFF], False, [DISABLE, CLOSE])
        self.replay([POD_POPUP, BOTH_OFF, POD_ON, TEA_OFF], False, [DISABLE, CLOSE])
        self.replay([POD_POPUP, TEA_OFF, POD_OFF], False, [DISABLE])
        self.replay([POD_POPUP, BOTH_OFF, POD_OFF, TEA_OFF], False, [DISABLE], failed=DISABLE)

    def test_teapot_is_independent_and_no_switch_is_retried_on_stale_frames(self):
        self.replay([POD_ON, POD_OFF], True, [OPEN], desired="skip")
        self.replay([POD_ON] * 10, False, [OPEN])
        self.replay([POD_POPUP] * 10, False, [DISABLE])
        self.replay([("popup", True, True), ("popup", False, True), BOTH_OFF, TEA_OFF, POD_OFF],
                    True, [DISABLE, "茶壶-弹窗设为关闭", CLOSE])
        self.replay([("popup", False, True), POD_OFF], True, [CLOSE], desired="skip")
        self.replay([POD_OFF, TEA_OFF, TEA_ON, POD_OFF], True, ["茶壶-直接设为开启"], desired=True)

    def test_unknown_and_tea_off_alone_cannot_prove_pod_off(self):
        for invalid in (UNKNOWN, ("transition", None, None), ("popup", None, False), TEA_ON, TEA_OFF):
            self.replay([invalid] * 8, False, [])
        self.replay([EMPTY, EMPTY, UNKNOWN, EMPTY, EMPTY], False, [])
        self.replay([TEA_OFF, EMPTY, EMPTY, EMPTY], False, [])
        self.replay([EMPTY] * 3, True, [])
        self.replay([POD_OFF, UNKNOWN, TEA_OFF], False, [])

    def test_fixed_ordeal_entry_requires_eight_uninterrupted_tea_off_frames(self):
        self.enterContext(patch.object(tea, "sleep"))
        for last in (TEA_OFF, TEA_ON, UNKNOWN, ("unreadable_pod", None, None)):
            with self.subTest(last=last):
                ctx = context()
                ctx.nodes[tea.POD_CONFIG_NODE]["attach"]["ordeal_entry_pod"] = True
                runner = tea.TeapotRunner(ctx)
                runner._item_frame = Mock(side_effect=[TEA_OFF] * 7 + [last])
                runner._act = Mock()
                self.assertIs(runner.run(), last == TEA_OFF)
                self.assertEqual(runner._item_frame.call_count, 8)
                runner._act.assert_not_called()

    def test_fixed_grand_entry_accepts_only_a_full_tea_off_observation(self):
        self.enterContext(patch.object(tea, "sleep"))
        for middle, ok in ((TEA_OFF, True), (TEA_ON, False), (UNKNOWN, False),
                           (("transition", None, None), False), (("unreadable_pod", None, None), False)):
            ctx = context()
            ctx.nodes[tea.POD_CONFIG_NODE]["attach"]["grand_entry_pod"] = True
            runner = tea.TeapotRunner(ctx)
            runner._item_frame = Mock(side_effect=[TEA_OFF] * 3 + [middle] + [TEA_OFF] * 4)
            runner._act = Mock()
            self.assertIs(runner.run(), ok)
            self.assertEqual(runner._item_frame.call_count, tea.OBSERVATION_ROUNDS)
            self.assertEqual([c.kwargs["paced"] for c in runner._item_frame.call_args_list],
                             [False, True, True, True] + [ok] * 4)
            runner._act.assert_not_called()

    def test_fixed_grand_observation_counts_capture_and_recognition_towards_interval(self):
        # Model the measured 440ms capture, 200/700ms idle and 70ms recognition.
        ctx = context()
        ctx.nodes[tea.POD_CONFIG_NODE]["attach"]["grand_entry_pod"] = True
        ctx.tasker.controller = NS()
        starts, seen = [], []
        now = 0.0

        def advance(seconds):
            nonlocal now
            now += seconds

        def task(name, pipeline_override=None):
            self.assertEqual(name, tea.WAIT_NODE)
            starts.append(now)
            delays = (pipeline_override or {}).get(name, {})
            advance(.44 + (delays.get("pre_delay", 200) + delays.get("post_delay", 700)) / 1000)
            ctx.tasker.controller.cached_image = [[[len(starts), 0, 0]]]
            return NS(status=NS(succeeded=True))

        def recognize(name, image):
            if name == "茶壶-识别弹窗":
                seen.append(int(image[0, 0, 0]))
                advance(.07)
            return NS(hit=name in ("茶壶-识别编队页", "茶壶-直接已关闭"))

        ctx.run_task = task
        ctx.run_recognition = recognize
        with patch.object(tea, "monotonic", lambda: now), patch.object(tea, "sleep", advance):
            self.assertTrue(tea.TeapotRunner(ctx).run())
        self.assertEqual(seen, list(range(1, 9)))
        self.assertEqual([round(t, 2) for t in starts], [0, 1.41, 2.11, 2.81, 3.51, 4.21, 4.91, 5.61])
        self.assertAlmostEqual(now, 6.12)  # originally 8 * 1.41 = 11.28s

    def test_fixed_grand_last_frame_change_and_post_input_recheck(self):
        self.enterContext(patch.object(tea, "sleep"))
        for last, actions in ((TEA_ON, []), (UNKNOWN, []), (POD_ON, [OPEN]), (POD_POPUP, [DISABLE])):
            ctx = context()
            ctx.nodes[tea.POD_CONFIG_NODE]["attach"]["grand_entry_pod"] = True
            runner = tea.TeapotRunner(ctx)
            runner._item_frame = Mock(side_effect=[TEA_OFF] * 7 + [last] + [TEA_OFF] * 8)
            runner._act = Mock()
            self.assertFalse(runner.run())
            self.assertEqual([c.args[0] for c in runner._act.call_args_list], actions)
            self.assertFalse(any(c.kwargs["paced"] for c in runner._item_frame.call_args_list[8:]))

    def test_paced_capture_never_uses_stale_cache_or_continues_after_stop(self):
        ctx = context()
        ctx.tasker.controller = NS(cached_image=[[[1, 2, 3]]])
        runner = tea.TeapotRunner(ctx)
        ctx.run_task.return_value.status.succeeded = False
        with self.assertRaisesRegex(tea.TeapotUnconfirmed, "新的编队画面"):
            runner._capture(paced=True)
        ctx.run_task.return_value.status.succeeded = True
        ctx.tasker.controller.cached_image = None
        with self.assertRaisesRegex(tea.TeapotUnconfirmed, "截图不可用"):
            runner._capture(paced=True)
        ctx.tasker.stopping = True
        with self.assertRaises(tea._Stopped):
            runner._capture(paced=True)
        self.assertEqual(ctx.run_task.call_count, 2)

    def test_missing_recognition_or_conflicting_switches_are_not_a_negative(self):
        runner = tea.TeapotRunner(context())
        runner._capture = Mock(return_value=object())
        runner.context.run_recognition = Mock(return_value=None)
        with self.assertRaises(tea.TeapotUnconfirmed):
            runner._item_frame(False)
        runner._hit = Mock(return_value=True)
        with self.assertRaisesRegex(tea.TeapotUnconfirmed, "冲突"):
            runner._item_frame(False)


if __name__ == "__main__":
    unittest.main()
