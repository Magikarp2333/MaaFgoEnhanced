"""Run the verified external client and receive one user-selected JSON export."""
from __future__ import annotations

import os
from pathlib import Path
import secrets
import stat
import subprocess
import tempfile
import threading
import time

from . import login_provider
from .box_accounts import current
from .capture_inventory import MAX_CAPTURE_BYTES, _integer
from .data_import import preview_login
from .storage import EditorError


def availability(root):
    client = login_provider.runtime(root) / login_provider.CLIENT
    return {"installed": os.name == "nt" and client.is_file(), "version": login_provider.VERSION,
            "method": "external"}


def _launch(root):
    base = login_provider.runtime(root)
    exe = base / login_provider.CLIENT
    if os.name != "nt" or not exe.is_file():
        raise EditorError("exporter_missing", "未安装外置抓包工具，可改用本地 JSON 导入。", 409)
    try:
        login_provider.verify_client(exe)
        # This directory is for the client's public data and image cache, not a capture inbox.
        cache = Path(root).resolve() / "config/BoxExporterData"
        if cache.resolve() != cache:
            raise EditorError("exporter_cache", "抓包工具数据目录异常。", 409)
        return subprocess.Popen([str(exe), "--data-dir", str(cache)], cwd=base, stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except (OSError, ValueError):
        raise EditorError("exporter_start", "无法启动原版 EXE，请检查文件版本、校验值和访问权限。", 409) from None


def _ordinary(info):
    return (stat.S_ISREG(info.st_mode) and info.st_nlink == 1
            and not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


class Login:
    """The only input is a file explicitly saved to this operation's private, temporary path."""

    def __init__(self, root, revision, expected, auto):
        self.home, account = current(root)
        if not account or expected != revision(root):
            raise EditorError("login_binding", "请先核验好友 ID，并刷新当前 Box。", 409)
        self.revision = expected
        self.auto = auto
        self.key = secrets.token_urlsafe(24)
        self.closed = threading.Event()
        self.lock = threading.RLock()
        self.deadline = time.monotonic() + 600
        self.process = None
        self.directory = Path(tempfile.mkdtemp(prefix="MaaFgo-Box-")).resolve()
        self.identity = self.directory.stat()
        self.path = self.directory / "Box.json"
        self.previous = None
        threading.Thread(target=self._expire, daemon=True).start()

    def _expire(self):
        if not self.closed.wait(max(0, self.deadline - time.monotonic())):
            self.close()

    def _safe_directory(self):
        try:
            return (self.directory.resolve() == self.directory and self.directory.is_dir()
                    and os.path.samestat(self.directory.stat(), self.identity))
        except (OSError, RuntimeError):
            return False

    def close(self):
        # Do not kill an independent client or remove other files saved by the user.
        with self.lock:
            if self.closed.is_set():
                return
            self.closed.set()
            if not self._safe_directory():
                return
            try:
                if _ordinary(self.path.lstat()):
                    self.path.unlink()
            except FileNotFoundError:
                pass
            except OSError:
                # A save may still be in flight. Retry only this operation's exact file.
                threading.Thread(target=self._retry_cleanup, daemon=True).start()
                return
            self._remove_empty_directory()

    def _remove_empty_directory(self):
        try:
            if self._safe_directory():
                self.directory.rmdir()
        except OSError:
            pass

    def _retry_cleanup(self):
        for _ in range(20):
            time.sleep(0.25)
            try:
                if not self._safe_directory() or not _ordinary(self.path.lstat()):
                    return
                self.path.unlink()
                break
            except FileNotFoundError:
                break
            except OSError:
                continue
        self._remove_empty_directory()

    def _check(self, root, revision):
        if (self.closed.is_set() or time.monotonic() >= self.deadline or not self._safe_directory()
                or current(root)[0] != self.home or revision(root) != self.revision):
            raise EditorError("login_changed", "接收已超时或账号、库存有变化，未更新 Box。", 409)

    def open_client(self, root, revision):
        with self.lock:
            self._check(root, revision)
            if self.process is not None:
                raise EditorError("exporter_started", "本次抓包工具已经启动。", 409)
            self.process = _launch(root)

    def _receive(self):
        try:
            info = self.path.lstat()
        except FileNotFoundError:
            if self.process.poll() is not None:
                raise EditorError("login_ended", "抓包工具已关闭，未收到原始 JSON。", 409)
            return None
        if not _ordinary(info) or self.path.resolve() != self.path:
            raise EditorError("exporter_target", "接收路径不是普通文件，未读取。", 409)
        if info.st_size > MAX_CAPTURE_BYTES:
            raise EditorError("capture_size", "导出文件超过 64 MiB。", 413)
        stamp = (info.st_ino, info.st_size, info.st_mtime_ns)
        if stamp != self.previous or not info.st_size:
            self.previous = stamp
            return None
        # On Windows the exporter does not share delete access while writing. Rename
        # first so that neither a partial file nor a later replacement can be consumed.
        claimed = self.directory / (secrets.token_hex(12) + ".tmp")
        try:
            self.path.rename(claimed)
        except (PermissionError, FileNotFoundError):
            return None
        try:
            after = claimed.lstat()
            if not _ordinary(after) or not os.path.samestat(info, after):
                raise EditorError("exporter_target", "保存期间导出文件被替换，未读取。", 409)
            with claimed.open("rb") as stream:
                return stream.read(MAX_CAPTURE_BYTES + 1)
        finally:
            claimed.unlink(missing_ok=True)

    def poll(self, root, revision, catalog):
        with self.lock:
            self._check(root, revision)
            if self.process is None:
                raise EditorError("exporter_not_started", "请先打开抓包工具。", 409)
            try:
                data = self._receive()
            except OSError:
                raise EditorError("exporter_io", "无法接收导出文件，请检查临时文件和磁盘权限。", 409) from None
            if data is None:
                return None
            preview = preview_login(root, data, catalog(), revision, snapshot=True)
            if preview.home != self.home or preview.revision != self.revision:
                raise EditorError("login_changed", "接收期间账号或库存发生变化，未更新 Box。", 409)
            return preview


def needs_review(preview):
    """Never silently evict held cards or discard known fields in an automatic sync."""
    from .box_scan import load
    from .bond_optimizer import read_inventory
    from .stat_import import read_details

    if any(row["removed"] for row in preview.public["roster"].values()):
        return True
    inventory = read_inventory(preview.home)
    for kind, keys in (("servants", ("bond_level", "bond_limit", "bondValue")), ("equips", ("limit_break",))):
        status, owned = inventory[kind]
        if not status["available"] and (preview.home / f"config/Inventory/player_{kind}.json").exists():
            return True
        for row in preview.snapshot.capture[kind]:
            prior = owned.get(row["id"], {})
            copies = _integer(prior.get("copies", 1))
            if copies is None or row.get("copies", 1) < copies:
                return True
            if any(prior.get(k) is not None and row.get(k) is None for k in keys):
                return True
    old = load(preview.home)
    new = preview.snapshot.box
    for kind in ("servants", "equips", "mysticCodes"):
        for sid, row in old[kind].items():
            current_row = new[kind].get(sid, {})
            if set(row) - set(current_row) - {"_observed", "cap", "bond_level", "bond_limit"}:
                return True
    previous = read_details(preview.home) or {}
    return any(previous.get(k) is not None and preview.snapshot.details.get(k) is None
               for k in ("storage", "items", "coins", "qp", "clears"))
