"""One JSON request per process. Device discovery never changes a binding."""
from concurrent.futures import ThreadPoolExecutor
import ipaddress
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "agent"))
from battle_editor.adb_identity import adb_avd_name, valid_avd_binding

PACKAGES = {"cn": "com.bilibili.fatego", "jp": "com.aniplex.fategrandorder"}
SERIAL = re.compile(r"[a-zA-Z0-9_\[\].:][a-zA-Z0-9_\[\].:-]{0,159}")
EMULATOR = re.compile(r"emulator-[0-9]+")
ADB_NAME = "adb.exe" if os.name == "nt" else "adb"


def search_dirs():
    for key in ("ANDROID_HOME", "ANDROID_SDK_ROOT"):
        if sdk := os.getenv(key):
            yield Path(sdk) / "platform-tools"
    if os.name == "nt":
        if local := os.getenv("LOCALAPPDATA"):
            yield Path(local) / "Android/Sdk/platform-tools"
    elif sys.platform == "darwin":
        yield Path.home() / "Library/Android/sdk/platform-tools"
        yield Path("/opt/homebrew/bin")
        yield Path("/usr/local/bin")
    for folder in os.get_exec_path():
        yield Path(folder)
    if os.name == "nt" and (programs := os.getenv("ProgramFiles")):
        # The Windows project also supports MuMu installations without an Android SDK.
        yield Path(programs) / "Netease/MuMu Player 12/nx_main"


def local(path):
    return path.is_absolute() and not str(path).startswith(("//", "\\\\"))


def find_adb(explicit):
    here = Path(__file__).resolve().parent
    excluded = {Path.cwd().resolve(), here, here.parent}
    paths = (Path(explicit),) if explicit else (d / ADB_NAME for d in search_dirs())
    for path in paths:
        if not local(path) or path.name.lower() not in ("adb", "adb.exe"):
            continue
        try:
            target = path.resolve(strict=True)
            if not local(target) or target.name.lower() not in ("adb", "adb.exe"):
                continue
            if not explicit and (path.parent.resolve() in excluded or target.parent in excluded):
                continue
            if target.is_file() and os.access(target, os.X_OK):
                return str(path)
        except (OSError, RuntimeError, ValueError):
            continue
    if explicit:
        raise ValueError("请指定本机可执行的 adb 或 adb.exe 的绝对路径。")
    raise ValueError("找不到 ADB，请安装 Android Platform Tools 或手动指定路径。")


def command(adb, *args, timeout=2):
    try:
        result = subprocess.run([adb, *args], cwd=Path(adb).parent, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=timeout,
                                encoding="utf-8", errors="replace",
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired:
        return None
    except OSError as exc:
        raise RuntimeError("无法启动 ADB，请检查路径与执行权限。") from exc
    return result.stdout if result.returncode == 0 else None


def listing(adb):
    output = command(adb, "devices", "-l", timeout=4)
    if output is None:
        raise RuntimeError("读取 ADB 设备列表失败或超时，请检查 ADB 后重试。")
    devices = {}
    for line in output.splitlines():
        fields = line.split()
        if len(fields) < 2 or line.startswith("List of devices") or not SERIAL.fullmatch(fields[0]):
            continue
        serial, state = fields[:2]
        if serial in devices or state not in ("device", "offline", "unauthorized"):
            state = "unknown"
        model = next((s[6:] for s in fields[2:] if s.startswith("model:")), "")
        devices[serial] = {"serial": serial, "state": state, "name": model.replace("_", " ") or serial}
    return devices


def avd_name(adb, serial):
    if EMULATOR.fullmatch(serial):
        try:
            return adb_avd_name(adb, serial, timeout=2)
        except ValueError:
            pass
    return None


def describe(adb, row):
    row["layers"] = []
    if row["state"] == "device":
        serial = row["serial"]
        if avd := avd_name(adb, serial):
            row["name"] = row["avd"] = avd
        size = command(adb, "-s", serial, "shell", "wm", "size") or ""
        # Android reports an override after the physical size when both exist.
        if sizes := re.findall(r"size:\s*([0-9]+)x([0-9]+)", size):
            row["size"] = "×".join(sizes[-1])
        for layer, package in PACKAGES.items():
            found = command(adb, "-s", serial, "shell", "pm", "path", package) or ""
            if found.strip().startswith("package:"):
                row["layers"].append(layer)
    return row


def loopback(serial):
    host, _, port = serial.rpartition(":")
    if not re.fullmatch(r"[1-9][0-9]{0,4}", port) or int(port) > 65535:
        return False
    try:
        return host == "[::1]" or ipaddress.IPv4Address(host).is_loopback
    except ValueError:
        return False


def check(adb, serial, expected, reconnect):
    def read():
        return listing(adb).get(serial, {"serial": serial, "state": "missing", "name": serial})

    row = read()
    if expected is not None and not valid_avd_binding(serial, expected):
        row["state"] = "mismatch"
        return row
    if reconnect and row["state"] in ("missing", "offline"):
        if loopback(serial):
            command(adb, "connect", serial, timeout=3)
        elif row["state"] == "offline" and EMULATOR.fullmatch(serial):
            command(adb, "-s", serial, "reconnect", timeout=3)
        else:
            return row
        # ADB may report success before the transport is ready.
        for pause in (0.2, 0.5):
            time.sleep(pause)
            row = read()
            if row["state"] not in ("missing", "offline"):
                break
    if expected and row["state"] == "device":
        actual = avd_name(adb, serial)
        if actual:
            row["name"] = row["avd"] = actual
        if actual != expected:
            row["state"] = "mismatch"
    return row


def handle(request):
    if not isinstance(request, dict) or request.get("op") not in ("scan", "check", "reconnect"):
        raise ValueError("请指定扫描、检查或重连操作。")
    if any(not isinstance(request.get(k, ""), str) for k in ("adb", "device", "avd")):
        raise ValueError("请检查 ADB 路径、设备地址或 AVD 名称。")
    serial = request.get("device", "")
    if request["op"] != "scan" and not SERIAL.fullmatch(serial):
        raise ValueError("请填写有效的设备地址或序列号。")
    adb = find_adb(request.get("adb"))
    if request["op"] == "scan":
        with ThreadPoolExecutor(max_workers=4) as pool:
            rows = list(pool.map(lambda row: describe(adb, row), listing(adb).values()))
    else:
        rows = [check(adb, serial, request.get("avd"), request["op"] == "reconnect")]
    return {"adb": adb, "devices": rows}


def main():
    try:
        request = json.loads(sys.stdin.buffer.readline(65537).decode("utf-8"))
        result = handle(request)
    except (json.JSONDecodeError, UnicodeError):
        result = {"error": "无法读取 ADB 请求，请检查 JSON 编码。"}
    except (ValueError, RuntimeError) as exc:
        result = {"error": str(exc)}
    except Exception:
        result = {"error": "ADB 检查失败，请确认设备与连接配置。"}
    sys.stdout.buffer.write((json.dumps(result, ensure_ascii=False) + "\n").encode("utf-8"))


if __name__ == "__main__":
    main()
