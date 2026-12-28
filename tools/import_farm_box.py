"""Project a local Chaldea backup or toplogin file onto the farm BOX allowlist."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "agent"))

from battle_editor.capture_inventory import _integer
from battle_editor.farm.login import project_login
from battle_editor.catalog import build_initial_catalog
from battle_editor.farm.box import normalize_box, read_snapshot
from battle_editor.storage import BattleStorage, EditorError, encode_json, within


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


def _chaldea(user, catalog, levels, notices):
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
        if sid in servants:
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
        servants[sid] = svt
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
    notices.append("只读当前持有，未采用培养计划。请核对仓库、同名个体、实际等级和技能强化版本。")
    return {"region": user["region"], "servants": servants, "equips": equips,
            "mysticCodes": user.get("mysticCodes", {})}


def project_snapshot(raw, region, catalog, levels, user_index=None):
    notices = []
    if "users" in raw:
        users = raw["users"]
        if user_index is None:
            if len(users) != 1:
                raise ValueError("多账号备份需指定 --user-index")
            user_index = 0
        if type(user_index) is not int or not 0 <= user_index < len(users):
            raise ValueError("账号序号无效")
        raw = users[user_index]
    elif user_index is not None:
        raise ValueError("单账号文件不能使用 --user-index")
    if "cache" in raw:
        projected = project_login(raw, catalog, notices)
    elif "craftEssences" in raw:
        projected = _chaldea(raw, catalog, levels, notices)
    else:
        if "region" not in raw:
            raise ValueError("区服未知")
        projected = raw
    result = normalize_box(projected, region)
    return result, notices + result.pop("warnings")


def main(argv=None):
    parser = argparse.ArgumentParser(description="本地导入 Chaldea userdata.json、toplogin JSON 或手写 BOX。")
    parser.add_argument("source", type=Path)
    parser.add_argument("--project", default=ROOT, type=Path)
    parser.add_argument("--region", choices=("CN", "JP"), default="CN")
    parser.add_argument("--user-index", type=int, help="多账号备份中的数组序号，从 0 开始")
    parser.add_argument("--list", action="store_true", help="只列出备份中的账号序号、区服和记录数")
    parser.add_argument("--dry-run", action="store_true", help="只检查，不保存")
    parser.add_argument("--replace", action="store_true", help="明确覆盖已有 BOX")
    args = parser.parse_args(argv)
    try:
        source = read_snapshot(args.source)
        if args.list:
            for index, user in enumerate(source["users"]):
                region = user["region"].upper()
                if region not in ("CN", "JP", "TW", "NA", "KR"):
                    region = "?"
                print(index, region, len(user["servants"]))
            return
        root = args.project.resolve()
        levels = json.loads((ROOT / "agent/battle_editor/data/ai_team_planner.json").read_bytes())["servants"]
        box, warnings = project_snapshot(source, args.region, build_initial_catalog(ROOT), levels, args.user_index)
        print(args.region, "自有从者", len(box["servants"]), "礼装", len(box["equips"]), "御主礼装", len(box["mysticCodes"]))
        for warning in warnings:
            print(warning)
        if not args.dry_run:
            from battle_editor.box_accounts import require_capture_owner
            root = require_capture_owner(root, source)
            target = within(root / "config/Farm" / args.region / "box.json", root)
            if target == args.source.resolve():
                parser.error("源文件与输出路径相同。")
            target.parent.mkdir(parents=True, exist_ok=True)
            BattleStorage(root)._atomic(target, encode_json(box), create=not args.replace)
            print("已生成", target)
    except EditorError as exc:
        parser.error(exc.message)
    except (AttributeError, TypeError, ValueError, KeyError, IndexError, OSError):
        parser.error("无法导入，请检查快照格式、账号序号、区服及目录权限。多账号请先用 --list，再指定 --user-index。")


if __name__ == "__main__":
    main()
