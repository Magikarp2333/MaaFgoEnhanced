"""Run a saved native project through MaaFramework and this checkout's own agent."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import uuid

from .adb_identity import valid_avd_binding, verify_avd
from .storage import atomic_write, battle_name, program_root, worker_environment
from .instance_lock import acquire, occupancy
from . import run_history


def resources(root):
    root = program_root(root)
    return root / "assets" if (root / "assets/resource/base").is_dir() else root


def write_policy(folder, snapshot):
    """Publish the complete preview snapshot for the child agent to verify."""
    atomic_write(Path(folder) / "policy.json", json.dumps(snapshot).encode("utf-8"), prefix=".policy-")


def load_bundles(runner, resource):
    base = resources(runner.root) / "resource"
    for layer in ("base", runner.layer):
        if not resource.post_bundle(base / layer).wait().succeeded:
            raise RuntimeError(f"资源包加载失败 {layer}")


def options(root, name, group, case):
    path = resources(root) / "options" / (name + ".json")
    choices = json.loads(path.read_text("utf-8-sig"))["option"][group]["cases"]
    return next(x["pipeline_override"] for x in choices if x["name"] == case)


def build_override(root, name, count, automatic, support):
    name = battle_name(name)
    if type(count) is not int or not 1 <= count <= 999 or type(automatic) is not bool:
        raise ValueError("场次数或自动编队开关无效")
    entry = "原生自动战斗_多次入口"
    source = {"chaldea_import_source": name}
    result = {entry: {"attach": {"battle_count": count},
                     "action": {"type": "Custom", "param": {
                         "custom_action": "auto_battle_repeat", "custom_action_param": source}}}}
    result.update(options(root, "Chaldea导入手动输入", "Chaldea编队方式", "自动" if automatic else "手动"))
    if support:
        result.update(options(root, "原生自动战斗助战方式", "原生自动战斗助战方式", "使用Chaldea配置"))
    for node in ("Chaldea助战action", "执行自动编队", "执行手动编队检查", "执行羁绊补齐自动编队"):
        result.setdefault(node, {}).setdefault("attach", {}).update(source)
    result["Chaldea助战action"]["attach"]["chaldea_enabled"] = True
    return entry, result


def _run_managed_agent():
    """The private stdin pipe closes even if the owning runner exits abruptly."""
    import runpy

    def watch_owner():
        try:
            if os.name == "nt":
                # A blocking read on this Windows pipe can deadlock native
                # library initialization. A broken pipe makes PeekNamedPipe raise.
                import _winapi
                import msvcrt
                handle = msvcrt.get_osfhandle(0)
                while True:
                    _winapi.PeekNamedPipe(handle)
                    time.sleep(.5)
            else:
                os.read(0, 1)
        except OSError:
            pass
        os._exit(1)

    threading.Thread(target=watch_owner, daemon=True).start()
    runpy.run_path(str(program_root(Path.cwd()) / "agent/main.py"), run_name="__main__")


def start_agent(root, client, folder, fusion=None, *, project_device=None):
    # The packaged embeddable Python uses an isolated ._pth.
    bootstrap = ('import sys;sys.path.insert(0,sys.argv.pop(1));'
                 'from battle_editor.local_runner import _run_managed_agent;_run_managed_agent()')
    env = {key: value for key, value in os.environ.items()
           if key not in ("MAAFGO_MCP_TOKEN", "MAAFGO_MCP_PID", "MAAFGO_JOB_CARDS", "MAAFGO_JOB_NP",
                          "MAAFGO_PROJECT_DEVICE")}
    if project_device:
        env["MAAFGO_PROJECT_DEVICE"] = project_device
    for key in ("cards", "np"):
        if key in (fusion or {}):
            env["MAAFGO_JOB_" + key.upper()] = "1" if fusion[key] else "0"
    agent = program_root(root) / "agent"
    return subprocess.Popen([sys.executable, "-B", "-X", "utf8", "-c", bootstrap, str(agent), client.identifier],
                            cwd=root, stdin=subprocess.PIPE, stdout=sys.stderr, stderr=sys.stderr,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                            env=worker_environment({**env, "MAAFGO_PROGRESS_DIR": str(folder)}, root))


def _shutdown_agent(client, process):
    """Reap only our own child, before releasing either lease, even on IPC errors."""
    try:
        if client and client.connected:
            client.set_timeout(5000)
            client.disconnect()
    finally:
        if process:
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
            finally:
                process.stdin.close()


class AgentSession:
    """Keep all native handles alive until the runner disconnects under its lease."""

    def __init__(self, root):
        from maa.agent_client import AgentClient
        from maa.resource import Resource
        from maa.tasker import Tasker
        from maa.toolkit import Toolkit

        Toolkit.init_option(root)
        Tasker.set_log_dir(str(root / "debug"))
        self.tasker, self.resource, self.client = Tasker(), Resource(), AgentClient.create_tcp(0)
        self.process = None

    def connect(self, runner, plan, *, queued=False):
        self.controller = runner.checked_controller()
        if not self.controller.post_connection().wait().succeeded:
            raise RuntimeError("设备连接失败")
        load_bundles(runner, self.resource)
        if queued:
            nodes = set(self.resource.node_list)
            for step in plan.steps:
                if step.host is None and step.entry not in nodes:
                    raise ValueError(f"安装中缺少「{step.name}」入口")
        if not self.tasker.bind(self.resource, self.controller) or not self.client.bind(self.resource):
            raise RuntimeError("MaaFramework 绑定失败")
        if not self.client.register_sink(self.resource, self.controller, self.tasker):
            raise RuntimeError("MaaFramework 绑定失败" if queued else "事件注册失败")
        self.process = start_agent(runner.root, self.client, runner.temp.name, plan.fusion,
                                   project_device=runner.device if queued else None)
        self.client.set_timeout(30000)
        if not self.client.connect() or (not queued and plan.action not in self.client.custom_action_list):
            raise RuntimeError("原生 Agent 未连接" if queued else f"原生 Agent 未注册 {plan.action}")
        self.client.set_timeout(86_400_000)
        return self.tasker

    def close(self):
        _shutdown_agent(self.client, self.process)


CAPTURES = ("Default", "EmulatorExtras", "Encode", "EncodeToFileAndPull", "RawWithGzip",
            "RawByNetcat", "MinicapDirect", "MinicapStream")
INPUTS = ("Default", "EmulatorExtras", "AdbShell", "MinitouchAndAdbKey", "Maatouch")


def controller_for(adb, device, capture="Default", input_method="Default", window=None):
    from maa.controller import AdbController
    if window is not None:
        if (sys.platform != "darwin" or type(window) is not int or window <= 0 or adb or device
                or (capture, input_method) != ("Default", "Default")):
            raise ValueError("macOS 仅支持有效的独立窗口 ID")
        from maa.controller import MacOSController
        return MacOSController(window)
    if not adb or not device or capture not in CAPTURES or input_method not in INPUTS:
        raise ValueError("ADB 设备或截图/输入方式无效")
    if capture == input_method == "Default":
        return AdbController(adb, device)
    from maa.define import MaaAdbScreencapMethodEnum, MaaAdbInputMethodEnum
    from maa.toolkit import Toolkit
    screen, touch = MaaAdbScreencapMethodEnum[capture], MaaAdbInputMethodEnum[input_method]
    config = None
    if "EmulatorExtras" in (capture, input_method):
        # Never silently bind a different instance or fall back to a different input method.
        matches = [d for d in Toolkit.find_adb_devices(adb) if d.address == device]
        if len(matches) != 1:
            raise ValueError("无法唯一确认增强通道的模拟器实例")
        target = matches[0]
        if not target.screencap_methods & screen or not target.input_methods & touch:
            raise ValueError("当前模拟器不支持指定的截图或输入方式")
        config = target.config
    return AdbController(adb, device, screen, touch, config)


class NativeRunner:
    def __init__(self, root, adb=None, device=None, layer="cn", *, capture="Default",
                 input_method="Default", window=None, avd=None):
        if avd is not None and (not adb or window is not None or not valid_avd_binding(device, avd)):
            raise ValueError("AVD 名称无效，或未绑定指定的 Android 模拟器")
        self.avd = avd
        self.root = Path(root).resolve()
        self.adb, self.device, self.layer = adb, device, layer
        self.capture, self.input_method, self.window = capture, input_method, window
        self.lock = threading.RLock()
        self.tasker = self.thread = self.temp = None
        self.stop = threading.Event()
        self.info = {"status": "idle"}

    @property
    def configured(self):
        return self.window is not None or bool(self.adb and self.device)

    def checked_controller(self):
        # A project queue may reach its first device step long after launch.
        verify_avd(self.adb, self.device, self.avd)
        return controller_for(self.adb, self.device, self.capture, self.input_method, self.window)

    def status(self, *, include_frames=False):
        with self.lock:
            result = self.info.copy()
            if self.thread and self.thread.is_alive():
                # This runner still owns both OS leases, including during disconnect.
                if result["status"] in ("completed", "failed", "stopped"):
                    result["cleanupPending"] = True
            elif result["status"] not in ("starting", "running", "stopping"):
                busy = occupancy(self.root, self.device, self.window)
                if busy:
                    result.update(busy)
                    # Keep a completed local run's ID, status and observations together.
                    if result["status"] == "idle":
                        result["status"] = "external_busy" if busy.get("externalBusy") else "lock_unavailable"
            if self.temp:
                path = Path(self.temp.name) / "progress.json"
                if path.exists():
                    progress = result["progress"] = json.loads(path.read_text("utf-8"))
                    if not include_frames:
                        progress.pop("_frames", None)
                    for key in ("observed", "evidence"):
                        if progress.get(key + "At"):
                            progress[key + "AgeSeconds"] = round(max(0, time.time() - progress[key + "At"]), 2)
                result["pauseRequested"] = (path.parent / "pause").is_file()
            if result.get("kind") == "project":
                result["progress"] = {**result.get("progress", {}), **{k: result[k] for k in
                                      ("stepName", "stepIndex", "stepsCompleted", "stepPaused") if k in result}}
            if result.get("kind") in ("weekly", "farm_rotate"):
                result["progress"] = {**result.get("progress", {}), **result.get("route", {})}
            return result

    def start(self, project, count=1, automatic=False):
        """Existing Python callers use the same local resource checks as MCP."""
        from .native_jobs import build_job
        if not self.configured:
            raise ValueError("未指定本机 ADB 和设备，当前仅可管理项目")
        return self.launch(build_job(self, {"kind": "battle", "options": {
            "count": count, "automatic": automatic}}, project))

    def control(self, action, run_id=None):
        with self.lock:
            if run_id is not None and self.info.get("runId") != run_id:
                raise ValueError("任务编号不匹配，请先查询 status")
            if action not in ("pause", "resume", "stop"):
                raise ValueError("未知控制动作")
            if self.info["status"] == "idle":
                state = self.status()
                if state.get("busyReason"):
                    raise ValueError(state["busyReason"])
                return state
            if self.info["status"] in ("starting", "running") and self.thread and self.thread.is_alive():
                if action != "stop" and self.info.get("kind") in ("formation", "inventory"):
                    raise ValueError("此任务仅支持停止")
                pause = Path(self.temp.name) / "pause"
                if action == "pause":
                    pause.touch()
                else:
                    pause.unlink(missing_ok=True)
                if action == "stop":
                    self.stop.set()
                    if self.tasker:
                        self.tasker.post_stop()
                    self.info.update(status="stopping")
            return self.status()

    def launch(self, plan):
        if not self.configured:
            raise ValueError("未指定本机 ADB 和设备，当前仅可管理项目")
        with self.lock:
            if self.thread and self.thread.is_alive():
                raise ValueError("已有任务运行中")
            if plan.blockers:
                raise ValueError("；".join(plan.blockers))
            lease = acquire(self.root, self.device, self.window)
            try:
                # Reject before allocating a run or replacing the previous result.
                verify_avd(self.adb, self.device, self.avd)
            except BaseException:
                lease.close()
                raise
            try:
                if self.temp:
                    self.temp.cleanup()
                self.temp = tempfile.TemporaryDirectory(prefix="maafgo-run-")
                self.stop.clear()
                if plan.snapshot:
                    write_policy(self.temp.name, plan.snapshot)
                self.info = {"status": "starting", "runId": uuid.uuid4().hex, "kind": plan.kind,
                             "project": plan.name, "hash": plan.hash, "startedAt": time.time(),
                             "requested": plan.count}
                if plan.kind == "farm_rotate" and plan.validation.get("autoStrategy"):
                    self.info["autoStrategy"] = plan.validation["autoStrategy"]
                if plan.policy.get("stormPodExchange"):
                    self.info["stormPodExchange"] = plan.policy["stormPodExchange"]
                if plan.recovery_from:
                    self.info["recoveryFrom"] = plan.recovery_from
                if plan.kind not in ("project", "weekly", "farm_rotate"):
                    (Path(self.temp.name) / "run.id").write_text(self.info["runId"], "ascii")
                run_history.begin(self, plan, self.info)
                self.thread = threading.Thread(target=self._run_locked, args=(plan, lease), daemon=True)
                self.thread.start()
            except BaseException:
                lease.close()
                self.info.update(status="failed")
                raise
            return self.status()

    def _run_locked(self, plan, lease):
        with lease:
            try:
                self._run(plan)
            finally:
                with self.lock:
                    self.info.setdefault("endedAt", time.time())
                    if self.info["status"] not in ("stopped", "completed", "failed"):
                        self.info["status"] = "failed"
                    try:
                        run_history.finish(self.root, self.status(include_frames=True))
                    except (ValueError, OSError, TypeError):
                        self.info["historyWarning"] = "终态写入失败，请核对现场和最近检查点"

    def _run(self, plan):
        if plan.kind in ("project", "weekly", "farm_rotate"):
            try:
                if plan.kind == "project":
                    from .project_runner import run_queue
                    run_queue(self, plan)
                else:
                    from .farm.automation import run_route
                    run_route(self, plan)
                with self.lock:
                    self.info.update(status="stopped" if self.stop.is_set() else "completed")
            except Exception as exc:
                with self.lock:
                    self.info.update(status="stopped" if self.stop.is_set() else "failed", reason=str(exc))
            return
        session = None
        try:
            from .storage import BattleStorage
            session = AgentSession(self.root)
            override = plan.override.copy()
            override.update(options(self.root, "资源包类型", "资源包类型-" + self.layer, self.layer))
            if "equip" in plan.fusion:
                override["资源包配置"]["attach"]["equip_fusion"] = plan.fusion["equip"]
            tasker = session.connect(self, plan)
            with self.lock:
                if self.stop.is_set():
                    self.info.update(status="stopped")
                    return
                if plan.name and BattleStorage(self.root).read_battle(plan.name)["hash"] != plan.hash:
                    raise ValueError("启动前方案已改变")
                self.tasker = tasker
                self.info.update(status="running")
                job = tasker.post_task(plan.entry, override)
            succeeded = job.wait().succeeded
            with self.lock:
                if succeeded and plan.kind == "battle":
                    progress = self.status().get("progress") or {}
                    reason = progress.get("stopReason")
                    if reason == "refill_stopped" or str(reason).startswith("raid_qp_"):
                        succeeded = False
                    if plan.policy.get("stormPodExchange") and (
                            progress.get("stormPending") or reason not in
                            ("storm_depleted", "storm_limit", "storm_prisms_low", "storm_ap_low",
                             "bond_max", "drop_goal")):
                        succeeded = False
                self.info.update(status="stopped" if self.stop.is_set() else "completed" if succeeded else "failed")
        except Exception as exc:
            with self.lock:
                self.info.update(status="stopped" if self.stop.is_set() else "failed", reason=str(exc))
        finally:
            with self.lock:
                self.tasker = None
                self.info.update(endedAt=time.time())
            try:
                if session is not None:
                    session.close()
            except Exception as exc:
                with self.lock:
                    self.info["cleanupWarning"] = f"Agent 清理异常，请核查本次任务进程 ({type(exc).__name__})"

    def close(self):
        if self.thread and self.thread.is_alive():
            self.control("stop")
            self.thread.join(timeout=40)
        if self.temp and (not self.thread or not self.thread.is_alive()):
            with self.lock:
                snapshot = self.status()
                # Never persist a transient external lease in this runner's last result.
                self.info.update({k: snapshot[k] for k in ("progress", "pauseRequested") if k in snapshot})
                self.temp, temp = None, self.temp
            temp.cleanup()
