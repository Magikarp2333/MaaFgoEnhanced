"""Offline frame conversion and native buffer ownership regressions."""
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image
from maa.agent.agent_server import AgentServer

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from formation_test_support import formation
from battle.perception.frame import normalize_frame, normalize_screencap

with patch.object(AgentServer, "custom_action", lambda *args: lambda cls: cls):
    import servant_up_action


class FrameNormalizationTests(unittest.TestCase):
    def test_retained_frames_survive_native_buffer_reuse(self):
        pixels = np.array([[[11, 22, 33, 44]]], dtype=np.uint8)
        job = SimpleNamespace(to_numpy=lambda: pixels)
        snapshots = [formation._norm_img(job), servant_up_action._norm_img(job)]
        self.assertTrue(np.shares_memory(normalize_frame(job), pixels))
        self.assertTrue(np.shares_memory(normalize_screencap(job), pixels))
        pixels.fill(0)
        for frame in snapshots:
            np.testing.assert_array_equal(frame, [[[11, 22, 33]]])

    def test_pil_screenshots_are_writable_without_reordering_channels(self):
        image = Image.new("RGBA", (1, 1), (3, 5, 7, 9))
        frame = normalize_screencap(image)
        np.testing.assert_array_equal(frame, [[[3, 5, 7]]])
        frame.fill(0)
        self.assertEqual(image.getpixel((0, 0)), (3, 5, 7, 9))

    def test_gray_depth_and_unsupported_shapes(self):
        gray = np.array([[2, 17]], dtype=np.uint16)
        for convert in (normalize_frame, normalize_screencap):
            result = convert(gray)
            self.assertEqual(result.dtype, np.uint8)
            np.testing.assert_array_equal(result, [[[2, 2, 2], [17, 17, 17]]])
            for invalid in (None, [], np.zeros(3), np.zeros((2, 3, 2)), np.zeros((2, 3, 5))):
                self.assertIsNone(convert(invalid))
