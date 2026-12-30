"""Read-only ADB diagnostics for the local macOS installation."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
PACKAGES = {"cn": "com.bilibili.fatego", "jp": "com.aniplex.fategrandorder"}


def avo_instances(root):
    """Only offer instances with a local Avo launcher. Never start it during setup."""
    return [(vm, port) for vm, port in ((2, 5565), (3, 5575))
            if (root.parent / f"Avo-FGO/VM/Avo VM {vm}.command").is_file()]


def loopback(value):
    match = re.fullmatch(r"(?:(?:localhost|127\.0\.0\.1):)?([0-9]{1,5})", value.strip())
    if not match or not 1 <= int(match[1]) <= 65535:
        raise ValueError("请输入本机模拟器端口或 127.0.0.1:端口。")
    return f"127.0.0.1:{int(match[1])}"


def adb_command(adb, *args):
    try:
        result = subprocess.run([adb, *args], timeout=10, capture_output=True, text=True, errors="replace")
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("ADB 等待超时，请检查模拟器是否已启动。") from exc
    if result.returncode:
        raise RuntimeError(result.stderr.strip()[:300] or "ADB 执行失败，请重新连接。")
    return result.stdout


def transport(adb, device, *, connect=False):
    # 'adb connect' can exit 0 for an offline endpoint. Verify this exact row.
    if connect:
        adb_command(adb, "connect", device)
    for line in adb_command(adb, "devices", "-l").splitlines():
        fields = line.split()
        if len(fields) < 2 or fields[0] != device:
            continue
        if fields[1] == "unauthorized":
            raise RuntimeError("请在模拟器里允许 ADB 调试，再重新连接。")
        if fields[1] == "device":
            for field in fields[2:]:
                value = field.removeprefix("transport_id:")
                if value != field and value.isdigit():
                    return value
    raise RuntimeError(f"{device} 未就绪。请先启动对应的模拟器，确认 ADB 端口后重试。")


def check_display(activities, package):
    """AdbShell inputs and screencap both use Android's default display."""
    display = None
    for line in activities.splitlines():
        header = re.match(r"^\s*Display\s+#(\d+)\b", line)
        if header:
            display = header[1]
        if re.search(r"\b(?:topResumedActivity|mResumedActivity)\s*[:=]", line):
            if re.search(r"\bu0 " + re.escape(package) + "/", line):
                if display == "0":
                    return
                if display is not None:
                    raise RuntimeError(f"游戏位于屏幕 {display}。请改用默认屏幕 0 的独立模拟器，避免操作错屏。")
    raise RuntimeError("已连上 ADB。请把所选区服的 FGO 打开到默认屏幕 0（主用户），再连接取图。")


def verify_device(adb, device, package, expected):
    if transport(adb, device) != expected:
        raise RuntimeError("ADB 连接已变化，请重新连接取图。")
    activities = adb_command(adb, "-s", device, "shell", "dumpsys", "activity", "activities")
    check_display(activities, package)


def probe(address, layer):
    device = loopback(address)
    package = PACKAGES[layer]
    adb = shutil.which("adb")
    if not adb:
        raise RuntimeError("找不到 adb，请安装 Android Platform Tools。")

    from battle_editor.local_runner import controller_for
    from core.device import capture
    from core.leases import acquire
    from maa.tasker import Tasker
    from maa.toolkit import Toolkit

    with acquire(ROOT, device, None):
        binding = transport(adb, device, connect=True)
        verify_device(adb, device, package, binding)
        Toolkit.init_option(ROOT)
        Tasker.set_log_dir(str(ROOT / "debug"))
        screen, touch = "RawWithGzip", "AdbShell"
        ctrl = controller_for(adb, device, screen, touch)
        if not ctrl.post_connection().wait().succeeded:
            raise RuntimeError("MaaFramework 连接失败，请检查模拟器 ADB 端口。")
        h, w = capture(ctrl, timeout=8).shape[:2]
        verify_device(adb, device, package, binding)
        if w * 9 != h * 16:
            raise RuntimeError(f"当前画面为 {w}×{h}，请将模拟器设为横屏 16:9，推荐 1280×720。")
        return {"device": device, "layer": layer, "width": w, "height": h,
                "capture": screen, "input": touch, "package": package}


def main():
    parser = argparse.ArgumentParser(description="通过 MaaFramework 只读检查本机模拟器，不点击或保存截图。")
    parser.add_argument("--device", required=True, help="例如 5565 或 127.0.0.1:5565")
    parser.add_argument("--layer", choices=PACKAGES, default="cn")
    args = parser.parse_args()
    os.chdir(ROOT)
    sys.path.insert(0, str(ROOT / "agent"))
    # Keep native logs on stderr so stdout contains just the diagnostic result.
    with os.fdopen(os.dup(sys.stdout.fileno()), "w", encoding="utf-8") as output:
        os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
        try:
            result = probe(args.device, args.layer)
        except (ImportError, OSError, ValueError, RuntimeError) as exc:
            parser.error(str(exc))
        print(json.dumps(result, ensure_ascii=False), file=output)


if __name__ == "__main__":
    main()
