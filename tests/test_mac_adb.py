"""Read-only Mac diagnostics with simulated ADB output and a mock controller."""
from contextlib import nullcontext
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "tools"), *sys.path]):
    import mac_adb as mac


DEVICE = "127.0.0.1:5565"
CN = "com.bilibili.fatego"
JP = "com.aniplex.fategrandorder"
ONLINE = f"{DEVICE} device product:avo model:Cuttlefish transport_id:23\n"
FOREGROUND = f"Display #0 (activities from top to bottom):\n  topResumedActivity=ActivityRecord{{abc u0 {CN}/.Main t1}}"


class DeviceTests(unittest.TestCase):
    def test_only_local_ports(self):
        for value in (" 5565 ", "localhost:05565", DEVICE):
            self.assertEqual(mac.loopback(value), DEVICE)
        for value in ("1", "65535"):
            self.assertEqual(mac.loopback(value), "127.0.0.1:" + value)
        for value in ("", "0", "65536", "-1", "emulator-5554", "10.0.0.2:5555",
                      "localhost.example:5555", "127.0.0.1:5555;id", "5555\n5565"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                mac.loopback(value)

    def test_adb_connect_requires_the_exact_online_transport(self):
        other = "List of devices attached\n127.0.0.1:55650 device transport_id:9\n"
        with patch.object(mac, "adb_command", side_effect=["connected", other + ONLINE]) as adb:
            self.assertEqual(mac.transport("adb", DEVICE, connect=True), "23")
            self.assertEqual(adb.call_args_list, [call("adb", "connect", DEVICE), call("adb", "devices", "-l")])
        for state in ("offline transport_id:23", "device", "device transport_id:bad", ""):
            listing = other + f"{DEVICE} {state}\n"
            with (self.subTest(state=state), patch.object(mac, "adb_command", side_effect=["connected", listing]),
                  self.assertRaises(RuntimeError)):
                mac.transport("adb", DEVICE, connect=True)
        with (patch.object(mac, "adb_command", return_value=f"{DEVICE} unauthorized transport_id:23"),
              self.assertRaisesRegex(RuntimeError, "允许 ADB")):
            mac.transport("adb", DEVICE)

    def test_foreground_requires_correct_package_user_and_default_display(self):
        mac.check_display(FOREGROUND, CN)
        mac.check_display(FOREGROUND.replace("topResumedActivity=", "mResumedActivity: ").replace(CN, JP), JP)
        for dump in (FOREGROUND.replace(CN, JP), FOREGROUND.replace(CN, CN + ".other"),
                     FOREGROUND.replace(" u0 ", " u10 "), FOREGROUND.replace("topResumedActivity", "mLastPausedActivity"),
                     FOREGROUND.splitlines()[1], ""):
            with self.subTest(dump=dump), self.assertRaises(RuntimeError):
                mac.check_display(dump, CN)
        for number, indent in ((3, ""), (14, "  ")):
            default = FOREGROUND.replace(CN, "com.android.launcher")
            dynamic = default + "\n" + indent + FOREGROUND.replace("#0", f"#{number}")
            with self.subTest(number=number), self.assertRaisesRegex(RuntimeError, f"屏幕 {number}"):
                mac.check_display(dynamic, CN)


class ProbeTests(unittest.TestCase):
    def setUp(self):
        self.adb = self.enterContext(patch.object(mac, "adb_command"))
        self.enterContext(patch.object(mac.shutil, "which", return_value="/mock/adb"))
        self.adb.side_effect = ["connected", ONLINE, ONLINE, FOREGROUND, ONLINE, FOREGROUND]
        self.ctrl = Mock()
        self.ctrl.post_connection.return_value.wait.return_value.succeeded = True
        self.acquire = Mock(return_value=nullcontext())
        self.controller = Mock(return_value=self.ctrl)
        self.capture = Mock(return_value=SimpleNamespace(shape=(720, 1280, 3)))
        self.enterContext(patch.dict(sys.modules, {
            "maa.tasker": SimpleNamespace(Tasker=Mock()),
            "maa.toolkit": SimpleNamespace(Toolkit=Mock()),
            "core.leases": SimpleNamespace(acquire=self.acquire),
            "battle_editor.local_runner": SimpleNamespace(controller_for=self.controller),
            "core.device": SimpleNamespace(capture=self.capture),
        }))

    def test_sample_checks_transport_and_foreground_before_and_after(self):
        result = mac.probe("5565", "cn")
        self.assertEqual(result, {"device": DEVICE, "layer": "cn", "width": 1280, "height": 720,
                                  "capture": "RawWithGzip", "input": "AdbShell", "package": CN})
        self.acquire.assert_called_once_with(mac.ROOT, DEVICE, None)
        self.controller.assert_called_once_with("/mock/adb", DEVICE, "RawWithGzip", "AdbShell")
        self.capture.assert_called_once_with(self.ctrl, timeout=8)
        self.assertEqual(self.ctrl.method_calls, [call.post_connection()])
        devices = call("/mock/adb", "devices", "-l")
        activities = call("/mock/adb", "-s", DEVICE, "shell", "dumpsys", "activity", "activities")
        self.assertEqual(self.adb.call_args_list, [call("/mock/adb", "connect", DEVICE), devices,
                                                  devices, activities, devices, activities])

    def test_mismatched_server_fails_before_capture(self):
        with self.assertRaises(RuntimeError):
            mac.probe("5565", "jp")
        self.controller.assert_not_called()
        self.capture.assert_not_called()

    def test_connection_failure_skips_capture(self):
        self.ctrl.post_connection.return_value.wait.return_value.succeeded = False
        with self.assertRaisesRegex(RuntimeError, "MaaFramework"):
            mac.probe("5565", "cn")
        self.capture.assert_not_called()

    def test_discard_frame_after_transport_or_display_change(self):
        for responses in ([ONLINE.replace(":23", ":24")], [ONLINE, FOREGROUND.replace("#0", "#3")]):
            self.adb.side_effect = ["connected", ONLINE, ONLINE, FOREGROUND, *responses]
            self.capture.reset_mock()
            with self.subTest(responses=responses), self.assertRaises(RuntimeError):
                mac.probe("5565", "cn")
            self.capture.assert_called_once()

    def test_reject_portrait_display(self):
        self.capture.return_value = SimpleNamespace(shape=(1784, 824, 3))
        with self.assertRaisesRegex(RuntimeError, "16:9"):
            mac.probe("5565", "cn")


if __name__ == "__main__":
    unittest.main()
