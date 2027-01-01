"""Bounded, atomic storage for original Chaldea trees and separate editor drafts."""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import stat
import threading
import uuid
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

if __package__ and __package__.endswith(".battle_editor"):
    from ..core.paths import program_root, instance_root, worker_environment
    from ..core.storage import ProjectError as EditorError, atomic_write, utc_now, within, within_resolved as _within_resolved
else:
    from core.paths import program_root, instance_root, worker_environment
    from core.storage import ProjectError as EditorError, atomic_write, utc_now, within, within_resolved as _within_resolved

MAX_JSON_BYTES = 4 * 1024 * 1024
# Multiple HTTP handlers (and storage objects in this process) share one sidecar.
_LIBRARY_LOCK = threading.RLock()
# Only the listing projections are cached, never data for opening or saving.
_SUMMARY_LIMIT = 512
_SUMMARY_FILE_LIMIT = 64 * 1024


def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def project_identity(root: Path) -> str:
    # normcase matters for two differently cased paths to the same Windows install.
    return digest(os.path.normcase(str(root.resolve())).encode("utf-8"))


def decode_json(raw: bytes) -> Any:
    if len(raw) > MAX_JSON_BYTES:
        raise EditorError("too_large", "JSON 超过 4 MiB 限制", 413)
    try:
        def invalid(value):
            raise ValueError(f"不支持的数值: {value}")
        return json.loads(raw.decode("utf-8-sig"), parse_constant=invalid)
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise EditorError("invalid_json", f"JSON 无法读取：{exc}", 400) from exc


def encode_json(value: Any) -> bytes:
    try:
        raw = (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")
    except (TypeError, ValueError, RecursionError) as exc:
        raise EditorError("invalid_json", f"数据无法序列化：{exc}") from exc
    if len(raw) > MAX_JSON_BYTES:
        raise EditorError("too_large", "JSON 超过 4 MiB 限制", 413)
    return raw


def battle_name(value: Any) -> str:
    if not isinstance(value, str) or not value or len(value) > 160:
        raise EditorError("invalid_name", "请使用 1–160 字符的 JSON 文件名")
    if value != value.strip() or value.endswith((".", " ")) or value.startswith("."):
        raise EditorError("invalid_name", "文件名不能以点开头或以空格、点结尾")
    if any(ord(c) < 32 or c in '\\/:*?"<>|' for c in value):
        raise EditorError("invalid_name", "文件名包含路径或 Windows 非法字符")
    if not value.lower().endswith(".json"):
        value += ".json"
    stem = value.split(".")[0].upper()
    if re.fullmatch(r"CON|PRN|AUX|NUL|COM[0-9¹²³]|LPT[0-9¹²³]", stem):
        raise EditorError("invalid_name", "文件名为 Windows 保留名称")
    return value


def _birth_time(stat) -> str | None:
    # st_ctime means metadata-change time on POSIX and must not be shown as birth.
    value = getattr(stat, "st_birthtime", None)
    if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
        return None
    try:
        return datetime.fromtimestamp(value, timezone.utc).isoformat()
    except (OverflowError, OSError, ValueError):
        return None


def _listing_file(path: Path, directory: Path, cache: dict) -> tuple[Path, os.stat_result, tuple | None]:
    """Reuse a summary only for an unchanged regular file in this listing's directory."""
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        resolved = _within_resolved(path, directory)
        return resolved, resolved.stat(), None
    key = None
    if info.st_ino and info.st_size <= _SUMMARY_FILE_LIMIT:
        key = (str(path), info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns, info.st_mode)
    # Always perform the original containment check before reading a file.
    return (path if key in cache else _within_resolved(path, directory)), info, key


def _grand_cost(data: dict) -> dict | None:
    """Only static, cacheable facts. Preview and start still recheck the BOX and open quest."""
    meta = data.get("_maaFarm")
    if "_maaWeekly" in data or not isinstance(meta, dict) or "grandStage" not in meta:
        return None
    try:
        # Portable editors can list plans even when the formation runtime is absent.
        if __package__ and __package__.endswith(".battle_editor"):
            from ..modules.farm.team import check_grand
        else:
            from modules.farm.team import check_grand
        check_grand(data)
    except (ImportError, KeyError, TypeError, ValueError):
        return None
    return {key: meta["grandStage"][key] for key in ("ap", "stormPods")}


def _empty_summary(title: str) -> dict:
    return {"title": title, "servants": [], "lineup": [None] * 6,
            "turnCount": 0, "extraTurnCount": 0, "skillCount": 0,
            "npCount": 0, "swapCount": 0, "turnPreview": []}


def _summary_member(member, roster) -> dict | None:
    if not isinstance(member, dict) or roster.is_empty_member(member):
        return None

    def positive(value):
        return value if type(value) is int and 0 < value < 2**53 else None

    sid = positive(member.get("svtId"))
    role = member.get("supportType")
    if not isinstance(role, str) or role not in roster.SUPPORT_TYPES:
        role = "none"
    # Support searches may specify an equip without naming a servant.
    if sid is None and (role == "none" or member.get("svtId") not in (None, 0)):
        return None
    equips = []
    for key in ("equip1", "equip2", "equip3"):
        equip = member.get(key)
        eid = equip.get("id") if isinstance(equip, dict) else None
        # An explicit zero clears the CE and must not revive a legacy ceId.
        if key == "equip1" and eid is None and (equip is None or isinstance(equip, dict)):
            eid = member.get("ceId")
        equips.append(positive(eid))
    return {"svtId": sid, "supportType": role, "ceId": equips[0],
            "ceIds": [eid for eid in equips if eid is not None]}


def _summarize_actions(summary: dict, data: dict, team: dict, roster) -> None:
    """Project only the fixed main turns. Optional branches do not alter the main lineup."""
    actions = data.get("actions")
    if not isinstance(actions, list):
        return
    lineup = summary["lineup"]
    ids = [m and m["svtId"] for m in lineup]
    # Stored cards address the current front. The picker needs original team slots,
    # including Laplace's promotion of reserves into empty front slots.
    order = roster.laplace_team_order(data, ids) or (range(3), range(3, 6))
    initial = [*order[0], *order[1]]
    positions = [i if lineup[index] else None for i, index in enumerate(initial)]
    positions += [None] * (6 - len(positions))
    mystic = team.get("mysticCode")
    code = mystic.get("mysticCodeId") if isinstance(mystic, dict) else None
    can_swap = type(code) is int and code in roster.ORDER_CHANGE_IDS
    delegate = data.get("delegate")
    pairs = delegate.get("replaceMemberIndexes") if isinstance(delegate, dict) else None
    pairs = iter(pairs) if isinstance(pairs, list) else iter(())

    def slot(value):
        return type(value) is int and 0 <= value < 3

    def owner(action):
        pos = action.get("svt")
        if action.get("anyServant", False) is not False or not slot(pos) or positions[pos] is None:
            return None
        actor = action.get("actor")
        index = initial[positions[pos]]
        if actor is not None and (not isinstance(actor, dict) or type(actor.get("initialSlot")) is not int
                                  or actor["initialSlot"] != positions[pos] or type(actor.get("svtId")) is not int
                                  or actor["svtId"] != ids[index]):
            return None
        return index if ids[index] else None

    def finish_turn(nps):
        summary["npCount"] += len(nps)
        summary["turnCount"] += 1
        if len(summary["turnPreview"]) < 3:
            summary["turnPreview"].append({"skills": skills, "nps": nps})

    skills = 0
    pending = False
    for action in actions:
        if not isinstance(action, dict):
            continue
        kind, pos = action.get("type"), action.get("svt")
        if kind == "skill" and slot(action.get("skill")) and (pos is None or slot(pos)):
            pending = True
            skills += 1
            summary["skillCount"] += 1
            if pos is None and can_swap and action["skill"] == 2:
                summary["swapCount"] += 1
                pair = next(pairs, None)
                if (isinstance(pair, list) and len(pair) == 2 and slot(pair[0])
                        and type(pair[1]) is int and 0 <= pair[1] < 6):
                    front, back = pair[0], 3 + pair[1] % 3
                    positions[front], positions[back] = positions[back], positions[front]
                else:
                    # Lost the mapping. Do not attribute later NPs to the old front.
                    positions = [None] * 6
        elif kind == "retire":
            pending = True
            if owner(action) is None:
                positions = [None] * 6
                continue
            backup = next((i for i in range(3, 6) if positions[i] is not None), None)
            if backup is None:
                positions[pos] = None
            else:
                positions[pos] = positions.pop(backup)
                positions.append(None)
        elif kind == "attack":
            cards = action.get("attacks")
            cards = cards[:3] if isinstance(cards, list) else []
            finish_turn([owner(card) for card in cards if isinstance(card, dict)
                         and card.get("isTD") is True and card.get("isAuto") is not True])
            if isinstance(action.get("maaExtraTurns"), list):
                summary["extraTurnCount"] += len(action["maaExtraTurns"])
            skills, pending = 0, False
    # The native interpreter finishes a trailing skill sequence with default cards.
    if pending:
        finish_turn([])


def _battle_summary(data, stem: str) -> dict:
    # The minimal agent launcher also imports storage, without the battle package.
    if __package__ and __package__.endswith(".battle_editor"):
        from ..battle.data import chaldea_roster
    else:
        from battle.data import chaldea_roster

    if not isinstance(data, dict):
        raise EditorError("invalid_structure", "缺少 Chaldea team 对象")
    team = data.get("team")
    if not isinstance(team, dict):
        # Strategy/actions-only files are valid editor documents too.
        # Validate their contract, but project an empty formation only
        # for the summary; listing must never materialize JSON fields.
        from .validation import validate_battle
        report = validate_battle(data)
        error = next((item for item in report["issues"] if item["severity"] == "error"), None)
        if error:
            raise EditorError("invalid_structure", f"{error['path']}: {error['message']}")
        team = {}
    if team.get("name") is not None and not isinstance(team["name"], str):
        raise EditorError("invalid_structure", "team.name 不是字符串，请修正原文件")
    front = team.get("onFieldSvts")
    summary = _empty_summary(team.get("name") or stem)
    if slots := chaldea_roster.formation_members(data):
        summary["lineup"] = [_summary_member(slot, chaldea_roster) for slot in slots]
    if isinstance(front, list):
        summary["servants"] = [m and m["svtId"] for m in summary["lineup"][:min(3, len(front))]]
    # Keep general resource editing locked. Only the separate apple picker
    # can request a refill allowance for a verified Grand repeat.
    if "_maaFarm" in data or "_maaWeekly" in data:
        summary["naturalApOnly"] = True
        if stage := _grand_cost(data):
            summary.update(appleRefills=True, grandStage=stage)
    _summarize_actions(summary, data, team, chaldea_roster)
    return summary


def _draft_summary(item, draft_id: str) -> dict:
    if (not isinstance(item, dict) or item.get("id") != draft_id
            or type(item.get("revision")) is not int or not isinstance(item.get("savedAt"), str)):
        raise EditorError("invalid_draft", "草稿元信息损坏")
    data = item.get("data")
    team = data.get("team") if isinstance(data, dict) else None
    title = team.get("name") if isinstance(team, dict) and isinstance(team.get("name"), str) else "未命名草稿"
    meta = {key: item.get(key) for key in ("id", "revision", "savedAt", "sourceName", "sourceHash")}
    for key in ("sourceName", "sourceHash"):
        if not isinstance(meta.get(key), str):
            meta[key] = None
    return meta | {"title": title}


class BattleStorage:
    def __init__(self, root: str | Path):
        self.root = Path(root).resolve()
        self.battle_dir = self.root / "config" / "Battle"
        self.editor_dir = self.root / "config" / "BattleEditor"
        self.draft_dir = self.editor_dir / "drafts"
        self.backup_dir = self.editor_dir / "backups"
        self.lock = threading.RLock()
        # Draft prefetch must not hold up opening a battle, or vice versa.
        self._draft_lock = threading.RLock()
        self._draft_listing_lock = threading.Lock()
        self._battle_summaries = {}
        self._draft_summaries = {}
        for directory in (self.battle_dir, self.draft_dir, self.backup_dir):
            within(directory, self.root)
            directory.mkdir(parents=True, exist_ok=True)
            within(directory, self.root)

    def library_counts(self) -> dict[str, int]:
        # Broken files are visible in the lists, so count their names too.
        return {key: sum(1 for _ in within(directory, self.root).glob("*.json"))
                for key, directory in (("battles", self.battle_dir), ("drafts", self.draft_dir))}

    def _path(self, name: str) -> Path:
        return within(self.battle_dir / battle_name(name), self.battle_dir)

    def _read(self, path: Path) -> bytes:
        if not path.is_file():
            raise EditorError("not_found", "文件不存在，请刷新方案库", 404)
        if path.stat().st_size > MAX_JSON_BYTES:
            raise EditorError("too_large", "JSON 超过 4 MiB 限制", 413)
        return path.read_bytes()

    def read_battle(self, name: str) -> dict:
        with self.lock:
            path = self._path(name)
            raw = self._read(path)
            return {"name": path.name, "data": decode_json(raw), "hash": digest(raw), "path": str(path)}

    def _library_path(self) -> Path:
        path = self.editor_dir / "library.json"
        if path.is_symlink():
            raise EditorError("library_metadata_path", "方案库收藏记录指向了其他位置，无法更新收藏。请将 config/BattleEditor/library.json 改名备份后，点击方案库“刷新”。", 500)
        return within(path, self.editor_dir)

    def _read_library(self) -> dict:
        try:
            path = self._library_path()
            try:
                path.stat()
            except FileNotFoundError:
                return {"version": 1, "files": {}}
            data = decode_json(self._read(path))
            if not isinstance(data, dict) or type(data.get("version")) is not int or data["version"] != 1 or not isinstance(data.get("files"), dict):
                raise ValueError("unsupported library format")
            for name, item in data["files"].items():
                if battle_name(name) != name or not isinstance(item, dict) or type(item.get("favorite")) is not bool:
                    raise ValueError("invalid library entry")
                created = item.get("createdAt")
                if not isinstance(created, str) or len(created) > 80 or datetime.fromisoformat(created).tzinfo is None:
                    raise ValueError("invalid library creation time")
                if item.get("createdAtSource") not in ("birthtime", "firstSeen"):
                    raise ValueError("invalid library time source")
            return data
        except OSError as exc:
            raise EditorError("library_metadata_read", "无法读取方案库收藏记录，已有方案仍可打开。请检查软件目录的读取权限后，点击方案库“刷新”。", 500) from exc
        except (EditorError, ValueError, TypeError, OverflowError) as exc:
            raise EditorError("library_metadata_invalid", "方案库收藏记录无法读取，已有方案仍可打开。请先备份并修复 config/BattleEditor/library.json，再点击方案库“刷新”；也可将该文件改名备份后重新收藏。", 500) from exc

    def _write_library(self, library: dict) -> None:
        try:
            self._atomic(self._library_path(), encode_json(library))
        except (EditorError, OSError) as exc:
            raise EditorError("library_metadata_write", "方案库收藏记录尚未保存。请检查软件目录的写入权限、磁盘空间或文件占用后重试，方案文件未被修改。", 500) from exc

    def _library_entry(self, name: str, stat, library: dict) -> tuple[dict, bool]:
        key = os.path.normcase(name)
        entry = library["files"].get(key)
        if entry is not None:
            return entry, False
        birth = _birth_time(stat)
        entry = {"favorite": False, "createdAt": birth or utc_now(),
                 "createdAtSource": "birthtime" if birth else "firstSeen"}
        library["files"][key] = entry
        return entry, True

    def _remember_creation(self, name: str, path: Path) -> None:
        # An atomic overwrite may replace the filesystem birth time. Keep the
        # original timestamp before that happens; metadata errors never block a save.
        try:
            with _LIBRARY_LOCK:
                library = self._read_library()
                _, changed = self._library_entry(name, path.stat(), library)
                if changed:
                    self._write_library(library)
        except (EditorError, OSError):
            pass

    def set_favorite(self, name: str, favorite: bool) -> dict:
        if type(favorite) is not bool:
            raise EditorError("invalid_favorite", "收藏状态无法读取，未修改收藏。请重新点击方案旁的星标。")
        name = battle_name(name)
        with self.lock, _LIBRARY_LOCK:
            path = self._path(name)
            if not path.is_file():
                raise EditorError("favorite_not_found", f"方案“{name}”已不存在，无法修改收藏。请点击方案库“刷新”后重新选择。", 404)
            library = self._read_library()
            entry, _ = self._library_entry(name, path.stat(), library)
            entry["favorite"] = favorite
            self._write_library(library)
            return {"name": name, "favorite": favorite}

    def list_battles(self) -> dict:
        rows = []
        warning = None
        with self.lock, _LIBRARY_LOCK:
            directory = within(self.battle_dir, self.root)
            summaries = {}
            try:
                library = self._read_library()
            except EditorError as exc:
                library, warning = None, exc.message
            changed = False
            first_seen_rows = []
            for file in sorted(directory.glob("*.json"), key=lambda p: p.name.casefold()):
                row = {"name": file.name, "favorite": False, "createdAt": None, "createdAtSource": "unknown"}
                try:
                    battle_name(file.name)
                    path, info, key = _listing_file(file, directory, self._battle_summaries)
                    row["modifiedAt"] = datetime.fromtimestamp(info.st_mtime, timezone.utc).isoformat()
                    if library is not None:
                        entry, added = self._library_entry(file.name, info, library)
                        row.update({field: entry[field] for field in ("favorite", "createdAt", "createdAtSource")})
                        changed |= added
                        if added and entry["createdAtSource"] == "firstSeen":
                            first_seen_rows.append(row)
                    else:
                        row["createdAt"] = _birth_time(info)
                        row["createdAtSource"] = "birthtime" if row["createdAt"] else "unknown"
                    summary = self._battle_summaries.get(key)
                    if summary is None:
                        raw = self._read(path)
                        row["hash"] = digest(raw)
                        data = decode_json(raw)
                        summary = _battle_summary(data, file.stem) | {"hash": row["hash"]}
                    if key is not None and len(summaries) < _SUMMARY_LIMIT:
                        summaries[key] = summary
                    row.update(deepcopy(summary))
                except (EditorError, OSError) as exc:
                    row.update(_empty_summary(file.stem))
                    row["error"] = str(exc)
                rows.append(row)
            self._battle_summaries = summaries
            if changed:
                try:
                    self._write_library(library)
                except EditorError as exc:
                    warning = exc.message
                    # Without a persisted first-seen record, do not pretend it is
                    # a stable creation timestamp on this filesystem.
                    for row in first_seen_rows:
                        row.update(createdAt=None, createdAtSource="unknown")
        result = {"battles": rows, "directory": str(self.battle_dir)}
        if warning:
            result["libraryWarning"] = warning
        return result

    def write_editor_json(self, relative_path: Path, value: Any) -> None:
        """Persist an editor sidecar with the same atomic write and verification as drafts."""
        path = within(self.editor_dir / relative_path, self.editor_dir)
        within(path, self.root)
        path.parent.mkdir(parents=True, exist_ok=True)
        self._atomic(path, encode_json(value))

    def _atomic(self, path: Path, raw: bytes, *, create: bool = False) -> None:
        try:
            atomic_write(path, raw, prefix=".editor-", create_only=create)
        except FileExistsError as exc:
            if create:
                raise EditorError("already_exists", "同名文件已经存在，请另存或打开后覆盖", 409) from exc
            raise
        actual = self._read(path)
        if actual != raw or digest(actual) != digest(raw):
            raise EditorError("verification_failed", "写入后的内容或哈希校验失败；原文件备份已保留", 500)

    def _backup_document(self, path: Path, raw: bytes) -> None:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
        backup = self.backup_dir / f"{path.stem}_{stamp}_{uuid.uuid4().hex[:8]}.json"
        self._atomic(within(backup, self.backup_dir), raw, create=True)

    def _read_for_delete(self, path: Path, expected_hash: str, kind: str) -> bytes:
        # Unlike _path(), never follow an alias to a different library entry.
        # On macOS resolve() can retain a caller's case or Unicode variant.
        # Require the exact spelling returned by the library listing.
        info = path.lstat()
        directory = path.parent.relative_to(self.root).as_posix()
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink > 1
                or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
                or path.resolve() != path or path.name not in os.listdir(path.parent)):
            raise EditorError("unsafe_path", f"“{path.name}”不是独立的{kind}文件，已停止删除。请到 {directory} 核对文件及链接。", 403)
        if info.st_size > MAX_JSON_BYTES:
            raise EditorError("too_large", f"{kind}“{path.name}”超过 4 MiB，无法备份，未删除。请到 {directory} 核对原文件。", 413)
        raw = path.read_bytes()
        if digest(raw) != expected_hash:
            raise EditorError("file_conflict", f"{kind}“{path.name}”的内容已变化，未删除。请点击“刷新”，核对后再删除。", 409)
        return raw

    def _delete_document(self, path: Path, expected_hash: str, kind: str) -> None:
        # The caller holds the same lock used to save this kind of document.
        if not isinstance(expected_hash, str) or not re.fullmatch("[0-9a-f]{64}", expected_hash):
            raise EditorError("hash_required", f"无法核对{kind}是否已变化，未删除。请点击“刷新”后重新选择。")
        try:
            old = self._read_for_delete(path, expected_hash, kind)
            if self.backup_dir.resolve() != self.backup_dir:
                raise EditorError("unsafe_path", f"备份目录指向其他位置，未删除{kind}。请核对 config/BattleEditor/backups 目录及链接。", 403)
            try:
                self._backup_document(path, old)
            except (OSError, EditorError) as exc:
                raise EditorError("backup_failed", f"未能备份{kind}“{path.name}”，原文件未删除。"
                                  "请检查 config/BattleEditor/backups 目录的写入权限和磁盘空间后重试。", 500) from exc
            self._read_for_delete(path, expected_hash, kind)
            path.unlink()
        except FileNotFoundError as exc:
            raise EditorError("delete_not_found", f"{kind}“{path.name}”已不存在。请点击“刷新”核对列表。", 404) from exc
        except OSError as exc:
            directory = path.parent.relative_to(self.root).as_posix()
            raise EditorError("delete_failed", f"无法删除{kind}“{path.name}”。"
                              f"请检查文件是否被占用、是否有 {directory} 的读写权限后重试。", 500) from exc

    def delete_battle(self, name: str, expected_hash: str) -> dict:
        if battle_name(name) != name:
            raise EditorError("invalid_name", "待删除方案的文件名不完整。请点击方案库“刷新”后重新选择。")
        with self.lock, _LIBRARY_LOCK:
            self._delete_document(self.battle_dir / name, expected_hash, "方案")
            result = {"name": name}
            try:
                library = self._read_library()
                if library["files"].pop(os.path.normcase(name), None) is not None:
                    self._write_library(library)
            except EditorError:
                result["libraryWarning"] = (f"已删除方案“{name}”，但未能清除收藏和创建时间记录。"
                                            "请检查 config/BattleEditor/library.json 是否可读写，重新使用同名文件时请核对收藏状态。")
            return result

    def save_battle(self, name: str, data: Any, expected_hash: str | None = None, *, create: bool = False) -> dict:
        raw = encode_json(data)
        with self.lock:
            path = self._path(name)
            if create:
                if path.stem.isdigit():
                    raise EditorError("invalid_name", "新建文件名请包含队名，避免与线上分享 ID 混淆")
                if path.exists():
                    raise EditorError("already_exists", "同名文件已经存在，请另存或打开后覆盖", 409)
                # Deleting a plan preserves its local policy. Recreating identical JSON under
                # the old name would silently reactivate the previous resource allowances.
                policy = self.root / "config/Tactics/projects" / path.name
                try:
                    policy.lstat()
                except FileNotFoundError:
                    pass
                except OSError as exc:
                    raise EditorError("policy_unreadable", "无法核实同名作业的本机额度，已停止新建。请检查目录权限。", 409) from exc
                else:
                    raise EditorError("policy_name_conflict",
                                      "该名称仍有旧作业的本机额度。请换一个新名称保存，再单独确认额度。", 409)
            else:
                if not isinstance(expected_hash, str) or not re.fullmatch("[0-9a-f]{64}", expected_hash):
                    raise EditorError("hash_required", "覆盖前必须提供打开文件时的 expectedHash")
                old = self._read(path)
                current_hash = digest(old)
                if current_hash != expected_hash:
                    raise EditorError("file_conflict", "该文件已被其他窗口或程序修改，请重新载入或另存", 409, {"currentHash": current_hash})
                self._remember_creation(path.name, path)
                self._backup_document(path, old)
                if digest(self._read(path)) != current_hash:
                    raise EditorError("file_conflict", "备份时原文件又发生变化，请重新载入或另存", 409, {"currentHash": digest(self._read(path))})
            self._atomic(path, raw, create=create)
            if create:
                self._remember_creation(path.name, path)
            return self.read_battle(path.name)

    @staticmethod
    def _check_draft_id(draft_id: str) -> None:
        if not isinstance(draft_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", draft_id):
            raise EditorError("invalid_draft_id", "无法识别草稿的文件名。请在草稿列表点击“刷新”后重新选择。")

    def _draft_path(self, draft_id: str) -> Path:
        self._check_draft_id(draft_id)
        return within(self.draft_dir / (draft_id + ".json"), self.draft_dir)

    def read_draft(self, draft_id: str) -> dict:
        with self._draft_lock:
            return decode_json(self._read(self._draft_path(draft_id)))

    def delete_draft(self, draft_id: str, expected_hash: str) -> dict:
        self._check_draft_id(draft_id)
        with self._draft_lock:
            self._delete_document(self.draft_dir / (draft_id + ".json"), expected_hash, "草稿")
            return {"id": draft_id}

    def list_drafts(self) -> dict:
        drafts = []
        with self._draft_listing_lock:
            directory = within(self.draft_dir, self.root)
            summaries = {}
            for path in directory.glob("*.json"):
                row = {"id": path.stem}
                try:
                    self._check_draft_id(path.stem)
                    target, _, key = _listing_file(path, directory, self._draft_summaries)
                    meta = self._draft_summaries.get(key)
                    if meta is None:
                        # A foreground switch flushes its draft. Keep the file
                        # handle protected from replacement only while open.
                        with self._draft_lock:
                            raw = self._read(target)
                        row["hash"] = digest(raw)
                        meta = _draft_summary(decode_json(raw), path.stem)
                    row.update(meta)
                    if key is not None and len(summaries) < _SUMMARY_LIMIT:
                        summaries[key] = row.copy()
                except (EditorError, OSError):
                    row["error"] = "草稿损坏，原文件仍保留"
                drafts.append(row)
            self._draft_summaries = summaries
        drafts.sort(key=lambda d: d.get("savedAt") or "", reverse=True)
        return {"drafts": drafts}

    def save_draft(self, draft_id: str, payload: dict) -> dict:
        with self._draft_lock:
            path = self._draft_path(draft_id)
            if "data" not in payload:
                raise EditorError("missing_data", "缺少草稿 data")
            revision = payload.get("revision")
            if type(revision) is not int or revision < 0:
                raise EditorError("invalid_revision", "revision 必须是非负整数")
            for key in ("sourceName", "sourceHash"):
                if payload.get(key) is not None and not isinstance(payload[key], str):
                    raise EditorError("invalid_draft_metadata", f"草稿 {key} 必须是字符串或 null")
            current = self.read_draft(draft_id) if path.exists() else None
            current_revision = current.get("revision", 0) if current else 0
            if revision != current_revision:
                reason = "这份草稿已不存在" if current is None else "这份草稿的版本已变化"
                raise EditorError("draft_conflict", f"{reason}，无法继续自动保存。"
                                  "请在“检查与保存”中点击“下载保真 JSON”备份当前内容，再重新打开编辑器导入。", 409,
                                  {"currentRevision": current_revision})
            item = {"id": draft_id, "revision": revision + 1, "savedAt": utc_now(), "data": payload["data"], "editorState": payload.get("editorState"), "sourceName": payload.get("sourceName"), "sourceHash": payload.get("sourceHash")}
            self._atomic(path, encode_json(item), create=current is None)
            return item
