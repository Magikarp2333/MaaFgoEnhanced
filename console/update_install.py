"""Stage a verified desktop release. Only the external, idle update worker commits it."""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import plistlib
import shutil
import struct
import subprocess
import sys
import tempfile

VERSION = "desktop-version.json"
PAYLOAD = Path("Contents/Resources/MaaFgo")
WIN_EXE = Path("console/build/workshop-release/maafgo_enhanced.exe")
# The install directory doubles as the Windows data directory. Only rotate
# known program subtrees, never mirror a staging directory over the install.
_WIN_DIRS = ("console", "python", "agent", "assets", "tools", "docs")
_WIN_FILES = ("LICENSE", "README.md", "requirements.txt", "requirements-maafw.txt",
              "打开增强控制台.cmd", "打开编队编辑器.cmd", VERSION)


def _run(*args):
    # The helper's stdout is a protocol channel. Never forward installer output.
    subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True, check=True)


def _version(root):
    path = root / VERSION
    if path.resolve(strict=True) != path or path.stat().st_size > 4096:
        raise ValueError("安装版本文件无效。")
    try:
        info = json.loads(path.read_text("utf-8"))
    except (ValueError, RecursionError) as exc:
        raise ValueError("安装版本文件无法解析。") from exc
    if (not isinstance(info, dict) or type(info.get("build")) is not int
            or not isinstance(info.get("version"), str)):
        raise ValueError("安装版本信息无效。")
    return info


def _match(root, meta):
    if _version(root) != meta:
        raise ValueError("安装包版本、架构或提交与下载记录不符。")
    for name in ("console/stdio_host.py", "agent/project_mcp.py", "assets/interface.json"):
        path = root / name
        if not path.is_file() or path.resolve(strict=True) != path:
            raise ValueError("安装包缺少核心文件或包含异常路径。")


def _verify_app(app, meta):
    _match(app / PAYLOAD, meta)
    info = plistlib.loads((app / "Contents/Info.plist").read_bytes())
    if (not isinstance(info, dict)
            or info.get("CFBundleIdentifier") != "local.maafgo.enhanced.console"
            or info.get("CFBundleExecutable") != "MaaFgoConsole"
            or info.get("CFBundleShortVersionString") != meta["version"]
            or info.get("CFBundleVersion") != str(meta["build"]) or meta["arch"] != "arm64"):
        raise ValueError("Mac 应用标识、版本或架构不匹配。")
    # The release runner builds thin arm64 binaries. lipo would require Xcode.
    for path in (app / "Contents/MacOS/MaaFgoConsole", app / PAYLOAD / "python/python3"):
        with path.open("rb") as binary:
            if (not os.access(path, os.X_OK) or not path.resolve().is_relative_to(app)
                    or binary.read(8) != struct.pack("<II", 0xFEEDFACF, 0x0100000C)):
                raise ValueError("需要 Apple Silicon 版应用和运行环境。")
    _run("/usr/bin/codesign", "--verify", "--deep", "--strict", app)


def _check_mac_data(root):
    for name in ("config", "Instances", "history", "debug", "cache", "BBchannel", "BOX"):
        path = root / name
        if path.exists() or path.is_symlink():
            raise ValueError("应用包内检测到用户数据。")


def _stage_mac(folder, package, meta):
    _run("/usr/bin/codesign", "--verify", "--strict", package)
    _run("/usr/bin/hdiutil", "verify", "-quiet", package)
    # Keep the mount separate from the transaction. Even if eject fails,
    # cleanup must never recursively traverse a mounted filesystem.
    mount = Path(tempfile.mkdtemp(prefix="maafgo-mount-"))
    stage = folder / "MaaFgo Enhanced.app"
    try:
        _run("/usr/bin/hdiutil", "attach", "-readonly", "-nobrowse", "-noautoopen",
             "-mountpoint", mount, package)
        try:
            source = mount / stage.name
            if source.is_symlink() or not source.is_dir():
                raise ValueError("磁盘映像中找不到独立版应用。")
            _run("/usr/bin/ditto", source, stage)
        finally:
            _run("/usr/bin/hdiutil", "detach", mount)
    finally:
        if mount.is_dir() and not mount.is_mount():
            mount.rmdir()
    _verify_app(stage, meta)
    return stage


def _swap_mac(app, stage):
    # Darwin renamex_np(..., RENAME_SWAP) exchanges the two directories in one
    # filesystem operation. A refusal or interruption leaves a complete app.
    import ctypes
    swap = ctypes.CDLL(None, use_errno=True).renamex_np
    swap.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint]
    swap.restype = ctypes.c_int
    if swap(os.fsencode(app), os.fsencode(stage), 0x00000002) != 0:
        raise OSError(ctypes.get_errno(), "无法替换应用，请检查「应用程序」目录权限。")


def _verify_windows(stage, meta):
    _match(stage, meta)
    if {p.name for p in stage.iterdir()} != set(_WIN_DIRS + _WIN_FILES):
        raise ValueError("Windows 安装包的程序文件清单不匹配。")
    for name in _WIN_DIRS + _WIN_FILES:
        path = stage / name
        if path.resolve(strict=True) != path or not (path.is_dir() if name in _WIN_DIRS else path.is_file()):
            raise ValueError("Windows 安装包目录无效。")
    machine = {"x64": 0x8664, "arm64": 0xAA64}[meta["arch"]]
    for name in (WIN_EXE, "python/python.exe"):
        path = stage / name
        with path.open("rb") as binary:
            header = binary.read(64)
            if len(header) == 64 and header[:2] == b"MZ" and path.resolve() == path:
                binary.seek(struct.unpack_from("<I", header, 60)[0])
                if binary.read(6) == struct.pack("<4sH", b"PE\0\0", machine):
                    continue
        raise ValueError("Windows 应用或 Python 架构不匹配。")


def _tree_digest(root):
    """Pin all extracted names and contents across the wait for running tasks."""
    digest = hashlib.sha256()

    def visit(path):
        if path.is_symlink() or path.is_junction():
            raise ValueError("暂存目录包含链接，已停止更新。")
        digest.update(path.relative_to(root).as_posix().encode("utf-8") + b"\0")
        if path.is_dir():
            digest.update(b"D")
            for child in sorted(path.iterdir()):
                visit(child)
        else:
            with path.open("rb") as file:
                digest.update(b"F" + hashlib.file_digest(file, "sha256").digest())

    visit(root)
    return digest.digest()


@contextmanager
def _setup_mutex():
    # Inno also creates this mutex. Block manual installers while committing
    # or rolling back, and refuse to touch files if one is already running.
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
    kernel.CreateMutexW.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.restype = wintypes.BOOL
    ctypes.set_last_error(0)
    handle = kernel.CreateMutexW(None, False, "MaaFgoEnhanced.Console.Setup")
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
            raise ValueError("安装程序正在运行，请稍后重试。")
        yield
    finally:
        kernel.CloseHandle(handle)


def _stage_windows(folder, package, meta):
    stage = folder / "new"
    _run(package, "/MaaFgoStage=1", "/VERYSILENT", "/SP-", "/SUPPRESSMSGBOXES",
         "/NOCLOSEAPPLICATIONS", "/NOFORCECLOSEAPPLICATIONS", "/NORESTARTAPPLICATIONS",
         "/NORESTART", "/RESTARTEXITCODE=3010", f"/DIR={stage}")
    _verify_windows(stage, meta)
    return stage


def _refresh_windows_version(root, meta):
    # Only update the existing per-user entry for this exact installation.
    # Portable copies and the CI fixture must never change the registered app.
    try:
        import winreg

        key = (r"Software\Microsoft\Windows\CurrentVersion\Uninstall"
               rf"\MaaFgoEnhanced.Console.{meta['arch']}_is1")
        access = winreg.KEY_QUERY_VALUE | winreg.KEY_SET_VALUE
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key, 0, access) as entry:
            location, _ = winreg.QueryValueEx(entry, "InstallLocation")
            if not isinstance(location, str) or Path(location) != root:
                return
            name = f"MaaFgo Enhanced {meta['version']} ({meta['arch']})"
            winreg.SetValueEx(entry, "DisplayVersion", 0, winreg.REG_SZ, meta["version"])
            winreg.SetValueEx(entry, "DisplayName", 0, winreg.REG_SZ, name)
    except (ImportError, OSError):
        # Display metadata is optional. The program files are already committed.
        pass


class _RestoreError(RuntimeError):
    """The old program files must be retained for manual recovery."""


def _switch_windows(root, stage, meta):
    _verify_windows(stage, meta)
    previous = stage.parent / "previous"
    previous.mkdir()
    undo = []

    def move(src, dst):
        src.rename(dst)
        undo.append((dst, src))

    try:
        # Remove the old launcher first; expose the new one only when its
        # runtime and metadata are in place. No process is ever terminated.
        for name in _WIN_DIRS + _WIN_FILES:
            source = root / name
            if source.is_symlink() or source.resolve() != source:
                raise ValueError("安装文件含重定向，已停止更新。")
            if source.exists():
                move(source, previous / name)
        for name in (*_WIN_DIRS[1:], *_WIN_FILES, "console"):
            move(stage / name, root / name)
    except BaseException:
        failed = False
        for src, dst in reversed(undo):
            try:
                src.rename(dst)
            except OSError:
                failed = True
        if failed:
            raise _RestoreError(f"文件被占用，未能完整恢复旧版。请保留备份目录 {previous}。")
        raise


@contextmanager
def prepare(root: Path, package: Path, meta: dict):
    """The caller validates the package hash and holds the installation lease.

    Yield a single-use commit operation. Cancelling or exiting the context
    before calling it only discards the staged files.
    """
    mac = sys.platform == "darwin"
    target = root.parents[2] if mac and len(root.parents) >= 3 else root
    if (sys.platform not in ("darwin", "win32") or root.resolve() != root
            or (mac and (target.suffix.lower() != ".app" or target / PAYLOAD != root))
            or (root / ".git").exists() or not package.is_file() or package.is_symlink()
            or package.suffix.lower() != (".dmg" if mac else ".exe")):
        raise ValueError("请从已安装的正式应用目录更新。")
    try:
        original = _version(root)
        if (original["platform"] != ("macos" if mac else "windows")
                or (original["platform"], original["arch"]) != (meta["platform"], meta["arch"])
                or tuple(map(int, original["version"].split("."))) >= tuple(map(int, meta["version"].split(".")))):
            raise ValueError("安装包不是适用于本机的更新版本。")
        _match(root, original)
        if mac:
            _check_mac_data(root)
        identity = target.stat()
        folder = Path(tempfile.mkdtemp(dir=target.parent, prefix=".maafgo-"))
    except (KeyError, OSError, ValueError) as exc:
        reason = "请检查应用版本及安装目录权限。"
        if mac:
            reason += "请确认应用已移出磁盘映像。"
        raise ValueError(reason) from exc

    keep = False
    try:
        try:
            stage = (_stage_mac if mac else _stage_windows)(folder, package, meta)
            if not mac:
                digest = _tree_digest(stage)
        except (OSError, subprocess.SubprocessError, KeyError, plistlib.InvalidFileException) as exc:
            raise ValueError("无法验证或准备更新，请检查安装包、可用空间和目录权限。") from exc
        used = False

        def check_current():
            if not os.path.samestat(identity, target.stat()) or _version(root) != original:
                raise ValueError("应用已被其他安装程序修改，请重新启动。")

        def apply():
            nonlocal keep, used
            if used or not folder.exists():
                raise ValueError("请重新准备更新。")
            used = True
            try:
                if mac:
                    _verify_app(stage, meta)
                    check_current()
                    _check_mac_data(root)
                    _swap_mac(target, stage)
                else:
                    if _tree_digest(stage) != digest:
                        raise ValueError("待安装的文件已被更改，请重新下载。")
                    with _setup_mutex():
                        check_current()
                        _switch_windows(root, stage, meta)
                        _refresh_windows_version(root, meta)
            except _RestoreError:
                keep = True
                raise
            except (OSError, subprocess.SubprocessError, plistlib.InvalidFileException) as exc:
                raise ValueError("无法替换应用，请退出其他实例并检查安装目录权限。") from exc

        yield apply
    finally:
        if not keep:
            shutil.rmtree(folder, ignore_errors=True)
