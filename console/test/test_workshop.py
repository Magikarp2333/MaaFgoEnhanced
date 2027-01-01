"""Exercise the same saving and draft operations as the Flutter client."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "agent"))
from project_mcp import Backend, NativeRunner, EditorError, build_initial_catalog
from workshop_catalog import snapshot


class WorkshopTests(unittest.TestCase):
    def test_offline_catalog(self):
        cat = snapshot(ROOT)
        self.assertTrue(any(s["id"] == 100100 and len(s["cards"]) == 5 for s in cat["servants"]))
        self.assertTrue(any(s["id"] == 210 and s["orderChange"] for s in cat["mysticCodes"]))
        unit = next(s for s in cat["servants"] if s["id"] == 100100)
        self.assertIn(unit["npColor"], (1, 2, 3))
        self.assertTrue(all(Path(skill["icon"]).is_file() for skill in unit["skills"]))
        self.assertTrue(any("enemy" in skill.get("targets", []) for s in cat["servants"] for skill in s["skills"]))
        self.assertTrue(any(ce["image"] for ce in cat["equips"]))
        self.assertNotIn("account", cat)

    def test_save_draft_restore_and_optimistic_update(self):
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            runner = NativeRunner(home)
            server = Backend(home, runner)
            self.addCleanup(runner.close)
            self.addCleanup(server.desktop.closed.set)
            server._catalog = build_initial_catalog(ROOT)
            doc = json.loads((ROOT / "tests/fixtures/battle_editor/chaldea_94255.json").read_text("utf-8-sig"))
            doc["team"]["name"] = "初稿"
            doc["testExtension"] = {"opaque": [1, 2, 3]}
            self.assertTrue(server.call("validate", {"data": doc})["valid"])
            initial = server.call("create_project", {"name": "工坊回归.json", "data": doc})
            ref = {"name": initial["name"], "hash": initial["hash"]}
            change = json.loads(json.dumps(doc))
            change["team"]["name"] = "修订"
            draft = {"revision": 0, "id": "flutter-qa", "data": change,
                     "sourceHash": ref["hash"], "sourceName": ref["name"]}
            server.call("save_draft", draft)
            with self.assertRaises(EditorError):
                server.call("save_draft", draft)
            saved = server.call("read_draft", {"id": draft["id"]})
            self.assertEqual(saved["data"], change)
            server.call("update_project", {**ref, "data": change})
            with self.assertRaises(EditorError):
                server.call("update_project", {**ref, "data": doc})
            self.assertEqual(server.call("read_project", {"name": ref["name"]})["data"], change)
            backups = list((home / "config/BattleEditor/backups").glob("*.json"))
            self.assertEqual(len(backups), 1)
            self.assertEqual(json.loads(backups[0].read_text("utf-8-sig")), doc)
