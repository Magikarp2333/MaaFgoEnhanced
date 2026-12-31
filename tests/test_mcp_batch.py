"""Offline MCP batch contracts. Compile real tasks, but never attach a controller."""
from copy import deepcopy
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "agent"))
import project_mcp as api
from battle_editor import project_tasks, run_history
from battle_editor.box_accounts import bind
from battle_editor.mcp_batch import BatchTracker, _split


def project(name="日常战斗", **fields):
    options = {"原生自动战斗是否使用茶壶": "No", "原生自动战斗风暴罐保护": "No", **fields}
    return {"kind": "project", "options": {"tasks": [{"name": name, "options": options}]}}


class BatchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = api.build_initial_catalog(ROOT)
        raw = json.loads((ROOT / "tests/fixtures/bbc/爱尔奎特_光狐_光狐.json").read_bytes())
        cls.data = api.import_bbc_document(ROOT, raw)["data"]
        cls.source = project_tasks.source(api.NativeRunner(ROOT))

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ, HOME=str(self.root), USERPROFILE=str(self.root)))
        self.enterContext(patch.object(tempfile, "tempdir", str(self.root)))
        (self.root / "options").mkdir()
        for name in ("Chaldea导入手动输入", "原生自动战斗助战方式"):
            path = ROOT / "assets/options" / (name + ".json")
            shutil.copy2(path, self.root / "options" / path.name)
        self.runner = api.NativeRunner(self.root, "unused", "memory")
        self.server = api.Backend(self.root, self.runner)
        self.server._catalog = self.catalog
        self.enterContext(patch.object(project_tasks, "source", return_value=self.source))
        self.batch = BatchTracker(self.runner)
        record = self.server.call("create_project", {"name": "同关", "data": self.data})
        self.battle = {"kind": "battle", "name": record["name"], "hash": record["hash"]}
        self.launch = self.enterContext(patch.object(self.runner, "launch", return_value={"runId": "first",
                                                                                        "status": "starting"}))

    def plan(self, args):
        normalized, cursor = self.batch.prepare(args)
        plan = self.server._plan(normalized)
        plan.mcp_batch = self.batch.bind(plan, cursor)
        return plan

    def save(self, plan, name="first", status="completed", **changes):
        self.assertFalse(plan.blockers)
        info = dict(runId=name, startedAt=123.0, kind=plan.kind, requested=plan.count,
                    project=plan.name, hash=plan.hash)
        run_history.begin(self.runner, plan, info)
        progress = {"completed": plan.mcp_batch["count"]}
        if plan.steps:
            progress.update(stepName=plan.steps[0].name, stepsCompleted=1, stepIndex=1)
        run_history.finish(self.root, dict(**info, status=status, progress={**progress, **changes}, endedAt=125.0))

    def test_positive_decimal_strings_beyond_python_integer_limit(self):
        for total in (1, 9, 99, 998, 999, 1000, 1998, 2000, 10001, 1000000, 10**35):
            self.assertEqual(_split(str(total)), (min(total, 999), str(max(total - 999, 0))))
        self.assertEqual(_split("1" + "0"*8000), (999, "9"*7997 + "001"))
        for value in ("1\n", "", " ", "03", "0", "+1", "-4", "1.5", "1e3", "４", 55, True, None):
            with self.assertRaises(ValueError):
                _split(value)

    def test_invalid_counts_and_task_types_rejected(self):
        first = project()
        first["options"]["tasks"] *= 2
        for request in ({"kind": "story"}, project("启动bbc"), first, project(battle_mode="bbc"),
                        project(原生自动战斗次数=998), {**self.battle, "afterRunId": "first"},
                        *({**self.battle, "options": {"count": x}} for x in (False, 12, 1000)),
                        {**self.battle, "options": {"stormPodExchange": 30}}):
            with self.subTest(request=request), self.assertRaises(ValueError):
                self.batch.prepare({**request, "target": "1000"})
        self.assertEqual(self.batch.prepare(self.battle), (self.battle, None))

    def test_project_count_and_step_receipts_are_distinct(self):
        for i, name in enumerate(("日常战斗", "迦勒底之门", "芥雏子学姐连续代打")):
            item = project(name, 原生自动战斗次数=999)
            original = deepcopy(item)
            plan = self.plan({**item, "target": "2304"})
            self.assertEqual(item, original)
            self.assertEqual(plan.steps[0].options["原生自动战斗次数"], 999)
            self.assertEqual(plan.count, 1)
            self.save(plan, str(i))
            view = BatchTracker(self.runner).remainder(str(i))
            self.assertEqual((view["remaining"], view["nextCount"]), ("1305", 999))
            with self.assertRaisesRegex(ValueError, "不符"):
                self.plan({**project(name, 原生自动战斗是否使用茶壶="Yes"), "afterRunId": str(i)})

    def test_only_latest_settled_win_count_is_a_remainder(self):
        plan = self.plan({**project(), "target": "1001"})
        for idx, changes in enumerate((dict(completed=None), dict(completed=998), dict(completed=1000),
                                       dict(stepsCompleted=0), dict(stepName="迦勒底之门"), dict(stepIndex=2),
                                       dict(stopReason="bond_max"), dict(status="unconfirmed"), dict(status="failed"))):
            with self.subTest(changes=changes):
                self.save(plan, str(idx), **changes)
                with self.assertRaises(ValueError):
                    self.batch.remainder(str(idx))
        self.save(plan, "complete")
        next_plan = self.plan({**project(), "afterRunId": "complete"})
        self.assertEqual(next_plan.steps[0].options["原生自动战斗次数"], 2)
        self.save(next_plan, "last")
        self.assertEqual(self.batch.remainder("last")["remaining"], "0")
        with self.assertRaisesRegex(ValueError, "无剩余"):
            self.plan({**project(), "afterRunId": "last"})
        with self.assertRaisesRegex(ValueError, "最新"):
            self.batch.remainder("complete")
        with self.assertRaisesRegex(ValueError, "最新"):
            self.save(next_plan, "stale")

    def test_must_match_task_version_device_and_active_profile(self):
        plan = self.plan({**self.battle, "target": "1100"})
        self.save(plan)
        with self.assertRaises(ValueError):
            self.plan({**project(), "afterRunId": "first"})
        changed = self.server.call("create_project", {"name": "其它", "data": self.data})
        with self.assertRaisesRegex(ValueError, "方案版本"):
            self.plan({"kind": "battle", "name": changed["name"], "hash": changed["hash"], "afterRunId": "first"})
        for field, value in (("device", "other"), ("layer", "jp")):
            with patch.object(self.runner, field, value), self.assertRaises(ValueError):
                self.batch.remainder("first")
        bind(self.root, "123456789012")
        with self.assertRaisesRegex(ValueError, "账号"):
            self.batch.remainder("first")

    def test_project_can_change_apples_without_changing_quest(self):
        first = project(chapter="冬木", 冬木="爆炸中心地", 吃苹果="gold")
        first["options"]["confirmRisks"] = ["apples"]
        self.save(self.plan({**first, "target": "1099"}))
        second = project(chapter="冬木", 冬木="爆炸中心地")
        plan = self.plan({**second, "afterRunId": "first"})
        self.assertEqual(plan.steps[0].options["吃苹果"], "none")
        with self.assertRaisesRegex(ValueError, "关卡"):
            self.plan({**project("迦勒底之门"), "afterRunId": "first"})

    def test_multibackend_keeps_target_and_remainder_in_the_selected_worker(self):
        self.save(self.plan({**project(), "target": "1234"}))
        other = api.Backend(self.root, api.NativeRunner(self.root, "unused", "different-device"))
        workers = {"a": self.server, "b": other}
        scheduler = api.Scheduler(workers, 2, api.IDENTITY, monitor=False,
                                  factory=lambda w, _: SimpleNamespace(call=w.call, close=w.runner.close))
        self.addCleanup(scheduler.close)
        multi = api.MultiBackend(scheduler)
        tools = {row["name"]: row["inputSchema"] for row in multi.tools("2025-06-18")}
        self.assertIn("target", tools["preview_job"]["properties"])
        self.assertIn("instance", tools["batch_remainder"]["required"])
        for params in ({"runId": "first"}, {"runId": "first", "instance": "b"}):
            with self.assertRaises(ValueError):
                multi.call("batch_remainder", params)
        valid = multi.call("batch_remainder", {"runId": "first", "instance": "a"})
        self.assertEqual(valid["remaining"], "235")
        preview = multi.call("preview_job", {**project(), "instance": "a", "afterRunId": valid["runId"]})
        self.assertEqual(preview["batch"]["count"], 235)
        self.launch.assert_not_called()

    def test_account_change_after_preview_is_rejected_before_launch(self):
        first = self.server.call("preview_job", {**project(), "target": "5000"})
        bind(self.root, "123456789012")
        with self.assertRaises(ValueError):
            self.server.call("start_job", {"planId": first["planId"]})
        self.launch.assert_not_called()

    def test_batch_status_crosses_restart_without_carrying_apple_authorization(self):
        path = self.root / "config/Tactics/projects" / self.battle["name"]
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({"sha256": self.battle["hash"], "refills": {"gold": 3}}), "utf8")
        first = {**self.battle, "target": "1009", "options": {"count": 999, "limits": {"refills": {"gold": 1}}}}
        preview = self.server.call("preview_job", first)
        self.assertEqual(preview["batch"]["remaining"], "10")
        self.assertEqual(preview["policy"]["refills"], {"gold": 1})
        self.launch.assert_not_called()
        receipt = self.server.call("start_job", {"planId": preview["planId"]})
        plan = self.launch.call_args.args[0]
        self.assertEqual(receipt["batch"], preview["batch"])
        self.save(plan, receipt["runId"])
        restarted = api.Backend(self.root, self.runner)
        restarted._catalog = self.catalog
        saved = restarted.call("job_history", {"runId": "first"})
        self.assertTrue(saved["hasBatch"])
        self.assertNotIn("_batch", saved)
        cursor = restarted.call("batch_remainder", {"runId": "first"})
        result = restarted.call("preview_job", {**self.battle, "afterRunId": cursor["afterRunId"]})
        self.assertEqual(result["count"], 10)
        self.assertEqual(result["policy"]["refills"], {})
        self.assertEqual(result["batch"]["remaining"], "0")
        self.launch.assert_called_once()
