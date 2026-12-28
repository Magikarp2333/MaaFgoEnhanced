"""Read-only coverage of CN login exports. Print aggregates only, in input order.

Run python -B tools/audit_capture_coverage.py [--json] FILE [FILE ...].
No account is opened or bound. OCR estimates assume a new full import,
unrestricted automatic selection and no actions since the capture.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

if __name__ == "__main__":
    sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "agent"), str(ROOT / "agent/chaldea")]
from battle_editor import box_scan, stat_import, weekly_progress
from battle_editor.capture_inventory import MAX_CAPTURE_BYTES, _integer, load_capture, project_capture
from battle_editor.farm import repair
from battle_editor.farm.box import normalize_box
from battle_editor.farm.login import project_login
from battle_editor.stat_fields import MISSION_TABLES
from battle_editor.storage import EditorError
from core.accounts import normalize_code
from mission_solver.data_loader import weekly_entry
from servant_aliases import selectable_servants

SERVANTS = {
    "lv": "等级", "limitCount": "灵基再临", "tdLv": "宝具", "skillLvs": "三项主动技能",
    "appendLvs": "追加技能", "atkFou": "攻击芙芙", "hpFou": "生命芙芙",
    "bond_level": "羁绊等级", "bond_limit": "羁绊上限", "bondValue": "羁绊点数",
}
EQUIPS = {"lv": "等级", "limitBreak": "满破状态"}
FRESHNESS = {"unknown": "无服务器时间", "future": "时间异常", "other_week": "已跨周",
             "same_week": "同周往日", "same_day": "国服当日", "no_schedule": "缺少排期"}
PAGES = {
    "levels": "从者等级与再临", "np_list": "宝具", "atkFou": "攻击芙芙", "hpFou": "生命芙芙",
    "skills": "主动技能", "append": "追加技能", "details": "羁绊详情", "equips": "礼装", "mystic": "御主礼装",
}


def catalog():
    """Use only public identity tables. The editor's catalog also reads the active inventory."""
    def read(name):
        return json.loads((ROOT / "agent" / name).read_bytes())

    source = read("battle_editor/data/catalog.json")
    servants = selectable_servants(read("custom/servant_list.json")["servants"])
    equips = {int(row["id"]) for row in source["equips"] + read("custom/equip_list.json")["equips"]}
    for region in ("CN", "JP"):
        path = f"utils/Chaldea/equip_names_{region}.json"
        if (ROOT / "agent" / path).is_file():
            equips.update(int(k) for k in read(path) if k.isdecimal())
    return {
        "servants": [dict(id=int(row["id"]), aliases=[int(x) for x in row.get("aliases", [])]) for row in servants],
        "equips": [dict(id=i) for i in equips],
        "mysticCodes": source["mysticCodes"],
    }


def _fields(rows, keys):
    return {k: sum(row.get(k) is not None and k not in row["uncertain"] for row in rows) for k in keys}


def _weekly(tables, captured_at, now):
    stamp = weekly_progress._stamp(captured_at)
    today = now.astimezone(weekly_progress.CN).date()
    day = stamp.astimezone(weekly_progress.CN).date() if stamp else None
    current = weekly_entry("CN", today)[1]
    captured = weekly_entry("CN", day)[1] if day else None
    counters = weekly_progress.project_week(tables, captured_at)
    available = counters["remaining"] if counters else {}
    usable = 0
    if not stamp:
        freshness = "unknown"
    elif stamp > now:
        freshness = "future"
    elif not captured or not current:
        freshness = "no_schedule"
    elif captured["id"] != current["id"]:
        freshness = "other_week"
    elif day != today:
        freshness = "same_week"
        # The runner rechecks unfinished goals on a different CN day.
        usable = sum(v == 0 for v in available.values())
    else:
        freshness = "same_day"
        usable = len(available)
    total = len(current["missions"]) if current else None
    return {
        "tables": {name: name in tables for name in MISSION_TABLES},
        "freshness": freshness,
        "atCapture": {"known": len(available), "total": len(captured["missions"]) if captured else None},
        "atLaunch": {"known": usable, "total": total, "ocr": total-usable if current else None},
    }


def audit_capture(raw: bytes, lookup: dict, *, now=None):
    """Audit one in-memory capture. Only counters and predefined field names leave this function."""
    now = now or datetime.now(timezone.utc)
    try:
        doc = load_capture(raw)
        summary = project_capture(doc, lookup, detailed_bond=True, allow_missing_bond=True)
        stat_import.validate_login(doc)
        tables = doc["cache"]["replaced"]
        if summary["region"] != "CN" or not normalize_code(tables["userGame"][0].get("friendCode")):
            return {"ok": False, "error": "无法确认国服登录归属"}
        partial, copies = {}, {}
        projected = project_login(doc, lookup, [], summary=summary, copies=copies, partial_skills=partial)
        registered = {item["id"] for item in lookup["mysticCodes"]}
        projected["mysticCodes"] = {str(_integer(k)): v for k, v in projected["mysticCodes"].items()
                                    if _integer(k) in registered}
        box = normalize_box(projected, allow_empty=True)
        if not all(box_scan.valid("servants", k, v)
                   for group in copies.values() for card in group for k, v in card.items()):
            return {"ok": False, "error": "同名个体记录无效"}
        quests = stat_import._counts(tables, "userQuest", "questId", "clearNum")
        counts = {kind: {str(r["id"]): r["copies"] for r in summary[kind]} for kind in ("servants", "equips")}
        pages = repair.targets(box, counts, {})
        skills = sum(v is not None for slots in partial.values() for v in slots)
        fields = _fields(box["servants"].values(), SERVANTS)
        single = len(box["servants"])
        return {
            "ok": True, "hasServerTime": summary["captured_at"] is not None,
            "servants": {"total": single, "duplicateGroups": len(counts["servants"])-single, "known": fields,
                         "skillSlots": {"known": 3*fields["skillLvs"]+skills, "total": 3*single}},
            "equips": {"total": len(box["equips"]), "duplicateGroups": sum(v > 1 for v in counts["equips"].values()),
                       "known": _fields(box["equips"].values(), EQUIPS)},
            "mysticCodes": {"known": len(box["mysticCodes"]), "total": len(tables.get("userEquip", [])),
                            "present": "userEquip" in tables},
            "userQuest": {"present": quests is not None, "known": len(quests or {}), "total": len(tables.get("userQuest", []))},
            "weekly": _weekly(tables, summary["captured_at"], now),
            "boxOCR": {"skip": [key for key in PAGES if key not in pages],
                       "review": {key: len(rows) for key, rows in pages.items()}},
        }
    except (EditorError, ValueError, TypeError, AttributeError, KeyError, IndexError,
            OverflowError, RecursionError, OSError):
        # Untrusted parser errors may contain player data. Never print exception text.
        return {"ok": False, "error": "无法核验，请检查完整国服登录文件、账号一致性及字段格式"}


def _file(path, lookup):
    try:
        file = Path(path)
        if not file.is_file():
            raise OSError
        with file.open("rb") as source:
            return audit_capture(source.read(MAX_CAPTURE_BYTES + 1), lookup)
    except (OSError, ValueError):
        return {"ok": False, "error": "无法读取本地文件"}


def _human(index, result):
    def ratio(n, total):
        return f"{n}/{total} ({n/total:.1%})" if total else "无分母"
    print(f"样本 {index}")
    if not result["ok"]:
        print(result["error"])
        return
    for kind, title, labels in (("servants", "唯一手持从者", SERVANTS), ("equips", "手持概念礼装种类", EQUIPS)):
        row = result[kind]
        print(f"{title} {row['total']}，同名多张 {row['duplicateGroups']} 组")
        for name, count in row["known"].items():
            print(f"  {labels[name]}  {ratio(count, row['total'])}")
    slots = result["servants"]["skillSlots"]
    print("主动技能按槽位", ratio(slots["known"], slots["total"]))
    for kind, title in (("mysticCodes", "御主礼装等级"), ("userQuest", "通关次数字段")):
        row = result[kind]
        print(title, ratio(row["known"], row["total"]) if row["present"] else "缺表")
    week = result["weekly"]
    print("周常快照时效", FRESHNESS[week["freshness"]])
    for key, label in (("atCapture", "快照当周"), ("atLaunch", "当前周常预计可用")):
        row = week[key]
        print(label, ratio(row["known"], row["total"]))
    print("当前周常待复核项数", week["atLaunch"]["ocr"] if week["atLaunch"]["total"] else "无排期")
    print("预计可跳过的 BOX 页面", "、".join(PAGES[k] for k in result["boxOCR"]["skip"]) or "无")
    print("待补读页面及目标数", "、".join(f"{PAGES[k]} × {n}" for k, n in result["boxOCR"]["review"].items()) or "无")
    if not result["hasServerTime"]:
        print("缺少服务器时间，不能完整导入。")
    print("按首次完整导入且快照后未出击估算。满绊和重复个体不参与补读，羁绊点数缺失时保持未知。")
    print("账号、实际编队和战后结果仍需现场核验。")


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        super().error("请提供一个或多个本地登录文件，可加 --json 输出匿名统计")


def main(argv=None):
    parser = _Parser(prog="audit_capture_coverage.py", description="只读核验国服登录快照的字段覆盖与 OCR 缺项")
    parser.add_argument("files", nargs="+", metavar="FILE")
    parser.add_argument("--json", action="store_true", help="输出匿名汇总数组，顺序与文件参数一致")
    args = parser.parse_args(argv)
    try:
        lookup = catalog()
    except (OSError, ValueError, TypeError, KeyError):
        print("项目公开图鉴不可用", file=sys.stderr)
        return 2
    results = [_file(path, lookup) for path in args.files]
    if args.json:
        print(json.dumps(results, ensure_ascii=False))
    else:
        for i, result in enumerate(results, 1):
            _human(i, result)
    return 0 if all(item["ok"] for item in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
