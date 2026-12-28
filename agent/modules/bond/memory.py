# -*- coding: utf-8 -*-
"""羁绊补齐自动记忆的稳定键、有效期与文档校验。"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime


SCHEMA_VERSION = 1
MAX_ENTRIES = 64
OPTIMIZER_VERSION = 4
MAX_AGE_SECONDS = 24 * 60 * 60


def _canonical_json(value) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def data_fingerprint(value) -> str:
    return hashlib.sha256(_canonical_json(value).encode("utf-8")).hexdigest()


def build_task_key(expected, settings) -> str:
    """按影响羁绊结果的稳定输入生成任务键，不使用一次性运行 ID。"""
    slots = []
    for item in expected:
        slots.append({
            "slot": int(item.get("slot", len(slots))),
            "kind": str(item.get("kind") or "EMPTY"),
            "svt_id": str(item.get("svt_id") or ""),
            "equip_id": str(item.get("equip_id") or ""),
            "equip_limit_break": bool(item.get("equip_limit_break", False)),
            "grand_svt": bool(item.get("grand_svt", False)),
        })
    payload = {
        "schema_version": SCHEMA_VERSION,
        "slots": slots,
        "settings": settings,
    }
    return hashlib.sha256(_canonical_json(payload).encode("utf-8")).hexdigest()


def formation_signature(servants, equips):
    """生成可直接比较的六槽签名；调用方必须先排除未知状态。"""
    if len(servants) != 6 or len(equips) != 6:
        raise ValueError("编队签名必须包含六个槽位")
    normalized_servants = [str(value) for value in servants]
    normalized_equips = []
    for value in equips:
        if isinstance(value, list):
            normalized_equips.append([str(item) for item in value])
        else:
            normalized_equips.append(str(value))
    return {
        "servants": normalized_servants,
        "equips": normalized_equips,
    }


def validate_document(document):
    if not isinstance(document, dict):
        raise ValueError("自动记忆顶层不是对象")
    if document.get("schema_version") != SCHEMA_VERSION:
        raise ValueError("自动记忆版本不兼容")
    entries = document.get("entries")
    if not isinstance(entries, dict):
        raise ValueError("自动记忆缺少 entries")
    for key, entry in entries.items():
        if not isinstance(key, str) or not isinstance(entry, dict):
            raise ValueError("自动记忆条目格式无效")
        signature = entry.get("formation")
        if (
            not isinstance(signature, dict)
            or not isinstance(signature.get("servants"), list)
            or len(signature["servants"]) != 6
            or not isinstance(signature.get("equips"), list)
            or len(signature["equips"]) != 6
        ):
            raise ValueError("自动记忆编队签名无效")
    return document


def active_signature(entry, now, *, max_age=MAX_AGE_SECONDS):
    if entry is None:
        return None
    try:
        updated = datetime.fromisoformat(entry["updated_at"])
        age = (now - updated).total_seconds()
    except (KeyError, TypeError, ValueError):
        return None
    # 实时模式无法廉价获得完整持有集合，限制记忆有效期避免长期冻结方案。
    if not 0 <= age <= max_age:
        return None
    return entry.get("formation")


def update_entries(document, task_key, signature, now, *, limit=MAX_ENTRIES):
    entries = document["entries"]
    entries[str(task_key)] = {
        "updated_at": now.isoformat(),
        "formation": signature,
    }
    if len(entries) > limit:
        ranked = sorted(
            entries.items(),
            key=lambda item: str(item[1].get("updated_at") or ""),
            reverse=True,
        )
        document["entries"] = dict(ranked[:limit])
