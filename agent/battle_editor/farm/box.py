"""Local, allowlisted roster for the farm solver. No device or remote calls."""
from __future__ import annotations

from collections import Counter
from pathlib import Path

from ..ai_team.training import list_training
from ..bond_optimizer import read_inventory
from ..capture_inventory import MAX_CAPTURE_BYTES, _integer, _load_capture_json
from ..storage import EditorError, within


def _check(test, message):
    if not test:
        raise EditorError("farm_box", message, 422)


def _number(value, label, low=1, high=2_147_483_647):
    n = _integer(value)
    _check(n is not None and low <= n <= high, f"BOX 的 {label} 应为 {low}～{high} 的整数。")
    return n


def _region(region):
    _check(isinstance(region, str) and region.upper() in ("CN", "JP"), "BOX 只支持 CN 或 JP。")
    return region.upper()


def _array(row, key, size, low, high):
    values = row.get(key)
    if values is None:
        return [low] * size
    _check(isinstance(values, list) and len(values) == size, f"BOX 的 {key} 需提供 {size} 项。")
    return [_number(v, key, low, high) for v in values]


def _missing(row, keys):
    uncertain = row.get("uncertain", [])
    _check(isinstance(uncertain, list) and all(k in keys for k in uncertain),
           "BOX 的 uncertain 字段无效。")
    return set(uncertain) | {k for k in keys if row.get(k) is None}


def _equip(row):
    _check(isinstance(row, dict), "礼装应为对象。")
    missing = _missing(row, ("lv", "limitBreak"))
    mlb = row.get("limitBreak")
    _check(mlb is None or type(mlb) is bool, "礼装满破标记应为布尔值。")
    return {"id": _number(row.get("id"), "礼装 ID"),
            "lv": _number(row["lv"] if row.get("lv") is not None else 1, "礼装等级", 1, 100),
            "limitBreak": mlb is True, "uncertain": sorted(missing)}


def _grand(row):
    _check(isinstance(row, dict), "冠位登记应为对象。")
    result = {"grandGraphId": _number(row.get("grandGraphId"), "冠位槽 ID", 10001, 10011)}
    for key in ("equip1", "equip2", "equip3"):
        if row.get(key) is not None:
            result[key] = _equip(row[key])
    if "grandBondEquipSkillChange" in row:
        change = row["grandBondEquipSkillChange"]
        _check(type(change) is bool, "冠位羁绊礼装效果切换标记应为布尔值。")
        result["grandBondEquipSkillChange"] = change
    return result


def _class_boards(raw):
    _check(isinstance(raw, dict) and len(raw) <= 1000, "职阶刻痕应按刻痕盘 ID 登记。")
    boards = {}
    for key, row in raw.items():
        board = str(_number(key, "刻痕盘 ID"))
        _check(isinstance(row, dict) and board not in boards, "职阶刻痕记录无效或重复。")
        boards[board] = {}
        for field in ("enhancedSquares", "unlockedSquares"):
            squares = row.get(field, [])
            _check(isinstance(squares, list) and len(squares) <= 10000, "刻痕节点应为编号数组。")
            boards[board][field] = sorted({_number(square, "刻痕节点 ID") for square in squares})
    return boards


def _class_statistics(raw):
    _check(isinstance(raw, list) and len(raw) <= 10000, "职阶统计应为数组。")
    values = {}
    for row in raw:
        _check(isinstance(row, dict), "职阶统计条目应为对象。")
        key = (_number(row.get("classId"), "职阶 ID"), _number(row.get("type"), "职阶统计类型", 1, 5))
        _check(key not in values, "同一职阶的统计类型重复。")
        values[key] = _number(row.get("typeVal"), "职阶统计值", 0)
    return [{"classId": cid, "type": kind, "typeVal": values[cid, kind]} for cid, kind in sorted(values)]


def _member(row, *, support=False):
    _check(isinstance(row, dict), "从者应为对象。")
    limits = {"lv": (1, 120), "tdLv": (1, 5), "limitCount": (0, 4), "atkFou": (0, 3000), "hpFou": (0, 3000)}
    missing = _missing(row, (*limits, "skillLvs", "appendLvs"))
    result = {"svtId": _number(row.get("svtId"), "从者 ID")}
    for key, (low, high) in limits.items():
        result[key] = _number(low if row.get(key) is None else row[key], key, low, high)
    result["skillLvs"] = _array(row, "skillLvs", 3, 0, 10)
    result["appendLvs"] = _array(row, "appendLvs", 5, 0, 10)
    if row.get("skillIds") is not None:
        result["skillIds"] = _array(row, "skillIds", 3, 0, 2_147_483_647)
    if row.get("tdId") is not None:
        result["tdId"] = _number(row["tdId"], "tdId")
    for key, low, high in (("bond_level", 0, 20), ("bond_limit", 1, 20), ("bondValue", 0, 1_000_000_000),
                           ("remaining", 0, 1_000_000_000), ("to15", 0, 1_000_000_000)):
        if row.get(key) is not None:
            result[key] = _number(row[key], key, low, high)
    _check(result.get("bond_level", 0) <= result.get("bond_limit", 20), "羁绊等级超过了上限。")
    _check(result.get("to15", 0) <= result.get("remaining", 1_000_000_000),
           "距 15 绊的点数不能超过距当前上限的点数。")
    if support and row.get("equip1") is not None:
        result["equip1"] = _equip(row["equip1"])
    if row.get("grand") is not None:
        result["grand"] = _grand(row["grand"])
    result["uncertain"] = sorted(missing)
    return result


def _indexed(raw, key):
    _check(isinstance(raw, (list, dict)) and len(raw) <= 10000, "BOX 名单应为数组或按游戏 ID 索引的表。")
    rows = raw.items() if isinstance(raw, dict) else ((None, row) for row in raw)
    result = {}
    for outer, row in rows:
        _check(isinstance(row, dict), "BOX 名单条目应为对象。")
        identity = _number(row.get(key, outer), key)
        _check(outer is None or _number(outer, key) == identity, f"BOX 的 {key} 与外层编号不符。")
        _check(identity not in result, f"BOX 的 {key} {identity} 重复，请核实游戏中能唯一选中对应个体。")
        result[identity] = {**row, key: identity}
    return result


def normalize_box(raw, region="CN", *, allow_empty=False):
    """Validate the farm format. Only approved game fields survive the conversion."""
    region = _region(region)
    _check(isinstance(raw, dict) and _region(raw.get("region", region)) == region, "BOX 区服与当前实例不符。")
    own = _indexed(raw.get("servants"), "svtId")
    _check(own or allow_empty, "没有可用的自有从者，请先导入对应账号的 BOX。")
    equips = _indexed(raw.get("equips", []), "id")
    supports = raw.get("supports", [])
    _check(isinstance(supports, list) and len(supports) <= 1000, "BOX 的 supports 应为助战数组。")
    codes = raw.get("mysticCodes", {})
    _check(isinstance(codes, dict), "mysticCodes 应为御主礼装 ID 到等级的映射。")
    result = {"region": region,
              "servants": {key: _member(value) for key, value in own.items()},
              "equips": {key: _equip(value) for key, value in equips.items()},
              "mysticCodes": {_number(key, "御主礼装 ID"): _number(lv, "御主礼装等级", 1, 10)
                              for key, lv in codes.items()},
              "supports": [_member(row, support=True) for row in supports],
              "warnings": []}
    _check(len(result["mysticCodes"]) == len(codes), "御主礼装 ID 重复。")
    cost = _integer(raw.get("costMax"))
    if cost is not None and 1 <= cost <= 300:
        result["costMax"] = cost
    if "classBoards" in raw:
        result["classBoards"] = _class_boards(raw["classBoards"])
    if "classStatistics" in raw:
        result["classStatistics"] = _class_statistics(raw["classStatistics"])
    registered = [s["grand"]["grandGraphId"] for s in result["servants"].values() if "grand" in s]
    _check(len(registered) == len(set(registered)), "同一冠位槽不能登记多位自有从者。")
    presets = [s["grand"][key] for s in [*result["servants"].values(), *result["supports"]]
               for key in ("equip1", "equip2", "equip3") if key in s.get("grand", {})]
    for label, rows in (("自有从者", result["servants"].values()), ("礼装", result["equips"].values()),
                        ("助战", result["supports"]), ("助战礼装", [s["equip1"] for s in result["supports"] if "equip1" in s]),
                        ("冠位预设礼装", presets)):
        counts = Counter(key for row in rows for key in row["uncertain"])
        if counts:
            fields = "、".join(f"{k} × {n}" for k, n in sorted(counts.items()))
            result["warnings"].append(f"{label}有未确认字段，按保守值试算，请核对 {fields}。")
    if not codes:
        result["warnings"].append("未登记御主礼装，请在本账号 overrides.json 中配置 mysticCodes。")
    return result


def _captured_rows(details, kind, status, rows):
    # The standalone inventory scanner may replace player_*.json without
    # seeing duplicate copies. Never promote scanned or storage-only IDs.
    roster = details["roster"]
    _check(isinstance(roster, dict) and isinstance(roster.get(kind), dict), "登录快照持有清单无效。")
    if status.get("source") == "capture":
        _check(status.get("capturedAt") == details["capturedAt"], "登录快照与库存时间不一致，请重新导入完整快照。")
        return rows
    held = {}
    for key, copies in roster[kind].items():
        identity = _number(key, "持有编号")
        count = _number(copies, "持有张数")
        prior = rows.get(identity, {})
        held[identity] = {**prior, "copies": max(count, _number(prior.get("copies", 1), "持有张数"))}
    return held


def _legacy_caps(root, details, status, snapshot):
    """Old full imports kept the shared cap exclusively in player_servants.json."""
    if (status.get("source") != "capture" or status.get("capturedAt") != details["capturedAt"]
            or not snapshot.get("lastScan")):
        return
    raw = read_snapshot(within(root / "config/Inventory/player_servants.json", root))
    if raw.get("captured_at") != details["capturedAt"]:
        return
    for item in raw["servants"]:
        cap = item.get("bond_limit")
        if type(cap) is not int or not cap or item.get("bond_level") != cap:
            continue
        row = snapshot["servants"].get(str(item["id"]))
        if row and row.get("bond_level", 0) <= cap and row.get("bond_limit", 0) <= cap:
            row.update(bond_level=cap, bond_limit=cap)
            if "bondValue" in item:
                row["bondValue"] = item["bondValue"]


def _inventory_box(root, region, snapshot, details):
    tables = read_inventory(root)
    status, own = tables["servants"]
    ce_status, ces = tables["equips"]
    _check(status["available"], "请先导入 BOX，或在当前工程完成从者库存扫描。")
    for info in (status, ce_status):
        _check(info.get("region", region) == region, "库存来源的区服与当前实例不符。")
    training = {r["svtId"]: r for r in list_training(root)}
    if details and "roster" in details:
        own = _captured_rows(details, "servants", status, own)
        ces = _captured_rows(details, "equips", ce_status, ces)
        warnings = ["按本账号完整登录快照确认持有与练度，扫描结果仅补充缺项。"]
    else:
        warnings = ["使用本工程库存及已登记练度，请核对账号、当前等级、灵基和强化版本。"]
        if details:
            _legacy_caps(root, details, status, snapshot)
    if not ce_status["available"] and not ces:
        warnings.append("礼装库不可用，仅尝试无需自有战斗礼装的队伍。")
    servants = {}
    for sid, row in own.items():
        if _number(row.get("copies", 1), "从者张数") > 1:
            warnings.append(f"从者 {sid} 存在同名个体，已排除。")
            continue
        declared = training.get(sid, {})
        servants[sid] = {"lv": row.get("level"), "tdLv": declared.get("np"), "skillLvs": declared.get("skills"),
                         "bond_level": row.get("bond_level"), "bond_limit": row.get("bond_limit"),
                         "bondValue": row.get("bondValue")}
    equips = {eid: {"lv": r.get("level"), "limitBreak": r.get("limit_break") if r.get("limit_break_known") else None}
              for eid, r in ces.items()}
    for eid, row in ces.items():
        if details and _number(row.get("copies", 1), "礼装张数") > 1:
            # The imported level is the minimum across matching copies. OCR
            # cannot prove which one it saw, even if the portrait is unique.
            seen = snapshot["equips"].get(str(eid), {})
            for key in ("lv", "limitBreak"):
                origin = seen.get("_observed", {}).get(key)
                if not (isinstance(origin, list) and origin and origin[0] == "login"):
                    seen.pop(key, None)
                    if ce_status.get("source") != "capture":
                        equips[eid].pop(key, None)
    raw = {"region": region, "servants": servants, "equips": equips}
    if details and "roster" in details:
        grands = details.get("grands", {})
        _check(isinstance(grands, dict), "登录快照中的冠位登记无效。")
        for sid, member in servants.items():
            if str(sid) in grands:
                member["grand"] = grands[str(sid)]
        for field in ("classBoards", "classStatistics"):
            if field in details:
                raw[field] = details[field]
    return raw, warnings


def _apply_overrides(raw, patch, region):
    from ..box_scan import discard_stale_points
    replace = ("supports", "classBoards", "classStatistics")
    _check(isinstance(patch, dict) and _region(patch.get("region", region)) == region and
           not patch.keys() - {"region", "mysticCodes", "servants", "equips", *replace}, "覆盖文件区服或字段不符。")
    result = dict(raw)
    for field, key in (("servants", "svtId"), ("equips", "id")):
        if field not in patch:
            continue
        base = _indexed(raw.get(field, []), key)
        for identity, update in _indexed(patch[field], key).items():
            _check(identity in base, f"覆盖文件中的 {key} {identity} 不在本账号 BOX。")
            target = base[identity]
            unknown = target.get("uncertain", [])
            _check(isinstance(unknown, list) and all(isinstance(k, str) for k in unknown), "未确认字段列表无效。")
            target["uncertain"] = [f for f in unknown if f not in update]
            _check("uncertain" not in update, "请为未知字段填写实际数值。")
            if field == "servants":
                discard_stale_points(target, update)
            target.update(update)
        result[field] = base
    for field in replace:
        if field in patch:
            result[field] = patch[field]
    if "mysticCodes" in patch:
        _check(isinstance(raw.get("mysticCodes", {}), dict) and isinstance(patch["mysticCodes"], dict),
               "御主礼装应按 ID 指定等级。")
        result["mysticCodes"] = {**raw.get("mysticCodes", {}), **patch["mysticCodes"]}
    return result


def read_snapshot(path):
    try:
        with Path(path).open("rb") as stream:
            data = stream.read(MAX_CAPTURE_BYTES + 1)
        _check(len(data) <= MAX_CAPTURE_BYTES, "BOX 文件过大。")
        raw = _load_capture_json(data)
    except (OSError, ValueError, RecursionError):
        raise EditorError("farm_box", "无法读取 BOX 文件，请检查本机 JSON。", 422) from None
    _check(isinstance(raw, dict), "BOX 文件应是 JSON 对象。")
    return raw


def load_box(root, region="CN", *, allow_empty=False):
    from ..box_accounts import current
    from .. import box_scan
    from ..ai_team.training import _declared
    from ..stat_import import read_details
    root, binding = current(root)
    region = _region(region)
    base = root / "config/Farm" / region
    path = within(base / "box.json", root)
    overrides = within(base / "overrides.json", root)
    snapshot = box_scan.load(root)
    # Only a confirmed full import supplies a roster. A fill-only import must
    # not switch the account's ownership source or merge unrelated lists.
    details = read_details(root) if region == "CN" else None
    captured = details is not None and "roster" in details
    standalone = path.exists()
    if standalone and not captured:
        raw, warnings = read_snapshot(path), []
        _check(_region(raw.get("region")) == region, "BOX 区服与当前实例不符。")
    else:
        raw, warnings = _inventory_box(root, region, snapshot, details)
        if standalone:
            warnings.append("独立的 Farm/CN/box.json 已保留，本次配队未使用。")
    if snapshot.get("lastScan"):
        box_scan.overlay(raw, snapshot, _declared(root))
        if not captured:
            warnings.append("已合并国服 Box 练度，请核对未确认的字段。")
    if overrides.exists():
        raw = _apply_overrides(raw, read_snapshot(overrides), region)
    result = normalize_box(raw, region, allow_empty=allow_empty)
    # The desktop planner gets this separately from account_cost. Master
    # level changes must not invalidate existing party fingerprints.
    result.pop("costMax", None)
    # Resolve after merging manual corrections, even for an imported roster with no OCR snapshot.
    for sid, member in result["servants"].items():
        box_scan.apply_versions(sid, member, snapshot["quests"])
    for support in result["supports"]:
        box_scan.apply_versions(support["svtId"], support, {})
    if any(m.get("cnAssumed") for m in result["servants"].values()):
        result["warnings"].append("强化本及幕间强化默认按国服开放进度启用，实际通关情况请在游戏内核对。")
    if binding:
        result["accountTag"] = binding["tag"]
    result["warnings"].extend(warnings)
    return result
