"""Installation-owned BBC sessions for the native project queue.

BBC has a single pair of loopback ports. Only BBC queues share this lease.
No discovery by executable basename, automatic device choice or port eviction.
"""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import socket
import tempfile

from .instance_lock import acquire
from .storage import instance_root
if __package__ and __package__.endswith(".battle_editor"):
    from ..modules.bbc import connection
else:
    from modules.bbc import connection


EXE = Path("BBchannel/dist/BBchannel64/BBchannel.exe")
COMMAND = ("127.0.0.1", 25001)


_endpoint = connection.endpoint


def bbc_blockers(root, device):
    problems = []
    root = Path(root).resolve()
    exe = root / EXE
    if not exe.is_file() or exe.resolve() != exe:
        problems.append("本安装缺少独立的 BBchannel/dist/BBchannel64/BBchannel.exe")
    try:
        _endpoint(device)
    except ValueError as exc:
        problems.append(str(exc))
    return problems


@contextmanager
def bbc_lease():
    """An OS lease on both ports, independent of project, emulator and temp root."""
    with acquire(Path.home() / ".maafgo-native-locks" / "bbc", "bbc:25001:25002", None):
        yield


class ProjectBbc:
    def __init__(self, root, device):
        self.root = Path(root).resolve()
        self.exe = self.root / EXE
        self.device = _endpoint(device)
        self.record = self.root / "config/MCP/bbc-owner.json"
        if self.record.resolve() != self.record or self.exe.resolve() != self.exe:
            raise ValueError("BBC 安装或运行记录不能指向其他工程")

    def _process(self, pid):
        import psutil
        process = psutil.Process(pid)
        if Path(process.exe()).resolve(strict=True) != self.exe:
            raise ValueError("BBC 进程不属于当前安装")
        return process

    def register(self, child):
        """Only register a child created by this agent. Never adopt an existing PID."""
        process = self._process(child.pid)
        stamp = process.create_time()
        if child.poll() is not None or not process.is_running():
            raise ValueError("BBC 已退出")
        self.record.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=self.record.parent, mode="w", encoding="utf8", delete=False) as f:
            json.dump({"pid": child.pid, "created": stamp, "device": self.device}, f)
        Path(f.name).replace(self.record)

    def owner(self):
        import psutil
        try:
            row = json.loads(self.record.read_text("utf8"))
        except FileNotFoundError:
            return None
        if not isinstance(row, dict) or type(row.get("pid")) is not int or row["pid"] <= 0:
            raise ValueError("BBC 进程记录不完整")
        try:
            process = self._process(row["pid"])
            if process.create_time() != row.get("created") or row.get("device") != self.device:
                raise ValueError("BBC 进程时间或绑定设备不符")
            return process if process.is_running() else None
        except psutil.NoSuchProcess:
            return None

    def check_launch(self):
        if not self.exe.is_file() or self.exe.resolve() != self.exe:
            raise ValueError("BBC 安装文件缺失或位置已改变")
        if self.owner() is not None:
            raise ValueError("已存在本工程启动的 BBC，请先核对进程")
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            sock.bind(COMMAND)

    def check_peer(self, sock):
        """Verify the actual accepted connection before sending any device commands."""
        import psutil
        owner = self.owner()
        if owner is None or sock.getpeername() != COMMAND:
            raise ValueError("BBC 命令连接归属不明")
        peer = sock.getsockname()
        if not any(conn.status == psutil.CONN_ESTABLISHED and conn.laddr == COMMAND and conn.raddr == peer
                   for conn in owner.net_connections(kind="tcp4")):
            raise ValueError("BBC 命令端口不属于本实例启动的进程")

    def matches(self, data, *, idle=True):
        return connection.project_matches(self.device, data, idle=idle)

    def stop(self):
        """psutil checks for PID reuse again immediately before termination."""
        process = self.owner()
        if process is None:
            return True
        process.terminate()
        process.wait(timeout=5)
        return True


def managed_project():
    if "MAAFGO_PROJECT_DEVICE" not in os.environ:
        return None
    return ProjectBbc(instance_root(), os.environ["MAAFGO_PROJECT_DEVICE"])
