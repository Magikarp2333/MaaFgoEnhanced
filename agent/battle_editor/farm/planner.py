"""Bounded farming search with separate simulation and execution eligibility."""
from __future__ import annotations

from collections import Counter
import hashlib
import json
from itertools import chain, islice
from pathlib import Path

from ..bond_forecast import forecast_bond
from ..bond_optimizer import DEFAULT_OPTIONS, BondPlanner
from ..catalog import build_catalog
from ..common_teams import grand_quest_class
from ..storage import EditorError
from ..validation import validate_battle
from .box import load_box, normalize_box
from .grand import GrandQuest, preset_blocker, stage_info
from .laplace import GrandLaplace, Laplace, PublicData, REVISION, Rejected

if __package__ and __package__.endswith(".battle_editor.farm"):
    from ...modules.farm import quest_match, team as rules
    from ...modules.farm.lottery import is_lottery_quest
else:
    from modules.farm import quest_match, team as rules
    from modules.farm.lottery import is_lottery_quest

LIMITS = rules.LIMITS
_data = rules.team_document
_bind = rules.bind_member
_verify_identity = rules.verify_identity
_check_skills = rules.check_skills
_rank = rules.rank


def settings(layer, quest_id, phase, options):
    opts = rules.settings(layer, quest_id, phase, options)
    group = grand_quest_class(quest_id, phase)
    if group:
        if opts.get("grandClass", group) != group:
            raise EditorError("farm_option", f"所选冠位职阶与关卡不符，本关限定 {group}。")
        opts["grandClass"] = group
    elif "grandBondMode" in opts:
        raise EditorError("farm_option", "冠位羁绊礼装效果只适用于已收录的冠位关卡。")
    return opts


def fingerprint(value):
    encoded = json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":"))
    return hashlib.sha256(encoded.encode()).hexdigest()


def _account(root, group=None):
    return with_default_supports(load_box(root, "CN"), group)


def resolve_cost(root, requested=None, observed=None):
    """Resolve only after validating the caller's optional positive manual limit."""
    from ..stat_import import account_cost
    known = observed if observed is not None else account_cost(root)
    if known is None:
        return (requested, "manual") if requested is not None else (117, "default")
    if requested is not None and requested < known:
        return requested, "manual"
    return known, "screen" if observed is not None else "account"


def with_default_supports(box, group=None):
    """Complete a normalized account BOX with the default support search pool."""
    if not box["supports"]:
        # Search requirements for the real support picker, not claims about
        # the contents of the player's friend list.
        # The normal support pool has no Saber, Archer, Lancer, Rider or Berserker.
        ids = {"saber": (100100, 104900), "archer": (200200, 202000),
               "lancer": (300400, 304800), "rider": (403200, 404300),
               "berserker": (704000, 704300)}.get(group, (604200, 504500, 2800100, 503900, 901400))
        allowed = [dict(svtId=sid, lv=90, tdLv=1, skillLvs=[10]*3, appendLvs=[0]*5,
                        atkFou=0, hpFou=0, limitCount=4)
                   for sid in ids]
        box["supports"] = normalize_box({**box, "supports": allowed})["supports"]
        from ..box_scan import apply_versions
        for support in box["supports"]:
            apply_versions(support["svtId"], support, {})
        box["warnings"].append("未设助战池，按预设助战的 90 级一宝、技能 10/10/10 筛选，请核对实际助战。")
    return box


def _profile(planner, box):
    # The optimizer and the combat engine must use exactly the same account.
    planner.servant_status = planner.equip_status = {"available": True}
    planner.owned_servants = box["servants"]
    planner.owned_equips = {eid: dict(limit_break=ce["limitBreak"],
                                       limit_break_known="limitBreak" not in ce["uncertain"])
                            for eid, ce in box["equips"].items()}


def _assemble(root, catalog, members, mc, level, turns):
    from ..ai_team.compiler import compile_workshop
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
        for k in ("skillIds", "tdId", "atkFou", "hpFou", "equip2", "equip3", "classBoardData"):
            if k in src:
                output[k] = src[k]
    return data


def _remaining(member, public):
    fields = {key: member[key] for key in ("remaining", "to15") if key in member}
    level, limit, value = (member.get(k) for k in ("bond_level", "bond_limit", "bondValue"))
    if public is not None and None not in (level, limit, value):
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
                  preferFullEquips=True, ownedServantsOnly=True, ownedEquipsOnly=True,
                  excludeServantIds=sorted(exclusions), excludeBondSlots=ignore)
    if group := options.get("grandClass"):
        config["allowedClassKeys"] = sorted(rules.GRAND_CLASSES[group])
    if options.get("_grandId"):
        config["preferOwnerBond"] = False
    # Preserve the shooter's required CE, the borrowed CE and all registered Grand slots.
    # Only fill ordinary empty slots, using effects the account can actually supply.
    states = {} if options.get("_lottery") else {
        eid: ce["limitBreak"] for eid, ce in box["equips"].items() if "limitBreak" not in ce["uncertain"]
    }
    optimized = planner.optimize(_data(core), config, equip_limit_breaks=states, require_full_team=True)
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
    grand_id = options.get("_grandId")
    if grand_id and not any(m["svtId"] == grand_id and m["supportType"] == "none" for m in core):
        core.append(_bind(box, {"svtId": grand_id}))
    _verify_identity(core, options)
    turns, mc = candidate["turns"], candidate["mysticCodeId"]
    if mc not in box["mysticCodes"]:
        raise Rejected("未登记该御主礼装")
    level = box["mysticCodes"][mc]
    _check_skills(core, turns)
    core = _party_member(planner, box, core, options)
    if engine is not None:
        provisional = _provisional(planner, box, core, options)
        engine.verify(quest, provisional, turns, mc, level)
    base = quest["bond"]
    team, cost, warnings = _optimize(planner, box, core, base, options)
    _verify_identity(team, options)
    extra = {}
    if grand_id:
        summary = engine.grand.summary(team)
        blocker = preset_blocker(box["servants"][grand_id], summary)
        if blocker:
            if options.get("_automatic"):
                raise Rejected(blocker)
            extra["executionBlocker"] = blocker
        if summary["switchRequired"]:
            effect = "初始 50% NP" if summary["bondMode"] == "np50" else "原效果"
            warnings.append(f"请在游戏内核对本人羁绊礼装效果，必要时手动切换为{effect}。")
        for row in team:
            if row["supportType"] == "none":
                row["classBoardData"] = engine.grand.board(row, engine.public.get("servant", row["svtId"])["classId"])
        extra["grand"] = summary
    data = _assemble(root, planner.catalog, team, mc, level, turns)
    # Replay the optimized formation even when the first pass needed no CE.
    replay = engine.verify(quest, team, turns, mc, level) if engine is not None else []
    forecast = _forecast(planner, team, box, base, options["count"], engine.public if engine is not None else None)
    for i, m in enumerate(team, 1):
        if m["supportType"] == "none":
            unknown = box["servants"][m["svtId"]].get("uncertain", [])
            if unknown:
                warnings.append(f"第{i}位未确认 {', '.join(unknown)}，使用保守值")
    damage_margin = min((hit["damage"] - hit["hp"] for s in replay for hit in s["damage"]), default=0)
    return dict(data=data, turns=turns, label=candidate["label"], cost=cost, replay=replay,
                forecast=forecast, margin=damage_margin, warnings=warnings + forecast["warnings"], **extra)


def _exclude_caps(planner, box, opts):
    # Alternate ascensions share bond. A borrowed support earns no player bond.
    caps = set(opts["exclude"]) | {sid for sid, row in box["servants"].items()
                                  if row.get("remaining") == 0 or
                                  (row.get("bond_limit") and row.get("bond_level") == row["bond_limit"])}
    canon = {planner.canonical.get(sid, sid) for sid in caps}
    opts["exclude"] = sorted(caps | {i for i in box["servants"] if planner.canonical.get(i, i) in canon})


def _owned_ids(team):
    return {m["svtId"] for m in team["onFieldSvts"] + team["backupSvts"] if m["supportType"] == "none"}


def _party_box(box, team, aliases):
    """Keep all account-wide combat data, narrowing only the rosters used by a fixed team."""
    rows = team["onFieldSvts"] + team["backupSvts"]
    owned = _owned_ids(team) | set(aliases)
    friends = {m["svtId"] for m in rows if m["supportType"] == "friend"}
    equips = {m[k]["id"] for m in rows if m["supportType"] == "none"
              for k in ("equip1", "equip2", "equip3") if m.get(k)}
    code = team["mysticCode"]["mysticCodeId"]
    active = {k: v for k, v in box.items() if k != "warnings"}
    active.update(servants={sid: box["servants"].get(sid) for sid in owned},
                  supports=[m for m in box["supports"] if m["svtId"] in friends],
                  equips={eid: box["equips"].get(eid) for eid in equips},
                  mysticCodes={code: box["mysticCodes"].get(code)})
    return active


def _party_digest(box, team, aliases):
    return fingerprint(_party_box(box, team, aliases))


def native_unverified(root, box):
    """Keep only copies whose level and ascension can be checked on the formation screen."""
    from ..ai_team.planner_data import planner_data
    if __package__.endswith(".battle_editor.farm"):
        from ...battle.perception.formation_training import level_proves_ascension
    else:
        from battle.perception.formation_training import level_proves_ascension
    servants = planner_data()["servants"]
    public = None
    for sid, row in box["servants"].items():
        if sid == 800100 or {"lv", "limitCount", "tdLv", "skillLvs"}.intersection(row["uncertain"]):
            yield sid
            continue
        limits = {"lvMax": servants.get(str(sid), {}).get("lvMax")}
        if level_proves_ascension(limits, row["lv"], row["limitCount"]):
            continue
        # A locally cached ascension table may also prove intermediate levels.
        try:
            public = public or PublicData(root, offline=True)
            limits = public.get("servant", sid).get("limits")
        except (OSError, ValueError, EditorError):
            limits = None
        if not level_proves_ascension(limits, row["lv"], row["limitCount"]):
            yield sid


def weekly_team(root, stage, options, rotation, *, box=None):
    """Native battle with a verified formation, without a simulated turn plan."""
    farming = rotation.get("autoStrategy") == "native"
    opts = settings("cn", stage["questId"], stage["phase"], options)
    if "costLimit" not in options:
        opts["costLimit"], _ = resolve_cost(root, observed=(box or {}).get("costMax"))
    if "grandClass" in opts or "grandClass" in stage:
        raise Rejected("冠位关卡须先验证专用编队和打法，不能使用通用挂机")
    if farming:
        from .routes import CHAPTERS
        daily = stage["warId"] == 1002 and stage.get("daily") in ("ember", "training", "qp")
        if stage["warId"] == 401:
            from .routes import ordeal_stages, cn_day
            if ordeal_stages(root, cn_day()).get(stage["questId"]) != stage:
                raise Rejected("白纸化地球关卡或消耗不符，请重新选关。")
        elif stage["warId"] not in CHAPTERS and not daily:
            raise Rejected("通用挂机仅支持可导航的常驻自由本和日常本")
    elif stage["warId"] not in (100, 101) and stage.get("daily") not in ("ember", "training"):
        raise Rejected("原生周常仅支持冬木、奥尔良和初级日常")
    label = "通用挂机" if farming else "原生周常"
    # Android passes a verified in-memory projection instead of replacing
    # the device's inventory files. Both paths use the same formation checks.
    box = _account(root) if box is None else box
    if box.get("region") != "CN" or not box.get("supports"):
        raise Rejected("请核对国服 BOX 和助战候选")
    if len(box["servants"]) < 5 or not box["mysticCodes"]:
        raise Rejected("请登记至少五名自有从者及御主礼装")
    catalog = build_catalog(root)
    planner = BondPlanner(root, catalog)
    _profile(planner, box)
    _exclude_caps(planner, box, opts)
    if farming:
        opts["exclude"] = sorted(set(opts["exclude"]).union(native_unverified(root, box)))
        if len(box["servants"].keys() - set(opts["exclude"])) < 5:
            raise Rejected("通用挂机需要五名可核验的未满绊从者，请核对等级、再临、技能和宝具")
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
            raise Rejected(f"{label}需要两名未满绊且至少 60 级的自有前排，请检查指定打手")
        support = max(box["supports"], key=lambda s: s["lv"])
        core = [_bind(box, {"svtId": s["svtId"]}) for s in units[:2]]
        core.append(_bind(box, dict(support, supportType="friend")))
    mc = opts.get("mysticCodeId") or max(box["mysticCodes"], key=box["mysticCodes"].get)
    if mc not in box["mysticCodes"]:
        raise Rejected("未登记指定御主礼装")
    # Native jobs have no simulated phase. A missing table entry uses the editor's
    # comparison base only, never a claimed reward or a fabricated forecast.
    base = quest_match.bond_base(stage) or DEFAULT_OPTIONS["bondBase"]
    opts["_lottery"] = is_lottery_quest(stage)
    team, _, _ = _optimize(planner, box, _party_member(planner, box, core, opts), base, opts)
    _verify_identity(team, opts)
    data = _data(team)
    title = "通用挂机" if farming else "自动周常"
    data["team"].update(name=title + " · " + stage["name"], mysticCode=dict(mysticCodeId=mc, level=box["mysticCodes"][mc]))
    data["actions"] = []
    report = validate_battle(data, catalog)
    if not report["valid"]:
        raise Rejected(str(report["issues"][:1]))
    data["_maaWeekly"] = dict(questId=stage["questId"], phase=stage["phase"],
                              boxDigest=fingerprint({k: v for k, v in box.items() if k != "warnings"}))
    if farming:
        data["_maaWeekly"].update(region="CN", autoStrategy="native")
    return dict(data=data, pinned={"team": team[:3]})


def plan(root, layer, quest_id, phase, options, *, notify=lambda **kw: None, rotation=None, observed_cost=None):
    from .search import candidates

    root = Path(root).resolve()
    opts = settings(layer, quest_id, phase, options)
    if rotation is None or "costLimit" not in options:
        opts["costLimit"], _ = resolve_cost(root, options.get("costLimit"), observed_cost)
    group = opts.get("grandClass")
    is_grand = bool(grand_quest_class(quest_id, phase))
    box = _account(root, group)
    if len(box["servants"]) < 5 or not box["mysticCodes"]:
        raise EditorError("farm_box", "请登记至少五名自有从者及御主礼装。", details=box["warnings"])
    public = PublicData(root, offline=opts["offline"])
    engine = None if is_grand else Laplace(public)
    quest, source = public.quest(quest_id, phase, opts.get("jpEnemyHash"), allow_preview=is_grand)
    opts["_lottery"] = is_lottery_quest(quest)
    grand_stage, entry = stage_info(quest) if is_grand else (None, {})
    if rotation is not None and is_grand:
        if not grand_stage or grand_stage != rotation["stage"]:
            raise Rejected(entry.get("executionBlocker") or "冠位关卡或消耗与预检不一致")
        if opts.get("grandBondMode", "preset") != "preset":
            raise Rejected("冠位自动轮换只能使用本人已登记的羁绊礼装预设")
        opts["_automatic"] = True
    catalog = build_catalog(root)
    planner = BondPlanner(root, catalog)
    # Preserve the full account fingerprint for check_saved, then scope every
    # binding (including pinned cores and both sets of reserves) to this class.
    active = {k: v for k, v in box.items() if k != "warnings"}
    digest = fingerprint(active)
    box = rules.class_pool(box, planner.public, group)
    _profile(planner, box)
    warnings = list(box["warnings"])
    if opts["_lottery"]:
        warnings.append("已识别无限池活动，保留战斗必需礼装，不自动补羁绊礼装。掉落加成请使用指定作业。")
    if source == "JP":
        warnings.append("敌方编成取自日服同关同小节，关卡规则、消耗和我方数据仍取自国服。")
    trials, passed, reasons = 0, [], Counter()
    if rotation is None and box.get("accountTag"):
        from ..weekly_progress import live_caps
        opts["exclude"] = sorted(set(opts["exclude"]) | live_caps(root))
    if rotation is not None or box.get("accountTag") or is_grand:
        _exclude_caps(planner, box, opts)
    if group:
        if "attacker" in opts and planner.public.get(opts["attacker"], {}).get("classKey") not in rules.GRAND_CLASSES[group]:
            raise EditorError("farm_option", f"指定打手不符合冠位职阶 {group}，请更换打手。")
        if not box["supports"]:
            raise EditorError("farm_box", f"助战池中没有符合冠位职阶 {group} 的助战。")
        if len(box["servants"].keys() - set(opts["exclude"])) < 5:
            raise EditorError("farm_box", f"需要至少五名符合冠位职阶 {group} 的可用自有从者，请检查 BOX 和排除名单。")
    grand = None
    if is_grand and any(m.get("grand") for m in box["servants"].values()):
        grand = GrandQuest(public, box, quest)
        engine = GrandLaplace(public, grand, quest)
        warnings.extend(grand.warnings)
    if engine is None:
        if rotation is not None:
            raise Rejected("未登记本人冠位，不能自动出击或轮换")
        if opts.get("grandBondMode", "preset") != "preset":
            raise EditorError("farm_box", "本职阶未登记本人冠位，不能指定冠位羁绊礼装效果。")
        warnings.append("缺少本职阶的本人冠位登记，仅按职阶配队，未验证出战条件、伤害和场地效果。")
    else:
        warnings.append("按已建模机制和最低伤害逐面验证。国服已开放的强化本与幕间强化默认生效，缺少实测记录时属于配队假设。")
    pinned = None
    reserve = False
    if rotation is not None:
        stage = rotation["stage"]
        if not is_grand and (quest.get("warId") != stage["warId"] or quest.get("consumeType") != "ap" or
                             quest.get("consume") != stage.get("catalogAP", stage["ap"]) or quest.get("name") != stage["name"]):
            raise Rejected("关卡名称、章节或 AP 消耗与导航目录不一致")
        opts["_party"] = rotation.get("party")
        pinned = rotation.get("pinned")
        reserve = rotation["mode"] == "reserve"
        if pinned:
            # Exhaust the original core first. Re-search is allowed only when
            # explicitly configured, and still has to pass both replays.
            affected = any(m["svtId"] in opts["exclude"] and m["supportType"] != "friend"
                           for m in pinned["team"])
            if affected and reserve:
                raise Rejected("战斗核心已满绊，只换后排模式停止")
            if affected:
                pinned = None
    if grand:
        attempts = grand.candidates(candidates, quest, catalog, opts, pinned=pinned, reserve=reserve)
    else:
        pool = candidates(box, quest, catalog, opts)
        if pinned:
            pool = [pinned] if reserve else chain([pinned], pool)
        attempts = ((box, opts, candidate) for candidate in pool)
    for scoped, options, candidate in islice(attempts, opts["maxTrials"]):
        trials += 1
        notify(trials=trials, passed=0 if engine is None else len(passed), label=candidate["label"])
        try:
            result = _trial(root, planner, scoped, quest, options, engine, candidate)
            report = validate_battle(result["data"], catalog)
            if not report["valid"]:
                raise Rejected(str(report["issues"][:1]))
            if rotation is not None:
                team = result["data"]["team"]
                lineup = team["onFieldSvts"] + team["backupSvts"]
                core_size = len(candidate["team"])
                if grand:
                    # Include a mandatory Grand even when the shooter is the borrowed unit.
                    core_size = max(core_size, result["grand"]["slot"])
                result["pinned"] = {**candidate, "team": lineup[:core_size]}
                if grand:
                    result["pinned"]["grandId"] = options["_grandId"]
            passed.append(result)
            if rotation is not None and candidate is pinned:
                break
        except (Rejected, EditorError) as exc:
            if isinstance(exc, EditorError) and exc.code.startswith("farm_"):
                raise
            reasons[str(exc)[:240]] += 1
    stats = dict(trials=trials, passed=len(passed), rejections=dict(reasons.most_common(10)))
    if engine is None:
        stats.update(candidates=len(passed), passed=0)
    if not passed:
        message = "未找到符合职阶、COST 和打手条件的队伍。" if engine is None else "搜索预算内未找到可验证的打法，未创建作业。"
        if grand and not trials:
            message = "未找到可充满宝具的冠位方案，请检查打手、羁绊礼装效果和初始 NP。"
        elif grand and reasons:
            message += "最常见的原因是" + reasons.most_common(1)[0][0]
        raise EditorError("farm_no_solution", message, details=stats)
    speed = rotation is not None and rotation.get("autoStrategy") == "speed"
    passed.sort(key=lambda item: _rank(item, speed=speed, lottery=opts["_lottery"]))
    best = passed[0]
    data = best["data"]
    data["team"]["name"] = f"CN {quest['name']} · {best['label']}"[:96]
    data["quest"] = dict(id=quest_id, phase=phase, region="CN", enemyHash=quest.get("enemyHash"))
    if group:
        best["grandClass"] = group
    if is_grand:
        best.update(entry)
        best.setdefault("grand", {"verified": False})
        if not grand:
            best["executionBlocker"] = "缺少本人冠位登记，仅按职阶试算，不能自动出击。"
        best["previewOnly"] = bool(best.get("executionBlocker"))
    if not best.get("previewOnly"):
        data["_maaFarm"] = dict(region="CN", questId=quest_id, phase=phase, enemySource=source,
                                questDigest=fingerprint(quest), boxDigest=digest, count=opts["count"],
                                revision=REVISION)
        if group:
            data["_maaFarm"]["grandClass"] = group
        if grand:
            data["_maaFarm"].update(grand=best["grand"], grandStage=grand_stage)
        if rotation is None and active.get("accountTag"):
            # Bind alternate ascensions too, even those not yet owned. They share bond caps.
            owned = _owned_ids(data["team"])
            shared = {planner.canonical.get(sid, sid) for sid in owned}
            aliases = sorted(sid for sid, base in planner.canonical.items() if base in shared and sid not in owned)
            data["_maaFarm"].update(bondAliases=aliases, partyDigest=_party_digest(active, data["team"], aliases))
        data["_maaFarm"]["planDigest"] = fingerprint(data)
    return dict(best, stats=stats, summary=best["forecast"]["summary"],
                alternatives=[dict(label=r["label"], cost=r["cost"], effective=r["forecast"]["summary"]["effective"],
                                   servants=[m["svtId"] for m in r["data"]["team"]["onFieldSvts"]],
                                   **({"grand": r["grand"]} if "grand" in r else {}))
                              for r in passed[1:6]],
                questName=quest["name"], warnings=list(dict.fromkeys(warnings + best["warnings"])))


def unique_login_card(root, meta, kind, identity):
    """只为当前作业中唯一持有的卡提供选卡前证据。换入后的核验仍以画面为准。"""
    from .. import box_scan, weekly_progress
    from ..box_accounts import current
    from ..stat_import import read_details

    if kind not in ("servants", "equips") or meta.get("region") != "CN" or not meta.get("boxDigest"):
        return None
    home, account = current(root)
    if not account:
        return None
    details = read_details(home) or {}
    key = str(identity)
    roster = details.get("roster")
    if not isinstance(roster, dict) or not isinstance(roster.get(kind), dict):
        return None
    count = roster[kind].get(key)
    if type(count) is not int or count != 1:
        return None
    box = _account(root, meta.get("grandClass"))
    if (box.get("accountTag") != account["tag"]
            or fingerprint({k: v for k, v in box.items() if k != "warnings"}) != meta["boxDigest"]):
        return None
    card = box[kind].get(identity)
    if not card:
        return None
    if kind == "servants" and (card.get("remaining") == 0 or
                               (card.get("bond_limit") and card.get("bond_level") == card["bond_limit"]) or
                               identity in weekly_progress.live_caps(root)):
        return None
    row = box_scan.load(home)[kind].get(key, {})
    fields = ("lv", "limitCount", "tdLv", "skillLvs") if kind == "servants" else ("limitBreak",)
    for field in fields:
        observed = row.get("_observed", {}).get(field)
        if (not isinstance(observed, list) or not observed or observed[0] != "login"
                or field in card.get("uncertain", ())
                or field not in row or row[field] != card.get(field)):
            return None
    return card


def check_saved(root, layer, data, count):
    return _check_saved(root, layer, data, count)


def _check_saved(root, layer, data, count, *, mobile=None):
    """Both readers must pass the same BOX, stage, live bond and preset checks."""
    meta = data["_maaFarm"]
    if (not isinstance(meta, dict) or layer != "cn" or meta.get("region") != "CN"
            or type(meta.get("count")) is not int or not 1 <= meta["count"] <= LIMITS["count"][1]
            or type(count) is not int or not 1 <= count <= LIMITS["count"][1]
            or (count > meta["count"] and not meta.get("grandStage"))):
        raise EditorError("farm_stale", "执行区服或次数不符合搜索条件，请重新规划。")
    proof = {**data, "_maaFarm": {k: v for k, v in meta.items() if k != "planDigest"}}
    if meta.get("revision") != REVISION or meta.get("planDigest") != fingerprint(proof):
        raise EditorError("farm_stale", "验证后作业内容已变化，请重新搜索。")
    box = _account(root, meta.get("grandClass")) if mobile is None else mobile.account(root, meta)
    if "partyDigest" in meta:
        if (not box.get("accountTag")
                or _party_digest(box, data["team"], meta["bondAliases"]) != meta["partyDigest"]):
            raise EditorError("farm_stale", "账号或本队所用的 BOX 数据已改变，请重新搜索。")
    elif fingerprint({k: v for k, v in box.items() if k != "warnings"}) != meta["boxDigest"]:
        raise EditorError("farm_stale", "BOX 已改变，请重新搜索。")
    if box.get("accountTag"):
        from ..weekly_progress import live_caps
        owned = _owned_ids(data["team"]) | set(meta.get("bondAliases", ()))
        if owned & live_caps(root):
            raise EditorError("farm_stale", "作业中已有结算确认满绊的自有从者，请重新配队。")
    is_grand = grand_quest_class(meta["questId"], meta["phase"])
    public = PublicData(root, offline=True) if mobile is None else mobile
    quest, source = public.quest(meta["questId"], meta["phase"],
        data["quest"].get("enemyHash") if meta["enemySource"] == "JP" else None, allow_preview=bool(is_grand))
    if source != meta["enemySource"] or fingerprint(quest) != meta["questDigest"]:
        raise EditorError("farm_stale", "关卡样本有变动，请重新搜索。")
    if is_grand:
        stage, info = stage_info(quest)
        if not stage or stage != meta.get("grandStage") or meta.get("grandClass") != is_grand:
            raise EditorError("farm_stale", info.get("executionBlocker") or "冠位关卡或消耗已变更，请重新搜索。")
        try:
            summary = rules.check_grand(data)
        except ValueError as exc:
            raise EditorError("farm_stale", str(exc)) from exc
        reason = preset_blocker(box["servants"].get(summary["svtId"], {}), summary)
        if reason:
            raise EditorError("farm_stale", reason)
        if count > meta["count"]:
            # The verified one-turn Grand chain stays fixed. Only the bond
            # forecast depends on run count. Recompute it against this BOX
            # at preview and launch, without mutating the signed plan.
            planner = BondPlanner(root, build_catalog(root))
            _profile(planner, box)
            opts = {"exclude": []}
            _exclude_caps(planner, box, opts)
            team = data["team"]
            owned = _owned_ids(team)
            if not owned <= box["servants"].keys() or owned.intersection(opts["exclude"]):
                raise EditorError("farm_stale", "本队有缺失或已满绊的自有从者，请重新配队。")
            forecast = _forecast(planner, team["onFieldSvts"] + team["backupSvts"],
                                 box, quest["bond"], count, public)
            return forecast["summary"]
    elif "grandStage" in meta or "grand" in meta:
        raise EditorError("farm_stale", "关卡编号与冠位作业不符，请重新搜索。")
