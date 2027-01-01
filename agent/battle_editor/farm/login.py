"""Shared, local projection of a decoded login response. Drops account and session data."""
from bisect import bisect_right

from ..capture_inventory import _integer, _snapshot_table, project_capture
from ..stat_fields import GRAND_TABLES
from ..storage import EditorError


# chaldea-center/chaldea-data@156e8e88609c7536faf4cf476ba613257e3e1206
# dist/constData.json → userLevel[1..200].maxCost. Each threshold adds one
# COST above 56. Native farming also works without installing Laplace.
_COST_LEVELS = (*range(3, 90, 2), 92, 95, 98, 101, 104, 107, 111, 115, 119,
                123, 127, 140, 150, 160, 170, 180, 190, 200)


def master_cost(player: dict) -> int | None:
    """Prefer the user's actual deck allowance. Never infer it from a servant level."""
    if not isinstance(player, dict):
        return None
    cap = _integer(player.get("costMax"))
    if cap is not None and 1 <= cap <= 300:
        return cap
    level = _integer(player.get("lv"))
    if level is not None and 1 <= level <= 200:
        return 56 + bisect_right(_COST_LEVELS, level)
    return None


def servant_training(item, tables, unlock, trained):
    """Use the card instance only for the join, never as an exported identifier."""
    learned = {_integer(n): 1 for n in unlock.get(_integer(item["svtId"]), [])}
    row = trained.get(_integer(item["id"]), {})
    for number, level in zip(row.get("appendPassiveSkillNums", []), row.get("appendPassiveSkillLvs", []), strict=True):
        learned[_integer(number)] = _integer(level)
    fields = {"lv": _integer(item.get("lv")), "limitCount": _integer(item.get("limitCount")),
              "tdLv": _integer(item.get("treasureDeviceLv1"))}
    skills = [_integer(item.get("skillLv" + str(i))) for i in range(1, 4)]
    if None not in skills:
        fields["skillLvs"] = skills
    if "userSvtAppendPassiveSkill" in tables and "userSvtAppendPassiveSkillLv" in tables:
        fields["appendLvs"] = [learned.get(i, 0) for i in range(100, 105)]
    for key, source in (("atkFou", "adjustAtk"), ("hpFou", "adjustHp")):
        value = _integer(item.get(source))
        if value is not None:
            fields[key] = 10 * value
    return {key: value for key, value in fields.items() if value is not None}


def _grand_equip(target, cards, owner):
    if not isinstance(target, dict):
        raise EditorError("box_login_invalid", "冠位预设礼装记录无效。")
    eid = _integer(target.get("svtId", 0))
    if eid == 0:
        return None
    if not eid or eid < 0 or ("userId" in target and (not owner or _integer(target["userId"]) != owner)):
        raise EditorError("box_login_invalid", "冠位预设礼装编号或所属账号无效。")
    # The preset can be older than the card. Upgrade it from the exact
    # instance, never from the aggregate MLB/level of all matching copies.
    card = cards.get(_integer(target.get("userSvtId")), {})
    if card and _integer(card["svtId"]) != eid:
        raise EditorError("box_login_invalid", "冠位预设礼装与卡片编号不符。")
    stage = _integer(card.get("limitCount", target.get("limitCount")))
    lv = _integer(card.get("lv", target.get("lv")))
    return {"id": eid, "lv": lv or None, "limitBreak": stage == 4 if stage in range(5) else None}


def _project_grands(tables, servants, aliases, notices):
    rows = _snapshot_table(tables, "userSvtGrand", "grandGraphId")
    cards = {_integer(card["id"]): card for card in tables["userSvt"]}
    owner = _integer(tables["userGame"][0].get("userId"))
    skipped = 0
    for graph, row in rows.items():
        source = _integer(row.get("svtId"))
        instance = _integer(row.get("userSvtId"))
        if not source and not instance:
            continue  # Unassigned graph slot.
        card = cards.get(instance)
        sid = aliases.get(source)
        if (sid not in servants or not card or _integer(card["svtId"]) != source
                or (_integer(card.get("status")) or 0) & 4):
            skipped += 1
            continue
        if "grand" in servants[sid]:
            raise EditorError("box_login_invalid", "同一从者重复登记为冠位，请核对登录快照。")
        grand = {"grandGraphId": graph}
        for index in range(1, 4):
            target = row.get(f"equipTarget{index}")
            if target is not None:
                equip = _grand_equip(target, cards, owner)
                if equip:
                    grand[f"equip{index}"] = equip
        script = row.get("script")
        if isinstance(script, dict):
            value = script.get("equipTarget2SkillChange")
            change = int(value) if type(value) is bool else _integer(value)
            if change is not None and change >= 0:
                grand["grandBondEquipSkillChange"] = change > 0
        servants[sid]["grand"] = grand
    if skipped:
        notices.append(f"有 {skipped} 条冠位登记无法匹配唯一手持个体，已跳过。")


def project_login(raw, catalog, notices, *, summary=None, copies=None, partial_skills=None):
    if summary is None:
        summary = project_capture(raw, catalog)
        if GRAND_TABLES.keys() & raw["cache"]["replaced"].keys():
            # The CLI has no editor preview step to check owner IDs.
            from ..stat_import import validate_login
            validate_login(raw)
    if summary["region"] is None:
        raise ValueError("无法确认快照区服")
    replaced = raw["cache"]["replaced"]
    aliases = {number: s["id"] for s in catalog["servants"] for number in [s["id"], *s.get("aliases", [])]}
    held = {s["id"]: s for s in summary["servants"]}
    equip_ids = {e["id"] for e in summary["equips"]}
    unlock = {_integer(row["svtId"]): row["unlockNums"] for row in replaced.get("userSvtAppendPassiveSkill", [])}
    trained = {_integer(row["userSvtId"]): row for row in replaced.get("userSvtAppendPassiveSkillLv", [])}
    servants, equips = {}, {}
    for item in replaced["userSvt"]:
        source = _integer(item["svtId"])
        if source in equip_ids:
            stage = _integer(item.get("limitCount"))
            mlb = stage == 4 if stage in range(5) else None
            existing = equips.get(source)
            # Match by ID and MLB only. Never assume the highest-level copy will be selected.
            lv = _integer(item.get("lv"))
            missing = lv is None
            if missing:
                lv = 1
            if existing and existing["limitBreak"] is True and not mlb:
                continue
            if existing and existing["limitBreak"] == mlb:
                lv = min(lv, existing["lv"])
                missing = missing or bool(existing.get("uncertain"))
            equips[source] = {"lv": lv, "limitBreak": mlb, "uncertain": ["lv"] if missing else []}
            continue
        sid = aliases.get(source)
        if sid not in held or (_integer(item.get("status")) or 0) & 4:
            continue
        if held[sid]["copies"] != 1:
            if copies is not None:
                copies.setdefault(sid, []).append(servant_training(item, replaced, unlock, trained))
            continue
        servants[sid] = {**servant_training(item, replaced, unlock, trained),
                         **({"bondValue": held[sid]["bondValue"]} if "bondValue" in held[sid] else {}),
                         "bond_level": held[sid]["bond_level"], "bond_limit": held[sid]["bond_limit"]}
        if partial_skills is not None and "skillLvs" not in servants[sid]:
            skills = [_integer(item.get(f"skillLv{i}")) for i in range(1, 4)]
            if any(v is not None for v in skills):
                if any(v is not None and not 0 <= v <= 10 for v in skills):
                    raise ValueError("主动技能等级无效")
                partial_skills[str(sid)] = skills
    if len(held) != len(servants):
        notices.append(f"已排除 {len(held)-len(servants)} 个存在同名个体或无法映射的从者。")
    if "userSvtGrand" in replaced:
        _project_grands(replaced, servants, aliases, notices)
    result = {"region": summary["region"], "servants": servants, "equips": equips,
              "mysticCodes": {row["equipId"]: row["lv"] for row in replaced.get("userEquip", [])
                              if row.get("lv") is not None}}
    players = replaced.get("userGame")
    if isinstance(players, list) and len(players) == 1:
        cost = master_cost(players[0])
        if cost is not None:
            result["costMax"] = cost
    if "userClassBoardSquare" in replaced:
        boards = _snapshot_table(replaced, "userClassBoardSquare", "classBoardBaseId")
        result["classBoards"] = {
            str(key): {"enhancedSquares": row.get("classBoardSquareIds", []),
                       "unlockedSquares": row.get("classBoardUnlockSquareIds", [])}
            for key, row in boards.items()}
    # Some inputs have no personal totals. Never substitute follower statistics.
    if "userClassStatistics" in replaced:
        # CN login uses value. Chaldea's class board model calls the same count typeVal.
        result["classStatistics"] = [
            dict(classId=row.get("classId"), type=row.get("type"), typeVal=row.get("typeVal", row.get("value")))
            for row in replaced["userClassStatistics"]]
    return result
