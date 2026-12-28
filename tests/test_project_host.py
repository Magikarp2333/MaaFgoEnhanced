"""Offline MXU built-in tests. All system side effects are mocked; leases use a temporary home."""
from datetime import datetime
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "agent"))
from battle_editor import project_host as host
from battle_editor.instance_lock import acquire, occupancy, desktop_markers, LeaseError


class HostTaskTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ, USERPROFILE=str(self.home), HOME=str(self.home)))
        self.enterContext(patch.object(tempfile, "tempdir", str(self.home)))
        self.a, self.b = [self.runner(name, i) for i, name in enumerate(("a", "b"), 1)]
        self.manifest = self.home / "enhanced-instances.json"
        self.manifest.write_text(json.dumps({"instances": [
            {"root": r.root.name, "alias": r.root.name, "adb": sys.executable, "device": r.device}
            for r in (self.a, self.b)]}), "utf8")
        self.program = self.home / "example.exe"
        self.program.write_bytes(b"not an actual executable")
        self.assertPower = self.enterContext(patch.object(host, "_power"))
        self.notify = self.enterContext(patch.object(host, "_notify"))
        self.popen = self.enterContext(patch.object(host.subprocess, "Popen"))
        self.enterContext(patch.object(host.subprocess, "CREATE_NO_WINDOW", 0, create=True))
        self.enterContext(patch.object(host.sys, "platform", "win32"))
        self.sensitive = self.enterContext(patch.object(host, "_check_sensitive"))

    def runner(self, name, port):
        root = self.home / name
        (root / "config/MCP").mkdir(parents=True)
        (root / "agent").mkdir()
        for filename in ("main.py", "project_mcp.py"):
            (root / "agent" / filename).touch()
        return SimpleNamespace(root=root, device=f"127.0.0.1:{port}", window=None,
                               stop=Mock(is_set=Mock(return_value=False), wait=Mock(return_value=False)))

    def grant(self, runner, *, stop=True, args=None, power=()):
        data = {"programs": {"demo": {"path": str(self.program), "args": args or [], "allowStop": stop}},
                "power": list(power)}
        (runner.root / "config/MCP/host.json").write_text(json.dumps(data), "utf8")

    def build(self, name, opts, runner=None):
        data, _, blockers = host.compile_host(runner or self.a, name, opts)
        self.assertFalse(blockers)
        return data

    def test_surface_and_defaults(self):
        self.assertEqual(set(host.BUILTINS), {"__MXU_" + n + "__" for n in
                         ("SLEEP", "WAITUNTIL", "NOTIFY", "LAUNCH", "KILLPROC", "POWER")})
        for name in host.BUILTINS:
            options = host.inspect_host(self.a.root, name)
            self.assertTrue(options)
            self.assertTrue(all({"name", "description", "type", "default"} <= row.keys() for row in options))
        self.assertEqual(self.build(host.SLEEP, {}), {"sleep_time": 5})
        self.assertEqual(self.build(host.UNTIL, {}), {"target_time": "08:00"})
        self.assertTrue(self.build(host.KILL, {})["self"])
        for name in (host.POWER, host.LAUNCH):
            self.assertTrue(host.compile_host(self.a, name, {})[2])
        host.execute_host(self.a, host.KILL, {"self": True})
        self.a.stop.set.assert_not_called()
        self.popen.assert_not_called()
        self.assertPower.assert_not_called()

    def test_waits_and_cancellation(self):
        payload = self.build(host.SLEEP, {"__MXU_SLEEP_OPTION__": {"sleep_time": "7"}})
        host.execute_host(self.a, host.SLEEP, payload)
        self.a.stop.wait.assert_called_once_with(7)
        until = self.build(host.UNTIL, {"__MXU_WAITUNTIL_OPTION__": "00:00:15"})
        class Fixed(datetime):
            @classmethod
            def now(cls):
                return datetime(2026, 12, 27, 23, 59, 58)
        with patch.object(host, "datetime", Fixed):
            host.execute_host(self.a, host.UNTIL, until)
            self.a.stop.wait.assert_called_with(17)
        self.b.stop.wait.return_value = True
        with self.assertRaisesRegex(ValueError, "停止"):
            host.execute_host(self.b, host.SLEEP, payload)

    def test_invalid_or_untrusted_arguments(self):
        for task, opts in ((host.SLEEP, {"sleep_time": 0}), (host.SLEEP, {"sleep_time": True}),
                           (host.SLEEP, {"sleep_time": 3, "__MXU_SLEEP_OPTION__": "2"}),
                           (host.UNTIL, {"target_time": "25:00"}), (host.NOTIFY, {"body": "a\0b"}),
                           (host.LAUNCH, {"__MXU_LAUNCH_OPTION__": {"program": "demo", "args": "anything"}}),
                           (host.LAUNCH, {"program": "../other"}), (host.LAUNCH, {"cmd": True}),
                           (host.KILL, {"program": "demo"}), (host.KILL, {"pid": 55}),
                           (host.POWER, {"action": "unsupported"}), (host.NOTIFY, {"url": "https://localhost"})):
            with self.subTest(task=task, opts=opts), self.assertRaises(ValueError):
                host.compile_host(self.a, task, opts)
        self.popen.assert_not_called()
        self.assertPower.assert_not_called()

    def test_local_notification(self):
        data = self.build(host.NOTIFY, {"__MXU_NOTIFY_OPTION__": {"title": "标题", "body": "消息"}})
        host.execute_host(self.a, host.NOTIFY, data)
        self.notify.assert_called_once_with("标题", "消息")
        self.a.stop.is_set.return_value = True
        with self.assertRaises(ValueError):
            host.execute_host(self.a, host.NOTIFY, data)
        self.notify.assert_called_once()

    def test_process_isolation_and_no_secret_in_payload(self):
        for r in (self.a, self.b):
            self.grant(r, args=["private-argument"])
        proc = self.popen.return_value
        proc.poll.return_value = None
        data = self.build(host.LAUNCH, {"__MXU_LAUNCH_OPTION__": {"program": "demo", "args": ""},
                                       "__MXU_LAUNCH_DELAY_OPTION__": 2, "__MXU_LAUNCH_SKIP_OPTION__": "Yes"})
        self.assertNotIn("private-argument", json.dumps(data))
        self.assertNotIn(str(self.program), str(data))
        with patch.dict(os.environ, MAAFGO_MCP_TOKEN="secret"):
            host.execute_host(self.a, host.LAUNCH, data)
        self.a.stop.wait.assert_called_once_with(2)
        host.execute_host(self.a, host.LAUNCH, data)
        self.popen.assert_called_once()
        self.assertFalse(self.popen.call_args.kwargs["shell"])
        self.assertNotIn("MAAFGO_MCP_TOKEN", self.popen.call_args.kwargs["env"])
        stop = self.build(host.KILL, {"__MXU_KILLPROC_SELF_OPTION__": "No",
                                      "__MXU_KILLPROC_NAME_OPTION__": {"process_name": "demo"}})
        with self.assertRaises(ValueError):
            host.execute_host(self.b, host.KILL, stop)
        proc.terminate.assert_not_called()
        host.execute_host(self.a, host.KILL, stop)
        proc.terminate.assert_called_once()

    def test_revoked_program(self):
        self.grant(self.a, stop=False)
        data = self.build(host.LAUNCH, {"program": "demo"})
        self.assertTrue(host.compile_host(self.a, host.KILL, {"self": False, "program": "demo"})[2])
        self.grant(self.a, args=["changed"])
        with self.assertRaises(ValueError):
            host.execute_host(self.a, host.LAUNCH, data)
        self.popen.assert_not_called()

    def test_peer_preflight_and_execution_interlock(self):
        self.grant(self.a, power=["mute"])
        peer = (self.b.root, self.b.device, None)
        data = self.build(host.POWER, {"__MXU_POWER_OPTION__": "mute"})
        with acquire(*peer):
            self.assertTrue(host.compile_host(self.a, host.POWER, data)[2])
            with self.assertRaises(LeaseError):
                host.execute_host(self.a, host.POWER, data)
        self.assertPower.assert_not_called()
        self.assertPower.side_effect = lambda action: self.assertTrue(occupancy(*peer)["externalBusy"])
        with acquire(self.a.root, self.a.device, None):
            host.execute_host(self.a, host.POWER, data)
        self.assertPower.assert_called_once_with("mute")
        self.assertEqual(occupancy(*peer), {})

    def test_desktop_reservation_and_unknown_occupancy(self):
        self.grant(self.a, power=["screenoff"])
        data = self.build(host.POWER, {"action": "screenoff"})
        marker = desktop_markers(self.b.root, self.b.device, None)[1]
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text("{}", "utf8")
        self.assertTrue(host.compile_host(self.a, host.POWER, data)[2])
        with self.assertRaises(LeaseError):
            host.execute_host(self.a, host.POWER, data)
        self.manifest.write_text("{}", "utf8")
        self.assertTrue(host.compile_host(self.a, host.POWER, data)[2])
        with self.assertRaises(ValueError):
            host.execute_host(self.a, host.POWER, data)
        self.assertPower.assert_not_called()

    def test_revoked_or_sensitive_power(self):
        self.grant(self.a, power=["shutdown"])
        data = self.build(host.POWER, {"action": "shutdown"})
        self.sensitive.side_effect = ValueError("occupied")
        self.assertTrue(host.compile_host(self.a, host.POWER, data)[2])
        with self.assertRaises(ValueError):
            host.execute_host(self.a, host.POWER, data)
        self.sensitive.side_effect = None
        self.grant(self.a)
        with self.assertRaises(ValueError):
            host.execute_host(self.a, host.POWER, data)
        self.assertPower.assert_not_called()
