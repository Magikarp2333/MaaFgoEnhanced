"""Bounded farming search: strict replay, owned bond fill, then exact party replay."""
from __future__ import annotations

from collections import Counter
import hashlib
import json
from itertools import chain, islice
from pathlib import Path

from ..ai_team.compiler import compile_workshop
from ..bond_forecast import forecast_bond
from ..bond_optimizer import BondPlanner
from ..catalog import build_catalog
from ..storage import EditorError
from ..validation import validate_battle
from .box import load_box, normalize_box
from .laplace import Laplace, PublicData, REVISION, Rejected

if __package__ and __package__.endswith(".battle_editor.farm"):
    from ...modules.farm import team as rules
else:
    from modules.farm import team as rules

LIMITS = rules.LIMITS
STATS = rules.STATS
settings = rules.settings
_data = rules.team_document
_bind = rules.bind_member
_verify_identity = rules.verify_identity
_check_skills = rules.check_skills
_rank = rules.rank


def fingerprint(value):
    encoded = json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":"))
    return hashlib.sha256(encoded.encode()).hexdigest()


def _account(root):
    box = load_box(root, "CN")
    if not box["supports"]:
        # Search requirements for the real support picker, not claims about
        # the contents of the player's friend list.
        allowed = [dict(svtId=sid, lv=90, tdLv=1, skillLvs=[10]*3, appendLvs=[0]*5,
                        atkFou=0, hpFou=0, limitCount=4)
                   for sid in (604200, 504500, 2800100, 503900, 901400)]
        box["supports"] = normalize_box({**box, "supports": allowed})["supports"]
        from ..box_scan import apply_versions
        for support in box["supports"]:
            apply_versions(support["svtId"], support, {})
        box["warnings"].append("未设助战池，按常用五名辅助的 90 级一宝、技能 10/10/10 筛选，实际借不到会停止。")
    return box


def _profile(planner, box):
    # The optimizer and the combat engine must use exactly the same account.
    planner.servant_status = planner.equip_status = {"available": True}
    planner.owned_servants = box["servants"]
    planner.owned_equips = {eid: dict(limit_break=ce["limitBreak"],
                                       limit_break_known="limitBreak" not in ce["uncertain"])
                            for eid, ce in box["equips"].items()}


def _assemble(root, catalog, members, mc, level, turns):
    slots = []
    for i, member in enumerate(members, 1):
        item = dict(member, slot=i, support=member["supportType"] == "friend")
        item["equips"] = [member["equip1"]] if member.get("equip1") else []
        slots.append(item)
    compiled = compile_workshop(root, {"team": slots, "mysticCodeId": mc, "turns": turns}, catalog)
    if compiled["skillChoices"]:
        raise Rejected("涉及需专用分支选项的技能")
    data = compiled["data"]
    data["team"]["mysticCode"]["level"] = level
    for output, src in zip(data["team"]["onFieldSvts"] + data["team"]["backupSvts"], members):
        for k in ("skillIds", "tdId", "atkFou", "hpFou"):
            if k in src:
                output[k] = src[k]
    return data


def _remaining(member, public):
    fields = {key: member[key] for key in ("remaining", "to15") if key in member}
    level, limit, value = (member.get(k) for k in ("bond_level", "bond_limit", "bondValue"))
    if None not in (level, limit, value):
        growth = public.get("servant", member["svtId"]).get("bondGrowth", [])
        if (1 <= limit <= len(growth) and growth == sorted(growth)
                and sum(value >= threshold for threshold in growth) == level):
            fields.setdefault("remaining", max(0, growth[limit - 1] - value))
            if limit >= 15:
                fields.setdefault("to15", max(0, growth[14] - value))
    return fields


def _forecast(planner, rows, box, base, count, public):
    slots = {str(n): _remaining(box["servants"][m["svtId"]], public)
             for n, m in enumerate(rows, 1) if m["supportType"] != "friend"}
    return forecast_bond(planner, _data(rows), {"bondBase": base, "runs": count, "slots": slots})


def _optimize(planner, box, core, base, options):
    exclusions = set(options["exclude"]) | {sid for sid, m in box["servants"].items() if m.get("remaining") == 0}
    capped = planner._max_bond_servants() | {sid for sid, m in box["servants"].items() if m.get("remaining") == 0}
    ignore = [i for i, m in enumerate(core) if m["supportType"] != "friend" and m["svtId"] in capped]
    config = dict(costLimit=options["costLimit"], bondBase=max(1, base), modifyEquips=False,
                  preferFullEquips=True, confirmedMlbOnly=True, ownedServantsOnly=True, ownedEquipsOnly=True,
                  excludeServantIds=sorted(exclusions), excludeBondSlots=ignore)
    optimized = planner.optimize(_data(core), config)
    party = optimized["data"]["team"]
    chosen = party["onFieldSvts"] + party["backupSvts"]
    if len(chosen) != 6 or not all(chosen):
        raise Rejected("可用 COST 和持有范围内未能配齐六人，请检查低星后排与上限")
    final = [_bind(box, row) for row in chosen]
    if any(a["svtId"] != b["svtId"] or a["supportType"] != b["supportType"]
           or (a.get("equip1") and a["equip1"] != b.get("equip1")) for a, b in zip(core, final)):
        raise Rejected("羁绊优化改变了必要战斗配置")
    if optimized["summary"]["afterCost"] > options["costLimit"]:
        raise Rejected("超过 COST 上限")
    return final, optimized["summary"]["afterCost"], optimized["warnings"]


def _provisional(planner, box, core, options):
    occupied = set(options["exclude"]) | {s["svtId"] for s in core if s["supportType"] == "none"}
    pool = [sid for sid in box["servants"] if sid not in occupied and sid in planner.servants]
    pool.sort(key=lambda sid: (planner.servants[sid]["cost"], sid))
    return core + [_bind(box, {"svtId": sid}) for sid in pool[:6-len(core)]]


def _party_member(planner, box, core, options):
    wanted = options.get("_party")
    if not wanted:
        return core

    def matches(sid):
        cls = planner.public.get(sid, {}).get("classKey")
        if wanted == "extra":
            return cls in ("shielder", "ruler", "avenger", "moonCancer", "alterEgo",
                           "foreigner", "pretender", "beast", "unBeast")
        return cls == wanted

    if any(m["supportType"] == "none" and matches(m["svtId"]) for m in core):
        return core
    used = set(options["exclude"]) | {m["svtId"] for m in core}
    pool = [sid for sid in box["servants"] if sid not in used and sid in planner.servants and matches(sid)]
    if not pool or len(core) >= 6:
        raise Rejected("没有符合周常职阶条件的可用自有从者")
    sid = min(pool, key=lambda i: (planner.servants[i]["cost"], i))
    return core + [_bind(box, {"svtId": sid})]


def _trial(root, planner, box, quest, options, engine, candidate):
    core = [_bind(box, m) for m in candidate["team"]]
    _verify_identity(core, options)
    turns, mc = candidate["turns"], candidate["mysticCodeId"]
    if mc not in box["mysticCodes"]:
        raise Rejected("未登记该御主礼装")
    level = box["mysticCodes"][mc]
    _check_skills(core, turns)
    core = _party_member(planner, box, core, options)
    provisional = _provisional(planner, box, core, options)
    engine.verify(quest, provisional, turns, mc, level)
    base = quest["bond"]
    team, cost, warnings = _optimize(planner, box, core, base, options)
    _verify_identity(team, options)
    data = _assemble(root, planner.catalog, team, mc, level, turns)
    # Replay the optimized formation even when the first pass needed no CE.
    replay = engine.verify(quest, team, turns, mc, level)
    forecast = _forecast(planner, team, box, base, options["count"], engine.public)
    for i, m in enumerate(team, 1):
        if m["supportType"] == "none":
            unknown = box["servants"][m["svtId"]].get("uncertain", [])
            if unknown:
                warnings.append(f"第{i}位未确认 {', '.join(unknown)}，使用保守值")
    damage_margin = min((hit["damage"] - hit["hp"] for s in replay for hit in s["damage"]), default=0)
    return dict(data=data, turns=turns, label=candidate["label"], cost=cost, replay=replay,
                forecast=forecast, margin=damage_margin, warnings=warnings + forecast["warnings"])


def _exclude_caps(planner, box, opts):
    # Alternate ascensions share bond. A borrowed support earns no player bond.
    caps = set(opts["exclude"]) | {sid for sid, row in box["servants"].items()
                                  if row.get("remaining") == 0 or
                                  (row.get("bond_limit") and row.get("bond_level") == row["bond_limit"])}
    canon = {planner.canonical.get(sid, sid) for sid in caps}
    opts["exclude"] = sorted(caps | {i for i in box["servants"] if planner.canonical.get(i, i) in canon})


def weekly_team(root, stage, options, rotation):
    """CN starter free quests and beginner gate only. Dynamic cards, no Laplace proof."""
    if stage["warId"] not in (100, 101) and stage.get("daily") not in ("ember", "training"):
        raise Rejected("原生周常仅支持冬木、奥尔良和初级日常")
    opts = settings("cn", stage["questId"], stage["phase"], options)
    box, catalog = _account(root), build_catalog(root)
    planner = BondPlanner(root, catalog)
    _profile(planner, box)
    _exclude_caps(planner, box, opts)
    opts["_party"] = rotation.get("party")
    pinned = rotation.get("pinned")
    if pinned and any(m["svtId"] in opts["exclude"] and m["supportType"] != "friend" for m in pinned["team"]):
        if rotation["mode"] == "reserve":
            raise Rejected("战斗核心已满绊，只换后排模式停止")
        pinned = None
    if pinned:
        core = [_bind(box, row) for row in pinned["team"]]
    else:
        units = [s for s in box["servants"].values() if s["svtId"] not in opts["exclude"]
                 and s["lv"] >= 60 and s["svtId"] in planner.servants]
        units.sort(key=lambda s: (s["svtId"] != opts.get("attacker"), -s["lv"], -s["atkFou"], s["svtId"]))
        if len(units) < 2 or ("attacker" in opts and opts["attacker"] != units[0]["svtId"]):
            raise Rejected("原生周常需要两名未满绊且至少 60 级的自有前排，请检查指定打手")
        support = max(box["supports"], key=lambda s: s["lv"])
        core = [_bind(box, {"svtId": s["svtId"]}) for s in units[:2]]
        core.append(_bind(box, dict(support, supportType="friend")))
    mc = opts.get("mysticCodeId") or max(box["mysticCodes"], key=box["mysticCodes"].get)
    if mc not in box["mysticCodes"]:
        raise Rejected("未登记指定御主礼装")
    team, _, _ = _optimize(planner, box, _party_member(planner, box, core, opts), 1, opts)
    _verify_identity(team, opts)
    data = _data(team)
    data["team"].update(name="自动周常 · " + stage["name"], mysticCode=dict(mysticCodeId=mc, level=box["mysticCodes"][mc]))
    data["actions"] = []
    report = validate_battle(data, catalog)
    if not report["valid"]:
        raise Rejected(str(report["issues"][:1]))
    data["_maaWeekly"] = dict(questId=stage["questId"], phase=stage["phase"],
                              boxDigest=fingerprint({k: v for k, v in box.items() if k != "warnings"}))
    return dict(data=data, pinned={"team": team[:3]})


def plan(root, layer, quest_id, phase, options, *, notify=lambda **kw: None, rotation=None):
    from .search import candidates

    root = Path(root).resolve()
    opts = settings(layer, quest_id, phase, options)
    box = _account(root)
    if len(box["servants"]) < 5 or not box["mysticCodes"]:
        raise EditorError("farm_box", "请登记至少五名自有从者及御主礼装。", details=box["warnings"])
    public = PublicData(root, offline=opts["offline"])
    engine = Laplace(public)
    quest, source = public.quest(quest_id, phase, opts.get("jpEnemyHash"))
    catalog = build_catalog(root)
    planner = BondPlanner(root, catalog)
    _profile(planner, box)
    active = {k: v for k, v in box.items() if k != "warnings"}
    digest = fingerprint(active)
    warnings = list(box["warnings"])
    if source == "JP":
        warnings.append("仅敌方编成使用指定日服样本。请确认国服敌人一致。")
    warnings.append("按已建模机制和最低伤害逐面验证。国服已开放的强化本与幕间强化默认生效，缺少实测记录时属于配队假设。")
    trials, passed, reasons = 0, [], Counter()
    if rotation is None and box.get("accountTag"):
        from ..weekly_progress import live_caps
        opts["exclude"] = sorted(set(opts["exclude"]) | live_caps(root))
        _exclude_caps(planner, box, opts)
    pool = candidates(box, quest, catalog, opts)
    if rotation is not None:
        _exclude_caps(planner, box, opts)
        stage = rotation["stage"]
        if (quest.get("warId") != stage["warId"] or quest.get("consumeType") != "ap" or
                quest.get("consume") != stage["ap"] or quest.get("name") != stage["name"]):
            raise Rejected("关卡名称、章节或 AP 消耗与导航目录不一致")
        opts["_party"] = rotation.get("party")
        pinned = rotation.get("pinned")
        if pinned:
            # Exhaust the original core first. Re-search is allowed only when
            # explicitly configured, and still has to pass both replays.
            affected = any(m["svtId"] in opts["exclude"] and m["supportType"] != "friend"
                           for m in pinned["team"])
            if affected and rotation["mode"] == "reserve":
                raise Rejected("战斗核心已满绊，只换后排模式停止")
            if not affected:
                pool = [pinned] if rotation["mode"] == "reserve" else chain([pinned], pool)
    for candidate in islice(pool, opts["maxTrials"]):
        trials += 1
        notify(trials=trials, passed=len(passed), label=candidate["label"])
        try:
            result = _trial(root, planner, box, quest, opts, engine, candidate)
            report = validate_battle(result["data"], catalog)
            if not report["valid"]:
                raise Rejected(str(report["issues"][:1]))
            if rotation is not None:
                team = result["data"]["team"]
                lineup = team["onFieldSvts"] + team["backupSvts"]
                result["pinned"] = {**candidate, "team": lineup[:len(candidate["team"])]}
            passed.append(result)
            if rotation is not None and candidate is pinned:
                break
        except (Rejected, EditorError) as exc:
            if isinstance(exc, EditorError) and exc.code.startswith("farm_"):
                raise
            reasons[str(exc)[:240]] += 1
    stats = dict(trials=trials, passed=len(passed), rejections=dict(reasons.most_common(10)))
    if not passed:
        raise EditorError("farm_no_solution", "搜索预算内未找到可验证的打法，未创建作业。", details=stats)
    passed.sort(key=_rank)
    best = passed[0]
    data = best["data"]
    data["team"]["name"] = f"CN {quest['name']} · {best['label']}"[:96]
    data["quest"] = dict(id=quest_id, phase=phase, region="CN", enemyHash=quest.get("enemyHash"))
    data["_maaFarm"] = dict(region="CN", questId=quest_id, phase=phase, enemySource=source,
                            questDigest=fingerprint(quest), boxDigest=digest, count=opts["count"],
                            revision=REVISION)
    data["_maaFarm"]["planDigest"] = fingerprint(data)
    return dict(best, stats=stats, summary=best["forecast"]["summary"],
                alternatives=[dict(label=r["label"], cost=r["cost"], effective=r["forecast"]["summary"]["effective"],
                                   servants=[m["svtId"] for m in r["data"]["team"]["onFieldSvts"]])
                              for r in passed[1:6]],
                questName=quest["name"], warnings=list(dict.fromkeys(warnings + best["warnings"])))


def check_saved(root, layer, data, count):
    meta = data["_maaFarm"]
    if (not isinstance(meta, dict) or layer != "cn" or meta.get("region") != "CN"
            or type(meta.get("count")) is not int or type(count) is not int or not 1 <= count <= meta["count"]):
        raise EditorError("farm_stale", "执行区服或次数不符合搜索条件，请重新规划。")
    proof = {**data, "_maaFarm": {k: v for k, v in meta.items() if k != "planDigest"}}
    if meta.get("revision") != REVISION or meta.get("planDigest") != fingerprint(proof):
        raise EditorError("farm_stale", "验证后作业内容已变化，请重新搜索。")
    box = _account(root)
    if fingerprint({k: v for k, v in box.items() if k != "warnings"}) != meta["boxDigest"]:
        raise EditorError("farm_stale", "BOX 已改变，请重新搜索。")
    if box.get("accountTag"):
        from ..weekly_progress import live_caps
        team = data["team"]
        owned = {m["svtId"] for m in team["onFieldSvts"] + team["backupSvts"] if m["supportType"] == "none"}
        if owned & live_caps(root):
            raise EditorError("farm_stale", "作业中已有结算确认满绊的自有从者，请重新配队。")
    quest, source = PublicData(root, offline=True).quest(meta["questId"], meta["phase"],
        data["quest"].get("enemyHash") if meta["enemySource"] == "JP" else None)
    if source != meta["enemySource"] or fingerprint(quest) != meta["questDigest"]:
        raise EditorError("farm_stale", "关卡样本有变动，请重新搜索。")
