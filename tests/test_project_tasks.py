"""Native project-task end-to-end contracts with no real device or host effects."""
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "agent"))
import project_mcp as api
from battle_editor import project_runner as queue
from battle_editor import project_tasks as tasks
from battle_editor.instance_lock import occupancy
from battle_editor.project_host import BUILTINS, SLEEP, POWER
from battle_editor.scheduler import Scheduler
from battle_editor.storage import EditorError


def item(name, **options):
    return {"name": name, "options": options}


class TaskTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ, HOME=str(self.folder), USERPROFILE=str(self.folder)))
        self.enterContext(patch.object(tempfile, "tempdir", str(self.folder)))
        self.runner = api.NativeRunner(ROOT, "unused", "localhost:22000")
        self.backend = api.Backend(ROOT, self.runner)
        self.addCleanup(self.runner.close)

    def preview(self, *steps, risks=()):
        return self.backend.call("preview_job", {"kind": "project", "options": {
            "tasks": list(steps), "confirmRisks": list(risks)}})

    def inspect(self, **opts):
        return self.backend.call("inspect_mxu_task", {"instance_id": "native", "page_size": 50, **opts})

    def test_full_registration_and_layer(self):
        catalog = self.inspect()
        self.assertEqual(catalog["total"], len(tasks.TASKS) + len(BUILTINS))
        names = {t["name"] for t in catalog["items"]}
        self.assertEqual(names, set(tasks.TASKS) | set(BUILTINS))
        self.assertEqual(set(tasks.source(self.runner)[0].tasks),set(tasks.TASKS))
        self.assertFalse(self.inspect(task="地狱的试炼")["available"])
        with self.assertRaises(ValueError):
            self.preview(item("地狱的试炼"))
        self.runner.layer = "jp"
        self.assertFalse(self.inspect(task="自动主线物语")["available"])
        for task in ("数据导入","自动主线物语"):
            with self.assertRaises(ValueError):
                self.preview(item(task))
        self.assertTrue(self.inspect(task="地狱的试炼")["available"])
        self.assertEqual(self.inspect(task="__MXU_SLEEP__")["items"][0]["default"], 5)

    def test_ordinary_run_preserves_selected_stage_count_and_refill(self):
        for layer in ("cn", "jp"):
            self.runner.layer = layer
            for task, target in [
                ("日常战斗", {"chapter": "冬木", "冬木": "爆炸中心地"}),
                ("迦勒底之门", {"chaldea_gate_quest_type": "QP"}),
                ("芥雏子学姐连续代打", {}),
            ]:
                with self.subTest(layer=layer, task=task):
                    defaults = self.preview(item(task))["validation"]["steps"][0]["options"]
                    self.assertEqual((defaults["原生自动战斗次数"], defaults["吃苹果"]), (1, "none"))
                    opts = {**target, "原生自动战斗次数": 10, "吃苹果": "gold",
                            "消耗完后吃其他苹果": "No", "原生自动战斗是否使用茶壶": "No",
                            "原生自动战斗风暴罐保护": "No"}
                    check = self.preview(item(task, **opts))
                    self.assertFalse(check["canStart"])
                    self.assertEqual(check["validation"]["requiredConfirmations"], ["apples"])
                    ready = self.preview(item(task, **opts), risks=["apples"])
                    self.assertTrue(ready["canStart"], ready["blockers"])
                    self.assertEqual(len(ready["validation"]["steps"]), 1)
                    self.assertLessEqual(opts.items(), ready["validation"]["steps"][0]["options"].items())
        for n in (0, 1000):
            with self.assertRaises(ValueError):
                self.preview(item("日常战斗", 原生自动战斗次数=n))

    def test_catalog_options_and_input(self):
        q = self.inspect(task="强化从者",option="强化从者-全从者列表",query="玛修")
        self.assertEqual(q["total"], 1)
        mash = q["items"][0]
        self.assertTrue(q["option"]["parents"])
        chosen = item("强化从者", **{"强化从者-选择方式":"all", "强化从者-全从者列表":mash["name"],
                                  mash["option"][0]: 86})
        p = self.preview(chosen, risks=["enhance"])
        self.assertTrue(p["canStart"],p["blockers"])
        self.assertEqual(p["validation"]["steps"][0]["options"][mash["option"][0]],86)
        self.assertFalse(self.preview(item("强化从者"),risks=["enhance"])["canStart"])
        with self.assertRaises(ValueError):
            self.inspect(task="截图",option="吃苹果")
        with self.assertRaises(ValueError):
            self.preview(item("强化从者",**{"强化从者-选择方式":"current","强化从者-当前从者目标等级":121}))

    def test_only_active_fields_and_bound_values(self):
        bad = [item("技能升级", 技能1等级=8), item("截图",entry="打开编队与战斗编辑器"),
               item("关闭游戏",**{"资源包类型-cn":"cn"}), item("原生自动战斗_多次入口"),
               item("启动bbc",connect_method="auto"), item("启动bbc",manual_port="localhost:22001"),
               item("BBC 配置转 Chaldea 本地队伍", BBC转换来源配置="../outside.json"),
               item("Chaldea 自动编队", Chaldea导入手动输入="C:/data/test.json"),
               item("自动抽护符",**{"自动抽护符-抽取次数":0}),item("截图",device="custom"),
               {"name":"截图","pipeline_override":{"截图":{"action":"Click"}}}]
        for task in bad:
            with self.subTest(task=task), self.assertRaises((ValueError,EditorError)):
                self.preview(task)
        with self.assertRaises(ValueError):
            self.preview()
        with self.assertRaises(ValueError):
            self.preview(*[item("截图")]*101)

    def test_preview_uses_immutable_plan_and_risk_list(self):
        skills = item("技能升级", 从者技能强化模式="custom", 技能1等级=8,技能2等级=9,技能3等级=10)
        jobs = [skills,item("素材兑换"),item("每日1石"),item("自动抽护符")]
        p = self.preview(*jobs)
        self.assertNotIn("planId",p)
        codes = p["validation"]["requiredConfirmations"]
        self.assertCountEqual(codes,["skills","exchange","paidSummon","ticket"])
        ready = self.preview(*jobs,risks=codes)
        self.assertTrue(ready["canStart"],ready["blockers"])
        original = ready["planId"]
        with patch.object(self.runner,"launch") as launch:
            self.backend.call("start_job", {"planId":original})
            self.assertEqual([s.name for s in launch.call_args.args[0].steps],[j["name"] for j in jobs])
            with self.assertRaises(ValueError):
                self.backend.call("start_job", {"planId":original})
            launch.assert_called_once()

    def test_real_threads_queue_isolation_and_stop(self):
        # Real leases, real telemetry, empty installation config; no real controller.
        first, second = [api.NativeRunner(self.folder/n, "unused", d)
                         for n,d in [("a","localhost:32001"),("b","localhost:32002")]]
        for runner in (first,second):
            runner.root.mkdir()
            self.addCleanup(runner.close)
        plan = api.build_job(self.runner, {"kind":"project","options":{"tasks":[item(SLEEP,sleep_time=3)]}})
        self.assertEqual(plan.steps[0].host, {"sleep_time":3})
        live = first.launch(plan)
        with self.assertRaises(ValueError):
            api.NativeRunner(self.folder/"c","unused","127.0.0.1:32001").launch(plan)
        other = second.launch(plan)
        first.control("stop",live["runId"])
        first.thread.join(5)
        self.assertEqual(first.status()["status"],"stopped")
        self.assertIn(second.status()["status"], ("running","starting"))
        second.thread.join(6)
        self.assertEqual(second.status()["status"],"completed")
        self.assertEqual(second.status()["stepsCompleted"],1)
        history=api.run_history.history(second,{"runId":other["runId"]})
        self.assertEqual(history["progress"]["stepsCompleted"],1)
        self.assertFalse(occupancy(first.root,first.device,None))

    def test_failure_stops_remaining_steps_and_no_override_leak(self):
        runner=api.NativeRunner(self.folder, "unused", "localhost:22001")
        self.addCleanup(runner.close)
        plan=api.build_job(self.runner,{"kind":"project","options":{"tasks":[
            item("技能升级",从者技能强化模式="custom",技能1等级=8,技能2等级=9,技能3等级=10),
            item("截图"),item("登录")],"confirmRisks":["skills"]}})
        tasker=Mock()
        tasker.post_task.side_effect=[Mock(**{"wait.return_value.succeeded":v}) for v in (True,False)]
        from contextlib import nullcontext
        with patch.object(queue,"_session",return_value=nullcontext(tasker)):
            runner.launch(plan)
            runner.thread.join(5)
        self.assertEqual(runner.status()["status"],"failed")
        self.assertEqual(runner.status()["stepsCompleted"],1)
        self.assertEqual(runner.status()["stepIndex"],2)
        self.assertEqual(tasker.post_task.call_count,2)
        self.assertEqual(tasker.post_task.call_args.args[0],"截图")
        self.assertEqual(set().union(*(p.keys() for p in tasker.post_task.call_args.args[1])),{"资源包配置"})

    def test_external_file_binding_and_override_safety(self):
        f=self.folder/"team.json"
        f.write_text("{}",encoding="utf8")
        s=tasks.Step("队伍","entry")
        s.bind(self.folder,f)
        f.write_text('{"v":2}',encoding="utf8")
        with self.assertRaises(ValueError):
            s.recheck(self.folder)
        self.assertEqual(tasks._substitute(["{n}","a{n}","{s}"],{"{n}":7,"{s}":"{n}"}),[7,"a7","{n}"])

    def test_host_exclusivity_on_parent_scheduler(self):
        class Worker:
            def __init__(self, alias, identity):
                self.info={"instance":alias}
            def call(self,name,args):
                if name=="preview_job":
                    return {"kind":"project","planId":args["kind"],"canStart":True,"expiresInSeconds":90,
                            "risks":[{"code":"power"}] if args["kind"]=="power" else []}
                return {"status":"running","runId":"example"}
            def close(self):
                pass
        s=Scheduler({"a":"a","b":"b"},2,api.IDENTITY,factory=Worker,monitor=False)
        self.addCleanup(s.close)
        for alias,kind in (("a","power"),("b","plain")):
            s.call("preview_job", {"instance":alias,"kind":kind})
        row=s.call("enqueue_job",{"instance":"a","planId":"power"})
        with self.assertRaises(ValueError):
            s.call("start_job", {"instance":"b","planId":"plain"})
        s.call("cancel_queued", {"instance":"a","ticketId":row["ticketId"]})
        s.call("start_job", {"instance":"b","planId":"plain"})
        s.call("preview_job", {"instance":"a","kind":"power"})
        with self.assertRaises(ValueError):
            s.call("enqueue_job", {"instance":"a","planId":"power"})
