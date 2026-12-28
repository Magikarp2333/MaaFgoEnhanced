"""Run against the installed Maa runtime with image-only controller and temporary inventory."""
import json
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import cv2
import numpy as np
from maa.define import LoggingLevelEnum
from maa.library import Library
from maa.resource import Resource
from maa.tasker import Tasker

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "agent"), str(ROOT / "agent/custom"), str(Path(__file__).parent)]
from test_formation_framework import MemoryController
import box_scan_action


class TestBoxFramework(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        binary = Path(os.environ.get("MAAFW_BINARY_PATH", ROOT / "install-mxu/maafw"))
        if not binary.is_dir():
            raise unittest.SkipTest("Set MAAFW_BINARY_PATH for integration tests")
        Library.open(binary.resolve())
        Tasker.set_log_dir("")
        Tasker.set_stdout_level(LoggingLevelEnum.Off)

    def test_cn_lists_and_wrong_screen(self):
        resource = Resource()
        resource.use_cpu()
        for layer in ("base", "cn"):
            self.assertTrue(resource.post_bundle(ROOT / "assets/resource" / layer).wait().succeeded)
        resource.register_custom_action("scan_cn_box", box_scan_action.ScanBox())
        fixtures = ROOT / "tests/fixtures"
        def frame(path):
            return cv2.imdecode(np.fromfile(fixtures / path, np.uint8), cv2.IMREAD_COLOR)
        controller = MemoryController(frame("strengthening/cn_list.png"))
        self.assertTrue(controller.post_connection().wait().succeeded)
        tasker = Tasker()
        self.assertTrue(tasker.bind(resource, controller))
        self.addCleanup(lambda: tasker.post_stop().wait())

        def execute(stage):
            return tasker.post_task("国服Box练度扫描", {
                "国服Box练度扫描": {"attach": {"stage": stage, "page_limit": 1}},
                "资源包配置": {"attach": {"resource_package": "cn"}},
            }).wait().succeeded

        # Single-page memory controller has no navigation. Test the ID gate independently.
        with TemporaryDirectory() as temp, patch.object(box_scan_action, "ROOT", Path(temp)), \
                patch("box_tour.Tour.leave"), patch("box_friend.identify", return_value=(Path(temp), {"label": "CN"})):
            snapshot = Path(temp) / "config/Inventory/box_cn.json"
            self.assertTrue(execute("rank"))
            self.assertEqual(json.loads(snapshot.read_bytes())["quests"]["94061501"]["state"], "available")
            controller.image = frame("interlude/cn_list_direct.png")
            self.assertTrue(execute("interlude"))
            self.assertIn("91201101", json.loads(snapshot.read_bytes())["quests"])
            controller.image = np.zeros((720, 1280, 3), np.uint8)
            controller.image[611:691, 650:730] = frame("mystic_code/cn_female_list_210.png")
            controller.image[345:415, 620:770] = frame("mystic_code/cn_page_marker.png")
            self.assertTrue(execute("mystic"))
            raw = snapshot.read_bytes()
            self.assertEqual(json.loads(raw)["mysticCodes"]["210"]["lv"], 1)
            self.assertFalse(execute("rank"))
            self.assertEqual(snapshot.read_bytes(), raw)
            self.assertEqual(controller.inputs, 0)
