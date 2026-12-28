"""
副本敌人数据 & 周常任务数据更新工具

从 Atlas Academy API 下载国服 Free 副本的敌人信息和周常任务历史数据。
保存到 agent/mission_solver/ 目录，供周常任务求解器离线使用。

用法:
    python tools/update_quest_data.py
    python tools/update_quest_data.py --region JP
    python tools/update_quest_data.py --missions-only   # 仅更新周常任务
    python tools/update_quest_data.py --quests-only     # 仅更新副本数据
"""

import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile
import sys
import time
import argparse
import urllib.request
from typing import Optional

# 强制 stdout UTF-8
if __name__ == "__main__" and sys.stdout.encoding != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ATLAS_API = "https://api.atlasacademy.io"
CHALDEA_DATA_HOST = "https://data.chaldea.center"

_TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(_TOOLS_DIR, "..", "agent", "mission_solver")

# 主线 War ID 范围（国服）
# War 100-399: 主线章节 (特异点/Lostbelt)
# War 1003: 迦勒底之门（修炼场等日常本）
MAIN_STORY_WAR_RANGE = range(100, 500)
CHALDEA_GATE_WAR_ID = 1003
ORDEAL_CALL_WAR_ID = 311  # 异闻带的试炼

# Trait ID -> classId 映射（Chaldea 数据中的 traits 包含职阶信息）
_TRAIT_CLASS_MAP = {
    100: 1,   # Saber
    101: 3,   # Lancer
    102: 2,   # Archer
    103: 4,   # Rider
    104: 5,   # Caster
    105: 6,   # Assassin
    106: 7,   # Berserker
    107: 9,   # Ruler
    108: 8,   # Shielder
    109: 10,  # Avenger
    110: 11,  # AlterEgo
    111: 12,  # MoonCancer
    112: 13,  # Foreigner
    113: 14,  # Pretender
}


def fetch_json(url: str, timeout: int = 60, retries: int = 3) -> Optional[dict | list]:
    """下载 JSON，带重试"""
    req = urllib.request.Request(url, headers={"User-Agent": "MaaFgo/1.0"})

    for attempt in range(retries):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.load(resp)
        except Exception as e:
            if attempt < retries - 1:
                print(f"    重试 ({attempt + 1}/{retries}): {e}")
                time.sleep(2)
            else:
                print(f"    失败: {e}")
                return None


def _extract_class_id_from_traits(traits: list) -> int:
    """从 traits 中提取 classId"""
    for t in traits:
        tid = t.get("id", t) if isinstance(t, dict) else t
        if tid in _TRAIT_CLASS_MAP:
            return _TRAIT_CLASS_MAP[tid]
    return 0


def update_quest_enemies_from_chaldea(region: str = "CN"):
    """从 Chaldea 数据服务器下载 Free 副本的敌人数据"""
    print(f"\n[更新副本敌人数据 - Chaldea数据源] region={region}")

    # 1. 获取版本信息
    version_data = fetch_json(f"{CHALDEA_DATA_HOST}/version.json")
    if version_data is None:
        print("  [FAIL] 无法获取 Chaldea 版本信息")
        return

    files = version_data.get("files", {})
    quest_files = [v for k, v in files.items() if v.get("key") == "questPhases"]
    if not quest_files:
        print("  [FAIL] 未找到 questPhases 文件")
        return

    print(f"  发现 {len(quest_files)} 个 questPhases 文件")

    # 2. 下载所有 questPhases 文件
    all_quests = {}
    for qf in quest_files:
        filename = qf.get("filename")
        url = f"{CHALDEA_DATA_HOST}/{filename}"
        print(f"  下载 {filename}...", end=" ")
        data = fetch_json(url)
        if data is None:
            print("失败")
            continue
        print(f"{len(data)} 个 quest")

        for q in data:
            quest_id = q.get("id", 0)
            phase = q.get("phase", 1)
            key = quest_id * 100 + phase
            all_quests[key] = q

    print(f"  总计: {len(all_quests)} 个 quest phase")

    # 3. 筛选 Free 副本并提取敌人数据
    free_quests = {}
    for q in all_quests.values():
        if q.get("afterClear") != "repeatLast":
            continue
        if not q.get("stages"):
            continue

        quest_id = q["id"]
        enemies = []
        for stage in q.get("stages", []):
            for enemy in stage.get("enemies", []):
                traits = [t.get("id", t) if isinstance(t, dict) else t for t in enemy.get("traits", [])]
                enemy_info = {
                    "svtId": enemy.get("svt", {}).get("id", 0),
                    "classId": _extract_class_id_from_traits(traits),
                    "traits": traits,
                    "deck": "enemy",
                    "isServant": 1000 in traits,
                }
                enemies.append(enemy_info)

        # 获取副本名称（国服需要中文名）
        quest_name = q.get("name", str(quest_id))

        quest_entry = {
            "id": quest_id,
            "name": quest_name,
            "consume": q.get("consume", 0),
            "warId": q.get("warId", 0),
            "individuality": [
                t.get("id", t) if isinstance(t, dict) else t
                for t in q.get("individuality", [])
            ],
            "enemies": enemies,
        }
        free_quests[str(quest_id)] = quest_entry

    # 保存
    out_path = os.path.join(DATA_DIR, f"quest_enemies_{region}.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(free_quests, f, ensure_ascii=False, indent=2)
    print(f"\n  [OK] 副本敌人数据: {len(free_quests)} 个 Free 副本 -> {out_path}")


def update_quest_enemies(region: str = "CN"):
    """下载所有主线 Free 副本的敌人数据（Atlas Academy API）"""
    print(f"\n[更新副本敌人数据 - Atlas API] region={region}")

    # 1. 获取主线 War 列表
    all_quests = {}
    war_ids = list(MAIN_STORY_WAR_RANGE) + [CHALDEA_GATE_WAR_ID]

    for war_id in war_ids:
        print(f"  获取 War {war_id}...", end=" ")
        war_data = fetch_json(f"{ATLAS_API}/nice/{region}/war/{war_id}")
        if war_data is None:
            print("跳过")
            continue

        free_quests = []
        # 国服 War 数据: quests 在 spots 中
        quests_source = war_data.get("quests", [])
        if not quests_source:
            for spot in war_data.get("spots", []):
                quests_source.extend(spot.get("quests", []))

        for quest in quests_source:
            # 筛选 Free 副本: afterClear == "repeatLast" 且有多个 phase
            after_clear = quest.get("afterClear", "")
            if after_clear == "repeatLast" and quest.get("phases"):
                free_quests.append(quest)

        if not free_quests:
            print(f"无 Free 副本")
            continue

        print(f"{len(free_quests)} 个 Free 副本")

        # 2. 获取每个 Free 副本的敌人数据
        for quest in free_quests:
            quest_id = quest["id"]
            phase = quest["phases"][-1]  # 取最后一个 phase
            quest_name = quest.get("name", str(quest_id))

            print(f"    [{quest_id}] {quest_name} phase={phase}...", end=" ")

            phase_data = fetch_json(f"{ATLAS_API}/nice/{region}/quest/{quest_id}/{phase}")
            if phase_data is None:
                print("失败")
                continue

            # 提取敌人信息
            enemies = []
            for stage in phase_data.get("stages", []):
                for enemy in stage.get("enemies", []):
                    svt = enemy.get("svt", {})
                    enemy_info = {
                        "svtId": svt.get("id", 0),
                        "classId": svt.get("className", 0),
                        "traits": [t.get("id", t) if isinstance(t, dict) else t for t in enemy.get("traits", [])],
                        "deck": enemy.get("deck", "enemy"),
                        "isServant": any(
                            (t.get("id", t) if isinstance(t, dict) else t) == 1000
                            for t in enemy.get("traits", [])
                        ),
                    }
                    # classId 可能是字符串（如 "saber"），转成数字
                    class_name = svt.get("className", "")
                    class_id = svt.get("classId", 0)
                    if isinstance(class_id, int) and class_id > 0:
                        enemy_info["classId"] = class_id
                    elif isinstance(class_name, str):
                        enemy_info["classId"] = _class_name_to_id(class_name)

                    enemies.append(enemy_info)

            quest_entry = {
                "id": quest_id,
                "name": quest_name,
                "consume": phase_data.get("consume", quest.get("consume", 0)),
                "warId": war_id,
                "individuality": [
                    t.get("id", t) if isinstance(t, dict) else t
                    for t in phase_data.get("individuality", [])
                ],
                "enemies": enemies,
            }
            all_quests[str(quest_id)] = quest_entry
            print(f"{len(enemies)} 个敌人")

            time.sleep(0.3)  # 控制请求频率

    # 保存
    out_path = os.path.join(DATA_DIR, f"quest_enemies_{region}.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(all_quests, f, ensure_ascii=False, indent=2)
    print(f"\n  [OK] 副本敌人数据: {len(all_quests)} 个副本 -> {out_path}")


def _save(name, value):
    path = Path(DATA_DIR) / name
    with NamedTemporaryFile("w", dir=path.parent, encoding="utf8", delete=False) as fp:
        # One record per line keeps subsequent weekly updates local to their dates.
        fp.write("[\n")
        fp.write(",\n".join(json.dumps(row, ensure_ascii=False, separators=(",", ":")) for row in value))
        fp.write("\n]\n")
    Path(fp.name).replace(path)


def _mission(em):
    clears = [c for c in em["conds"] if c["missionProgressType"] == "clear"]
    if len(clears) != 1:
        raise ValueError("无法拆分周常完成条件")
    c = clears[0]
    if c["condType"] == "eventMissionClear":
        return None  # 完成其余任务后自动完成
    result = {"id": em["id"], "description": c.get("conditionMessage") or em["name"],
              "count": c["targetNum"], "conds": []}
    # The outer target is a progress counter. The nested targets are traits,
    # classes or items, and are not keys in userEventMissionConditionDetail.
    counters = c.get("targetIds") or []
    if (c["condType"] == "missionConditionDetail" and len(counters) == 1
            and type(counters[0]) is int and counters[0] > 0):
        result["detailId"] = counters[0]
    parts = c.get("details", [])
    if c["condType"] != "missionConditionDetail" or len(parts) != 1:
        return result
    detail = parts[0]
    kind = detail["missionCondType"]
    ids = detail["targetIds"]
    if any(detail.get(k) for k in ("addTargetIds", "targetEventIds", "targetQuestIndividualities")):
        return result
    # Only conditions determined by fixed enemy lists or by clearing a Free Quest.
    field = {1: "enemy", 2: "trait", 6: "enemy", 10: "quest", 13: "trait",
             14: "enemyClass", 15: "servantClass", 16: "enemyNotServantClass"}.get(kind)
    if kind in (24, 31) and ids == [0]:
        field = "anyQuest"
    if field and ids:
        result["conds"] = [{"type": field, "targetIds": ids, "useAnd": kind == 13}]
    return result


def weekly_schedule(data, region):
    zone = timezone(timedelta(hours={"CN": 8, "JP": 9, "NA": -7}[region]))
    def day(ts):
        return datetime.fromtimestamp(ts, zone).date().isoformat()

    rows = []
    for mm in data:
        if not 100000 <= mm["id"] < 200000 or not 0 < mm["startedAt"] < mm["endedAt"]:
            continue
        tasks = [task for raw in mm["missions"] if (task := _mission(raw))]
        if tasks:
            rows.append(dict(id=mm["id"], startedAt=day(mm["startedAt"]),
                             endedAt=day(mm["endedAt"]), missions=tasks))
    if not rows:
        raise ValueError("未取得周常排期，保留已有数据")
    return sorted(rows, key=lambda row: row["startedAt"])


def free_index(wars, region):
    enemies = json.loads((Path(DATA_DIR) / f"quest_enemies_{region}.json").read_text("utf8"))
    rows = []
    for war in wars:
        for spot in war.get("spots", []):
            for quest in spot.get("quests", []):
                key = str(quest["id"])
                if key not in enemies or quest["type"] != "free" or quest["afterClear"] != "repeatLast":
                    continue
                if (quest["consume"] != enemies[key]["consume"] or war["id"] != enemies[key]["warId"]
                        or not quest["phases"] or not quest["consume"]):
                    continue
                rows.append(dict(id=quest["id"], name=quest["name"], phase=max(quest["phases"]),
                                 war=war["name"], warId=war["id"], ap=quest["consume"],
                                 openedAt=quest["openedAt"], closedAt=quest["closedAt"]))
    if not rows or len({row["id"] for row in rows}) != len(rows):
        raise ValueError("Free 副本索引为空或重复")
    return sorted(rows, key=lambda row: row["id"])


def update_master_missions(region: str = "CN"):
    data = fetch_json(f"{ATLAS_API}/export/{region}/nice_master_mission.json")
    if not data:
        raise RuntimeError("周常排期下载失败，未更改文件")
    rows = weekly_schedule(data, region)
    if region == "CN":
        wars = fetch_json(f"{ATLAS_API}/export/CN/nice_war.json")
        if not wars:
            raise RuntimeError("国服关卡资料下载失败，未更改文件")
        index = free_index(wars, region)
        _save("free_index_CN.json", index)
    _save(f"master_missions_{region}.json", rows)
    print(f"  [OK] {region} 周常排期至 {rows[-1]['endedAt']}")


# SvtClass name -> id 映射
_CLASS_NAME_MAP = {
    "saber": 1, "archer": 2, "lancer": 3, "rider": 4,
    "caster": 5, "assassin": 6, "berserker": 7,
    "shielder": 8, "ruler": 9, "avenger": 10,
    "alterEgo": 11, "moonCancer": 12, "foreigner": 13,
    "pretender": 14, "beast": 15,
}


def _class_name_to_id(name: str) -> int:
    return _CLASS_NAME_MAP.get(name, 0)


def main():
    parser = argparse.ArgumentParser(description="更新副本敌人数据和周常任务数据")
    parser.add_argument("--region", default="CN", choices=["CN", "JP", "NA"], help="服务器区域（默认 CN）")
    parser.add_argument("--quests-only", action="store_true", help="仅更新副本数据")
    parser.add_argument("--missions-only", action="store_true", help="仅更新周常任务")
    parser.add_argument("--source", default="auto", choices=["auto", "atlas", "chaldea"],
                        help="副本数据来源: auto=自动选择, atlas=Atlas Academy API, chaldea=Chaldea数据服务器")
    args = parser.parse_args()

    os.makedirs(DATA_DIR, exist_ok=True)
    region = args.region.upper()

    if args.missions_only:
        update_master_missions(region)
    elif args.quests_only:
        if args.source == "chaldea":
            update_quest_enemies_from_chaldea(region)
        elif args.source == "atlas":
            update_quest_enemies(region)
        else:
            # auto: 国服默认用 Chaldea，其他用 Atlas
            if region == "CN":
                update_quest_enemies_from_chaldea(region)
            else:
                update_quest_enemies(region)
    else:
        if args.source == "chaldea":
            update_quest_enemies_from_chaldea(region)
        elif args.source == "atlas":
            update_quest_enemies(region)
        else:
            if region == "CN":
                update_quest_enemies_from_chaldea(region)
            else:
                update_quest_enemies(region)
        update_master_missions(region)

    print("\n[完成]")


if __name__ == "__main__":
    main()
