"""Farm options, exact roster binding and ranking. Never infer a player's missing records."""
from copy import deepcopy

from ..bond.completion import GRAND_EXTRA_CLASSES, STANDARD_SERVANT_CLASSES
from .replay import Rejected
if __package__ and __package__.endswith(".modules.farm"):
    from ...core.storage import ProjectError
else:
    from core.storage import ProjectError


LIMITS = {"costLimit": (1, 300), "count": (1, 999), "maxTrials": (1, 100),
          "attacker": (1, 2**31-1), "mysticCodeId": (1, 10000)}
STATS = ("svtId", "lv", "tdLv", "skillLvs", "appendLvs", "limitCount", "atkFou", "hpFou", "skillIds", "tdId")
GRAND_CLASSES = {
    **{key: frozenset({key}) for key in STANDARD_SERVANT_CLASSES},
    **GRAND_EXTRA_CLASSES,
    "extra": GRAND_EXTRA_CLASSES["ex1"] | GRAND_EXTRA_CLASSES["ex2"],
}


def check_grand(data):
    meta = data.get("_maaFarm")
    if (not isinstance(meta, dict) or meta.get("region") != "CN"
            or not isinstance(meta.get("grandClass"), str) or meta["grandClass"] not in GRAND_CLASSES
            or any(type(meta.get(k)) is not int or meta[k] < 1 for k in ("questId", "phase"))):
        raise Rejected("缺少已验证的国服冠位关卡")
    stage = meta.get("grandStage")
    if (not isinstance(stage, dict) or stage.get("grandClass") != meta["grandClass"]
            or any(type(stage.get(k)) is not int or stage[k] != meta[k] for k in ("questId", "phase"))
            or type(stage.get("ap")) is not int or stage["ap"] != 40
            or type(stage.get("stormPods")) is not int or stage["stormPods"] not in (0, 1)):
        raise Rejected("冠位关卡或消耗与已验证的方案不符")
    # Portable editors can browse the quest catalogue without the formation runtime.
    from ..formation.planner import farm_grand_preset
    proof = farm_grand_preset(data)
    team = data["team"]
    verify_identity(team["onFieldSvts"] + team["backupSvts"], {"exclude": [], "_grandId": proof["svtId"]})
    return proof


def settings(layer, quest_id, phase, options):
    if layer != "cn":
        raise ProjectError("farm_region", "日服接口已预留，尚未开放自动规划和执行。")
    values = dict(maxTrials=24, costLimit=117, count=1, offline=False, exclude=[])
    if not isinstance(options, dict) or options.keys() - LIMITS.keys() - {
            "offline", "exclude", "jpEnemyHash", "grandClass", "grandBondMode"}:
        raise ProjectError("farm_option", "未知周回搜索选项")
    if options.get("grandBondMode", "preset") not in ("preset", "auto", "bond", "np50"):
        raise ProjectError("farm_option", "冠位羁绊礼装请选择预设、自动比较、原效果或初始 50% NP")
    if "grandClass" in options and (not isinstance(options["grandClass"], str)
                                    or options["grandClass"] not in GRAND_CLASSES):
        raise ProjectError("farm_option", "冠位职阶无效，请选择七个常规职阶、EXⅠ、EXⅡ或 EX 合并")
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


def class_pool(box, metadata, group):
    """Filter before ranking or binding. Exclusions elsewhere only apply to owned units."""
    if group is None:
        return box
    allowed = GRAND_CLASSES[group]

    def eligible(sid):
        return metadata.get(sid, {}).get("classKey") in allowed

    return {**box, "servants": {sid: m for sid, m in box["servants"].items() if eligible(sid)},
            "supports": [m for m in box["supports"] if eligible(m["svtId"])]}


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
                   and all(m.get(k) == row.get(k) for k in ("grandSvt", "equip2", "equip3", "classBoardData")
                           if m.get(k) or row.get(k))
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
    if source.get("grandSvt"):
        # Only the quest-scoped BOX can activate a Grand preset. Never take
        # an extra CE or a mode switch from the proposed formation.
        fixed = source.get("equip1") or {}
        if fixed and wanted and (wanted.get("id") != fixed.get("id") or wanted.get("limitBreak") != fixed.get("limitBreak")):
            raise Rejected("冠位普通礼装与预设不一致")
        for key in ("grandSvt", "classBoardData", "equip1", "equip2", "equip3"):
            if key in source:
                member[key] = deepcopy(source[key])
        if fixed or support:
            return member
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
    if options.get("_grandId") and [m["svtId"] for m in owned if m.get("grandSvt")] != [options["_grandId"]]:
        raise Rejected("必须编入一位已登记的本人冠位，助战不能替代")
    for ids in ([m["svtId"] for m in owned],
                [m[k]["id"] for m in owned for k in ("equip1", "equip2", "equip3") if m.get(k)]):
        if len(ids) != len(set(ids)):
            raise Rejected("同一自有从者或礼装被重复使用")


def rank(result, *, speed=False, lottery=False):
    score = result["forecast"]["summary"]
    bond = () if lottery else (-score["effective"], score["overflow"])
    turns = result["turns"]
    operations = sum(len(t["actions"]) for t in turns)
    if speed or lottery:
        # Both replays already require one turn per wave. A swap adds a
        # formation animation even if the two scripts use equal action counts.
        swaps = sum(a["kind"] == "swap" for t in turns for a in t["actions"])
        priority = (len(turns), swaps, operations, *bond)
    else:
        priority = (*bond, len(turns), operations)
    return (*priority, -result["margin"], result["cost"])
