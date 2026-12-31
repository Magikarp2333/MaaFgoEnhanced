"""Trusted local instance manifest and isolated stdio workers for MaaFgo.

Each process owns its current directory, Python module caches, Maa toolkit
options and desktop pairing. No RPC can choose a directory or executable.
"""
from dataclasses import dataclass
import json
import os
from pathlib import Path
from queue import Empty, Queue
import re
import subprocess
import sys
import threading
import uuid

if __package__ and __package__.endswith(".battle_editor"):
    from ..core.leases import device_key
    from ..core.paths import worker_program
else:
    from core.leases import device_key
    from core.paths import worker_program

from .adb_identity import valid_avd_binding
from .local_runner import CAPTURES, INPUTS
from .storage import EditorError, worker_environment


@dataclass(frozen=True)
class Instance:
    alias: str
    root: Path
    layer: str = "cn"
    adb: Path | None = None
    device: str | None = None
    capture: str = "Default"
    input: str = "Default"
    window: int | None = None
    desktop: bool = False
    autoReconnect: bool = False
    avd: str | None = None

    def argv(self):
        args = ["--layer", self.layer]
        if self.adb:
            args.extend(["--adb", str(self.adb), "--device", self.device,
                         "--capture", self.capture, "--input", self.input])
            if self.avd is not None:
                args.extend(["--avd", self.avd])
        if self.window is not None:
            args.extend(["--mac-window", str(self.window)])
        return args

    def environment(self):
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith("MAAFGO_")}
        if self.desktop:
            for key in ("TOKEN", "PID"):
                env["MAAFGO_MCP_" + key] = os.getenv(f"MAAFGO_MCP_{self.alias.upper()}_{key}", "")
        return worker_environment(env, self.root)


def load_instances(path):
    from maafgo_mcp import _parse
    path = path.resolve(strict=True)
    if path.stat().st_size > 65536:
        raise ValueError("实例配置超过 64 KiB")
    data = _parse(path.read_text("utf-8-sig").encode())
    if not isinstance(data, dict) or data.keys() - {"instances", "maxParallel"}:
        raise ValueError("实例配置仅支持 instances 和 maxParallel")
    rows, limit = data.get("instances"), data.get("maxParallel", 1)
    if (not isinstance(rows, list) or not 1 <= len(rows) <= 16 or
            type(limit) is not int or not 1 <= limit <= len(rows)):
        raise ValueError("需要 1～16 个实例，并行度须在 1 和实例数之间")
    profiles = {}
    roots, targets = set(), set()
    for row in rows:
        if (not isinstance(row, dict) or row.keys() - Instance.__dataclass_fields__.keys()
                or not isinstance(row.get("alias"), str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,30}", row["alias"])
                or row["alias"] in profiles or not isinstance(row.get("root"), str) or not row["root"]):
            raise ValueError("实例要求唯一的小写英文 alias、工程 root 和受支持的字段")
        root = (path.parent / row["root"]).resolve(strict=True)
        program = worker_program(root)
        if not (program / "agent/project_mcp.py").is_file() or not (program / "agent/main.py").is_file():
            raise ValueError(f"{row['alias']} 需要完整工程或 Instances 下带 .shared-runtime 的数据目录")
        if program != root:
            if row.get("desktop"):
                raise ValueError("共享程序的实例不支持配对其他安装的 MXU 桌面")
            for name in ("config", "debug", "BBchannel", "history", "cache"):
                if (root / name).resolve() != root / name:
                    raise ValueError(f"{row['alias']} 需要独立的 {name} 目录")
        if root in roots or (root / "config").resolve() != root / "config":
            raise ValueError("每个实例必须使用独立工程和本地配置目录")
        roots.add(root)
        if "adb" in row:
            if not isinstance(row["adb"], str) or not row["adb"]:
                raise ValueError("需要有效的 adb 文件路径")
            row["adb"] = (path.parent / row["adb"]).resolve(strict=True)
            if not row["adb"].is_file():
                raise ValueError("需要有效的 adb 文件路径")
        spec = Instance(**{**row, "root": root})
        if (spec.layer not in ("cn", "jp") or spec.capture not in CAPTURES or spec.input not in INPUTS
                or type(spec.desktop) is not bool or ("adb" in row) != ("device" in row)
                or ("device" in row and (not isinstance(spec.device, str) or not re.fullmatch(
                    r"[a-zA-Z0-9_\[\].:][a-zA-Z0-9_\[\].:-]{0,159}", spec.device)))
                or ("autoReconnect" in row and (not spec.adb or type(spec.autoReconnect) is not bool))
                or ("avd" in row and not valid_avd_binding(spec.device, spec.avd))
                or ("window" in row and (sys.platform != "darwin" or type(spec.window) is not int
                                         or spec.window <= 0 or spec.adb))
                or (not spec.adb and (spec.input, spec.capture) != ("Default", "Default"))
                or (spec.desktop and (spec.adb or spec.window))):
            raise ValueError(f"{spec.alias} 的控制器、区服或桌面配对设置无效")
        if spec.device or spec.window:
            key = device_key(spec.device, spec.window)
            if key in targets:
                raise ValueError("禁止重复绑定同一设备")
            targets.add(key)
        profiles[spec.alias] = spec
    return profiles, limit


class Worker:
    """Single writer/reader per alias. Never respawn or replay an ambiguous request."""
    def __init__(self, spec, identity):
        self.lock = threading.Lock()
        self.replies = Queue()
        self.process = subprocess.Popen(
            [sys.executable, "-B", "-X", "utf8", str(worker_program(spec.root) / "agent/project_mcp.py"), *spec.argv()],
            cwd=spec.root, env=spec.environment(), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=sys.stderr,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()
        try:
            hello = self._rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                             "clientInfo": identity})
            if hello["serverInfo"] != identity:
                raise ValueError(f"{spec.alias} 的 MCP 版本不一致")
            self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})
            cap = self.call("capabilities", {})
            self.registered = {t["name"] for t in self._rpc("tools/list", {})["tools"]}
            if self.registered != {k for group in cap["tools"].values() for k in group}:
                raise ValueError(f"{spec.alias} 的 MCP 工具注册与能力声明不一致")
            self.kinds = set(cap["native"]["jobs"])
            native = cap["native"]
            if (Path(cap["projectRoot"]).resolve() != spec.root or cap["layer"] != spec.layer
                    or (native["device"], native["window"], native.get("avd")) !=
                    (spec.device, spec.window, spec.avd)):
                raise ValueError(f"{spec.alias} 的工程或设备绑定不一致")
            self.info = {"instance": spec.alias, "projectRoot": str(spec.root), "layer": spec.layer,
                         "device": spec.device, "window": spec.window, "deviceConfigured": native["deviceConfigured"],
                         "pairingConfigured": cap["mxu"]["pairingConfigured"]}
            if spec.avd is not None:
                self.info["avd"] = spec.avd
            if worker_program(spec.root) != spec.root:
                self.info["sharedRuntime"] = True
        except BaseException:
            self.close()
            raise

    def _read(self):
        try:
            for line in self.process.stdout:
                self.replies.put(line)
        finally:
            self.replies.put(None)

    def _send(self, message):
        self.process.stdin.write((json.dumps(message, ensure_ascii=False, allow_nan=False) + "\n").encode())
        self.process.stdin.flush()

    def _rpc(self, method, params):
        with self.lock:
            key = uuid.uuid4().hex
            try:
                self._send({"jsonrpc": "2.0", "id": key, "method": method, "params": params})
                raw = self.replies.get(timeout=90)
                reply = json.loads(raw) if raw else None
                if not reply or reply["id"] != key:
                    raise ValueError()
                return reply["result"]
            except (Empty, OSError, KeyError, ValueError, TypeError) as exc:
                try:
                    self.process.stdin.close()
                except OSError:
                    pass
                raise RuntimeError("实例通信中断，任务结果未知。请核对设备，禁止自动重试。") from exc

    def call(self, name, args):
        result = self._rpc("tools/call", {"name": name, "arguments": args})
        data = result["structuredContent"]
        if result["isError"]:
            raise EditorError(data["code"], data["message"], details=data.get("details"))
        return data

    def close(self):
        try:
            self.process.stdin.close()
        except OSError:
            pass
        try:
            self.process.wait(timeout=45)
        except subprocess.TimeoutExpired:
            self.process.terminate()
            self.process.wait(timeout=5)
        self.reader.join(timeout=1)
        self.process.stdout.close()
