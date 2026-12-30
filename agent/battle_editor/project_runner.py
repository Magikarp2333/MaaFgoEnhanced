"""Run one prevalidated task list under NativeRunner's existing installation/device lease."""
from contextlib import contextmanager, ExitStack
from pathlib import Path

from . import local_runner, run_history
from .project_host import execute_host


@contextmanager
def _session(runner, plan):
    session = local_runner.AgentSession(runner.root)
    try:
        tasker = session.connect(runner, plan, queued=True)
        with runner.lock:
            runner.tasker = tasker
        yield tasker
    finally:
        with runner.lock:
            runner.tasker = None
        session.close()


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
                    local_runner.write_policy(folder, step.policy)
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
