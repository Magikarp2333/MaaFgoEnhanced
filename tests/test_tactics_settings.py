"""Loopback editor and read-only MCP diagnostics, independent of ADB."""
import http.client
import json
from pathlib import Path
import tempfile
import threading
import unittest

import cv2
import numpy as np

from agent.battle_editor.server import create_server
from agent.battle_editor.storage import EditorError
from agent.battle_editor.tactics_settings import inspect_tactics, inspect_template


def plan():
    return {
        "team": {"name": "测试", "onFieldSvts": [{"svtId": 100100}, None, None],
                 "backupSvts": [None, None, None]},
        "actions": [{"type": "attack", "attacks": []}],
        "delegate": {"maaTactics": {"waves": [1], "turns": [{
            "blocks": [{"when": {"statuses": [[1, "sleep", False]]}, "steps": [{"skill": 1}]}],
            "cards": [{"slots": [[{"code": "star"}], [{}], [{}]]}]}]}},
        "future": [None, {"key": 12}],
    }


class EditorTacticsTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        static = self.root / "assets/web/battle-editor"
        static.mkdir(parents=True)
        (static / "index.html").write_text("test")
        self.server = create_server(self.root, 0)
        self.port = self.server.server_address[1]
        thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": .02})
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(self.server.shutdown)
        self.storage = self.server.storage
        self.record = self.storage.save_battle("测试", plan(), create=True)
        self.sidecar = self.root / "config/Tactics/projects/测试.json"
        self.body = {"name": "测试.json", "expectedHash": self.record["hash"], "expectedPolicyHash": None,
                     "policy": {"refills": {"blue": 2, "gold": 1}, "seals": 1, "drops": {"ce5": 1}}}

    def request(self, route, body, *, method="POST", expected=200, omit=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            headers = {"Origin": f"http://127.0.0.1:{self.port}", "X-Editor-Token": self.server.token,
                       "X-Editor-Project": self.server.health()["projectId"], "Content-Type": "application/json"}
            headers.pop(omit, None)
            conn.request(method, "/api/tactics/" + route, json.dumps(body), headers)
            res = conn.getresponse()
            data = json.loads(res.read())
            self.assertEqual(res.status, expected, data)
            return data
        finally:
            conn.close()

    def confirm(self, ticket, status=200):
        return self.request("policy", {"ticket": ticket, "confirm": True}, method="PUT", expected=status)

    def test_named_preview_bind_once_and_save_as_preserves_document_without_allowance(self):
        ticket = self.request("preview", self.body)["ticket"]
        self.assertFalse(self.sidecar.exists())
        self.request("policy", {"ticket": ticket}, method="PUT", expected=403)
        self.confirm(ticket)
        self.confirm(ticket, 409)
        current = self.request("inspect", self.body)
        self.assertEqual(current["binding"], "current")
        self.assertEqual(current["policy"]["sha256"], self.record["hash"])
        self.assertEqual(list(current["policy"]["refills"]), ["blue", "gold"])
        self.assertEqual(self.storage.read_battle("测试")["data"], plan())
        self.assertEqual(sorted(t["path"] for t in current["templates"]),
                         ["codes/star.png", "drops/ce5.png", "status/sleep.png"])
        self.storage.save_battle("副本", self.record["data"], create=True)
        self.assertEqual(inspect_tactics(self.storage, "副本")["binding"], "none")
        self.assertEqual(self.storage.read_battle("副本")["data"], plan())

    def test_recreating_deleted_battle_does_not_reactivate_old_allowance(self):
        self.confirm(self.request("preview", self.body)["ticket"])
        before = self.sidecar.read_bytes()
        self.storage.delete_battle("测试.json", self.record["hash"])
        for data in (plan(), plan() | {"future": 1}):
            with self.subTest(changed=data != plan()):
                with self.assertRaises(EditorError) as caught:
                    self.storage.save_battle("测试", data, create=True)
                self.assertEqual((caught.exception.code, caught.exception.status), ("policy_name_conflict", 409))
                self.assertFalse((self.storage.battle_dir / "测试.json").exists())
                self.assertEqual(self.sidecar.read_bytes(), before)
        self.storage.save_battle("新方案", plan(), create=True)
        self.assertEqual(inspect_tactics(self.storage, "新方案")["binding"], "none")

    def test_reject_missing_project_origin_token_and_stale_confirmation(self):
        for header in ("Origin", "X-Editor-Token", "X-Editor-Project"):
            self.request("preview", self.body, expected=403, omit=header)
        ticket = self.request("preview", self.body)["ticket"]
        self.server.tactics_previews[ticket] = (0, self.body)
        self.confirm(ticket, 409)
        self.assertFalse(self.sidecar.exists())

    def test_conflicts_check_both_hashes_and_stale_requires_rebinding(self):
        first = self.request("preview", self.body)["ticket"]
        second = self.request("preview", {**self.body, "policy": {"seals": 0}})["ticket"]
        self.confirm(first)
        self.confirm(second, 409)
        previous = self.sidecar.read_bytes()
        info = inspect_tactics(self.storage, "测试")
        self.body["expectedPolicyHash"] = info["policyHash"]
        ticket = self.request("preview", self.body)["ticket"]
        newer = self.storage.save_battle("测试", plan() | {"future": 1}, self.record["hash"])
        self.confirm(ticket, 409)
        self.request("inspect", self.body, expected=409)
        self.assertEqual(inspect_tactics(self.storage, "测试")["binding"], "stale")
        self.assertEqual(previous, self.sidecar.read_bytes())
        self.body["expectedHash"] = newer["hash"]
        self.confirm(self.request("preview", self.body)["ticket"])
        self.assertEqual(inspect_tactics(self.storage, "测试")["binding"], "current")

    def test_bad_limits_or_untrusted_path_never_written(self):
        for policy in ({"seals": 4}, {"flames": {"2": 90}}, {"refills": {"gold": -1}},
                       {"flameLimits": {"2": 1}}, {"flameLimits": {"01": 0}},
                       {"drops": {"../escape": 1}}, {"recovery": {"layer": "cn", "frozenSeconds": 2}}):
            self.request("preview", {**self.body, "policy": policy}, expected=422)
        self.request("inspect", {"name": "../other.json"}, expected=400)
        with self.assertRaises(EditorError):
            inspect_tactics(self.storage, "..\\other")
        self.assertFalse(self.sidecar.exists())

    def test_explicit_flame_identity_slot_and_empty_maps_survive_confirmation(self):
        policy = {"flames": {"123": 12}, "flameLimits": {"4": 1}, "refills": {}, "seals": 0}
        preview = self.request("preview", {**self.body, "policy": policy})
        saved = self.confirm(preview["ticket"])
        self.assertEqual(preview["policy"], saved["policy"])
        self.assertEqual(saved["policy"], {"sha256": self.record["hash"], **policy})

    def test_draft_validation_template_color_dimensions_and_region(self):
        broken = plan()
        broken["delegate"]["maaTactics"]["waves"] = [2]
        self.assertFalse(self.request("check", {"data": broken})["validation"]["valid"])
        report = self.request("check", {"data": plan()})
        self.assertEqual(len(report["templates"]), 2)
        self.assertFalse(report["ready"])
        for icon in ("codes/star.png", "status/sleep.png"):
            path = self.root / "config/Tactics" / icon
            path.parent.mkdir(parents=True)
            image = np.zeros((16, 16, 3), np.uint8)
            path.write_bytes(cv2.imencode(".png", image)[1].tobytes())
            self.assertFalse(inspect_template(self.root, *icon.split("/"))["ok"])
            image[:7] = 255
            path.write_bytes(cv2.imencode(".png", image)[1].tobytes())
        self.assertTrue(self.request("check", {"data": plan()})["ready"])
        self.assertFalse(inspect_template(self.root, "../", "star.png")["ok"])
        self.assertFalse(inspect_template(self.root, "codes", "../status/sleep.png")["ok"])
        self.request("inspect", {"name": "测试", "layer": "none"}, expected=400)
        self.assertFalse(self.sidecar.exists())
