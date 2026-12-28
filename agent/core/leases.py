"""Per-user, nonblocking native runner leases. An OS lock dies with its process."""
from contextlib import ExitStack
import errno
from hashlib import sha256
import os
from pathlib import Path
import re
import tempfile
import threading

from .runtime_state import process_value

__all__ = ('LeaseError', 'acquire', 'desktop_markers', 'device_key', 'occupancy')


class LeaseError(ValueError):
    def __init__(self, code, scope, message):
        super().__init__(f"{code} [{scope}] {message}")
        self.code, self.scope = code, scope


_guard = process_value("leases.guard", threading.Lock())
_held = process_value("leases.held", {})
LeaseError = process_value("leases.error", LeaseError)


def _contended(exc):
    if getattr(exc, "winerror", None) is not None:
        return exc.winerror in (32, 33)
    return exc.errno in (errno.EACCES, errno.EAGAIN, errno.EDEADLK)


def _release(path, handle):
    with _guard:
        try:
            handle.close()
        finally:
            _held.pop(path, None)


def device_key(device, window):
    if window is not None:
        return f"window:{window}"
    serial = device.strip().casefold()
    local = re.fullmatch(r"(?:localhost|127\.0\.0\.1|\[::1\]):([0-9]{1,5})", serial)
    if local:
        serial = f"127.0.0.1:{int(local[1])}"
    return "adb:" + serial


def _paths(root, device, window):
    # TEMP and even LOCALAPPDATA can be virtualized per app container.
    # All updated clients must take the user-wide lease first, including
    # clients that share neither a project nor a temporary directory.
    try:
        home = Path.home()
        if not home.is_absolute() or not home.is_dir():
            raise ValueError("missing user home")
        shared = home / ".maafgo-native-locks"
        if shared.resolve() != home.resolve() / shared.name:
            raise ValueError("redirected lock directory")
        # Keep the previous same-TEMP interlock during a rolling upgrade.
        legacy = Path(tempfile.gettempdir()) / "maafgo-native-locks"
    except (OSError, RuntimeError, ValueError) as exc:
        raise LeaseError("lock_unavailable", "project", "无法核实当前用户的共享锁目录") from exc
    keys = [("project", "工程", "root:" + os.path.normcase(str(Path(root).resolve())))]
    if device or window is not None:
        keys.append(("device", "设备", device_key(device, window)))
    for scope, label, key in keys:
        filename = sha256(key.encode("utf-8")).hexdigest() + ".lock"
        yield scope, label, shared / filename
        yield scope, label, legacy / filename


def _lock(handle, *, probe=False):
    handle.seek(0)
    if os.name == "nt":
        import msvcrt
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBRLCK if probe else msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        mode = fcntl.LOCK_SH if probe else fcntl.LOCK_EX
        fcntl.flock(handle, mode | fcntl.LOCK_NB)


def desktop_markers(root, device, window):
    # Persistent reservations bridge the GUI confirmation and the life of a
    # desktop job, which can outlive both the stdio client and our process.
    return [path.with_suffix(".mxu") for _, _, path in _paths(root, device, window)
            if path.parent.name == ".maafgo-native-locks"]


def _reserved(path):
    if path.parent.name == ".maafgo-native-locks":
        try:
            path.with_suffix(".mxu").lstat()
            return True
        except FileNotFoundError:
            pass
    return False


def occupancy(root, device, window):
    """Check existing leases only. Never create files, signal owners, or trust stale file presence."""
    try:
        paths = list(_paths(root, device, window))
    except LeaseError as exc:
        return {"lockUnavailable": True, "busyScope": exc.scope, "busyReason": str(exc)}
    for scope, label, path in paths:
        try:
            if _reserved(path):
                return {"externalBusy": True, "busyScope": scope,
                        "busyReason": f"{label}由 MXU 预留，请用 get_run 确认桌面任务已结束"}
            with path.open("rb") as handle:
                try:
                    _lock(handle, probe=True)
                except OSError as exc:
                    if not _contended(exc):
                        raise
                    return {"externalBusy": True, "busyScope": scope,
                            "busyReason": f"{label}已被其他原生任务占用，请在原服务查看或控制任务"}
        except FileNotFoundError:
            continue
        except OSError:
            return {"lockUnavailable": True, "busyScope": scope,
                    "busyReason": f"无法核实{label}锁，请检查用户目录与临时目录权限"}
    return {}


def acquire(root, device, window, *, desktop_task=False):
    """Hold both locks through disconnect. Never unlink a potentially open lock file."""
    if not device and window is None:
        raise ValueError("原生任务需要绑定设备")
    with ExitStack() as locks:
        for scope, label, path in _paths(root, device, window):
            with _guard:
                if path in _held:
                    if _held[path] == threading.get_ident():
                        raise LeaseError("nested_lock", scope, f"当前调用已持有{label}锁，禁止嵌套启动独立任务")
                    raise LeaseError("local_busy", scope, f"本进程的另一任务持有{label}锁")
                try:
                    path.parent.mkdir(mode=0o700, exist_ok=True)
                    handle = path.open("a+b")
                except OSError as exc:
                    raise LeaseError("lock_unavailable", scope, f"无法打开{label}锁，请检查用户目录与临时目录权限") from exc
                try:
                    _lock(handle)
                except OSError as exc:
                    handle.close()
                    if _contended(exc):
                        raise LeaseError("external_busy", scope, f"{label}已被其他原生任务占用") from exc
                    raise LeaseError("lock_unavailable", scope, f"无法取得{label}锁，系统错误 {exc.errno}") from exc
                _held[path] = threading.get_ident()
                locks.callback(_release, path, handle)
            if _reserved(path):
                # The desktop's actual repeat action must still take both OS
                # leases; only its own pair of matching reservations is allowed.
                if desktop_task:
                    markers = desktop_markers(root, device, window)
                    if len(markers) == 2 and markers[0].read_bytes() == markers[1].read_bytes():
                        continue
                raise LeaseError("external_busy", scope, f"{label}由 MXU 预留，请先核实桌面任务")
        return locks.pop_all()
