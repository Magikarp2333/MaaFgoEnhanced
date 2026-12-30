"""Offline checks for Flutter discovery and temporary provider settings."""
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "console"))
from workshop_service import NativeWorkshop, EditorError
from modules.jobs.tools import KINDS, job_forms, job_options_schema, project_tools


class GuiContract(unittest.TestCase):
    def test_project_metadata_shares_safe_defaults_without_private_fields(self):
        from project_catalog import metadata

        catalog = SimpleNamespace(tasks={"日常战斗": {"option": ["吃苹果", "connect_method", "files"]}}, options={
            "吃苹果": {"default": "gold", "cases": [{"name": "none", "option": ["limit", "secret", "jp"]}]},
            "limit": {"type": "input", "inputs": [{"name": "count", "default": "1"}]},
            "secret": {"type": "input", "inputs": [{"name": "key", "password": True, "default": "hidden"}]},
            "jp": {"resource": ["JP"], "cases": [{"name": "hidden", "option": ["unreachable"]}]},
            "connect_method": {"cases": [{"name": "hidden"}]},
            "files": {"type": "scan_select"},
        })
        with patch("project_catalog.source", return_value=(catalog, {"name": "CN"})):
            fields = metadata(ROOT, "cn", "日常战斗")["fields"]
        self.assertEqual(set(fields), {"吃苹果", "limit", "secret", "jp"})
        self.assertEqual(fields["吃苹果"]["option"]["default"], "none")
        self.assertEqual(fields["limit"]["option"]["default"], "1")
        for key in ("secret", "jp"):
            self.assertFalse(fields[key]["option"]["available"])
            self.assertNotIn("default", fields[key]["option"])
            self.assertEqual(fields[key]["items"], [])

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
