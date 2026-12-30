"""Verify an explicitly bound Android emulator without selecting or reconnecting devices."""
import re
import subprocess


def _emulator(device):
    return isinstance(device, str) and re.fullmatch(r"emulator-[0-9]+", device) is not None


def valid_avd_binding(device, avd):
    return (_emulator(device) and isinstance(avd, str)
            and re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}", avd) is not None)


def adb_avd_name(adb, device, *, timeout=5):
    if not adb or not _emulator(device):
        raise ValueError("核对 AVD 需要指定 adb 和 emulator-数字 设备")
    try:
        result = subprocess.run(
            [str(adb), "-s", device, "emu", "avd", "name"], stdin=subprocess.DEVNULL,
            capture_output=True, text=True, encoding="utf-8", errors="strict", timeout=timeout,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired, UnicodeError) as exc:
        raise ValueError(f"无法核对 {device} 的 AVD 名称，请检查模拟器连接") from exc
    lines = result.stdout.splitlines()
    if lines and lines[-1] == "OK":
        lines.pop()
    if result.returncode or len(lines) != 1 or lines[0] == "KO" or not valid_avd_binding(device, lines[0]):
        raise ValueError(f"无法确认 {device} 的 AVD 名称，请检查模拟器连接")
    return lines[0]


def verify_avd(adb, device, avd):
    if avd is not None and adb_avd_name(adb, device) != avd:
        raise ValueError(f"{device} 的 AVD 与绑定的 {avd} 不一致，已停止，请重新核对设备")
