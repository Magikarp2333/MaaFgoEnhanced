"""Run one prevalidated task list under NativeRunner's existing installation/device lease."""
from contextlib import contextmanager, ExitStack
import json
from pathlib import Path

from . import local_runner, run_history
from .project_host import execute_host


@contextmanager
def _session(runner, plan):
    from maa.agent_client import AgentClient
    from maa.resource import Resource
    from maa.tasker import Tasker
    from maa.toolkit import Toolkit

    Toolkit.init_option(runner.root)
    Tasker.set_log_dir(str(runner.root / "debug"))
    tasker, resource, client = Tasker(), Resource(), AgentClient.create_tcp(0)
    process = None
    try:
        ctrl = local_runner.controller_for(runner.adb, runner.device, runner.capture, runner.input_method, runner.window)
        if not ctrl.post_connection().wait().succeeded:
            raise RuntimeError("设备连接失败")
        for layer in ("base", runner.layer):
            if not resource.post_bundle(local_runner.resources(runner.root) / "resource" / layer).wait().succeeded:
                raise RuntimeError(f"资源包加载失败 {layer}")
        nodes = set(resource.node_list)
        for step in plan.steps:
            if step.host is None and step.entry not in nodes:
                raise ValueError(f"安装中缺少「{step.name}」入口")
        if not tasker.bind(resource, ctrl) or not client.bind(resource) or not client.register_sink(resource, ctrl, tasker):
            raise RuntimeError("MaaFramework 绑定失败")
        process = local_runner.start_agent(runner.root, client, runner.temp.name, plan.fusion,
                                           project_device=runner.device)
        client.set_timeout(30000)
        if not client.connect():
            raise RuntimeError("原生 Agent 未连接")
        client.set_timeout(86_400_000)
        with runner.lock:
            runner.tasker = tasker
        yield tasker
    finally:
        with runner.lock:
            runner.tasker = None
        local_runner._shutdown_agent(client, process)


def _checkpoint(runner):
    try:
        run_history.checkpoint(runner.root, runner.info["runId"], runner.status().get("progress", {}))
    except (ValueError, OSError):
        runner.info["historyWarning"] = "无法写入最近任务的进度"


def _resume(runner, folder):
    while (folder / "pause").exists() and not runner.stop.is_set():
        with runner.lock:
            runner.info["stepPaused"] = True
        runner.stop.wait(.2)
    with runner.lock:
        runner.info["stepPaused"] = False
    return not runner.stop.is_set()


def run_queue(runner, plan):
    folder = Path(runner.temp.name)
    with ExitStack() as stack:
        if any(s.bbc for s in plan.steps):
            from .project_bbc import bbc_lease
            stack.enter_context(bbc_lease())
        with runner.lock:
            runner.info["stepsCompleted"] = 0
        tasker = None
        for index, step in enumerate(plan.steps, 1):
            if not _resume(runner, folder):
                return
            with runner.lock:
                if runner.stop.is_set():
                    return
                runner.info.update(status="running", stepIndex=index, stepName=step.name)
                # Stale results or policy from a preceding task must not cross the step boundary.
                for file in ("progress.json", "policy.json"):
                    (folder / file).unlink(missing_ok=True)
                if step.policy:
                    (folder / "policy.json").write_text(json.dumps(step.policy), "utf8")
                _checkpoint(runner)
            if step.host is not None:
                execute_host(runner, step.name, step.host)
            else:
                if tasker is None:
                    tasker = stack.enter_context(_session(runner, plan))
                if not _resume(runner, folder):
                    return
                with runner.lock:
                    if runner.stop.is_set():
                        return
                    step.recheck(runner.root)
                    overrides = [*step.overrides, {"资源包配置": {"attach": {"equip_fusion": plan.fusion["equip"]}}}]
                    # The ordered override list belongs to this task only, never the shared Resource.
                    job = tasker.post_task(step.entry, overrides)
                if not job.wait().succeeded:
                    raise RuntimeError(f"第 {index} 项「{step.name}」执行失败，后续任务未启动")
                reason = (runner.status().get("progress") or {}).get("stopReason")
                if reason:
                    raise RuntimeError(f"第 {index} 项「{step.name}」提前停止：{reason}")
            with runner.lock:
                if runner.stop.is_set():
                    return
                runner.info["stepsCompleted"] = index
                _checkpoint(runner)
