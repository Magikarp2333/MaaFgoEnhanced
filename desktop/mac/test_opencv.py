"""Check the Mac wheel cache and native warnings without compiling OpenCV."""
import io
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from desktop.mac import opencv


class MacOpenCVTests(unittest.TestCase):
    def test_private_wheel_avoids_the_standard_pip_cache_and_is_reused(self):
        tags = iter(("macosx_15_0_arm64", "macosx_13_0_universal2"))

        def build(command, *, env, check):
            self.assertIn("--no-cache-dir", command)
            self.assertIn("-DWITH_AVFOUNDATION=OFF", env["CMAKE_ARGS"])
            self.assertIn("objdetect", env["CMAKE_ARGS"])
            self.assertIn("#sha256=", command[-1])
            folder = Path(command[command.index("--wheel-dir") + 1])
            (folder / f"opencv_python_headless-5.1.0.95-cp312-cp312-{next(tags)}.whl").touch()

        with tempfile.TemporaryDirectory() as root, patch.object(opencv, "ROOT", Path(root)), \
                patch.object(opencv.sys, "platform", "darwin"), \
                patch.object(opencv.sys, "version_info", (3, 12)), \
                patch.object(opencv.platform, "machine", return_value="arm64"), \
                patch.object(opencv.platform, "mac_ver", return_value=("15.0", (), "arm64")) as mac, \
                patch.object(opencv.subprocess, "run", side_effect=build) as run:
            first = opencv.wheel()
            self.assertTrue(first.is_file())
            self.assertEqual(opencv.wheel(), first)
            run.assert_called_once()
            mac.return_value = ("14.0", (), "arm64")
            other = opencv.wheel()
            self.assertNotEqual(other.parent, first.parent)
            self.assertTrue(other.name.endswith("_universal2.whl"))
            self.assertEqual(opencv.wheel(), other)
            self.assertEqual(run.call_count, 2)

    def test_duplicate_class_warning_fails_even_with_zero_exit_code(self):
        warning = "objc[123]: Class CaptureDelegate is implemented in both cv2 and Maa"
        for index in (0, 1):
            results = [subprocess.CompletedProcess([], 0, stderr=warning if i == index else "")
                       for i in range(2)]
            with self.subTest(index=index), patch.object(opencv.subprocess, "run", side_effect=results), \
                    patch("sys.stderr", new_callable=io.StringIO) as stderr:
                with self.assertRaisesRegex(RuntimeError, "CaptureDelegate"):
                    opencv.verify(Path("python3"))
                self.assertIn(warning, stderr.getvalue())

    def test_loads_both_libraries_in_each_order(self):
        with patch.object(opencv.subprocess, "run",
                          return_value=subprocess.CompletedProcess([], 0, stderr="")) as run:
            opencv.verify(Path("python3"))
        first, second = (call.args[0][-1] for call in run.call_args_list)
        self.assertLess(first.index("import cv2"), first.index("Library.version()"))
        self.assertLess(second.index("Library.version()"), second.index("import cv2"))
