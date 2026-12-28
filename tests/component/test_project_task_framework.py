"""Compile the project interface and probe Maa's real task-local override parser offline.

Only the synthetic, terminal observer is ever submitted. No game task, ADB
controller, desktop client or external program is launched.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
ASSETS = ROOT / "assets"
HERE = Path(__file__).resolve()


def _registration_probe():
    # Loading AgentServer switches the library into server mode. Exercise the
    # real decorators in a fresh interpreter, without invoking main() or IPC.
    import runpy
    sys.path[:0] = [str(ROOT / "agent"), str(ROOT / "agent/custom")]
    import mfaalog
    from maa.agent.agent_server import AgentServer
    mfaalog._diagnostic_handler = False
    runpy.run_path(str(ROOT / "agent/main.py"), run_name="_registration_probe")
    print(json.dumps({"custom_action": sorted(AgentServer._custom_action_holder),
                      "custom_recognition": sorted(AgentServer._custom_recognition_holder)}))


def _references(data):
    if isinstance(data, list):
        for item in data:
            yield from _references(item)
    elif isinstance(data, dict):
        for key, value in data.items():
            if key in ("custom_action", "custom_recognition") and isinstance(value, str):
                yield key, value
            else:
                yield from _references(value)


def _resource_probe(test):
    import maa
    import numpy as np
    from maa.controller import CustomController
    from maa.custom_action import CustomAction
    from maa.define import LoggingLevelEnum
    from maa.library import Library
    from maa.resource import Resource
    from maa.tasker import Tasker
    sys.path.insert(0, str(ROOT / "agent"))
    from battle_editor.local_runner import NativeRunner
    from battle_editor.project_tasks import TASKS, compile_project

    class Memory(CustomController):
        inputs = 0

        def connect(self):
            return True

        def request_uuid(self):
            return "mxu-project-memory-test"

        def get_features(self):
            return 0

        def screencap(self):
            return np.zeros((720, 1280, 3), dtype=np.uint8)

        def reject(self, *args):
            self.inputs += 1
            return False

        start_app = stop_app = click = swipe = touch_down = touch_move = touch_up = reject
        click_key = input_text = key_down = key_up = reject

    class Observe(CustomAction):
        def run(self, context, argv):
            self.observed = {key: context.get_node_data(key) for key in self.keys}
            return True

    Library.open(Path(os.environ.get("MAAFW_BINARY_PATH", Path(maa.__file__).parent / "bin")))
    Tasker.set_log_dir("")
    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    env = {k: v for k, v in os.environ.items() if not k.startswith("MAAFGO_")}
    output = subprocess.check_output([sys.executable, "-B", "-X", "utf8", str(HERE), "--registrations"],
                                     cwd=ROOT, env=env, timeout=60)
    registered = json.loads(output.splitlines()[-1])
    interface = json.loads((ASSETS / "interface.json").read_bytes())
    parts = [interface] + [json.loads((ASSETS / name).read_bytes()) for name in interface["import"]]
    tasks = {t["name"]: t for part in parts for t in part.get("task", []) if not t["name"].startswith("__")}
    test.assertEqual(len(tasks), 39)
    test.assertCountEqual(tasks, TASKS)
    probe = "QA_Project_Inspect"
    terminal = {probe: {"action": {"type": "Custom", "param": {"custom_action": probe}},
                        "pre_delay": 0, "post_delay": 0, "timeout": 500}}
    # Independent expectations for nested choices, scalar conversion and
    # successive tasks with the same name. Keys address the live node data.
    checks = [
        ("技能升级", {"从者技能强化模式": "custom", "技能1等级": "8", "技能2等级": "9", "技能3等级": "10"},
         ("自动强化-等级识别1-2", "recognition", "param", "expected", 0), "Lv. 8/10"),
        ("被动升级", {"从者追加技能强化模式": "custom", "追加技能1等级": "8"},
         ("追加强化-等级识别1-2", "recognition", "param", "expected", 0), "Lv. 8/10"),
        ("终章", {"终章-选点方式": "手动填写", "终章-地图点名称": "Lostbelt-No.3"},
         ("终章-地名中心", "attach", "target"), "Lostbelt-No.3"),
        ("强化从者", {"强化从者-选择方式": "current", "强化从者-当前从者目标等级": 77},
         ("执行强化从者", "attach", "target_level"), 77),
        ("日常战斗", {"原生自动战斗次数": 7}, ("原生自动战斗_多次入口", "attach", "battle_count"), 7),
        ("自动抽护符", {"自动抽护符-抽取次数": 6}, ("自动抽护符开始", "attach", "ticket_count"), 6),
        ("自动抽护符", {}, ("自动抽护符开始", "attach", "ticket_count"), 1),
    ]
    covered = set()
    for layer, excluded in (("cn", {"地狱的试炼"}), ("jp", {"自动主线物语", "数据导入"})):
        runner = NativeRunner(ROOT, "dummy", "127.0.0.1:16384", layer)
        bundle, = [r for r in interface["resource"] if f"resource/{layer}" in r["path"]]
        names = [k for k, v in tasks.items() if not v.get("resource") or bundle["name"] in v["resource"]]
        test.assertEqual(set(tasks) - set(names), excluded)
        queue = [{"name": k} for k in names]
        queue.extend({"name": name, "options": opts} for name, opts, _, _ in checks)
        steps = compile_project(runner, {"tasks": queue})
        test.assertEqual([s.name for s in steps], [item["name"] for item in queue])
        resource, ctrl, tasker = Resource(), Memory(), Tasker()
        resource.use_cpu()
        for path in bundle["path"]:
            test.assertTrue(resource.post_bundle(ASSETS / path).wait().succeeded, path)
        nodes = set(resource.node_list)
        test.assertNotIn(probe, nodes)
        # The only desktop-only legacy node is not a project task entry.
        refs = {ref for k in nodes - {"MXU_KILLPROC"} for ref in _references(resource.get_node_data(k))}
        for kind, key in refs:
            test.assertIn(key, registered[kind], (layer, key))
        observer = Observe()
        resource.register_custom_action(probe, observer)
        test.assertTrue(ctrl.post_connection().wait().succeeded)
        test.assertTrue(tasker.bind(resource, ctrl))
        try:
            for i, step in enumerate(steps):
                context = (layer, step.name, i)
                test.assertEqual(step.entry, tasks[step.name]["entry"], context)
                test.assertIn(step.entry, nodes, context)
                observer.keys = {k for override in step.overrides for k in override} | {step.entry, "资源包配置"}
                test.assertNotIn(probe, observer.keys)
                observer.observed = {}
                # Resource.override_pipeline() only accepts one object, whereas
                # post_task() accepts the complete ordered list the runner uses.
                test.assertTrue(tasker.post_task(probe, [*step.overrides, terminal]).wait().succeeded, context)
                result = observer.observed
                test.assertEqual(result.keys(), observer.keys, context)
                test.assertTrue(all(result.values()), context)
                for kind, key in set(_references(result)):
                    test.assertIn(key, registered[kind], context)
                expected = {(name, key): val for patch in step.overrides for name, node in patch.items()
                            for key, val in node.get("attach", {}).items()}
                for (name, key), val in expected.items():
                    test.assertEqual(result[name]["attach"][key], val, (context, name, key))
                test.assertEqual(result["资源包配置"]["attach"]["resource_package"], "cn" if layer == "cn" else "base")
                if step.name == "关闭游戏":
                    test.assertEqual(result[step.entry]["next"], [])
                if step.name == "Chaldea 自动编队":
                    test.assertTrue(step.blockers, context)
                if step.name == "启动bbc" and not (ROOT / "BBchannel/dist/BBchannel64/BBchannel.exe").is_file():
                    test.assertTrue(step.blockers, context)
                if i >= len(names):
                    _, _, keys, want = checks[i - len(names)]
                    actual = result
                    for key in keys:
                        actual = actual[key]
                    test.assertEqual(actual, want, context)
                covered.add(step.name)
            test.assertEqual(ctrl.inputs, 0)
        finally:
            tasker.post_stop().wait()
    test.assertEqual(covered, set(tasks))


class ProjectTaskFrameworkTests(unittest.TestCase):
    def test_project_entries_and_ordered_overrides(self):
        # Component suites may already have imported agent-side code. Keep
        # the tasker interpreter isolated from their global Maa library mode.
        subprocess.run([sys.executable, "-B", "-X", "utf8", str(HERE), "--probe"], cwd=ROOT,
                       check=True, timeout=120)


if __name__ == "__main__":
    if sys.argv[1:] == ["--registrations"]:
        _registration_probe()
    elif sys.argv[1:] == ["--probe"]:
        _resource_probe(unittest.TestCase())
    else:
        unittest.main()
