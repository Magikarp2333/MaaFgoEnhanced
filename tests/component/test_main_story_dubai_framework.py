"""国服迪拜通知。只保留 2026-12-27 实拍的标题、正文、按钮及定位色块。"""
from pathlib import Path
import unittest
from unittest.mock import patch

import numpy as np
from maa.custom_action import CustomAction
from maa.tasker import Tasker
from test_main_story_framework import FrameworkResources, ScreenController, StoryRunner, StoryStopped


def frame(kind):
    # t223-0、dcnt-0、nextA/post、nextE/post 实拍归一为 1280×720。排除账号、队伍及资源区域。
    image = np.zeros((720, 1280, 3), dtype=np.uint8)
    path = Path(__file__).resolve().parents[1] / "fixtures/main_story/cn_dubai_rois.npz"
    with np.load(path, allow_pickle=False) as data:
        for key in data.files:
            group, x, y = key.split("_")
            if group == kind:
                x, y = int(x), int(y)
                h, w = data[key].shape[:2]
                image[y:y+h, x:x+w] = data[key]
    return image


class DubaiNoticeTests(FrameworkResources, unittest.TestCase):
    def test_only_verified_notifications_click_and_leave_quest_count_untouched(self):
        notice, counter, entry = frame("notice"), frame("counter"), frame("entry")
        controller = ScreenController(notice)
        self.assertTrue(controller.post_connection().wait().succeeded)
        checks = {}

        class Probe(CustomAction):
            def run(self, context, argv):
                def check(label, image, *, automatic=False, repeat=False, entering=True):
                    r = StoryRunner(context)
                    r.auto_handle_restrictions = automatic
                    r.pause = lambda *_: None
                    controller.clicks.clear()
                    outcome = []
                    with patch.object(r, "action", wraps=r.action) as action:
                        for _ in range(2 if repeat else 1):
                            try:
                                outcome.append(r.interrupt(image, entering=entering, forming=True))
                            except StoryStopped:
                                outcome.append("stop")
                        if label == "entry":
                            checks["entry_actions"] = [call.args[0] for call in action.call_args_list]
                    checks[label] = (outcome, controller.clicks.copy(), r.completed, r.battles)

                check("notice", notice, repeat=True)
                beach = frame("beach")
                check("beach", beach, repeat=True)
                no_city = beach.copy()
                no_city[:70, 1135:] = 0
                check("beach_without_city", no_city)
                check("auto", notice, automatic=True)
                check("counter", counter, repeat=True)
                check("entry", entry)
                check("outside_entry", entry, entering=False)
                for label, (x, y, w, h) in (
                        ("quest", (570, 230, 142, 40)), ("formation", (440, 275, 397, 40)),
                        ("question", (496, 343, 284, 50)), ("cancel", (386, 535, 103, 52)),
                        ("start", (749, 525, 185, 74))):
                    missing = entry.copy()
                    missing[y:y+h, x:x+w] = 0
                    check(label, missing)
                for label, top, bottom in (("title", 0, 70), ("location", 222, 259),
                                           ("unlock", 259, 303), ("body", 321, 353),
                                           ("count", 358, 401), ("close", 510, 603)):
                    missing = notice.copy()
                    left, right = (840, 1250) if label == "title" else (440, 825)
                    missing[top:bottom, left:right] = 0
                    check(label, missing, automatic=True)
                panel_lost = notice.copy()
                panel_lost[330:370, 993:1063] = 0
                check("missing_panel", panel_lost, automatic=True)
                extra = notice.copy()
                extra[526:602, 210:496] = notice[526:602, 497:783]
                check("second_button", extra, automatic=True)
                for label, top, bottom in (("reward_title", 30, 110), ("amount", 310, 440), ("rolling", 606, 695)):
                    missing = counter.copy()
                    missing[top:bottom] = 0
                    check(label, missing)
                return True

        resource = self.resource("cn")
        resource.register_custom_action("dubai_probe", Probe())
        tasker = Tasker()
        self.assertTrue(tasker.bind(resource, controller))
        try:
            node = {"action": {"type": "Custom", "param": {"custom_action": "dubai_probe"}}}
            self.assertTrue(tasker.post_task("dubai_probe", {"dubai_probe": node}).wait().succeeded)
        finally:
            tasker.post_stop().wait()
        self.assertEqual(checks.pop("entry_actions"), ["进本-编队提示-点击开始"])
        self.assertEqual(len(checks), 23)
        for label, (outcome, clicks, completed, battles) in checks.items():
            with self.subTest(label=label):
                self.assertEqual((completed, battles), (0, 0))
                if label == "entry":
                    self.assertEqual(outcome, [True])
                    self.assertEqual(len(clicks), 1)
                    x, y = clicks[0]
                    self.assertTrue(745 <= x < 940 and 520 <= y < 604, clicks)
                elif label == "outside_entry":
                    self.assertEqual((outcome, clicks), ([False], []))
                elif label in ("quest", "formation", "question", "cancel", "start"):
                    self.assertEqual((outcome, clicks), (["stop"], []))
                elif label in ("notice", "beach", "auto", "counter"):
                    self.assertEqual(outcome, [True] if label == "auto" else [True, "stop"])
                    self.assertEqual(len(clicks), 1)
                    x, y = clicks[0]
                    if label == "counter":
                        self.assertTrue(490 <= x < 790 and 614 <= y < 680, clicks)
                    else:
                        self.assertTrue(590 <= x < 690 and 535 <= y < 590, clicks)
                else:
                    self.assertNotIn(True, outcome)
                    self.assertEqual(clicks, [])
        self.assertEqual(controller.swipes, [])


if __name__ == "__main__":
    unittest.main()
