"""Translate a local FGO Stat Exporter login into the existing CN inventory model.

Only this adapter knows about the supplementary statistics. Never retain the
response, userGame, raw card rows, owner IDs or session fields in a preview.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass

from . import box_scan
from .bond_optimizer import read_inventory
from .capture_inventory import _integer, _snapshot_table
from .farm.box import _apply_overrides, normalize_box, read_snapshot
from .farm.login import master_cost, project_login
from .inventory_storage import save_capture_inventory
from .stat_fields import GRAND_TABLES, MISSION_TABLES, TABLES
from .storage import MAX_JSON_BYTES, EditorError, decode_json, utc_now, within

DETAILS = "config/Inventory/stat_cn.json"


def _require(ok):
    if not ok:
        raise EditorError("box_login_invalid", "登录快照含重复、混合账号或无效记录，请重新导出完整的国服 JSON。")


def _number(value, maximum=10**12):
    n = _integer(value)
    _require(n is not None and 0 <= n <= maximum)
    return n


def validate_login(doc):
    """Reject ambiguous joins before either mode sees an instance or append level."""
    logins = [r for r in doc["response"] if isinstance(r, dict) and r.get("nid") == "login"]
    _require(len(logins) == 1 and not logins[0].get("fail"))
    tables = doc["cache"]["replaced"]
    _require(len(tables["userGame"]) == 1)
    player = tables["userGame"][0]
    owner = _integer(player.get("userId"))
    for table in (TABLES.keys() | MISSION_TABLES.keys() | GRAND_TABLES.keys()) & tables.keys():
        rows = tables[table]
        _require(isinstance(rows, list) and len(rows) <= 100_000)
        for row in rows:
            _require(isinstance(row, dict))
            if "userId" in row:
                _require(owner is not None and owner > 0 and _integer(row["userId"]) == owner)
    for table, key in (("userSvtAppendPassiveSkill", "svtId"), ("userSvtAppendPassiveSkillLv", "userSvtId"),
                       ("userEquip", "equipId")):
        if table not in tables:
            continue
        for row in _snapshot_table(tables, table, key).values():
            if table == "userEquip":
                continue
            nums = row["unlockNums" if key == "svtId" else "appendPassiveSkillNums"]
            _require(isinstance(nums, list) and len(nums) <= 5)
            numbers = {_integer(v) for v in nums}
            _require(len(numbers) == len(nums) and numbers <= set(range(100, 105)))
            if key == "userSvtId":
                levels = row["appendPassiveSkillLvs"]
                _require(isinstance(levels, list) and len(levels) == len(nums))
                _require(all(_integer(v) in range(1, 11) for v in levels))


def read_details(home):
    path = within(home / DETAILS, home)
    if not path.exists():
        return None
    with path.open("rb") as stream:
        data = decode_json(stream.read(MAX_JSON_BYTES + 1))
    if (not isinstance(data, dict) or data.get("schema") != 1 or data.get("region") != "CN"
            or not isinstance(data.get("capturedAt"), str)):
        raise EditorError("box_stat_invalid", "本地登录快照摘要无法读取，请检查 stat_cn.json。")
    return data


def account_cost(root) -> int | None:
    """Read only the bound account and match load_box's roster precedence."""
    from .box_accounts import current
    home, account = current(root)
    if not account:
        return None
    details = read_details(home)
    if details is not None and "roster" in details:
        # Earlier snapshots omitted this field. An unrelated standalone
        # roster cannot supply the missing Master's allowance.
        return master_cost({"costMax": details.get("costMax")})
    path = within(home / "config/Farm/CN/box.json", home)
    if path.exists():
        box = read_snapshot(path)
        if str(box.get("region")).upper() == "CN":
            return master_cost({"costMax": box.get("costMax")})
    return None


def _counts(tables, table, key, field):
    if table not in tables:
        return None
    rows = _snapshot_table(tables, table, key)
    return {str(sid): _number(row[field]) for sid, row in rows.items() if row.get(field) is not None}


@dataclass
class Snapshot:
    capture: dict
    box: dict
    details: dict

    def commit(self, home, check):
        _, backup = save_capture_inventory(home, self.capture, snapshot=self, before_write=check)
        return {**self.box["lastScan"], "backupCreated": backup, "mode": "snapshot"}


def _observations(home, incoming, clears):
    # Replace observations together with their roster. Never transfer old levels
    # to a different copy, and never infer a clear from the release calendar.
    now = utc_now()
    box = {"schema": 1, "region": "CN", **{kind: {} for kind in box_scan.KINDS}}
    totals = Counter()

    def record(kind, sid, fields):
        if fields:
            _require(all(box_scan.valid(kind, k, v) for k, v in fields.items()))
            origins = {k: ["login", now] for k in fields}
            box[kind][str(sid)] = {**fields, "_observed": origins}
            totals.update(fields.keys() if kind != "mysticCodes" else ["mysticCodes"])

    for kind in ("servants", "equips"):
        for sid, row in incoming[kind].items():
            record(kind, sid, {k: v for k, v in row.items()
                               if k not in row["uncertain"] and box_scan.valid(kind, k, v)})
    for sid, lv in incoming["mysticCodes"].items():
        record("mysticCodes", sid, {"lv": lv})
    old = box_scan.load(home)
    box_scan.preserve_bond(old, box)
    box["quests"] = old["quests"]
    quests = box_scan.rules()["quests"]
    for qid, count in (clears or {}).items():
        if qid in quests:
            if count:
                record("quests", qid, {"state": "completed", "phase": quests[qid]["final"]})
            elif qid not in box["quests"]:
                # An explicit zero is evidence against assuming an unlocked upgrade.
                record("quests", qid, {"state": "available", "phase": 0})
    written = sum(len(box[k]) for k in ("servants", "equips", "mysticCodes"))
    box["lastScan"] = {"stage": "login", "at": now, "pages": 0, "written": written, "review": []}
    return box, dict(totals)


def build_snapshot(home, doc, catalog, summary, notices):
    from .weekly_progress import project_week
    tables = doc["cache"]["replaced"]
    if not summary["servants"] or not summary["captured_at"]:
        raise EditorError("box_snapshot_incomplete", "完整导入需要可识别的手持从者和服务器时间。请重新导出或改用仅补缺。")
    previous = read_details(home)
    if previous and previous["capturedAt"] > summary["captured_at"]:
        raise EditorError("box_snapshot_old", "所选快照早于已导入的快照，请使用较新的文件。", 409)
    farm = home / "config/Farm/CN"
    if within(farm / "box.json", home).exists():
        notices.append("确认后配队优先使用本次完整抓包。独立的 Farm/CN/box.json 会原样保留，不参与配队。"
                       "如需沿用其中的助战池，请在 overrides.json 中设置。")
    for row in summary["servants"]:
        _require(all(row[k] is None or box_scan.valid("servants", k, row[k]) for k in ("bond_level", "bond_limit")))
    copies, partial = {}, {}
    raw = project_login(doc, catalog, notices, summary=summary, copies=copies, partial_skills=partial)
    registered = {r["id"] for r in catalog["mysticCodes"]}
    raw["mysticCodes"] = {str(_integer(k)): v for k, v in raw["mysticCodes"].items() if _integer(k) in registered}
    incoming = normalize_box(raw, allow_empty=True)
    overrides = within(farm / "overrides.json", home)
    if overrides.exists():
        # A stale override must not make the Box unreadable after confirmation.
        normalize_box(_apply_overrides(raw, read_snapshot(overrides), "CN"), allow_empty=True)
        notices.append("已核对手动修正，配队时仍优先使用修正值。")
    for group in copies.values():
        _require(all(box_scan.valid("servants", k, v) for card in group for k, v in card.items()))
    qp = tables["userGame"][0].get("qp")
    storage = None
    if "userSvtStorage" in tables:
        stored = _snapshot_table(tables, "userSvtStorage", "id")
        storage = [{"id": _number(r["svtId"]), "lv": _number(r["lv"], 120) if r.get("lv") is not None else None}
                   for r in stored.values()]
    details = {"schema": 1, "region": "CN", "capturedAt": summary["captured_at"],
               "qp": _number(qp) if qp is not None else None, "storage": storage,
               "roster": {kind: {str(r["id"]): r["copies"] for r in summary[kind]}
                          for kind in ("servants", "equips")},
               "items": _counts(tables, "userItem", "itemId", "num"),
               "coins": _counts(tables, "userSvtCoin", "svtId", "num"),
               "clears": _counts(tables, "userQuest", "questId", "clearNum"),
               "copies": [{"id": r["id"], "name": r["name"], "bond": r["bond_level"], "cards": copies[r["id"]]}
                          for r in summary["servants"] if r["id"] in copies]}
    # Keep presets bound to this complete roster. Supplementary OCR observations
    # cannot identify the registered copy or refresh a class board.
    if "userSvtGrand" in tables:
        details["grands"] = {str(sid): member["grand"] for sid, member in incoming["servants"].items()
                             if "grand" in member}
        notices.append(f"已读取 {len(details['grands'])} 位本人冠位从者及其预设礼装。")
    for field in ("classBoards", "classStatistics", "costMax"):
        if field in incoming:
            details[field] = incoming[field]
    box, fields = _observations(home, incoming, details["clears"])
    if partial:
        box["partialSkills"] = partial
    inventory = read_inventory(home)
    change = {}
    for kind in ("servants", "equips"):
        old = set(inventory[kind][1])
        new = {r["id"] for r in summary[kind]}
        change[kind] = {"total": len(new), "added": len(new - old), "removed": len(old - new)}
    missing = sorted(TABLES.keys() - tables.keys())
    if missing:
        notices.append("快照缺少以下表，对应数据将保持未知或不可用：" + "、".join(missing))
    public = {"mode": "snapshot", "roster": change, "count": box["lastScan"]["written"],
              "fields": fields, "skipped": summary["unmatched_card_count"], "qp": details["qp"],
              "bonds": sum(r["bond_limit"] is not None for r in summary["servants"]),
              "counts": {k: len(details[k]) if details[k] is not None else None
                         for k in ("storage", "items", "coins", "clears", "copies")}}
    if "costMax" in details:
        public["costMax"] = details["costMax"]
        notices.append(f"本次快照的队伍 COST 上限为 {details['costMax']}，确认导入后可自动用于配队。")
    weekly = project_week(tables, summary["captured_at"])
    if weekly is not None:
        details["weekly"] = public["weekly"] = weekly
    if not weekly or len(weekly["remaining"]) < weekly["total"]:
        notices.append("周常进度缺失或读数冲突的项目将在自动周常启动时通过游戏画面复核。")
    return Snapshot(summary, box, details), public
