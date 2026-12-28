"""
周常任务求解器 — 本地数据加载

数据文件位于 agent/mission_solver/，由 tools/update_quest_data.py 预下载。
运行时完全离线，零网络请求。
"""

import json
import logging
import os
from datetime import datetime, date, timedelta, timezone
from typing import Optional

from .models import QuestPhase, Mission, MissionCond

logger = logging.getLogger("MissionSolver")

# 数据目录: 与当前模块同级目录
RESOURCE_DIR = os.path.dirname(os.path.abspath(__file__))


def _load_json(filename: str) -> dict | list:
    filepath = os.path.join(RESOURCE_DIR, filename)
    if not os.path.exists(filepath):
        raise FileNotFoundError(f"数据文件不存在: {filepath}\n请先运行: python tools/update_quest_data.py")
    with open(filepath, "r", encoding="utf-8") as f:
        return json.load(f)


def load_quest_enemies(region: str = "CN") -> dict[int, QuestPhase]:
    """
    加载本地副本敌人数据。

    Returns:
        {quest_id: QuestPhase} 字典
    """
    data = _load_json(f"quest_enemies_{region}.json")
    quests = {}
    for quest_id_str, quest_data in data.items():
        quest = QuestPhase.from_dict(quest_data)
        quests[quest.id] = quest
    logger.info(f"加载了 {len(quests)} 个副本 (region={region})")
    return quests


def load_master_missions_schedule(region: str = "CN") -> list[dict]:
    """
    加载本地周常任务时间表。

    Returns:
        周常任务列表，每项包含 startedAt, endedAt, missions
    """
    return _load_json(f"master_missions_{region}.json")


def _parse_mission(data: dict) -> Mission:
    """从 JSON dict 解析一条任务"""
    conds = []
    for cond_data in data.get("conds", []):
        conds.append(MissionCond(
            type=cond_data.get("type", ""),
            target_ids=cond_data.get("targetIds", []),
            use_and=cond_data.get("useAnd", False),
        ))
    return Mission(
        count=data.get("count", 0),
        conds=conds,
        cond_and=data.get("condAnd", False),
        description=data.get("description", ""),
    )


def weekly_entry(region="CN", target_date=None):
    offset = {"CN": 8, "JP": 9, "NA": -7}[region]
    day = target_date or datetime.now(timezone(timedelta(hours=offset))).date()
    matches = []
    for entry in load_master_missions_schedule(region):
        if not 100000 <= entry["id"] < 200000:
            continue
        start, end = _parse_date(entry["startedAt"]), _parse_date(entry["endedAt"])
        if start and end and start < end and start <= day <= end:
            matches.append(entry)
    if len(matches) > 1:
        raise ValueError("周常排期重叠，请刷新本地区服数据")
    return day, matches[0] if matches else None


def get_current_missions(region: str = "CN", target_date: Optional[date] = None) -> list[Mission]:
    """Return supported weekly conditions only. Never substitute an event."""
    _, entry = weekly_entry(region, target_date)
    if not entry:
        return []
    return [mission for item in entry["missions"] if (mission := _parse_mission(item)).is_valid]


def get_free_quests(region: str = "CN", max_war_id: int = 0) -> list[QuestPhase]:
    """
    获取候选 Free 副本列表。

    Args:
        region: 服务器区域
        max_war_id: 主线进度限制（0 = 不限制）

    Returns:
        Free 副本列表
    """
    all_quests = load_quest_enemies(region)
    quests = list(all_quests.values())

    if max_war_id > 0:
        quests = [q for q in quests if q.war_id <= max_war_id]
        logger.info(f"按进度过滤 (warId <= {max_war_id}): {len(quests)} 个副本")

    # 过滤掉 AP=0 的副本
    quests = [q for q in quests if q.consume > 0]

    return quests


def _parse_date(date_str: str) -> Optional[date]:
    """解析日期字符串 (YYYY-MM-DD)"""
    if not date_str:
        return None
    try:
        return datetime.strptime(date_str, "%Y-%m-%d").date()
    except ValueError:
        return None
