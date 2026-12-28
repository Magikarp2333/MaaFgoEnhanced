"""MAAFGO_DUBAI_FIXED_FRAMES 指向本机迪拜关卡截图目录。全程拒绝控制器输入。"""
import os
from pathlib import Path
import sys
import traceback
import unittest
from unittest.mock import patch


@unittest.skipUnless(os.environ.get("MAAFGO_DUBAI_FIXED_FRAMES"), "需本机迪拜固定助战截图")
class FixedSupportReplay(unittest.TestCase):
    def test_three_supports_only_skip_bond_check_and_keep_item_guard(self):
        import cv2
        import numpy as np
        root = Path(__file__).resolve().parents[2]
        sys.path[:0] = [str(root / p) for p in ("tests/component", "agent", "agent/custom")]
        from test_formation_framework import MemoryController, Library, LoggingLevelEnum, Tasker, Resource, CustomAction
        from formation_action import FormationConfirmationLighting, FormationRequiredSlotsFilled
        from battle.runtime.formation_session import GATE_NODE, TEAPOT_NODE, session_override, sessions
        from battle.runtime.bond_stop_state import bond_stops
        from maa.agent.agent_server import AgentServer
        with patch.object(AgentServer, "custom_action", lambda *_: lambda cls: cls), \
             patch.object(AgentServer, "custom_recognition", lambda *_: lambda cls: cls):
            from main_story_action import StoryRunner
            from story_bond import check_party
            from teapot_action import CONFIG_NODE, POD_CONFIG_NODE, story_item_override

        def frame(file):
            path = Path(os.environ["MAAFGO_DUBAI_FIXED_FRAMES"]) / file
            return cv2.resize(cv2.imdecode(np.fromfile(path, np.uint8), 1), (1280, 720))

        first, second = frame("entry51-0.png"), frame("entry51check-0.png")
        extra = (Path(os.environ["MAAFGO_DUBAI_FIXED_FRAMES"]) / "q52raw.png").is_file()
        Library.open(Path(os.environ.get("MAAFW_BINARY_PATH", root / "install-mxu/maafw")))
        Tasker.set_log_dir("")
        Tasker.set_stdout_level(LoggingLevelEnum.Off)
        resource = Resource()
        resource.use_cpu()
        for layer in ("base", "cn"):
            self.assertTrue(resource.post_bundle(root / "assets/resource" / layer).wait().succeeded)
        resource.register_custom_recognition("formation_confirmation_lighting", FormationConfirmationLighting())
        resource.register_custom_recognition("formation_required_slots_filled", FormationRequiredSlotsFilled())
        ctrl = MemoryController(first)
        self.assertTrue(ctrl.post_connection().wait().succeeded)
        errors, outcomes = [], []

        class Probe(CustomAction):
            def run(self, ctx, argv):
                job = ctx.get_task_job().job_id
                token = sessions.begin(job)
                try:
                    bond_stops.begin(job)
                    runner = StoryRunner(ctx)
                    if not ctx.override_pipeline({**session_override(token), **story_item_override(ctx)}):
                        raise RuntimeError("无法配置道具保护")
                    hidden = second.copy()
                    hidden[337:368, 264:406] = 0
                    swapped = second.copy()
                    swapped[:, 40:228], swapped[:, 240:428] = second[:, 240:428], second[:, 40:228]
                    # 另一关的一位灵衣没有匹配头像，不能把低分候选当作已确认身份。
                    cases = [(first, second, True), (first, hidden, False), (first, swapped, False)]
                    if extra:
                        cases.append((frame("nextB/post.png"), frame("q52raw.png"), True))
                    for number, (before, after, accepted) in enumerate(cases, 1):
                        bond_stops.battle_started(job, number)
                        frames = iter((before, after))
                        runner.frame = lambda: next(frames)
                        try:
                            check_party(runner, "box")
                        except ValueError:
                            if accepted:
                                raise
                        else:
                            if not accepted:
                                raise AssertionError("错误接受了遮挡或交换的助战")
                        outcomes.append((bond_stops.check_skipped(job),
                                         ctx.get_node_data(GATE_NODE)["next"][0]["name"],
                                         ctx.get_node_data(POD_CONFIG_NODE)["attach"]["use_storm_pod"]))
                    return True
                except Exception:
                    errors.append(traceback.format_exc())
                    return False
                finally:
                    sessions.finish(job, token)
                    bond_stops.finish(job)

        node = "read_fixed_support_party"
        self.assertTrue(resource.register_custom_action(node, Probe()))
        tasker = Tasker()
        self.assertTrue(tasker.bind(resource, ctrl))
        try:
            result = tasker.post_task(node, {
                "资源包配置": {"attach": {"resource_package": "cn"}},
                CONFIG_NODE: {"attach": {"use_teapot": False}},
                node: {"action": {"type": "Custom", "param": {"custom_action": node}},
                       "next": [], "on_error": []},
            }).wait()
            self.assertTrue(result.succeeded, errors)
            expected = [True, False, False] + ([True] if extra else [])
            self.assertEqual(outcomes, [(ok, TEAPOT_NODE, False) for ok in expected])
            self.assertEqual(ctrl.inputs, 0)
        finally:
            tasker.post_stop().wait()
