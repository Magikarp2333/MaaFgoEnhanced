"""Farm options, exact roster binding and ranking. Never infer a player's missing records."""
from copy import deepcopy

from .replay import Rejected
if __package__ and __package__.endswith(".modules.farm"):
    from ...core.storage import ProjectError
else:
    from core.storage import ProjectError


LIMITS = {"costLimit": (1, 300), "count": (1, 999), "maxTrials": (1, 100),
          "attacker": (1, 2**31-1), "mysticCodeId": (1, 10000)}
STATS = ("svtId", "lv", "tdLv", "skillLvs", "appendLvs", "limitCount", "atkFou", "hpFou", "skillIds", "tdId")


def settings(layer, quest_id, phase, options):
    if layer != "cn":
        raise ProjectError("farm_region", "日服接口已预留，尚未开放自动规划和执行。")
    values = dict(maxTrials=24, costLimit=117, count=1, offline=False, exclude=[])
    if not isinstance(options, dict) or options.keys() - LIMITS.keys() - {"offline", "exclude", "jpEnemyHash"}:
        raise ProjectError("farm_option", "未知周回搜索选项")
    values.update(options)
    bounds = {**LIMITS, "questId": (1, 2**31-1), "phase": (1, 999)}
    for key, n in {**values, "questId": quest_id, "phase": phase}.items():
        if key in bounds and (type(n) is not int or not bounds[key][0] <= n <= bounds[key][1]):
            raise ProjectError("farm_option", f"{key} 超出支持范围")
    if (type(values["offline"]) is not bool or not isinstance(values["exclude"], list)
            or len(values["exclude"]) > 1000
            or any(type(i) is not int or i < 1 for i in values["exclude"])
            or ("jpEnemyHash" in values and not isinstance(values["jpEnemyHash"], str))):
        raise ProjectError("farm_option", "请检查离线开关、排除名单和敌方样本编号")
    return values


def team_document(rows):
    return {"team": {"onFieldSvts": rows[:3], "backupSvts": rows[3:]}}


def bind_member(box, row):
    sid = row["svtId"]
    support = row.get("supportType") == "friend"
    wanted = row.get("equip1") or {}
    if support:
        members = [m for m in box["supports"] if m["svtId"] == sid
                   and (m.get("equip1") or {}).get("id") == wanted.get("id")
                   and (m.get("equip1") or {}).get("limitBreak") == wanted.get("limitBreak")
                   and all(m.get(k) == row[k] for k in STATS if k in row and k not in ("atkFou", "hpFou"))]
        if len(members) != 1:
            raise Rejected("助战条件与登记清单不一致或不唯一")
        source = members[0]
        equip = source.get("equip1")
    else:
        source = box["servants"].get(sid)
        if not source:
            raise Rejected("候选包含未持有从者")
        equip = box["equips"].get(wanted.get("id"))
    member = {k: deepcopy(source[k]) for k in STATS if k in source}
    member["supportType"] = "friend" if support else "none"
    if support:
        # These two stats cannot be required by Maa's support filter.
        member.update(atkFou=0, hpFou=0)
    if wanted:
        if not equip or (wanted.get("limitBreak") and not equip["limitBreak"]):
            raise Rejected("缺少指定礼装或满破条件")
        member["equip1"] = dict(id=equip["id"], lv=1 if support else equip["lv"],
                                limitBreak=equip["limitBreak"])
    return member


def check_skills(team, turns):
    for row in turns:
        for a in row["actions"]:
            if a["kind"] == "skill":
                member = team[a["actor"]-1]
                if member["limitCount"] < (0, 1, 3)[a["skill"]-1]:
                    raise Rejected("未确认当前灵基阶段可用此技能")


def verify_identity(core, options):
    if not 3 <= len(core) <= 6 or sum(m["supportType"] == "friend" for m in core) != 1:
        raise Rejected("候选必须包含一位指定助战")
    owned = [m for m in core if m["supportType"] == "none"]
    if set(options["exclude"]).intersection(m["svtId"] for m in owned):
        raise Rejected("候选使用了排除名单中的从者")
    for ids in ([m["svtId"] for m in owned], [m["equip1"]["id"] for m in owned if m.get("equip1")]):
        if len(ids) != len(set(ids)):
            raise Rejected("同一自有从者或礼装被重复使用")


def rank(result):
    score = result["forecast"]["summary"]
    return (-score["effective"], score["overflow"], len(result["turns"]),
            sum(len(t["actions"]) for t in result["turns"]), -result["margin"], result["cost"])
