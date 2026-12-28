"""Validate inventory snapshots and atomically replace them on capture import."""
from __future__ import annotations

from contextlib import contextmanager
import json
import logging
import os
from pathlib import Path
import shutil
import stat
from uuid import uuid4

from .storage import EditorError, MAX_JSON_BYTES, encode_json, utc_now, within
try:
    from inventory_lock import inventory_lock
except ModuleNotFoundError:
    from ..inventory_lock import inventory_lock


if __package__ and __package__.endswith(".battle_editor"):
    from ..core.inventory import bond_progress, inventory_document_status, positive_id
else:
    from core.inventory import bond_progress, inventory_document_status, positive_id


logger = logging.getLogger(__name__)


def _valid_capture(stream, size, kind):
    if size > MAX_JSON_BYTES:
        return False
    document = json.loads(stream.read().decode("utf-8-sig"))
    status, _ = inventory_document_status(document, kind)
    return status.get("source") == "capture"


def repair_legacy_inventory(root: Path | str) -> None:
    """Best effort on startup, using only the permissions of the current process."""
    if os.name != "nt":
        return
    directory = Path(root) / "config/Inventory"
    try:
        for parent in (directory.parent, directory):
            info = parent.lstat()
            if not stat.S_ISDIR(info.st_mode) or info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                return
        from .inventory_windows import restore_inheritance

        with inventory_lock(directory):
            for kind in ("servants", "equips"):
                target = directory / f"player_{kind}.json"
                try:
                    if restore_inheritance(target, lambda stream, size: _valid_capture(stream, size, kind)):
                        logger.info("旧版抓包库存已恢复目录权限继承：%s", target.name)
                except FileNotFoundError:
                    continue
                except (OSError, ValueError, RecursionError) as exc:
                    logger.debug("未调整 %s 的库存权限：%s", target.name, exc)
    except FileNotFoundError:
        return
    except (ImportError, OSError) as exc:
        logger.warning("未能检查旧版库存权限：%s", exc)


def _new_directory(parent: Path, prefix: str) -> Path:
    # On Windows tempfile.mkdtemp uses a private 0700 ACL. os.replace keeps
    # that ACL even after moving the file out of the staging/backup directory.
    directory = parent / (prefix + uuid4().hex)
    directory.mkdir(mode=0o777 if os.name == "nt" else 0o700)
    return directory


@contextmanager
def _staging_directory(parent: Path):
    directory = _new_directory(parent, ".capture-")
    try:
        yield directory
    finally:
        shutil.rmtree(directory, ignore_errors=True)


def _backup_inventory(target: Path, destination: Path):
    try:
        shutil.copyfile(target, destination)
    except PermissionError as exc:
        if os.name != "nt" or exc.filename != str(target):
            raise
        logger.warning("读取原库存失败，未能备份：%s", exc)
        kind = {"player_servants.json": "从者", "player_equips.json": "礼装",
                "box_cn.json": "练度", "stat_cn.json": "快照"}.get(target.name, "个人")
        if getattr(exc, "winerror", None) in (32, 33):
            raise EditorError("capture_inventory_busy", f"原{kind}库存正被占用，无法备份。请关闭占用 {target.name} 的程序，再点击“导入抓包文件”。", 409) from exc
        raise EditorError(
            "capture_inventory_access",
            f"Windows 拒绝读取原{kind}库存，无法备份，导入已停止。请先关闭占用文件的程序。若是旧版抓包库存，请右键"
            "“打开编队编辑器.cmd”，选择“以管理员身份运行”一次。页面打开后点击底部"
            "“停止服务”，再双击该脚本，用普通权限重新导入。", 500,
        ) from exc


def save_capture_inventory(root: Path, capture: dict, *, snapshot=None, before_write=None) -> tuple[dict, bool]:
    """Install the roster and optional Box projections as a single rollback group."""
    from .box_accounts import data_root
    root = data_root(root)
    now = utc_now()
    directory = within(root / "config/Inventory", root)
    # Serialize both projections before acquiring the lock or moving any file.
    updates = {}
    statuses = {}
    for kind in ("servants", "equips"):
        rows = capture[kind]
        document = {
            "schema_version": 1,
            "kind": kind,
            "source": "capture",
            "region": capture.get("region"),
            "captured_at": capture.get("captured_at"),
            "generated_at": now,
            "scan_complete": True,
            "catalog_complete": capture.get("catalog_complete", True),
            "count": len(rows),
            kind: rows,
        }
        status, _ = inventory_document_status(document, kind)
        statuses[kind] = status
        updates[f"player_{kind}.json"] = encode_json(document)
    if snapshot is not None:
        updates["box_cn.json"] = encode_json(snapshot.box)
        updates["stat_cn.json"] = encode_json(snapshot.details)

    try:
        directory.mkdir(parents=True, exist_ok=True)
        with inventory_lock(directory), _staging_directory(directory) as staged:
            if before_write is not None:
                before_write()
            originals = []
            for name, raw in updates.items():
                target = directory / name
                if target.is_symlink() or (target.exists() and not target.is_file()):
                    raise EditorError("capture_inventory_target", "库存文件的位置或类型异常，导入未写入。请检查 config/Inventory 中的从者库和礼装库后重试。")
                with (staged / name).open("xb") as stream:
                    stream.write(raw)
                    stream.flush()
                    os.fsync(stream.fileno())
                if target.exists():
                    originals.append(name)

            if originals:
                backups = within(directory / "capture_backups", directory)
                backups.mkdir(exist_ok=True)
                backup = _new_directory(backups, now[:10] + "-")
                try:
                    for name in originals:
                        _backup_inventory(directory / name, backup / name)
                except (OSError, EditorError):
                    # No destination has been replaced yet. Never leave a partial
                    # backup looking like a usable pair of snapshots.
                    shutil.rmtree(backup, ignore_errors=True)
                    raise

            replaced = []
            try:
                for name in updates:
                    os.replace(staged / name, directory / name)
                    replaced.append(name)
            except OSError:
                try:
                    for name in reversed(replaced):
                        if name in originals:
                            os.replace(backup / name, directory / name)
                        else:
                            (directory / name).unlink()
                except OSError as exc:
                    raise EditorError("capture_inventory_recovery", "导入时未能还原全部库存。请先关闭占用库存文件的程序，再从 config/Inventory/capture_backups 中恢复本次备份。", 500) from exc
                raise
            return statuses, bool(originals)
    except TimeoutError as exc:
        raise EditorError("capture_inventory_busy", "个人库存正由另一项任务读写，抓包尚未导入。请等库存操作结束后重试。", 409) from exc
    except OSError as exc:
        logger.warning("保存抓包库存失败：%s", exc)
        raise EditorError("capture_inventory_write", "未能完整保存数据，原库存已保留。请检查 config/Inventory 的写入权限、磁盘空间和文件占用后重试。", 500) from exc
