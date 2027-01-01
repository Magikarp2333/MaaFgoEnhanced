"""CN quest recognition is local, bounded to the selected frame, and never clicks."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np

from agent.battle_editor import current_quest_screen as screen
from agent.battle_editor.local_runner import NativeRunner
from agent.core.device import CaptureFailed
from agent.modules.farm import quest_screen


ROOT = Path(__file__).resolve().parents[1]


def frame(name="interlude/cn_map_free_only_live.png"):
    return cv2.imdecode(np.fromfile(ROOT / "tests/fixtures" / name, np.uint8), cv2.IMREAD_COLOR)


def inspect(image):
    return screen.inspect_quest_frame(image, project_root=ROOT)


class CurrentQuestScreenTests(unittest.TestCase):
    def test_only_card_real_ocr_preserves_title_ap_and_chapter(self):
        with patch("urllib.request.urlopen", side_effect=AssertionError("network")):
            for width, height in ((1280, 720), (1920, 1080), (960, 540)):
                with self.subTest(width=width):
                    result = inspect(cv2.resize(frame(), (width, height)))
                    self.assertEqual(result, {"screen": "detail", "message": "",
                                              "lines": ["黑森林", "AP15", "永续疯狂帝国七丘之城"]})

    def test_android_resource_layout_and_wide_bgra_frame(self):
        image = cv2.cvtColor(frame(), cv2.COLOR_BGR2BGRA)
        image = cv2.copyMakeBorder(image, 0, 0, 160, 160, cv2.BORDER_CONSTANT)
        # The Android agent receives a frame and resources at ROOT/resource.
        result = quest_screen.inspect_quest_frame(image, project_root=ROOT / "assets")
        self.assertEqual(result["lines"], ["黑森林", "AP15", "永续疯狂帝国七丘之城"])

    def test_multiple_cards_including_a_story_row_without_an_info_icon(self):
        for name in ("interlude/cn_map_interlude.png", "interlude/cn_map_merged_background.png",
                     "interlude/cn_map_without_interlude_return.png", "main_story/jp_christmas_next.png"):
            with self.subTest(name=name):
                result = inspect(frame(name))
                self.assertEqual(result["lines"], [])
                self.assertIn("唯一", result["message"])
        # A second AP label must block the first row even if its own info icon is absent.
        image = frame()
        image[288:435, 626:1100] = image[103:250, 626:1100]
        self.assertEqual(inspect(image)["lines"], [])

    def test_confirmation_takes_precedence_over_visible_cards(self):
        # Use the real button and mock only the text recognizer. A selection
        # must be explicitly supported by both the question and a stable title.
        image = frame()
        button = quest_screen._template(ROOT, "cn/image/dungeon_enter.png")
        image[549:549+button.shape[0], 778:778+button.shape[1]] = button
        image[88:150, 200:1080] = (180, 140, 35)
        # Light map decoration behind an Ordeal Call dialog, far from the title.
        cv2.circle(image, (328, 94), 17, (255, 255, 255), -1)
        cv2.putText(image, "Free Quest", (523, 132), cv2.FONT_HERSHEY_SIMPLEX, 1.3, (255, 255, 255), 3)
        title = "神剑改 风舞魔枪"
        with patch.object(quest_screen, "load_reader") as reader:
            reader.return_value.read.side_effect = [(s, .98) for s in
                ("是否挑战该关卡？", title, title, "AP 消耗：40", "")]
            result = inspect(image)
            self.assertEqual(result, {"screen": "confirm", "message": "", "lines": ["神剑改风舞魔枪", "AP40"]})
            reader.return_value.read.side_effect = [("是否挑战该关卡？", .99), (title, .98), ("另一张卡", .99)]
            self.assertEqual(inspect(image)["lines"], [])
            reader.return_value.read.side_effect = [("是否消耗苹果？", .98)]
            self.assertEqual(inspect(image)["lines"], [])

    def test_support_and_formation_do_not_identify_a_quest_from_players(self):
        for label, page in (("助战选择", "support"), ("队伍确认", "formation")):
            with patch.object(quest_screen, "load_reader") as reader:
                reader.return_value.read.return_value = (label, .99)
                result = inspect(np.zeros((720, 1280, 3), np.uint8))
                self.assertEqual(result["screen"], page)
                self.assertEqual(result["lines"], [])
                crops = [call.args[0].shape for call in reader.return_value.read.call_args_list]
                self.assertEqual(crops, [(64, 320, 3)] + ([(28, 128, 3)] if page == "formation" else []))

    def test_formation_reads_total_cost_without_guessing_quest(self):
        result = inspect(frame("formation_class/Lancer_Grand.png"))
        self.assertEqual(result["screen"], "formation")
        self.assertEqual(result["lines"], [])
        self.assertEqual(result["screenLimits"], {"costUsed": 91, "costMax": 113})

    def test_no_inference_for_non_quest_or_truncated_frame(self):
        for item in (None, np.zeros((720, 1280, 3), np.uint8), frame("main_story/cn_quest_complete_reward.png"),
                     frame("strengthening/jp_support_start.png"), frame("strengthening/jp_formation_start.png"),
                     frame("main_story/cn_battle_tutorial_forward.png"), frame("strengthening/cn_list.png"),
                     frame()[:280]):
            self.assertEqual(inspect(item)["lines"], [])


class CaptureQuestTests(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, HOME=tmp, USERPROFILE=tmp))
        self.enterContext(patch.object(tempfile, "tempdir", tmp))
        self.runner = NativeRunner(ROOT, "test-adb", "emulator-5554", avd="OnlyHere")
        self.addCleanup(self.runner.close)
        self.enterContext(patch("maa.toolkit.Toolkit.init_option"))
        self.verify = self.enterContext(patch("agent.battle_editor.local_runner.verify_avd"))
        self.controller = Mock(spec=["post_screencap", "post_connection"])
        self.controller.post_connection.return_value.wait.return_value.succeeded = True
        self.factory = self.enterContext(patch("agent.battle_editor.local_runner.controller_for",
                                               return_value=self.controller))

    def test_one_fresh_capture_on_bound_device(self):
        job = self.controller.post_screencap.return_value.wait.return_value
        job.succeeded, job.get.return_value = True, frame()
        self.assertEqual(screen.capture_quest_screen(self.runner)["lines"][0], "黑森林")
        self.verify.assert_called_once_with("test-adb", "emulator-5554", "OnlyHere")
        self.controller.post_screencap.assert_called_once()
        self.assertIsNone(self.runner.thread)
        self.assertIsNone(self.runner.tasker)

    def test_failed_capture_never_reads_previous_image(self):
        job = self.controller.post_screencap.return_value.wait.return_value
        job.succeeded = False
        with self.assertRaises(CaptureFailed):
            screen.capture_quest_screen(self.runner)
        job.get.assert_not_called()

    def test_busy_mismatched_or_unsupported_device_is_not_used(self):
        self.runner.layer = "jp"
        with self.assertRaisesRegex(ValueError, "国服"):
            screen.capture_quest_screen(self.runner)
        self.runner.layer = "cn"
        self.runner.thread = Mock()
        try:
            with self.assertRaisesRegex(ValueError, "运行中"):
                screen.capture_quest_screen(self.runner)
        finally:
            self.runner.thread = None
        self.verify.side_effect = ValueError("AVD 变更")
        with self.assertRaisesRegex(ValueError, "AVD"):
            screen.capture_quest_screen(self.runner)
        self.factory.assert_not_called()
