"""Visible MXU built-ins for the native runner. Only local configuration can grant host actions."""
from contextlib import ExitStack
import ctypes
from datetime import datetime, timedelta
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from uuid import UUID

from . import instance_lock


SLEEP, UNTIL, NOTIFY, LAUNCH, KILL, POWER = (
    f"__MXU_{s}__" for s in ("SLEEP", "WAITUNTIL", "NOTIFY", "LAUNCH", "KILLPROC", "POWER"))
BUILTINS = {SLEEP: "倒计时", UNTIL: "定时等待", NOTIFY: "系统通知",
            LAUNCH: "自定义程序", KILL: "结束进程", POWER: "电脑操作"}
ACTIONS = {"shutdown": "关机", "restart": "重启", "screenoff": "息屏", "sleep": "睡眠",
           "hibernate": "休眠", "mute": "静音", "unmute": "解除静音"}
# MXU option names and the equivalent flat input names for native clients.
_FIELDS = {
    SLEEP: {"SLEEP": ("sleep_time",)},
    UNTIL: {"WAITUNTIL": ("target_time",)},
    NOTIFY: {"NOTIFY": ("title", "body")},
    LAUNCH: {"LAUNCH": ("program",), "LAUNCH_WAIT": ("wait",), "LAUNCH_SKIP": ("skip",),
             "LAUNCH_DELAY": ("startup_delay",), "LAUNCH_CMD": ("cmd",)},
    KILL: {"KILLPROC_SELF": ("self",), "KILLPROC_NAME": ("program",)},
    POWER: {"POWER": ("action",)},
}
_KEY = re.compile(r"[\w-]{1,64}")
_CLOCK = re.compile(r"(?:[01][0-9]|2[0-3]):[0-5][0-9](?::[0-5][0-9])?")


def _settings(root):
    path = Path(root).resolve() / "config/MCP/host.json"
    if path.resolve() != path:
        raise ValueError("主机任务配置必须位于本安装目录")
    try:
        if path.stat().st_size > 65536:
            raise ValueError("配置过大")
        data = json.loads(path.read_text("utf-8-sig"))
    except FileNotFoundError:
        return {}, []
    except (OSError, ValueError):
        raise ValueError("无法读取 config/MCP/host.json") from None
    if not isinstance(data, dict) or data.keys() - {"programs", "power"}:
        raise ValueError("主机任务配置仅接受 programs 和 power")
    programs, power = data.get("programs", {}), data.get("power", [])
    if (not isinstance(programs, dict) or any(not _KEY.fullmatch(k) for k in programs)
            or not isinstance(power, list) or any(not isinstance(k, str) or k not in ACTIONS for k in power)):
        raise ValueError("主机任务预设或电脑操作许可无效")
    return programs, power


def inspect_host(root, name):
    def option(key, kind, description, default, choices=()):
        row = {"name": f"__MXU_{key}_OPTION__", "type": kind, "description": description,
               "default": default, "fields": list(_FIELDS[name][key])}
        if kind == "select":
            row["cases"] = [{"name": k, "label": ACTIONS[k] if name == POWER else k} for k in choices]
        return row

    if name == SLEEP:
        return [option("SLEEP", "input", "等待秒数，1～86400", 5)]
    if name == UNTIL:
        return [option("WAITUNTIL", "input", "本地时间 HH:MM 或 HH:MM:SS，已过则等到次日", "08:00")]
    if name == NOTIFY:
        return [option("NOTIFY", "input", "仅在本机显示通知", {"title": "MXU", "body": ""})]
    programs, power = _settings(root)
    if name == POWER:
        return [dict(option("POWER", "select", "需在 config/MCP/host.json 的 power 中许可", None, ACTIONS),
                     allowed=power)]
    if name == KILL:
        return [option("KILLPROC_SELF", "switch", "只结束当前队列，不退出原生 MCP 服务", True),
                option("KILLPROC_NAME", "select", "关闭本实例启动且允许结束的程序，需 self=false", None,
                       [k for k, v in programs.items() if isinstance(v, dict) and v.get("allowStop") is True])]
    if name == LAUNCH:
        return [option("LAUNCH", "select", "本机预设名，路径和参数仅从 config/MCP/host.json 读取", None, programs),
                option("LAUNCH_WAIT", "switch", "等待退出", False),
                option("LAUNCH_SKIP", "switch", "本实例已启动此预设时跳过", False),
                option("LAUNCH_DELAY", "input", "启动后等待秒数，0～86400", 0)]
    raise ValueError("未知 MXU 内置任务")


def _normalize(name, options):
    if not isinstance(options, dict) or name not in _FIELDS:
        raise ValueError("无效的内置任务或选项")
    values = {}
    for key, value in options.items():
        if not isinstance(key, str):
            raise ValueError("内置任务选项名无效")
        groups = _FIELDS[name]
        fields = next((v for k, v in groups.items() if key == f"__MXU_{k}_OPTION__"), None)
        if fields:
            if isinstance(value, dict):
                group = dict(value)
                if name == KILL and "process_name" in group and "program" not in group:
                    group["program"] = group.pop("process_name")
                if name == LAUNCH and group.get("args") == "":
                    group.pop("args")
                if not group or group.keys() - set(fields):
                    raise ValueError("内置任务输入无效，不接受命令行参数")
            elif len(fields) == 1:
                group = {fields[0]: value}
            else:
                raise ValueError("通知需要 title、body 输入")
        elif any(key in names for names in groups.values()):
            group = {key: value}
        else:
            raise ValueError("未知的内置任务选项")
        if values.keys() & group.keys():
            raise ValueError("内置任务选项重复")
        values.update(group)
    for key in ("self", "wait", "skip", "cmd"):
        if key in values and type(values[key]) is not bool:
            if values[key] not in ("Yes", "No"):
                raise ValueError("开关应为布尔值或 Yes、No")
            values[key] = values[key] == "Yes"
    if values.pop("cmd", False):
        raise ValueError("原生任务只允许直接启动本机预设，不接受 shell")
    return values


def _seconds(value, minimum):
    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,5}", value):
        value = int(value)
    if type(value) is not int or not minimum <= value <= 86400:
        raise ValueError(f"秒数范围是 {minimum}～86400")
    return value


def _program(root, alias, stopping):
    if not isinstance(alias, str) or not _KEY.fullmatch(alias):
        raise ValueError("仅接受本地程序预设名")
    row = _settings(root)[0].get(alias)
    if (not isinstance(row, dict) or row.keys() - {"path", "args", "allowStop"}
            or not isinstance(row.get("path"), str) or not isinstance(row.get("args", []), list)
            or not all(isinstance(s, str) and "\0" not in s for s in row.get("args", []))
            or type(row.get("allowStop", False)) is not bool):
        raise ValueError("未配置有效程序预设")
    if stopping and not row.get("allowStop"):
        raise ValueError("本机预设未授权结束此程序")
    exe = Path(row["path"])
    if (not exe.is_absolute() or str(exe).startswith(("//", "\\\\")) or exe.suffix.lower() != ".exe"
            or exe.resolve() != exe or not exe.is_file()):
        raise ValueError("需要未重定向的本机 EXE")
    stat = exe.stat()
    stamp = json.dumps([row, stat.st_size, stat.st_mtime_ns], sort_keys=True).encode()
    return [str(exe), *row.get("args", [])], hashlib.sha256(stamp).hexdigest()


def _peers(runner):
    from .instances import load_instances
    root = Path(runner.root).resolve()
    manifest = root.parent / "enhanced-instances.json"
    profiles, _ = load_instances(manifest)
    rows = list(profiles.values())
    if any(not p.device and p.window is None for p in rows) or not any(
            (p.root, p.device, p.window) == (root, runner.device, runner.window) for p in rows):
        raise ValueError("无法核对电脑操作涉及的全部本机设备")
    return [(p.root, p.device, p.window) for p in rows if p.root != root]


def _check_sensitive(action):
    import psutil
    # A GUI, an independently launched agent or a running emulator need not own an MCP lease.
    blocked = {"maafgo.exe", "mxu.exe", "bbchannel.exe"}
    if action in ("restart", "shutdown", "sleep", "hibernate"):
        blocked.update({"mumuplayer.exe", "mumuvmmheadless.exe", "mumunxdevice.exe", "nemuplayer.exe",
                        "ldplayer.exe", "dnplayer.exe", "ldvboxheadless.exe", "hd-player.exe", "nox.exe",
                        "qemu-system-x86_64.exe", "emulator.exe"})
    for p in psutil.process_iter(["name"]):
        name = p.info.get("name")
        if not name or name.lower() in blocked:
            raise ValueError("有 MXU、BBC、相关模拟器运行或进程状态无法核实，拒绝电脑操作")


def compile_host(runner, name, options):
    values = _normalize(name, options)
    risks, blockers = [], []
    if name == SLEEP:
        return {"sleep_time": _seconds(values.get("sleep_time", 5), 1)}, risks, blockers
    if name == UNTIL:
        target = values.get("target_time", "08:00")
        if not isinstance(target, str) or not _CLOCK.fullmatch(target):
            raise ValueError("等待时间须为 HH:MM 或 HH:MM:SS")
        return {"target_time": target}, risks, blockers
    if name == KILL and values.get("self", True):
        if "program" in values:
            raise ValueError("指定预设时须明确设置 self=false")
        return {"self": True}, [{"code": "finish", "label": "结束当前队列，保留原生服务"}], blockers
    if sys.platform != "win32":
        blockers.append("此内置任务需要 Windows")
    if name == NOTIFY:
        title, body = values.get("title", "MXU"), values.get("body", "")
        if (not isinstance(title, str) or not isinstance(body, str) or len(title) > 128
                or len(body) > 1024 or "\0" in title + body):
            raise ValueError("通知标题最多 128 字，正文最多 1024 字")
        data = {"title": title, "body": body}
        risks.append({"code": "notify", "label": "在本机显示通知"})
    elif name == POWER:
        action = values.get("action")
        if action is not None and (not isinstance(action, str) or action not in ACTIONS):
            raise ValueError("电脑操作类型无效")
        data = {"action": action}
        risks.append({"code": "power", "label": "影响整台电脑 · " + ACTIONS.get(action, "未选择")})
        if action not in _settings(runner.root)[1]:
            blockers.append("请明确选择已在本机 config/MCP/host.json 中许可的电脑操作")
        elif not blockers:
            try:
                if any(instance_lock.occupancy(*peer) for peer in _peers(runner)):
                    blockers.append("其他实例正在运行、已预留或无法核实占用")
                _check_sensitive(action)
            except (OSError, ValueError, ImportError):
                blockers.append("请核对设备清单并确保没有其他实例、桌面客户端或相关模拟器在运行")
    else:
        alias = values.get("program")
        if alias is not None and (not isinstance(alias, str) or not _KEY.fullmatch(alias)):
            raise ValueError("只能使用本机程序预设名")
        data = {"program": alias}
        if name == LAUNCH:
            data.update(wait=values.get("wait", False), skip=values.get("skip", False),
                        startup_delay=_seconds(values.get("startup_delay", 0), 0))
            risks.append({"code": "launch", "label": "启动本机程序预设"})
        else:
            data["self"] = False
            risks.append({"code": "killProc", "label": "仅结束本实例在当前服务启动的预设进程"})
        try:
            data["stamp"] = _program(runner.root, alias, name == KILL)[1]
        except (ValueError, OSError):
            blockers.append("请在本机 config/MCP/host.json 配置目标程序及对应许可")
    return data, risks, blockers


def _notify(title, body):
    answer = ctypes.c_ulong()
    ok = ctypes.windll.wtsapi32.WTSSendMessageW(
        None, -1, title, len(title.encode("utf-16-le")), body, len(body.encode("utf-16-le")),
        0x40, 12, ctypes.byref(answer), False)
    if not ok:
        raise OSError("系统通知未发送")


def _mute(enabled):
    # Use IAudioEndpointVolume::SetMute. Simulated mute keys would toggle an unknown state.
    import ctypes as c
    ole = c.OleDLL("ole32")
    pointer = c.c_void_p

    def guid(s):
        return c.create_string_buffer(UUID(s).bytes_le)

    def method(obj, index, result, *types):
        table = c.cast(obj, c.POINTER(c.POINTER(pointer)))[0]
        return c.WINFUNCTYPE(result, pointer, *types)(table[index])

    ole.CoInitializeEx(None, 0)
    with ExitStack() as cleanup:
        cleanup.callback(c.windll.ole32.CoUninitialize)
        enum, device, volume = pointer(), pointer(), pointer()
        ole.CoCreateInstance(guid("BCDE0395-E52F-467C-8E3D-C4579291692E"), None, 1,
                             guid("A95664D2-9614-4F35-A746-DE8DB63617E6"), c.byref(enum))
        cleanup.callback(method(enum, 2, c.c_ulong), enum)
        # IMMDeviceEnumerator::GetDefaultAudioEndpoint(eRender, eMultimedia)
        method(enum, 4, c.HRESULT, c.c_int, c.c_int, pointer)(enum, 0, 1, c.byref(device))
        cleanup.callback(method(device, 2, c.c_ulong), device)
        method(device, 3, c.HRESULT, pointer, c.c_uint, pointer, pointer)(
            device, guid("5CDF2C82-841E-4546-9722-0CF74078229A"), 1, None, c.byref(volume))
        cleanup.callback(method(volume, 2, c.c_ulong), volume)
        method(volume, 14, c.HRESULT, c.c_int, pointer)(volume, enabled, None)


def _power(action):
    if action in ("mute", "unmute"):
        _mute(action == "mute")
    elif action == "screenoff":
        if not ctypes.windll.user32.PostMessageW(0xffff, 0x0112, 0xf170, 2):
            raise OSError("未能发送息屏请求")
    elif action in ("hibernate", "sleep"):
        if not ctypes.windll.powrprof.SetSuspendState(action == "hibernate", False, False):
            raise OSError("系统不支持休眠或睡眠")
    elif action in ("restart", "shutdown"):
        buf = ctypes.create_unicode_buffer(32768)
        length = ctypes.windll.kernel32.GetSystemDirectoryW(buf, len(buf))
        if not 0 < length < len(buf):
            raise OSError("系统目录不可用")
        subprocess.run([str(Path(buf.value) / "shutdown.exe"), "/r" if action == "restart" else "/s", "/t", "0"],
                       check=True, creationflags=subprocess.CREATE_NO_WINDOW)
    else:
        raise ValueError("电脑操作类型无效")


def _wait(stop, seconds):
    if stop.wait(seconds):
        raise ValueError("等待已停止")


def execute_host(runner, name, payload):
    if runner.stop.is_set():
        raise ValueError("队列已停止")
    if name == SLEEP:
        return _wait(runner.stop, payload["sleep_time"])
    if name == UNTIL:
        now = datetime.now()
        target = datetime.fromisoformat(now.date().isoformat() + "T" + payload["target_time"])
        if target < now:
            target += timedelta(days=1)
        return _wait(runner.stop, max(0, target.timestamp() - now.timestamp()))
    if name == KILL and payload["self"]:
        return  # The caller ends this queue; never terminate the shared MCP process.
    if sys.platform != "win32":
        raise ValueError("此内置任务需要 Windows")
    if name == NOTIFY:
        return _notify(payload["title"], payload["body"])
    if name == POWER:
        action = payload["action"]
        with ExitStack() as locks:
            for peer in _peers(runner):
                locks.enter_context(instance_lock.acquire(*peer))
            _check_sensitive(action)
            if action not in _settings(runner.root)[1] or runner.stop.is_set():
                raise ValueError("电脑操作已取消或本地许可已撤销")
            _power(action)
        return
    if name not in (LAUNCH, KILL):
        raise ValueError("未知内置任务")
    alias = payload["program"]
    argv, stamp = _program(runner.root, alias, name == KILL)
    if stamp != payload.get("stamp") or runner.stop.is_set():
        raise ValueError("程序预设已改变或运行已取消")
    # Retain OS child handles in this runner only. Never target a process by name or by saved PID.
    if not hasattr(runner, "_host_children"):
        runner._host_children = {}
    children = runner._host_children
    children[alias] = [(s, p) for s, p in children.get(alias, []) if p.poll() is None]
    if name == KILL:
        owned = [p for s, p in children[alias] if s == stamp]
        if not owned:
            raise ValueError("本实例未启动该预设，拒绝按名关闭其他进程")
        for child in owned:
            child.terminate()
            child.wait(timeout=10)
        return
    if payload["skip"] and any(s == stamp for s, _ in children[alias]):
        return
    env = {k: v for k, v in os.environ.items() if k.upper() in
           {"SYSTEMROOT", "WINDIR", "TEMP", "TMP", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "PROGRAMDATA"}}
    child = subprocess.Popen(argv, cwd=Path(argv[0]).parent, env=env, shell=False,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             creationflags=subprocess.CREATE_NO_WINDOW)
    children[alias].append((stamp, child))
    _wait(runner.stop, payload["startup_delay"])
    if payload["wait"]:
        while child.poll() is None:
            _wait(runner.stop, .25)
        if child.returncode:
            raise ValueError("预设程序退出异常")
