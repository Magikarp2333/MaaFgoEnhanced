"""Read-only CN Free Quest planning shared by the workshop, MCP and CLI."""
from datetime import date, datetime, timedelta, timezone

from .data_loader import _load_json, _parse_mission, get_free_quests, weekly_entry
from .matcher import count_mission_target
from .solver import solve


def plan_week(options=None, *, region="cn", cleared=()):
    if region != "cn":
        raise ValueError("周常选本目前仅支持国服")
    options = {} if options is None else options
    if not isinstance(options, dict) or options.keys() - {"date", "maxWarId", "remaining", "questIds"}:
        raise ValueError("周常选本参数无效")
    limit = options.get("maxWarId", 0)
    if type(limit) is not int or not 0 <= limit <= 9999:
        raise ValueError("主线进度须为 0～9999 的整数")
    allow = options.get("questIds")
    if allow is not None and (not isinstance(allow, list) or not 1 <= len(allow) <= 500
                              or not all(type(q) is int and q > 0 for q in allow)):
        raise ValueError("可用关卡 ID 列表无效")
    raw_date = options.get("date")
    if "date" in options and (not isinstance(raw_date, str) or len(raw_date) != 10):
        raise ValueError("日期格式应为 YYYY-MM-DD")
    target = date.fromisoformat(raw_date) if raw_date else None
    if target and target.isoformat() != raw_date:
        raise ValueError("日期格式应为 YYYY-MM-DD")
    day, week = weekly_entry("CN", target)
    if not week:
        raise ValueError(f"本地没有 {day} 的国服周常，请运行 python tools/update_quest_data.py --missions-only")
    remaining = options.get("remaining", {})
    if not isinstance(remaining, dict) or remaining.keys() - {str(m["id"]) for m in week["missions"]}:
        raise ValueError("进度不属于本周，请重新读取周常")
    stamp = datetime.combine(day, datetime.min.time(), timezone(timedelta(hours=8))).timestamp()
    index = {row["id"]: row for row in _load_json("free_index_CN.json")
             if row["openedAt"] <= stamp <= row["closedAt"] and (allow is None or row["id"] in allow)}
    quests = [q for q in get_free_quests("CN", limit)
              if q.id in index and (q.consume, q.war_id) == (index[q.id]["ap"], index[q.id]["warId"])]
    missions, goals = [], []
    for raw in week["missions"]:
        key = str(raw["id"])
        amount = remaining.get(key, raw["count"])
        if type(amount) is not int or not 0 <= amount <= raw["count"]:
            raise ValueError(f"任务 {key} 的剩余数量应在 0～{raw['count']} 之间")
        item = dict(id=key, description=raw["description"], count=raw["count"], remaining=amount)
        goals.append(item)
        mission = _parse_mission(dict(raw, count=amount))
        if not amount:
            item["status"] = "done"
        elif not mission.is_valid:
            item["status"] = "manual"
        elif not any(count_mission_target(mission, q) for q in quests):
            item["status"] = "unmatched"
        else:
            item["status"] = "planned"
            missions.append((key, mission))

    route = []
    if missions:
        # Cumulative clears prove past access, never weekly progress. Prefer a
        # proven pool only if it can cover every currently plannable objective.
        known = [q for q in quests if q.id in cleared]
        if known and all(any(count_mission_target(m, q) for q in known) for _, m in missions):
            quests = known
        try:
            result = solve(quests, [m for _, m in missions])
        except ImportError as exc:
            raise ValueError("周常选本需要 highspy，请安装项目 requirements.txt") from exc
        if not result.plan:
            raise ValueError("未得到满足全部已匹配目标的整数解")
        for q in quests:
            runs = result.plan.get(q.id)
            if not runs:
                continue
            meta = index[q.id]
            contribution = {key: n * runs for key, m in missions if (n := count_mission_target(m, q))}
            route.append(dict(questId=q.id, name=meta["name"], phase=meta["phase"], war=meta["war"],
                              warId=q.war_id, runs=runs, ap=runs*q.consume, contribution=contribution,
                              cleared=q.id in cleared))
        route.sort(key=lambda row: (-row["runs"], row["questId"]))
    pending = any(row["status"] in ("unmatched", "manual") for row in goals)
    if pending:
        status = "partial" if route else "unavailable"
    else:
        status = "planned" if route else "done"
    return dict(date=day.isoformat(), weekId=week["id"], start=week["startedAt"], end=week["endedAt"],
                status=status,
                goals=goals, route=route, candidateCount=len(quests), totalAP=sum(r["ap"] for r in route),
                totalRuns=sum(r["runs"] for r in route))
