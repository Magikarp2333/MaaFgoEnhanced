"""No ADB daemon or attached devices required."""
from contextlib import chdir
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import adb_devices as service


VM = "emulator-5554"
TCP = "127.0.0.1:5565"
LIST = ("devices", "-l")
NAME = ("-s", VM, "emu", "avd", "name")


class Devices(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.adb = self.make_adb(self.root / "Android SDK" / "platform-tools")

    def make_adb(self, folder):
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / service.ADB_NAME
        path.touch()
        path.chmod(0o755)
        return str(path)

    def invoke(self, op, replies, **kwargs):
        self.calls = []

        def run(cmd, **options):
            self.assertEqual(cmd[0], self.adb)
            self.assertFalse(options.get("shell"))
            self.assertGreater(options["timeout"], 0)
            self.assertEqual(options["creationflags"], getattr(subprocess, "CREATE_NO_WINDOW", 0))
            args = tuple(cmd[1:])
            self.calls.append(args)
            output = replies[args]
            if isinstance(output, list):
                output = output.pop(0)
            if output is None:
                raise subprocess.TimeoutExpired(cmd, options["timeout"])
            return subprocess.CompletedProcess(cmd, 0, output, "")

        with patch.object(subprocess, "run", run), patch.object(service.time, "sleep"):
            return service.handle({"adb": self.adb, "op": op, **kwargs})["devices"]

    def test_scan_preserves_order_and_only_queries_online_devices(self):
        text = ("List of devices attached\n" + VM + " device model:Generic transport_id:2\n"
                + TCP + " offline model:Avo_VM\nusb unauthorized\nusb2 recovery\n")
        prefix = ("-s", VM, "shell")
        devices = self.invoke("scan", {
            LIST: text, NAME: "Avo_2\r\nOK\r\n",
            prefix + ("wm", "size"): "Physical size: 1920x1080\nOverride size: 1280x720\n",
            prefix + ("pm", "path", "com.bilibili.fatego"): "package:/data/app/cn.apk",
            prefix + ("pm", "path", "com.aniplex.fategrandorder"): "",
        })
        self.assertEqual(devices[0], {"serial": VM, "state": "device", "name": "Avo_2",
                                     "avd": "Avo_2", "size": "1280×720", "layers": ["cn"]})
        self.assertEqual([d["state"] for d in devices[1:]], ["offline", "unauthorized", "unknown"])
        self.assertEqual(devices[1]["name"], "Avo VM")
        self.assertEqual(devices[2]["layers"], [])

    def test_scan_tcp_never_assumes_avd_and_tolerates_metadata_timeout(self):
        prefix = ("-s", TCP, "shell")
        rows = self.invoke("scan", {
            LIST: TCP + " device model:Generic", prefix + ("wm", "size"): None,
            prefix + ("pm", "path", "com.bilibili.fatego"): "package:cn",
            prefix + ("pm", "path", "com.aniplex.fategrandorder"): "package:jp",
        })
        self.assertEqual(rows, [{"serial": TCP, "state": "device", "name": "Generic", "layers": ["cn", "jp"]}])

    def test_exact_check_never_probes_other_serials(self):
        other = TCP + "0 device\n" + VM + " device\n"
        for text, state in [(other, "missing"), (other + TCP + " offline", "offline"),
                            (other + TCP + " device", "device"), ((TCP + " device\n") * 2, "unknown")]:
            rows = self.invoke("check", {LIST: text}, device=TCP)
            self.assertEqual(rows, [{"serial": TCP, "state": state, "name": TCP}])
            self.assertEqual(self.calls, [LIST])

    def test_saved_avd_requires_positive_match(self):
        for actual, state in [("Avo_2\nOK", "device"), ("Avo_3\nOK", "mismatch"), (None, "mismatch")]:
            rows = self.invoke("reconnect", {LIST: VM + " device", NAME: actual}, device=VM, avd="Avo_2")
            self.assertEqual(rows[0]["state"], state)
            self.assertEqual(self.calls, [LIST, NAME])

    def test_invalid_avd_binding_cannot_reconnect(self):
        for serial, avd in ((VM, ""), (TCP, "Avo_2")):
            row, = self.invoke("reconnect", {LIST: serial + " offline"}, device=serial, avd=avd)
            self.assertEqual(row["state"], "mismatch")
            self.assertEqual(self.calls, [LIST])

    def test_reconnect_local_port_rechecks_the_binding(self):
        for before in ("", TCP + " offline"):
            rows = self.invoke("reconnect", {LIST: [before, TCP + " offline", TCP + " device"],
                                             ("connect", TCP): "connected"}, device=TCP)
            self.assertEqual(rows[0]["state"], "device")
            self.assertEqual(self.calls, [LIST, ("connect", TCP), LIST, LIST])

    def test_connect_success_message_is_not_proof_of_identity(self):
        row, = self.invoke("reconnect", {LIST: TCP + "0 device", ("connect", TCP): "connected"}, device=TCP)
        self.assertEqual(row["state"], "missing")
        self.assertEqual(self.calls, [LIST, ("connect", TCP), LIST, LIST])

    def test_reconnect_offline_emulator_is_directed_and_rechecks_avd(self):
        reconnect = ("-s", VM, "reconnect")
        rows = self.invoke("reconnect", {LIST: [VM + " offline", VM + " device"],
                                        reconnect: "", NAME: "New"}, device=VM, avd="Old")
        self.assertEqual(rows[0]["state"], "mismatch")
        self.assertEqual(self.calls, [LIST, reconnect, LIST, NAME])

    def test_no_global_remote_or_unrequested_reconnect(self):
        for serial, state in [(VM, "missing"), (VM, "unauthorized"), (TCP, "device"), (TCP, "unauthorized"),
                              ("10.0.0.1:5555", "offline"), ("127.0.0.1:65536", "offline"),
                              ("localhost:5555", "missing"), ("usb42", "offline")]:
            output = "" if state == "missing" else serial + " " + state
            row, = self.invoke("reconnect", {LIST: output}, device=serial)
            self.assertEqual(row["state"], state)
            self.assertEqual(self.calls, [LIST])

    def test_invalid_request_or_list_timeout_does_not_trigger_connect(self):
        with self.assertRaises(RuntimeError):
            self.invoke("reconnect", {LIST: None}, device=TCP)
        for device in ("", "-d", "5555; cmd", 5):
            with self.assertRaises(ValueError):
                self.invoke("reconnect", {}, device=device)

    def test_explicit_path_does_not_fall_back_to_search(self):
        wrong = self.root / "adb.cmd"
        wrong.touch()
        wrong.chmod(0o755)
        with patch.object(service, "search_dirs", side_effect=AssertionError):
            for path in (str(wrong), "adb", "./adb", str(self.root / "missing/adb"), "//share/bin/adb"):
                with self.assertRaises(ValueError):
                    service.find_adb(path)
            self.assertEqual(service.find_adb(self.adb), self.adb)

    def test_sdk_lookup_and_no_implicit_cwd(self):
        with patch.dict(os.environ, {"ANDROID_HOME": str(self.root / "Android SDK")}, clear=True):
            self.assertEqual(service.find_adb(None), self.adb)
        self.make_adb(self.root)
        with (chdir(self.root), patch.object(service, "search_dirs", return_value=[
                Path("."), self.root, Path(self.adb).parent])):
            self.assertEqual(service.find_adb(None), self.adb)

    def test_cli_malformed_input_returns_one_utf8_json_error(self):
        result = subprocess.run([sys.executable, "-B", service.__file__], cwd=self.root,
                                input=b"{bad}\n", capture_output=True, check=True, timeout=5)
        self.assertEqual(len(result.stdout.splitlines()), 1)
        self.assertIn("请求", json.loads(result.stdout.decode("utf-8"))["error"])
