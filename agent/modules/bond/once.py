"""本机单次任务的只读授权规则。执行层持有任务锁、重读授权并独占创建占用记录。"""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import re
import unicodedata


GRANT_SIZE = 4096
PROJECT_SIZE = 4 * 1024 * 1024
FLAME_FIELDS = {"installation", "project", "sha256", "slot", "servantId", "from", "to", "uses", "expiresAt"}
RESERVE_FIELDS = {"installation", "project", "sha256", "slot", "servantId", "level", "limit",
                  "candidates", "expiresAt"}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def require_standalone(node, message):
    require(node and not node.get("next") and not node.get("on_error") and node.get("repeat", 1) == 1, message)


def unique_object(pairs, message):
    result = dict(pairs)
    require(len(result) == len(pairs), message)
    return result


def local_bytes(path, limit, message):
    require(path.resolve() == path and path.is_file() and 0 < path.stat().st_size <= limit, message)
    return path.read_bytes()


def bound_plan(root, grant, *, name_for, read, unique, name_error, version_error):
    """保留旧入口的文件名校验，在解析前核验作业原始字节，拒绝任意层级重复键。"""
    name = name_for(grant["project"])
    require(name == grant["project"], name_error)
    raw = read(root / "config/Battle" / name, PROJECT_SIZE)
    require(hashlib.sha256(raw).hexdigest() == grant["sha256"], version_error)
    return json.loads(raw, object_pairs_hook=unique)


def validate_flame_grant(grant, root, clock):
    require(isinstance(grant, dict) and grant.keys() == FLAME_FIELDS and
             all(type(grant[k]) is int for k in ("slot", "servantId", "from", "to", "uses", "expiresAt")) and
             (grant["from"], grant["to"], grant["uses"]) == (11, 12, 1), "只支持指定从者一次 11→12 开放")
    require(isinstance(grant["installation"], str) and Path(grant["installation"]) == root,
             "单次授权不属于此安装")
    require(clock() < grant["expiresAt"] <= clock() + 3600, "单次授权已过期或超过一小时")
    slot, sid = grant["slot"], grant["servantId"]
    require(1 <= slot <= 6 and sid > 0, "目标号位或从者无效")


def verify_flame_member(grant, team):
    slot, sid = grant["slot"], grant["servantId"]
    front, back = team["onFieldSvts"], team["backupSvts"]
    require(isinstance(front, list) and isinstance(back, list) and len(front) == len(back) == 3,
             "需提供完整的六槽作业")
    member = (front + back)[slot - 1]
    require(isinstance(member, dict) and type(member.get("svtId")) is int and member["svtId"] == sid
             and member.get("supportType", "none") == "none", "作业指定号位不是已授权的自有从者")


def validate_reserve_grant(grant, root, clock):
    require(isinstance(grant, dict) and grant.keys() - {"minNext", "includeExtended", "candidateCopies"} == RESERVE_FIELDS
             and isinstance(grant["installation"], str) and Path(grant["installation"]) == root,
             "本机授权不属于当前工程或字段错误")
    # 保持旧授权的规范形式，供重读比对及原有 .used 文件名计算。
    grant.setdefault("minNext", 0)
    require(type(grant.get("includeExtended", False)) is bool and
             (not grant.get("includeExtended") or
              (type(grant["minNext"]) is int and grant["minNext"] > 0)),
             "使用已开放上限的候选时须指定正数羁绊余量")
    require(all(type(grant[key]) is int for key in
                 ("slot", "servantId", "level", "limit", "expiresAt", "minNext"))
             and grant["slot"] in (4, 5, 6) and grant["servantId"] > 0
             and 10 <= grant["limit"] <= 15 and grant["limit"]-1 <= grant["level"] <= grant["limit"]
             and 0 <= grant["minNext"] <= 2_000_000, "仅能指定已满或距上限一级的自有后排 4～6 号位")
    now = clock()
    require(now < grant["expiresAt"] <= now + 3600, "本机换人授权已过期或超过一小时")


def verify_reserve_plan(grant, plan, *, rotation_slots, canonical, servant_cost):
    slots = rotation_slots(plan)
    slot = grant["slot"]
    if slot == 4:
        # The first reserve is normally the next actor after retirement or
        # Order Change. Only allow an explicitly idle slot in a fixed plan.
        delegate = plan.get("delegate") or {}
        require(not delegate.get("replaceMemberIndexes") and not delegate.get("maaTactics")
                 and not plan.get("maaBondRotation") and not plan.get("maaAdvancedStrategy")
                 and not any(a.get("type") not in ("attack", "skill") or a.get("maaExtraTurns")
                             for a in plan.get("actions", [])),
                 "4 号位只支持不换人、无退场的固定作业")
    front, back = (plan["team"][k] for k in ("onFieldSvts", "backupSvts"))
    require(len(front) == len(back) == 3 and len(slots) == 5 and
             all(isinstance(m, dict) and type(m.get("svtId")) is int and m["svtId"] > 0 for m in front+back)
             and sum(m.get("supportType") == "friend" for m in front+back) == 1,
             "须提供六人完整作业并指定唯一助战")
    require(slots.get(slot) == grant["servantId"] and not back[slot-4].get("grandSvt"),
             "指定号位与作业不符或为助战、冠位")
    candidates = grant["candidates"]
    current = {canonical(m["svtId"]) for m in front+back}
    require(isinstance(candidates, list) and 1 <= len(candidates) <= 12
             and all(type(i) is int and i > 0 and canonical(i) == i and i not in current
                     and i != 800100 and servant_cost(i) is not None for i in candidates)
             and len(set(candidates)) == len(candidates), "白名单须为不在队中的独立、已知 COST 从者 ID")
    copies = grant.get("candidateCopies", {})
    require(isinstance(copies, dict) and set(copies) <= set(map(str, candidates)),
             "同名个体必须在候选白名单中")
    for spec in copies.values():
        require(isinstance(spec, dict) and spec.keys() <= {"lv", "limitCount", "maaCopyFace", "skillLvs", "tdLv"}
                 and ("maaCopyFace" not in spec or isinstance(spec["maaCopyFace"], str)
                      and re.fullmatch(r"f_[0-9]+d?\.png", spec["maaCopyFace"]))
                 and type(spec.get("lv")) is int and 1 <= spec["lv"] <= 120
                 and ("tdLv" not in spec or type(spec["tdLv"]) is int and 1 <= spec["tdLv"] <= 5)
                 and ("skillLvs" not in spec or isinstance(spec["skillLvs"], list) and len(spec["skillLvs"]) == 3
                      and all(type(n) is int and 0 <= n <= 10 for n in spec["skillLvs"]))
                 and ("limitCount" not in spec or type(spec["limitCount"]) is int
                      and 0 <= spec["limitCount"] <= 4), "同名个体等级或再临阶段错误")


def eligible_reserves(grant, cost, owned, full, servant_cost):
    require(owned, "需要本机完整从者库存")
    used, maximum = cost
    old = servant_cost(grant["servantId"])
    require(old is not None and old <= used <= maximum, "队伍 COST 不符")
    candidates = [sid for sid in grant["candidates"]
                  if sid in owned and sid not in full and used-old+servant_cost(sid) <= maximum]
    require(candidates, "白名单在库存中没有未满且符合 COST 上限的候选")
    return candidates


def with_member(plan, slot, sid):
    copy = deepcopy(plan)
    member = copy["team"]["backupSvts"][slot-4]
    retained = {k: member[k] for k in ("equip1", "ceId", "ceLv", "ceLimitBreak") if k in member}
    member.clear()
    member.update(svtId=sid, supportType="none", **retained)
    return copy


def parse_remaining(text):
    text = unicodedata.normalize("NFKC", text).strip()
    if re.fullmatch(r"[0-9]{1,3}(?:,[0-9]{3}){0,2}|[0-9]{4,7}", text):
        return int(text.replace(",", ""))
    return None
