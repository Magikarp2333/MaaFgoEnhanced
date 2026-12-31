"""Offline contracts for the native editor, isolated from user installations."""
import base64
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "console"))
from workshop_service import NativeWorkshop, EditorError
from battle_editor.catalog import build_initial_catalog
from battle_editor.share_image import decode_share_blocks
from workshop_catalog import snapshot


class NativeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = build_initial_catalog(ROOT)
        cls.plan = json.loads((ROOT / "tests/fixtures/battle_editor/chaldea_94255.json").read_text("utf-8-sig"))

    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.root = Path(home.name).resolve()
        self.service = NativeWorkshop(self.root, "cn")
        self.addCleanup(self.service.close_services)
        self.service._catalog = self.catalog
        self.call = self.service.handle

    def test_export_android_grand_is_bound_to_current_cn_project_and_version(self):
        args = {"name": "固定队.json", "hash": "version"}
        with patch("battle_editor.farm.mobile.export_grand", return_value=b'{"team":{}}') as export:
            result = self.call("exportAndroidGrand", args)
            self.assertEqual(base64.b64decode(result["payload"]), b'{"team":{}}')
            export.assert_called_once_with(self.root, args["name"], args["hash"])
            self.service.layer = "jp"
            with self.assertRaisesRegex(ValueError, "国服"):
                self.call("exportAndroidGrand", args)
            self.assertEqual(export.call_count, 1)

    def test_current_teams_uses_local_quest_and_repeatable_phase_only(self):
        request = {"questId": 93000001, "phase": 3, "sort": "upvotes", "offset": 0}
        with patch("battle_editor.common_teams.search_common_teams", return_value={"teams": []}) as search:
            for bad in ({"phase": 1}, {"questId": 333}, {"phase": True}, {"url": "invalid"}):
                self.assertRaises(ValueError, self.call, "currentQuestTeams", {**request, **bad})
            search.assert_not_called()
            self.assertEqual(self.call("currentQuestTeams", request), {"teams": []})
            search.assert_called_once_with("current-cn-93000001-3", region="CN", sort="upvotes", offset=0,
                                           resolved_quest={"questIds": [93000001], "phase": 3})
        with patch("battle_editor.current_quest.refresh_quest_index") as refresh:
            self.assertRaises(ValueError, self.call, "refreshQuestIndex", {"url": "invalid"})
            self.assertEqual({"updated": True}, self.call("refreshQuestIndex", {}))
            refresh.assert_called_once_with(project_root=self.root, force=True)

    def test_catalog_has_workshop_metadata(self):
        cat = snapshot(ROOT)
        self.assertTrue(cat["special"])
        self.assertGreaterEqual(len(cat["scopes"]), 14)
        self.assertTrue(any(s.get("forms") and s.get("npVariants") for s in cat["servants"]))
        self.assertTrue(any(s["hits"] and s.get("npFilter") for s in cat["servants"]))

    def test_no_http_or_site_needed(self):
        self.assertFalse(hasattr(self.service, "socket"))
        self.assertTrue(self.call("grand", {})["finale"])
        self.assertTrue(self.call("grand", {})["quests"])
        self.assertNotIn("apiKey", self.call("vision", {})["config"])
        self.assertRaises(ValueError, self.call, "open_browser", {})
        self.assertRaises(ValueError, self.call, "recognize", {"bytes": ""})

    def test_preferences_are_limited_to_appearance_and_editor_choices(self):
        self.assertEqual({}, self.call("prefs", {}))
        self.call("savePrefs", {"dark": True, "limit": 150, "token": "not stored", "autoDraft": "invalid"})
        self.assertEqual({"dark": True, "limit": 150}, self.call("prefs", {}))

    def test_draft_hash_survives_list_cache_and_stale_delete(self):
        draft = {"revision": 0, "data": self.plan}
        self.service.storage.save_draft("demo", draft)
        meta = self.call("drafts", {})["drafts"][0]
        self.assertEqual(meta["hash"], self.call("drafts", {})["drafts"][0]["hash"])
        self.assertRaises(ValueError, self.call, "deleteDraft", meta)
        self.service.storage.save_draft("demo", dict(draft, revision=1))
        self.assertRaises(EditorError, self.call, "deleteDraft", dict(meta, confirm=True))
        current = self.call("drafts", {})["drafts"][0]
        self.call("deleteDraft", dict(current, confirm=True))
        self.assertEqual([], self.call("drafts", {})["drafts"])
        self.assertEqual(1, len(list(self.service.storage.backup_dir.glob("*.json"))))

    @patch("workshop_service.occupancy", return_value={})
    def test_delete_needs_confirmation_and_current_hash(self, occupied):
        request = {"name": "测试", "data": self.plan}
        record = self.service.storage.save_battle(request["name"], request["data"], create=True)
        self.assertRaises(ValueError, self.call, "deleteProject", record)
        self.assertRaises(EditorError, self.call, "deleteProject", dict(record, hash="0"*64, confirm=True))
        occupied.return_value = {"externalBusy": True}
        self.assertRaises(ValueError, self.call, "deleteProject", dict(record, confirm=True))
        occupied.return_value = {}
        self.call("deleteProject", dict(record, confirm=True))
        self.assertFalse(Path(record["path"]).exists())
        self.assertEqual(1, len(list(self.service.storage.backup_dir.glob("*.json"))))
        policy = self.root / "config/Tactics/projects" / record["name"]
        policy.parent.mkdir(parents=True)
        policy.write_text("{}", encoding="utf8")
        with self.assertRaises(EditorError) as err:
            self.service.storage.save_battle(request["name"], request["data"], create=True)
        self.assertEqual("policy_name_conflict", err.exception.code)

    def test_policy_is_version_bound_and_requires_single_use_ticket(self):
        saved = self.service.storage.save_battle("演练", self.plan, create=True)
        base = dict(name=saved["name"], expectedHash=saved["hash"])
        current = self.call("inspect", base)
        request = dict(base, expectedPolicyHash=current["policyHash"], policy={"seals": 0})
        token = self.call("previewPolicy", request)["ticket"]
        self.assertRaises(EditorError, self.call, "confirmPolicy", {"ticket": token})
        confirm = {"ticket": token, "confirm": True}
        self.assertEqual("current", self.call("confirmPolicy", confirm)["binding"])
        self.assertRaises(EditorError, self.call, "confirmPolicy", confirm)
        self.assertRaises(EditorError, self.call, "previewPolicy", request)

    def test_import_and_marker_round_trip(self):
        raw = json.dumps(self.plan).encode()
        self.assertEqual(self.call("importJson", {"bytes": base64.b64encode(raw).decode()})["data"], self.plan)
        try:
            import cv2  # noqa: F401
        except ImportError:
            self.skipTest("full desktop runtime required")
        packet = self.call("share", {"data": self.plan})
        self.assertEqual(self.plan, decode_share_blocks([item["text"] for item in packet["markers"]])["data"])

    def test_chat_is_cancellable_and_local_dispatch_only(self):
        with patch("workshop_service.chat_events", return_value=iter([("delta", {"text":"ok"}), ("done", {})])):
            self.call("chat", {"message": "mock", "costLimit": 117, "plan": {}})
            self.service.chat.join(2)
            self.assertEqual(["delta", "done", "finished"], [e["event"] for e in self.call("chatPoll", {})["events"]])
            self.call("chatCancel", {})
            self.assertTrue(self.service.cancel.is_set())
