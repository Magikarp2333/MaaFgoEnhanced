"""Route CN player data only. Executables, public data and projects stay in their installation."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import tempfile
import unicodedata

from .paths import program_root
from .storage import ProjectError, atomic_write, utc_now
if __package__ and __package__.endswith(".core"):
    from ..inventory_lock import inventory_lock
else:
    from inventory_lock import inventory_lock


POINTER = "config/BoxAccounts/active-cn.json"
PERSONAL_FILES = (
    "Inventory/player_servants.json", "Inventory/player_equips.json",
    "Inventory/box_cn.json", "Inventory/box_run_cn.json",
    "BattleEditor/ai-team/training.json", "Farm/CN/box.json", "Farm/CN/overrides.json", "Farm/CN/growth.json",
)


def normalize_code(value):
    """The CN search panel displays four groups of three. Never repair a digit."""
    s = unicodedata.normalize("NFKC", str(value)).strip()
    if not re.fullmatch(r"(?:[0-9]{12}|[0-9]{3}(?:,\s*[0-9]{3}){3})", s):
        return None
    code = re.sub(r"[, ]|\s", "", s)
    return code if len(set(code)) > 1 else None


def identity(value):
    code = normalize_code(value)
    if not code:
        raise ProjectError("box_friend_code", "国服好友 ID 格式无法确认，已停止写入。")
    return hashlib.sha256(("MaaFgo/CN/Box/v1/" + code).encode("ascii")).hexdigest()


def _safe(root, child):
    path = root / child
    if path.resolve() != path or not path.is_relative_to(root):
        raise ProjectError("box_binding_path", "账号数据路径异常，请检查 BoxAccounts 目录。")
    return path


def _read(file):
    try:
        if file.stat().st_size > 65536:
            raise ValueError
        doc = json.loads(file.read_bytes())
        if not isinstance(doc, dict):
            raise ValueError
        return doc
    except (ValueError, OSError) as exc:
        raise ProjectError("box_binding", "好友 ID 绑定记录不可读，请从终端重新核验。") from exc


def _registry(root):
    if program_root(root) != root:
        return _safe(root, "config/BoxAccounts/CN")
    # Only siblings registered in the same local instance manifest share storage.
    manifest = root.parent / "enhanced-instances.json"
    if manifest.is_file() and not manifest.is_symlink():
        entries = _read(manifest).get("instances", [])
        for row in entries if isinstance(entries, list) else []:
            if (isinstance(row, dict) and isinstance(row.get("root"), str)
                    and (root.parent / row["root"]).resolve() == root and row.get("layer", "cn") == "cn"):
                return _safe(root.parent, "BoxAccounts/CN")
    return _safe(root, "config/BoxAccounts/CN")


def _atomic(file, content):
    file.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(file, content, prefix=".account-")


def _owner(home, key):
    info = _read(_safe(home, "owner.json"))
    if (info.get("version") != 1 or info.get("region") != "CN" or info.get("key") != key
            or not re.fullmatch("[0-9]{4}", str(info.get("tail", "")))):
        raise ProjectError("box_binding_invalid", "账号目录与绑定标识不一致，未切换数据。")
    for name in ("config", "config/Inventory", "config/BattleEditor/ai-team", "config/Farm/CN"):
        _safe(home, name)
    return info


def _pointer(root):
    # A fixed Grand run verifies the logged-in friend ID into a private
    # pointer. Do not reroute MaaFwApp's normal inventory or other jobs.
    from .android_session import account_pointer
    return account_pointer(root) or _safe(root, POINTER)


def current(root):
    """Read the active pointer exactly once. Never fall back on a broken binding."""
    root = Path(root).resolve()
    pointer = _pointer(root)
    if not pointer.exists():
        if pointer.with_name("initialized-cn").exists():
            raise ProjectError("box_binding_missing", "账号指针缺失，请重新核验好友 ID。")
        return root, None
    entry = _read(pointer)
    key = entry.get("key")
    if (entry.get("version") != 1 or entry.get("region") != "CN" or not isinstance(key, str)
            or not re.fullmatch("[0-9a-f]{64}", key)):
        raise ProjectError("box_binding_invalid", "Box 绑定文件无效，请重新识别好友 ID。")
    home = _safe(_registry(root), key)
    info = _owner(home, key)
    return home, {"label": "国服 · 尾号 " + info["tail"], "tag": key[:10],
                  "verifiedAt": entry.get("verifiedAt")}


def data_root(root):
    return current(root)[0]


def bind(root, value, *, adopt=False):
    root = Path(root).resolve()
    key = identity(value)
    tail = normalize_code(value)[-4:]
    pointer = _pointer(root)
    initialized = _safe(root, pointer.with_name("initialized-cn"))
    registry = _registry(root)
    home = _safe(registry, key)
    registry.mkdir(parents=True, exist_ok=True)
    with inventory_lock(registry):
        first = not pointer.exists() and not initialized.exists()
        created = not home.exists()
        copied = 0
        if created:
            with tempfile.TemporaryDirectory(prefix=".bind-", dir=registry) as name:
                staging = Path(name)
                (staging / "config/Inventory").mkdir(parents=True)
                if first and adopt:
                    with inventory_lock(root / "config/Inventory"):
                        for rel in PERSONAL_FILES:
                            src = _safe(root, "config/" + rel)
                            if not src.exists():
                                continue
                            if not src.is_file() or src.stat().st_size > 64 * 1024 * 1024:
                                raise ProjectError("box_legacy", "旧库存文件类型或大小异常，已保留原文件。")
                            content = src.read_bytes()
                            doc = json.loads(content)
                            if not isinstance(doc, dict) or doc.get("region") not in (None, "CN"):
                                raise ProjectError("box_legacy", "旧资料不属于国服，已停止接续。")
                            _atomic(staging / "config" / rel, content)
                            copied += 1
                meta = {"version": 1, "region": "CN", "key": key, "tail": tail,
                        "createdAt": utc_now(), "legacyFiles": copied}
                (staging / "owner.json").write_text(json.dumps(meta), encoding="utf8")
                staging.rename(home)
        if _owner(home, key)["tail"] != tail:
            raise ProjectError("box_binding_invalid", "账号校验失败，未切换。")
        entry = {"version": 1, "region": "CN", "key": key, "verifiedAt": utc_now()}
        _atomic(initialized, b"1")
        _atomic(pointer, json.dumps(entry).encode())
        return home, {"label": "国服 · 尾号 " + tail, "tag": key[:10], "verifiedAt": entry["verifiedAt"],
                      "created": created, "legacyFiles": copied}
