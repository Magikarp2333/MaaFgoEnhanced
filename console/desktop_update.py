"""Line protocol for the installed console. Only a live GUI can authorize an update."""
from contextlib import ExitStack
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "console"), str(ROOT / "agent")]
from core import leases
from core.paths import installation_data_root
import update_feed
import update_install


def emit(event, **values):
    print(json.dumps({"event": event, **values}), flush=True)


def windows_runtime():
    # No DLL, .pyd, Python zip or current directory may keep the old tree open.
    source = ROOT / "python"
    runtime = Path(tempfile.mkdtemp(prefix="maafgo-updater-")).resolve()
    try:
        if runtime.is_relative_to(ROOT):
            raise ValueError("临时文件目录不能位于安装目录内。")
        for path in source.iterdir():
            if path.is_file():
                shutil.copyfile(path, runtime / path.name)
        # Ed25519 verification must also run from the detached interpreter.
        # Copy only its dependencies, never the entire application runtime.
        packages = Path("Lib/site-packages")
        for name in ("psutil", "cryptography"):
            package = packages / name
            shutil.copytree(source / package, runtime / package)
        for name in ("cffi", "pycparser", "cffi.libs", "cryptography.libs"):
            package = packages / name
            if (source / package).is_dir():
                shutil.copytree(source / package, runtime / package)
        for pattern in ("_cffi_backend*.pyd", "typing_extensions.py"):
            for file in (source / packages).glob(pattern):
                shutil.copyfile(file, runtime / packages / file.name)
        return runtime / "python.exe"
    except Exception:
        shutil.rmtree(runtime, ignore_errors=True)
        raise


def cleanup_runtime():
    # An executable cannot remove its own loaded DLLs on Windows. Pass this
    # private directory directly to a short-lived child, never through prefs.
    runtime = Path(sys.executable).resolve().parent
    if (sys.platform != "win32" or runtime.parent != Path(tempfile.gettempdir()).resolve()
            or not runtime.name.startswith("maafgo-updater-")):
        return
    script = """
import shutil, sys, time
for _ in range(60):
    time.sleep(.5)
    try:
        shutil.rmtree(sys.argv[1])
        break
    except OSError:
        pass
"""
    subprocess.Popen([ROOT / "python/python.exe", "-I", "-B", "-c", script, runtime],
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)


def executable():
    if sys.platform == "darwin":
        return ROOT.parents[1] / "MacOS/MaaFgoConsole"
    return ROOT / update_install.WIN_EXE


def launch_args(parent):
    argv = parent.cmdline()[1:]
    result = ["--workshop"] if "--workshop" in argv else []
    for flag in ("--instances", "--python"):
        if flag in argv:
            value = argv[argv.index(flag) + 1]
            if flag == "--instances" or os.path.dirname(value):
                value = str(Path(parent.cwd()) / value)
            result.extend([flag, value])
    return result


def restart(args):
    command = (["/usr/bin/open", "-n", ROOT.parents[2]] if sys.platform == "darwin"
               else [executable()])
    if args:
        command.extend((["--args"] if sys.platform == "darwin" else []) + args)
    subprocess.Popen(command, cwd=installation_data_root(), stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def reserve(locks, profiles):
    if not profiles:
        raise ValueError("未能核对实例状态。")
    devices = set()
    roots = set()
    for profile in profiles:
        root = Path(profile["projectRoot"])
        if not root.is_absolute() or not root.is_dir() or root.resolve() in roots:
            raise ValueError("实例目录异常，请检查实例配置。")
        roots.add(root.resolve())
        serial = profile.get("device") or ""
        window = profile.get("window")
        key = leases.device_key(serial, window)
        if key in devices or (not serial and window is None):
            serial, window = f"update:{root}", None
        devices.add(key)
        locks.enter_context(leases.acquire(root, serial, window))
    # Another GUI or CLI can share this install with a different manifest.
    primary = installation_data_root()
    shared = primary / "Instances"
    for root in [primary, *(shared.iterdir() if shared.is_dir() else ())]:
        if root in roots or root.resolve() != root:
            continue
        marker = root / ".shared-runtime"
        if root == primary or (marker.is_file() and not marker.is_symlink()):
            locks.enter_context(leases.acquire(root, f"update:{root}", None))


def authorize(stream, parent, apply, *, on_exit=lambda: None):
    import psutil

    for line in stream:
        request = json.loads(line)
        if request.get("command") != "install" or not parent.is_running():
            return
        with ExitStack() as locks:
            try:
                reserve(locks, request["profiles"])
            except leases.LeaseError as exc:
                if exc.code == "lock_unavailable":
                    raise ValueError("无法确认设备锁状态，请检查用户目录权限。") from exc
                emit("busy")
                continue
            # Wait only for our own stdio workers, never signal them or ADB.
            processes = [parent]
            for pid in request["workers"]:
                try:
                    worker = psutil.Process(pid)
                    if worker.ppid() == parent.pid:
                        processes.append(worker)
                except psutil.NoSuchProcess:
                    pass
            if not parent.is_running():
                return
            emit("armed")
            if stream.readline().strip() != "exit":
                return
            on_exit()
            _, alive = psutil.wait_procs(processes, timeout=60)
            if alive:
                raise ValueError("仍有服务未退出，已保留当前版本。")
            apply()
            return True


def install(current, channel, digest, pid):
    import psutil

    if sys.platform == "win32" and Path(sys.executable).resolve().is_relative_to(ROOT):
        raise ValueError("更新服务必须在安装目录外运行。")
    parent = psutil.Process(int(pid))
    if Path(parent.exe()).resolve() != executable().resolve(strict=True):
        raise ValueError("请从已安装的控制台启动更新。")
    release = update_feed.latest(current, channel)
    if not release or release["sha256"] != digest:
        raise ValueError("发布内容已变更，请重新检查更新。")
    target = ROOT.parents[2] if sys.platform == "darwin" else ROOT
    if not os.access(target.parent, os.W_OK):
        raise ValueError("无法写入安装目录，请先将应用移出磁盘映像或检查目录权限。")
    args = launch_args(parent)
    confirmed = False

    def on_exit():
        nonlocal confirmed
        confirmed = True

    try:
        changed = stage_and_install(release, parent, on_exit)
    except Exception:
        # The GUI compares its version with the pending marker on startup.
        # If the transaction rolled back, reopen the original installation.
        if confirmed and not parent.is_running() and executable().is_file():
            restart(args)
        raise
    if changed:
        restart(args)


def stage_and_install(release, parent, on_exit):
    with tempfile.TemporaryDirectory(prefix="maafgo-download-") as directory:
        def progress(received, total):
            emit("progress", received=received, total=total)

        package = update_feed.download(release, Path(directory), progress)
        emit("preparing")
        with update_install.prepare(ROOT, package, release["meta"]) as apply:
            emit("ready")
            return authorize(sys.stdin, parent, apply, on_exit=on_exit)


def main(command, *args):
    current = json.loads((ROOT / "desktop-version.json").read_text("utf-8"))
    if command == "verify":
        # CI runs this from the actual packaged interpreter, without network.
        import ctypes
        import psutil
        update_feed.verify_runtime()
        if not executable().is_file() or not psutil.Process().is_running():
            raise ValueError("缺少更新组件。")
        emit("verified", meta=current)
    elif command == "check":
        emit("checked", release=update_feed.latest(current, *args))
    elif command == "runtime" and sys.platform == "win32":
        emit("runtime", python=str(windows_runtime()))
    elif command == "install":
        install(current, *args)
    else:
        raise ValueError("未知的更新操作。")


if __name__ == "__main__":
    try:
        main(*sys.argv[1:])
    except BrokenPipeError:
        pass  # User cancelled or closed the UI before granting permission.
    except Exception as exc:
        message = str(exc) if isinstance(exc, (ValueError, RuntimeError)) else "更新未完成，请检查网络及安装目录权限。"
        try:
            emit("error", message=message)
        except OSError:
            pass
        sys.exit(1)
    finally:
        if sys.argv[1:2] in (["install"], ["verify"]):
            cleanup_runtime()
