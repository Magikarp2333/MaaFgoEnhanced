"""关前编队识别回放。MAAFGO_RANK_SETTLEMENT_FRAMES 指向本机 natural-dual-1227。

只读本地成对截图，使用内存控制器和项目资源。不读安装日志、Box 或账号配置。
"""
import os
from pathlib import Path
import sys
import time
import traceback
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]


# 目录、同队另一帧、六位从者 ID、助战位（1 起）、实拍总消耗。上限均为 117。
CASES = (
    ("a6-0", "mallparty10-0.png", (200600, 704000, 2300300, 2500700, 201200, 505100), 2, 113),
    ("a4-0", "d43team14-0.png", (704300, 100800, 1101600, 2501200, 1101900, 501500), 5, 115),
    ("a1-1", "q1full-1.png", (704000, 500800, 504500, 2801200, 501900, 800100), 1, 100),
    ("a1-0", "ready-0.png", (704000, 500800, 504500, 2801200, 501900, 800100), 1, 100),
    ("a2-1", "rankready-1.png", (704300, 100800, 1101600, 2501200, 704000, 700500), 5, 115),
    ("a3-1", "r3team13-1.png", (604200, 4000100, 500800, 1101600, 704000, 704300), 5, 112),
)

# 实拍结算栏不含助战，逐张标注的是实际编队号位。
MAX_SLOTS = {"a1-0": (2, 3, 5, 6), "a1-1": (5,), "a2-1": (2, 6), "a4-0": (6,), "a6-0": (3, 6)}


@unittest.skipUnless(os.environ.get("MAAFGO_RANK_SETTLEMENT_FRAMES"), "需要本地队伍确认截图")
class GuardedFormationFrames(unittest.TestCase):
    def test_identity_cost_and_equipment_on_independent_frames(self):
        # 无本机样本时不加载 MaaFramework，也不注册 Agent 动作。
        import cv2
        import numpy as np
        sys.path[:0] = [str(ROOT / d) for d in ("tests/component", "agent", "agent/custom")]
        from test_formation_framework import MemoryController
        from maa.custom_action import CustomAction
        from maa.define import LoggingLevelEnum
        from maa.library import Library
        from maa.resource import Resource
        from maa.tasker import Tasker
        from battle.runtime.formation_session import session_override, sessions
        from battle.runtime.bond_stop_state import bond_stops
        from bond_stop_action import _read_maxima
        from bond_rotation_planner import rotation_slots
        from mxu_bond_rotation import with_party
        from resource_package import resolve_resource_package
        from maa.agent.agent_server import AgentServer
        # 其他组件可能已在本进程启动客户端库，离线回放不向 AgentServer 注册。
        with patch.object(AgentServer, "custom_action", lambda *_: lambda cls: cls), \
             patch.object(AgentServer, "custom_recognition", lambda *_: lambda cls: cls):
            from story_bond import _PartyEdit

        class AlternatingFrames(MemoryController):
            def __init__(self, frames):
                self.frameset = frames
                super().__init__(frames[0])

            def screencap(self):
                self.image = self.frameset[self.frames % len(self.frameset)]
                return super().screencap()

        folder = Path(os.environ["MAAFGO_RANK_SETTLEMENT_FRAMES"])

        def frame(name):
            image = cv2.imdecode(np.fromfile(folder / name, np.uint8), cv2.IMREAD_COLOR)
            return cv2.resize(image, (1280, 720), interpolation=cv2.INTER_LINEAR)

        Library.open(Path(os.environ.get("MAAFW_BINARY_PATH", ROOT / "install-mxu/maafw")))
        Tasker.set_log_dir("")
        Tasker.set_stdout_level(LoggingLevelEnum.Off)
        resource = Resource()
        resource.use_cpu()
        for layer in ("base", "cn"):
            self.assertTrue(resource.post_bundle(ROOT / "assets/resource" / layer).wait().succeeded)
        ctrl = AlternatingFrames((frame("a6-0/pre.png"),))
        self.assertTrue(ctrl.post_connection().wait().succeeded)
        checked, errors = [], []

        def verify(ctx, controller, case):
            name, alternate, ids, support, used = case
            ctrl.frameset = (frame(f"{name}/pre.png"), frame(alternate))
            self.assertFalse(np.array_equal(*ctrl.frameset), name)
            job = ctx.get_task_job().job_id
            token = sessions.begin(job)
            edit = _PartyEdit("check", set())
            edit.context, edit.controller = ctx, controller
            try:
                self.assertTrue(ctx.override_pipeline(session_override(token)))
                edit._begin_verified_formation_update()
                self.assertIsNotNone(edit._formation_update)
                edit._use_current_formation = True
                edit.use_support_substitution = edit.auto_equip = False
                edit.direct_formation_mode = edit.list_view_prepared = False
                edit.grand_class = ""
                edit.region = resolve_resource_package(ctx, caller="羁绊换人").upper()
                edit._init_paths()
                edit._set_targets(with_party(None))
                self.assertTrue(edit._wait_initial_load(time.monotonic() - 10))
                self.assertIsNotNone(edit._init_scale())
                self.assertEqual(edit._wait_for_formation_page(), "confirm", name)
                plan = edit._current_plan(with_party(None), read_only=True)
                own = rotation_slots(plan)
                self.assertEqual(own, {i: sid for i, sid in enumerate(ids, 1) if i != support}, name)
                self.assertEqual(tuple(row["svt_id"] for row in edit.expected), ids, name)
                self.assertEqual([i for i, kind in enumerate(edit._fixed_kinds, 1) if kind == "SUPPORT"],
                                 [support], name)
                for _ in range(2):
                    self.assertEqual(edit._cost(), (used, 117), name)
                refs = edit._equipment(own)
                self.assertEqual(refs.keys(), own.keys(), name)
                edit._check_equipment(refs)
                if name in MAX_SLOTS:
                    run_token = bond_stops.begin(job)
                    try:
                        bond_stops.battle_started(job, 1)
                        bond_stops.set_formation(job, [dict(slot=i, status="identified", servant_id=sid,
                                                           is_support=i == support, reason="")
                                                       for i, sid in enumerate(ids, 1)])
                        bond_stops.prechecked(job, own, allow_rotation=True)
                        post = frame(f"{name}/post.png")
                        columns = tuple(list(own).index(i) + 1 for i in MAX_SLOTS[name])
                        self.assertEqual(_read_maxima(ctx, run_token, post, "all", 0, ()),
                                         (columns, MAX_SLOTS[name]), name)
                    finally:
                        bond_stops.finish(job)
                if name == "a6-0":
                    other = frame("a4-0/pre.png")
                    ctrl.frameset = (ctrl.frameset[0], other)
                    with self.assertRaisesRegex(ValueError, "两帧编队不一致"):
                        edit._current_plan(with_party(None), read_only=True)
                    ctrl.frameset = (other,)
                    with self.assertRaisesRegex(ValueError, "礼装画面变化"):
                        edit._check_equipment(refs)
                checked.append(name)
            finally:
                edit._discard_unpublished_formation()
                sessions.finish(job, token)

        class Probe(CustomAction):
            def run(self, context, argv):
                try:
                    controller = context.tasker.controller
                    for case in CASES:
                        verify(context, controller, case)
                    return True
                except Exception:
                    errors.append(traceback.format_exc())
                    return False

        node = "guarded_formation_frames"
        self.assertTrue(resource.register_custom_action(node, Probe()))
        tasker = Tasker()
        self.assertTrue(tasker.bind(resource, ctrl))
        try:
            result = tasker.post_task(node, {
                "资源包配置": {"attach": {"resource_package": "cn"}},
                node: {"action": {"type": "Custom", "param": {"custom_action": node}},
                       "next": [], "on_error": []},
            }).wait()
            self.assertTrue(result.succeeded, errors)
            self.assertEqual(checked, [case[0] for case in CASES])
            self.assertEqual(ctrl.inputs, 0)
        finally:
            tasker.post_stop().wait()


if __name__ == "__main__":
    unittest.main()
