"""Only exercise desktop MCP locally. Every launch is a mock, no controller is attached."""
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tests"), str(ROOT / "agent")]
import project_mcp as api
from battle_editor.mcp_tasks import JobDrafts
from android_grand_fixture import desktop_plan


class TaskTools(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home)))
        self.enterContext(patch.object(tempfile, "tempdir", str(self.home)))
        self.runner = api.NativeRunner(ROOT, "unused", "localhost:22000")
        self.addCleanup(self.runner.close)
        self.server = api.Backend(ROOT, self.runner)
        self.launch = self.enterContext(patch.object(self.runner, "launch", side_effect=AssertionError("unexpected run")))
        self.call = self.server.call
        self.form = {"kind": "project", "options": {"tasks": [
            {"name": "日常战斗", "options": {"chapter": "冬木", "冬木": "爆炸中心地", "吃苹果": "gold",
             "消耗完后吃其他苹果": "No", "原生自动战斗是否使用茶壶": "No", "原生自动战斗风暴罐保护": "No"}}
        ], "confirmRisks": ["apples"]}}

    def test_actual_mcp_registry_and_json_rpc(self):
        tools = {x["name"]: x for x in self.server.tools(self.server.version)}
        for name in ("save_job_draft", "discard_job_draft", "export_android_grand"):
            self.assertFalse(tools[name]["annotations"]["readOnlyHint"])
        for name in ("job_drafts", "read_job_draft", "batch_remainder"):
            self.assertTrue(tools[name]["annotations"]["readOnlyHint"])
        response = self.server.dispatch({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "save_job_draft", "arguments": {"id": "F", "revision": 0, "request": self.form}}})
        self.assertFalse(response["result"]["isError"])
        self.assertEqual(response["result"]["structuredContent"]["omitted"], ["confirmRisks"])

    def test_unfinished_draft_scoped_to_account_and_session(self):
        drafts = JobDrafts(self.home)
        with patch("battle_editor.mcp_tasks.current", return_value=(self.home / "one", None)):
            a = drafts.save("练习", 0, {**self.form, "target": ""})
            self.assertEqual(JobDrafts(self.home).list()["drafts"], [])
        with patch("battle_editor.mcp_tasks.current", return_value=(self.home / "two", None)):
            self.assertEqual(drafts.list()["drafts"], [])
            with self.assertRaises(ValueError):
                drafts.read("练习")
            drafts.save("练习", 0, {"kind": "battle"})
        with patch("battle_editor.mcp_tasks.current", return_value=(self.home / "one", None)):
            self.assertEqual(drafts.read("练习")["request"]["target"], "")
            drafts.discard("练习", a["revision"])
            fresh = drafts.save("练习", 0, {"kind": "inventory"})
            self.assertGreater(fresh["revision"], a["revision"])
            with self.assertRaises(ValueError):
                drafts.discard("练习", a["revision"])

    def test_preview_rechecks_revision_and_never_restores_confirmations(self):
        a = self.call("save_job_draft", {"id": "A", "revision": 0, "request": self.form})
        self.assertEqual(self.call("job_drafts", {})["drafts"][0]["id"], "A")
        data = self.call("read_job_draft", {"id": "A"})["request"]
        self.assertNotIn("confirmRisks", data["options"])
        self.assertIn("confirmRisks", self.form["options"])
        self.assertEqual(data["options"]["tasks"], self.form["options"]["tasks"])
        args = {"kind": "project", "draftId": "A", "draftRevision": a["revision"]}
        preview = self.call("preview_job", args)
        self.assertFalse(preview["canStart"])
        self.assertEqual(preview["validation"]["requiredConfirmations"], ["apples"])
        ready = self.call("preview_job", {**args, "options": {"confirmRisks": ["apples"]}})
        self.assertTrue(ready["canStart"], ready["blockers"])
        self.call("discard_job_draft", {"id": "A", "revision": a["revision"]})
        with self.assertRaises(ValueError):
            self.call("start_job", {"planId": ready["planId"]})
        self.launch.assert_not_called()

    def test_no_saved_storm_permission_or_continuation(self):
        request = {"kind": "battle", "options": {"count": 39, "maxStormPods": 39, "stormPodExchange": 30}}
        a = self.call("save_job_draft", {"id": "A", "revision": 0, "request": request})
        self.assertEqual(a["omitted"], ["stormPodExchange"])
        with self.assertRaisesRegex(ValueError, "stormPodExchange"):
            self.call("preview_job", {"kind": "battle", "draftId": "A", "draftRevision": a["revision"]})
        for key in ("afterRunId", "planId", "instance", "request_id", "recovery"):
            with self.assertRaises(ValueError):
                self.call("save_job_draft", {"id": "B", "revision": 0, "request": {**request, key: "invalid"}})

    def test_continuation_from_draft_requires_new_count_and_budgets(self):
        drafts = self.server.job_drafts
        opts = {"count": 999, "limits": {"refills": {"gold": 10}}, "maxStormPods": 9, "automatic": True}
        saved = drafts.save("A", 0, {"kind": "battle", "target": "1010", "options": opts})
        follow = {"kind": "battle", "draftId": "A", "draftRevision": saved["revision"], "afterRunId": "run"}
        self.assertEqual(drafts.resolve(follow), {"kind": "battle", "options": {"automatic": True}, "afterRunId": "run"})
        self.assertEqual(drafts.resolve({**follow, "options": {"maxStormPods": 2}})["options"]["maxStormPods"], 2)
        self.assertEqual(drafts.read("A")["request"]["options"], opts)

    def test_export_verified_plan_to_instance_and_never_overwrite(self):
        with desktop_plan() as (root, name, digest):
            runner = api.NativeRunner(root)
            self.addCleanup(runner.close)
            call = api.Backend(root, runner).call
            args = {"name": name, "hash": digest}
            with self.assertRaises(ValueError):
                call("export_android_grand", {**args, "hash": "stale"})
            with self.assertRaises(ValueError):
                call("export_android_grand", {**args, "path": "../other.json"})
            output = call("export_android_grand", args)
            path = Path(output["path"])
            self.assertEqual(path.parent, root.resolve() / "config/Exports/AndroidGrand")
            self.assertIn("_maaAndroidGrand", json.loads(path.read_bytes()))
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), output["sha256"])
            self.assertNotIn("payload", output)
            self.assertEqual(output, call("export_android_grand", args))
            path.write_bytes(b"keep")
            with self.assertRaises(ValueError):
                call("export_android_grand", args)
            self.assertEqual(path.read_bytes(), b"keep")
            runner.layer = "jp"
            with self.assertRaisesRegex(ValueError, "国服"):
                call("export_android_grand", args)
