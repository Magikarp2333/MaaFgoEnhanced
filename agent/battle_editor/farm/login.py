"""Shared, local projection of a decoded login response. Drops account and session data."""
from ..capture_inventory import _integer, project_capture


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


def project_login(raw, catalog, notices, *, summary=None, copies=None, partial_skills=None):
    if summary is None:
        summary = project_capture(raw, catalog)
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
    return {"region": summary["region"], "servants": servants, "equips": equips,
            "mysticCodes": {row["equipId"]: row["lv"] for row in replaced.get("userEquip", [])
                            if row.get("lv") is not None}}
