"""Offline checks for Flutter discovery and temporary provider settings."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "console"))
from workshop_service import NativeWorkshop, EditorError
from modules.jobs.tools import KINDS, job_forms, job_options_schema, project_tools


class GuiContract(unittest.TestCase):
    def test_job_metadata_covers_the_backend(self):
        metadata = job_forms()
        self.assertEqual(set(KINDS), set(metadata))
        schema = job_options_schema({"type": "array"})
        keys = set()
        for row in metadata.values():
            self.assertTrue(row["title"])
            self.assertLessEqual(set(row.get("required", [])), set(row["fields"]))
            keys.update(row["fields"])
        self.assertEqual(set(schema["properties"]), keys)
        advertised = next(t for t in project_tools({"type": "array"}, {"type": "string"})
                          if t["name"] == "preview_job")
        props = advertised["inputSchema"]["properties"]
        self.assertEqual(metadata, props["options"]["x-job-forms"])
        self.assertEqual(set(KINDS), set(props["kind"]["enum"]))

    def test_temporary_model_key_not_in_reports_repr_or_files(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            native = NativeWorkshop(root, "cn")
            config = dict(key="test-no-real-credentials", endpoint="https://example.invalid/v1",
                          thinking="low", model="offline-test")
            try:
                call = native.handle
                self.assertRaises(EditorError, call, "teamConnection",
                                  {**config, "endpoint": "http://example.invalid/v1"})
                status = call("teamConnection", config)
                self.assertTrue(status["configured"] and status["session"])
                self.assertNotIn(config["key"], repr(native.team_connection))
                self.assertNotIn(config["key"], json.dumps(status))
                self.assertNotIn(config["key"], json.dumps(call("teamConnection", {})))
                self.assertFalse(call("teamConnection", {"clear": True})["session"])
                self.assertIsNone(native.team_connection)
                for path in root.rglob("*"):
                    if path.is_file():
                        self.assertNotIn(config["key"].encode(), path.read_bytes())
            finally:
                native.close_services()
