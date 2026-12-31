"""MaaFramework replay only. No device, game launch, or actual input."""
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import cv2
import maa
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tests/component"), str(ROOT / "agent/custom")]
from test_formation_framework import MemoryController, Library, Tasker, Resource, CustomAction, LoggingLevelEnum
import teapot_action as tea


GATES = ("风暴罐-外层开启状态请求关闭", "风暴罐-弹窗开启状态请求关闭", "风暴罐-确认关闭后退出弹窗")


def image(path):
    return cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)


class PodController(MemoryController):
    def __init__(self):
        super().__init__(np.zeros((720, 1280, 3), np.uint8))
        self.clicks = []
        self.responses = {}

    def click(self, x, y):
        self.clicks.append((x, y))
        target = self.responses.get((x, y))
        if target is None:
            return self._reject(x, y)
        self.image = target
        return True


class StormPodFrameworkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        Library.open(Path(os.environ.get("MAAFW_BINARY_PATH", Path(maa.__file__).parent / "bin")))
        Tasker.set_log_dir("")
        Tasker.set_stdout_level(LoggingLevelEnum.Off)

    def probe(self, callback):
        failures = []
        controller = PodController()
        resource = Resource()
        resource.use_cpu()
        for layer in ("base", "cn"):
            self.assertTrue(resource.post_bundle(ROOT / "assets/resource" / layer).wait().succeeded)

        class Probe(CustomAction):
            def run(self, context, argv):
                try:
                    settings = tea.story_item_override(context)
                    settings.update({node: {"pre_delay": 0, "post_delay": 1}
                                     for node in (*GATES, tea.WAIT_NODE, tea.NOTICE_NODE)})
                    self_test.assertTrue(context.override_pipeline(settings))
                    self_test.assertIs(tea._pod_mode(context), False)
                    callback(context, controller)
                except BaseException as exc:
                    failures.append(exc)
                return True

        self_test = self
        self.assertTrue(resource.register_custom_action("pod_test", Probe()))
        self.assertTrue(controller.post_connection().wait().succeeded)
        tasker = Tasker()
        self.assertTrue(tasker.bind(resource, controller))
        try:
            with patch.object(tea, "mfaalog"):
                job = tasker.post_task("probe", {"probe": {"action": {
                    "type": "Custom", "param": {"custom_action": "pod_test"}}, "next": [], "on_error": []}})
                self.assertTrue(job.wait().succeeded)
            if failures:
                raise failures[0]
            self.assertEqual(controller.inputs, 0)
        finally:
            tasker.post_stop().wait()

    def test_popup_requires_title_both_icons_and_left_switch(self):
        # Existing historical title and tea crops with the game icon and switch
        # templates placed at the measured CN coordinates. No full private frames.
        parts = ROOT / "tests/fixtures/teapot"
        layout = json.loads((parts / "fixtures.json").read_bytes())["parts"]
        panel = np.zeros((720, 1280, 3), np.uint8)
        for key in ("cn_popup_title", "cn_popup_tea_off"):
            x, y, w, h = layout[key]["roi"]
            panel[y:y+h, x:x+w] = image(parts / layout[key]["image"])
        panel[371:403, 435:474] = image(ROOT / "assets/resource/base/image/battle/teapot/bar_storm_icon.png")
        panel[378:410, 541:585] = image(ROOT / "assets/resource/cn/image/battle/teapot/toggle_on.png")

        def check(context, controller):
            runner = tea.TeapotRunner(context)
            self.assertEqual([runner._hit(g, panel) for g in GATES], [False, True, False])
            for x, y, w, h in ((460, 95, 360, 60), (418, 365, 81, 70),
                                (680, 365, 80, 70), (525, 365, 80, 85)):
                incomplete = panel.copy()
                incomplete[y:y+h, x:x+w] = 0
                self.assertFalse(any(runner._hit(g, incomplete) for g in GATES))
            off = panel.copy()
            off[378:410, 541:585] = image(ROOT / "assets/resource/cn/image/battle/teapot/toggle_off.png")
            self.assertEqual([runner._hit(g, off) for g in GATES], [False, False, True])
            self.assertEqual(controller.clicks, [])

        self.probe(check)

    def test_strict_restricted_bypass_reports_failure_without_input(self):
        def check(context, controller):
            for entry in ("进本-限制编队直接开战", "进本-限制编队确认开始"):
                # Stub only entry recognition and the mark-restricted action.
                # The actual next edge and failure barrier remain intact.
                result = context.run_task(entry, pipeline_override={
                    entry: {"recognition": {"type": "DirectHit"}, "action": {"type": "DoNothing"}},
                })
                self.assertTrue(result.status.failed)
                self.assertEqual(controller.clicks, [])
        self.probe(check)

    def test_fixed_grand_rechecks_eight_real_frames_without_mutating_wait_node(self):
        parts = ROOT / "tests/fixtures/teapot"
        layout = json.loads((parts / "fixtures.json").read_bytes())["parts"]
        page = np.zeros((720, 1280, 3), np.uint8)
        for key in ("header_cn", "bar_tea_off", "cn_toggle_off"):
            x, y, w, h = layout[key]["roi"]
            page[y:y+h, x:x+w] = image(parts / layout[key]["image"])
        for name, x, y in (("开始任务.png", 1097, 653), ("配置变更.png", 190, 642)):
            crop = image(ROOT / "assets/resource/cn/image/battle" / name)
            h, w = crop.shape[:2]
            page[y:y+h, x:x+w] = crop

        def check(context, controller):
            self.assertTrue(context.override_pipeline({
                tea.POD_CONFIG_NODE: {"attach": {"use_storm_pod": False, "grand_entry_pod": True}},
                tea.CONFIG_NODE: {"attach": {"use_teapot": False}},
            }))
            controller.image = page
            runner = tea.TeapotRunner(context)
            before = controller.frames
            wait_node = context.get_node_data(tea.WAIT_NODE)
            with patch.object(tea, "sleep"):
                self.assertTrue(runner.run())
            self.assertEqual(controller.frames - before, 8)
            self.assertEqual(context.get_node_data(tea.WAIT_NODE), wait_node)
            self.assertEqual(controller.clicks, [])

        self.probe(check)

    @unittest.skipUnless(os.getenv("MAAFGO_STORM_FIXTURES"), "set MAAFGO_STORM_FIXTURES to natural-dual-1227")
    def test_local_cn_captures_and_guarded_input_sequence(self):
        local = Path(os.environ["MAAFGO_STORM_FIXTURES"])

        def frame(name):
            return cv2.resize(image(local / (name + ".png")), (1280, 720), interpolation=cv2.INTER_LINEAR)

        expected = {
            ("bar", True, None): ("live4-1", "q1-1", "party2-1"),
            ("bar", False, None): ("a1-0/pre", "a6-0/pre", "ready-0", "r14-1"),
            ("bar", None, False): ("ready-1", "mallparty13-0", "a2-1/pre"),
            ("popup", True, False): ("podOff-1",),
            ("popup", False, False): ("podOff2-1",),
            ("transition", None, None): ("a1-1/pre", "mallparty12-0", "r3team13-1"),
            ("unknown", None, None): ("r3sup-1", "rank-1", "xp1-1", "r2loot-1"),
        }

        def check(context, controller):
            runner = tea.TeapotRunner(context)
            for state, names in expected.items():
                for name in names:
                    current = frame(name)
                    with self.subTest(name=name), patch.object(runner, "_capture", return_value=current):
                        self.assertEqual(runner._item_frame(True), state)
                        hits = tuple(runner._hit(g, current) for g in GATES)
                        self.assertEqual(hits, (state == ("bar", True, None), state == ("popup", True, False),
                                                state == ("popup", False, False)))
            controller.image = frame("party2-1")
            controller.responses = {(884, 678): frame("podOff-1"), (563, 404): frame("podOff2-1"),
                                    (640, 564): frame("ready-1")}
            capture = runner._capture

            def alternating_bar(**kwargs):
                current = capture(**kwargs)
                if len(controller.clicks) == 3:
                    controller.image = frame("r14-1")
                return current

            with patch.object(runner, "_capture", side_effect=alternating_bar):
                self.assertTrue(runner.run())
            self.assertEqual(controller.clicks, [(884, 678), (563, 404), (640, 564)])

            # A stale positive from the observer cannot click a fresh OFF frame.
            for gate, terminal in (("风暴罐-直接设为关闭", "r14-1"), ("风暴罐-弹窗设为关闭", "podOff2-1"),
                                   ("风暴罐-关闭设定弹窗", "podOff-1")):
                controller.image = frame(terminal)
                result = context.run_task(gate, pipeline_override={gate: {"timeout": 100}})
                self.assertTrue(result.status.failed, gate)
                self.assertEqual(len(controller.clicks), 3)

        self.probe(check)


if __name__ == "__main__":
    unittest.main()
