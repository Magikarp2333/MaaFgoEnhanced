"""把 MXU 中只对本次周回有效的设置合并到战斗方案，不回写编辑器文件。"""
from __future__ import annotations

from functools import lru_cache
import json
from pathlib import Path

from chaldea.servant_aliases import selectable_servants
from modules.bond import options


flame_slots = options.flame_slots
with_party = options.with_party
_disabled = options._disabled


@lru_cache(maxsize=1)
def _candidate_index():
    """只按完整名字、图鉴编号或从者 ID 解析。不能用模糊搜索直接确定上场人选。"""
    try:
        source = Path(__file__).with_name("servant_list.json")
        servants = selectable_servants(json.loads(source.read_text("utf-8-sig"))["servants"])
        return options.candidate_index(servants)
    except (OSError, TypeError, ValueError, KeyError) as exc:
        raise ValueError("无法读取换人候选的从者资料。请更新 MaaFGO 资源后重新选择候选。") from exc


def _manual_candidates(attach: dict) -> list[int]:
    return options.manual_candidates(attach, _candidate_index)


def resolve_rotation_plan(attach: dict, share: dict | None) -> dict | None:
    return options.resolve_rotation_plan(attach, share, read_manual=_manual_candidates)
