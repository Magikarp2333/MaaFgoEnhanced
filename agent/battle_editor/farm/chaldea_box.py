"""Only current, owned Chaldea rows are eligible for the battle BOX."""
from ..capture_inventory import _integer


def _fou(cur, kind):
    for suffix, base, multiplier, maximum in (("5", 2000, 100, 10), ("", 1000, 20, 50), ("3", 0, 50, 20)):
        raw = cur.get("fou" + kind + suffix)
        if raw is None:
            continue
        n = _integer(raw)
        if n is None or not 0 <= n <= maximum:
            raise ValueError("芙芙数量无效")
        if n:
            return base + multiplier * n
        if suffix == "3" and n == 0:
            return 0
    return None


def _level_floor(sid, lv_max, cur):
    # The planner's grail and ascension counters describe caps, not current level.
    stage = _integer(cur.get("ascension"))
    if sid != 800100 and lv_max in (60, 65, 70, 80, 90) and stage in (1, 2, 3, 4):
        if stage == 4 and (_integer(cur.get("grail")) or 0) > 0:
            return lv_max
        return lv_max - 10 * (5 - stage)
    return 1


def project_chaldea(user, catalog, levels, notices, *, copies=None):
    by_no = {s["collectionNo"]: s["id"] for s in catalog["servants"]}
    low_rarity = {s["id"] for s in catalog["servants"] if s.get("rarity") in (0, 1, 2, 3)}
    equip_by_no = {e["collectionNo"]: e["id"] for e in catalog["equips"]}
    duplicate_map = user.get("dupServantMapping", {})
    # Chaldea stores planning defaults in cur, including auto-filled NP5 for
    # low rarity servants and 20 ordinary Fous. Never retain account metadata.
    imported = bool(user.get("lastImportId"))
    ambiguous_np = ambiguous_fou = 0
    servants, equips = {}, {}
    duplicates = set()
    omitted = 0
    for key, status in user["servants"].items():
        current = status["cur"]
        if current.get("favorite") is not True:
            continue
        sid = by_no.get(_integer(duplicate_map.get(key, key)))
        if not sid:
            omitted += 1
            continue
        identity = sid
        if copies is not None and key in duplicate_map:
            identity = copies[key]
        if identity in servants:
            duplicates.add(sid)
            continue
        svt = {"lv": current.get("lv", status.get("lv")), "tdLv": current.get("npLv"),
               "skillLvs": current.get("skills"), "appendLvs": current.get("appendSkills"),
               "limitCount": current.get("ascension"), "atkFou": _fou(current, "Atk"),
               "hpFou": _fou(current, "Hp"), "bond_level": status.get("bond"),
               "bond_limit": current.get("bondLimit"), "bondValue": status.get("bondValue")}
        # Chaldea planning rows default even locked skills to Lv.1. Omit the
        # slots until the corresponding ascension is reached.
        if isinstance(svt["skillLvs"], list):
            stage = _integer(svt["limitCount"]) or 0
            if len(svt["skillLvs"]) != 3:
                raise ValueError("技能数无效")
            svt["skillLvs"] = [lv if stage >= unlock else 0
                               for lv, unlock in zip(svt["skillLvs"], (0, 1, 3))]
        if svt["lv"] is None:
            svt["lv"] = _level_floor(sid, levels.get(str(sid), {}).get("lvMax"), current)
            svt["uncertain"] = ["lv"]
        if not imported:
            if svt["atkFou"] == svt["hpFou"] == 1000:
                ambiguous_fou += 1
                svt["atkFou"] = svt["hpFou"] = None
            if sid in low_rarity and _integer(svt["tdLv"]) == 5:
                ambiguous_np += 1
                svt["tdLv"] = None
        servants[identity] = svt
    for sid in duplicates:
        del servants[sid]
    for key, row in user.get("craftEssences", {}).items():
        if _integer(row.get("status")) != 2:
            continue
        eid = equip_by_no.get(_integer(key))
        if not eid:
            omitted += 1
            continue
        stage = _integer(row.get("limitCount"))
        equips[eid] = {"lv": row.get("lv"), "limitBreak": stage == 4 if stage in range(5) else None}
    if duplicates or omitted:
        notices.append(f"排除 {len(duplicates)} 个重复从者及 {omitted} 条无法映射的图鉴记录。")
    if ambiguous_np or ambiguous_fou:
        notices.append(f"手动规划档无法区分默认值。双芙芙 1000 有 {ambiguous_fou} 条按 0，"
                       f"低星五宝有 {ambiguous_np} 条按一宝，核实后可用 overrides.json 补回。")
    if imported:
        notices.append("该规划档有导入历史，保留 cur 明示的宝具和芙芙数值。请核对与默认值相同的条目。")
    notices.append("战斗 BOX 仅采用当前持有值。请核对仓库、同名个体、实际等级和技能强化版本。")
    return {"region": user["region"], "servants": servants, "equips": equips,
            "mysticCodes": user.get("mysticCodes", {})}
