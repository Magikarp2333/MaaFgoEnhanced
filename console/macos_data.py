"""Prepare the standalone Mac console's data directory before starting a worker."""
import json
import os
from pathlib import Path
import shutil
import stat
import sys
import tempfile


NAME = "MaaFgo Enhanced"
DATA = ("config", "history", "debug", "cache", "BBchannel")


class MigrationError(ValueError):
    """Actionable messages safe to surface in the startup window."""


def _copy(source, target):
    # Only copy local, regular data. Never install a previous release's code,
    # permissions, symlinks or optional Laplace engine into the new data tree.
    info = source.lstat()
    if stat.S_ISDIR(info.st_mode):
        target.mkdir(mode=0o700)
        for child in source.iterdir():
            if source.name == "Farm" and (child.name == "grand-engine" or child.name.startswith("v1.")):
                continue
            if child.name not in ("__pycache__", ".DS_Store"):
                _copy(child, target / child.name)
    elif stat.S_ISREG(info.st_mode):
        if source.suffix.lower() in {".py", ".pyc", ".sh", ".command", ".dylib", ".so", ".dll", ".exe"}:
            return
        # Some older copies have +x on ordinary data. Do not silently drop
        # configuration or journals just because they came from such a volume.
        if info.st_mode & 0o111 and source.suffix.lower() not in {".json", ".sqlite3", ".txt", ".png", ".jpg"}:
            return
        shutil.copyfile(source, target)
        target.chmod(0o600)
        os.utime(target, ns=(info.st_atime_ns, info.st_mtime_ns))
    else:
        raise MigrationError("旧版数据包含链接或特殊文件，请检查后重试。")


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("实例配置含重复字段")
    return obj


def _relocate(manifest, old, roots):
    # ADB stays external. Only managed roots can use the bundled worker.
    if manifest.stat().st_size > 65536:
        raise ValueError("实例配置过大")
    doc = json.loads(manifest.read_text("utf-8-sig"), object_pairs_hook=_unique)
    if not isinstance(doc["instances"], list) or not doc["instances"]:
        raise ValueError("旧版实例配置无效")
    for row in doc["instances"]:
        for field in ("root", "adb"):
            if field == "adb" and field not in row:
                continue
            if not isinstance(row[field], str) or not row[field]:
                raise ValueError("路径无效")
            path = Path(os.path.normpath(old / "config" / row[field]))
            if field == "root" and path not in roots:
                raise MigrationError("旧版含外部实例。请先备份并调整旧版 config/gui-instances.json，"
                                     "仅保留主目录和 Instances 下的本地实例，再重新打开。")
            row[field] = os.path.relpath(path, old / "config") if field == "root" else str(path)
    data = json.dumps(doc, ensure_ascii=False, allow_nan=False, indent=2) + "\n"
    if len(data.encode()) > 65536:
        raise ValueError("实例配置过大")
    manifest.write_text(data, encoding="utf-8")


def _migrate(old, stage):
    if (old.resolve() != old or not (old / "MaaFgo Console.app").is_dir()
            or not (old / "agent/project_mcp.py").is_file()):
        return
    roots = [old]
    instances = old / "Instances"
    if instances.is_symlink():
        raise MigrationError("旧版实例目录不能是链接。")
    if instances.is_dir():
        for instance in instances.iterdir():
            marker = instance / ".shared-runtime"
            if instance.is_symlink() or marker.is_symlink():
                raise MigrationError("旧版实例目录不能是链接。")
            if marker.is_file() or (instance / "agent/project_mcp.py").is_file():
                roots.append(instance)
    for root in roots:
        target = stage / root.relative_to(old)
        if root != old:
            target.mkdir(mode=0o700, parents=True)
            (target / ".shared-runtime").touch(mode=0o600)
        for name in DATA:
            source = root / name
            if source.is_symlink() or source.exists():
                _copy(source, target / name)
    manifest = stage / "config/gui-instances.json"
    if manifest.is_file():
        _relocate(manifest, old, roots)


def prepare():
    home = Path.home().resolve(strict=True)
    support = home / "Library/Application Support"
    target = support / NAME
    if target.resolve() != target:
        raise ValueError("数据目录不能是链接")
    if target.is_dir():
        return target
    support.mkdir(parents=True, exist_ok=True)
    # A failed migration must leave the old directory intact and the next
    # launch free to retry. Publish only the complete tree, on the same volume.
    with tempfile.TemporaryDirectory(dir=support, prefix=".maafgo-") as folder:
        stage = Path(folder) / NAME
        stage.mkdir(mode=0o700)
        _migrate(home / "Applications" / NAME, stage)
        if not target.exists():
            stage.rename(target)
    if target.is_symlink() or not target.is_dir():
        raise ValueError("数据目录不可用")
    return target


if __name__ == "__main__":
    try:
        print(prepare())
    except MigrationError as error:
        sys.exit(f"未迁移用户数据。{error}")
    except (OSError, ValueError, RuntimeError, KeyError, TypeError):
        sys.exit("无法准备用户数据。请检查「应用程序」下的旧版数据、实例配置、磁盘空间和 Application Support 目录权限。")
