"""Exercise the public capture tool and the native observation channel on one real HUD."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import cv2
import numpy as np
from maa.custom_action import CustomAction
from maa.tasker import Tasker

from test_main_story_framework import FrameworkResources, ROOT, ScreenController
from battle.core.decider import RuleDecider
from battle.core.policy import StrategyProfile
from battle.perception import perception
from battle.runtime.progress import begin_battle, observe
from battle.runtime.runtime import AutoBattleRuntime
from battle_editor import run_history
from project_mcp import Backend, NativeRunner


class ProbeTests(FrameworkResources, unittest.TestCase):
    def setUp(self):
        path = ROOT / "tests/fixtures/battle_preset_fallback_cn/main_after_cancel.png"
        self.image = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)
        self.controller = ScreenController(self.image)
        self.runner = NativeRunner(ROOT, "test", "memory")
        self.addCleanup(self.runner.close)
        self.server = Backend(ROOT, self.runner)

    def test_capture_does_not_start_a_job_or_click(self):
        with (patch("battle_editor.local_runner.controller_for", return_value=self.controller),
              patch("maa.toolkit.Toolkit.init_option"), patch("maa.tasker.Tasker.set_log_dir")):
            reply = self.server.dispatch({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                          "params": {"name": "capture_battle", "arguments": {}}})["result"]
        self.assertFalse(reply["isError"], reply)
        row = reply["structuredContent"]
        self.assertEqual(json.loads(reply["content"][0]["text"]), json.loads(json.dumps(row)))
        self.assertEqual(row["source"], "single_frame")
        self.assertFalse(row["sample"]["samplingErrors"])
        self.assertEqual(row["sample"]["roster"][:3], ("504500", "500300", "501900"))
        self.assertEqual(row["sample"]["hud"]["targetSlot"], 3)
        self.assertEqual(row["sample"]["icons"]["enemies"][0]["charge"]["maximum"], 4)
        self.assertEqual(self.server.call("status", {}), {"status": "idle"})
        self.assertEqual((self.controller.clicks, self.controller.swipes), ([], []))

    def test_failed_adb_capture_never_uses_a_cached_frame(self):
        # Maa's get() reads cached_image, which can still be valid after a disconnect.
        with (patch("battle_editor.local_runner.controller_for", return_value=self.controller),
              patch("maa.toolkit.Toolkit.init_option"), patch("maa.tasker.Tasker.set_log_dir"),
              patch.object(self.controller, "post_screencap") as request):
            job = request.return_value.wait.return_value
            job.succeeded = False
            job.get.return_value = self.image
            with self.assertRaisesRegex(RuntimeError, "战斗采样失败"):
                self.server.call("capture_battle", {})
            job.get.assert_not_called()
        self.assertEqual(self.server.call("status", {}), {"status": "idle"})
        self.assertEqual((self.controller.clicks, self.controller.swipes), ([], []))

    def test_reverify_frontline_on_a_second_read_after_reopening_the_journal(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        previous, current = (NativeRunner(root, "test", "memory") for _ in range(2))
        self.addCleanup(previous.close)
        self.addCleanup(current.close)
        second = ScreenController(self.image)
        with (patch("battle_editor.local_runner.controller_for", side_effect=[self.controller, second]),
              patch("battle_editor.local_runner.resources", return_value=ROOT / "assets"),
              patch("maa.toolkit.Toolkit.init_option"), patch("maa.tasker.Tasker.set_log_dir")):
            sample = Backend(root, previous).call("capture_battle", {})["sample"]
            plan = SimpleNamespace(fusion={}, recovery_from=None, battle_options={}, policy={})
            info = dict(kind="battle", runId="observed", project="offline", hash="test",
                        requested=1, startedAt=sample["observedAt"])
            run_history.begin(previous, plan, info)
            run_history.checkpoint(root, info["runId"], {
                "state": sample["state"], "observedAt": sample["observedAt"],
                "_frames": {"main_battle": sample}})
            response = Backend(root, current).call("capture_battle", {"runId": "observed"})
        self.assertTrue(response["recovery"]["restored"], response["recovery"])
        self.assertFalse(response["recovery"]["actionsResumed"])
        verified = response["sample"]
        self.assertGreater(verified["observedAt"], sample["observedAt"])
        self.assertEqual(verified["identity"]["battleId"], sample["identity"]["battleId"])
        for old, new in zip(sample["identity"]["members"][:3], verified["identity"]["members"][:3]):
            self.assertEqual(old["memberId"], new["memberId"])
            self.assertEqual(new["identitySource"], "checkpoint_verified")
        for ctrl in (self.controller, second):
            self.assertEqual((ctrl.clicks, ctrl.swipes), ([], []))

    def test_recorded_frame_reaches_battle_state_without_executing_a_turn(self):
        image, ctrl = self.image, self.controller
        class Probe(CustomAction):
            def run(self, ctx, argv):
                runtime = AutoBattleRuntime(ctx, ctrl, RuleDecider(), StrategyProfile(),
                                            roster_servant_ids=("504500", "500300", "501900", None, None, None))
                runtime._observation_image = image
                state = perception.build(ctx, image, enemy_slots=(), read_skill_cooldowns=False)
                begin_battle()
                observe(runtime, state, 0)
                return True

        self.assertTrue(ctrl.post_connection().wait().succeeded)
        resource = self.resource("cn")
        self.assertTrue(resource.register_custom_action("sample_probe", Probe()))
        tasker = Tasker()
        self.assertTrue(tasker.bind(resource, ctrl))
        self.runner.info = {"status": "running", "runId": "fixture"}
        self.runner.temp = TemporaryDirectory()
        try:
            with patch.dict(os.environ, {"MAAFGO_PROGRESS_DIR": self.runner.temp.name}):
                self.assertTrue(tasker.post_task("Sample", {"Sample": {"action": {
                    "type": "Custom", "param": {"custom_action": "sample_probe"}}}}).wait().succeeded)
            sample = self.server.call("battle_state", {"runId": "fixture", "scene": "main_battle"})["sample"]
            self.assertFalse(sample["samplingErrors"])
            self.assertEqual(sample["identity"]["members"][0]["servantId"], "504500")
            self.assertEqual(sample["hud"]["enemies"][0]["hp"], 576919)
            self.assertEqual(sample["hud"]["servants"][0]["npPercent"], 60)
            self.assertIsNone(sample["state"]["master_skills"][0]["available"])
            self.assertEqual((ctrl.clicks, ctrl.swipes), ([], []))
        finally:
            tasker.post_stop().wait()
