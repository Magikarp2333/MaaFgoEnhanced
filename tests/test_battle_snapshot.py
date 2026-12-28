"""Verify observations remain a single frame even when tactical metadata changes."""
from dataclasses import replace
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "agent"))
from battle.core.enums import CardColor, Scene
from battle.core.models import BattleState, CommandCard, Confidence, ServantState, SkillState
from battle.runtime import progress
from project_mcp import Backend, NativeRunner


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(TemporaryDirectory())
        self.runner = NativeRunner(Path(folder))
        self.runner.temp = TemporaryDirectory(dir=folder)
        self.addCleanup(self.runner.close)
        self.enterContext(patch.dict(os.environ, {"MAAFGO_PROGRESS_DIR": self.runner.temp.name}))
        self.runner.info.update(status="running", runId="first")
        self.call = Backend(Path(folder), self.runner).call
        self.runtime = SimpleNamespace(ctx=SimpleNamespace(tasker=SimpleNamespace(stopping=False)),
                                       _observation_image=object(), _observation_time=100, _turn_index=1,
                                       roster_servant_ids=("123", None, None, None, None, None),
                                       identity_snapshot=Mock(return_value={"battleId": "battle-1"}))
        plan = SkillState(True, Confidence(1, "plan:skip_cd"))
        servant = ServantState(1, (plan,) * 3, Confidence(1), "123")
        closed = SkillState(True, Confidence(1, "template:no_cd"))
        self.main = BattleState(Scene.MAIN_BATTLE, Confidence(1), (), (), (), (servant,), (closed,) * 3)
        card = CommandCard(2, CardColor.BUSTER, 1, Confidence(1))
        self.hand = BattleState(Scene.COMMAND_SELECTION, Confidence(1), (card,), (), ())
        self.hud = self.enterContext(patch("battle.perception.battle_hud.read_hud",
                                           return_value={"enemies": [{"slot": 3}], "turn": 2}))
        self.icons = self.enterContext(patch("battle.perception.battle_icons.read_icons",
                                             return_value={"servants": [], "enemies": []}))
        self.enterContext(patch("battle.perception.perception._detect_crit_percent", return_value=60))

    def test_local_diagnostics_match_frame_and_are_bounded_per_scene(self):
        import cv2
        import numpy as np
        folder = Path(self.runner.temp.name).resolve()
        out = folder / "samples"
        self.enterContext(patch.object(progress, "_EVIDENCE_DIR", out))
        image = np.zeros((720, 1280, 3), dtype=np.uint8)
        image[320:351, 312:340] = (55, 135, 225)
        frame = progress.sample_frame(self.runtime.ctx, image, self.hand, self.runtime.identity_snapshot, 101)
        progress._record_sample(image, frame)
        self.assertFalse(out.exists())
        (folder / "run.id").write_text("test", "ascii")
        with patch.dict(os.environ, MAAFGO_SAVE_BATTLE_SAMPLES="0"):
            progress._record_sample(image, frame)
        self.assertFalse(out.exists())
        with patch.dict(os.environ, MAAFGO_SAVE_BATTLE_SAMPLES="1"):
            for i in range(13):
                progress._record_sample(image, dict(frame, observedAt=101+i))
            progress._record_sample(image, progress.sample_frame(
                self.runtime.ctx, image, self.main, self.runtime.identity_snapshot, 120))
        self.assertEqual(len(list(out.glob("hand-*.zip"))), 12)
        self.assertEqual(len(list(out.iterdir())), 13)
        times = []
        for path in out.glob("hand-*.zip"):
            with zipfile.ZipFile(path) as sample:
                report = json.loads(sample.read("sample.json"))
                times.append(report["observedAt"])
                self.assertNotIn("identity", report)
                self.assertEqual(report["cards"][0]["crit_percent"], 60)
                for name, tile in (("frame.png", image), ("card-2.png", image[290:470, 256:512])):
                    np.testing.assert_array_equal(cv2.imdecode(np.frombuffer(sample.read(name), np.uint8), 1), tile)
        self.assertIn(113, times)

    def test_separate_hand_hud_timestamps_and_reset(self):
        progress.publish(battle=2)
        progress.begin_battle()
        self.assertFalse(self.call("battle_state", {})["available"])
        self.assertFalse(progress.observe(self.runtime, self.main, 1))
        self.icons.assert_called_once_with(self.runtime.ctx, self.runtime._observation_image, self.main,
                                           enemies=[{"slot": 3}])
        self.assertIs(self.main.master_skills[1].available, True)
        self.runtime._observation_time = 102
        self.hud.return_value = {"enemies": [], "turn": None}
        progress.observe(self.runtime, self.hand, 1)
        progress.update_cards(replace(self.hand, cards=(replace(self.hand.cards[0], codes=("code",)),)))
        progress.publish(wave=4, planIndex=5)
        with patch("time.time", return_value=104):
            main = self.call("battle_state", {"scene": "main_battle", "runId": "first"})
            current = self.call("battle_state", {})
            self.assertEqual((main["ageSeconds"], current["ageSeconds"]), (4, 2))
            self.assertTrue(main["stale"])
            self.assertFalse(current["stale"])
            self.assertTrue(self.call("battle_state", {"maxAgeSeconds": 1})["stale"])
            self.assertEqual(current["sample"]["battle"], 2)
            self.assertEqual(current["sample"]["planIndex"], 1)
            self.assertEqual(current["sample"]["identity"]["battleId"], "battle-1")
            self.assertEqual(main["sample"]["hud"]["turn"], 2)
            self.assertIsNone(current["sample"]["hud"]["turn"])
            self.assertIsNone(main["sample"]["state"]["master_skills"][0]["available"])
            self.assertIsNone(main["sample"]["state"]["servants"][0]["skills"][0]["available"])
            card = current["sample"]["state"]["cards"][0]
            self.assertEqual((card["crit_percent"], card["codes"]), (60, ["code"]))
            self.assertNotIn("_frames", self.call("status", {})["progress"])
            progress.publish(battleResult="victory")
            self.assertTrue(self.call("battle_state", {})["stale"])
        progress.begin_battle()
        for scene in ("latest", "main_battle", "command_selection"):
            self.assertIsNone(self.call("battle_state", {"scene": scene})["sample"])

    def test_failures_never_publish_a_previous_frame_as_new(self):
        progress.observe(self.runtime, self.main, 1)
        self.hud.side_effect = RuntimeError("must not expose raw details")
        self.icons.side_effect = ValueError()
        self.runtime.identity_snapshot.side_effect = KeyError()
        self.runtime._observation_time += 1
        progress.observe(self.runtime, self.main, 2)
        sample = self.call("battle_state", {})["sample"]
        self.assertEqual(sample["observedAt"], 101)
        self.assertEqual(sample["samplingErrors"], ["identity:KeyError", "hud:RuntimeError", "icons:ValueError"])
        for key in ("hud", "icons", "identity"):
            self.assertIsNone(sample[key])
        progress.observe(self.runtime, replace(self.main, scene=Scene.VICTORY), 3)
        self.assertTrue(self.call("battle_state", {"scene": "main_battle"})["stale"])
        self.assertEqual(self.hud.call_count, 2)

    def test_no_extra_vision_outside_runner_and_no_arbitrary_inputs(self):
        with patch.dict(os.environ, {"MAAFGO_PROGRESS_DIR": ""}):
            self.assertFalse(progress.observe(self.runtime, self.main, 1))
            self.hud.assert_not_called()
        for args in ({"runId": "other"}, {"scene": "menu"}, {"maxAgeSeconds": -1},
                     {"maxAgeSeconds": False}, {"device": "unknown"}):
            with self.assertRaises(ValueError):
                self.call("battle_state", args)
        with patch("battle_editor.local_runner.controller_for") as controller:
            with self.assertRaises(ValueError):
                self.call("capture_battle", {})
            self.runner.adb, self.runner.device = "mock", "mock"
            self.runner.thread = Mock()
            self.runner.thread.is_alive.return_value = True
            with self.assertRaises(ValueError):
                self.call("capture_battle", {})
            self.runner.thread = None
            controller.assert_not_called()
