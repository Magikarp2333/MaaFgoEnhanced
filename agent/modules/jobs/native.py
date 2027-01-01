"""Job specifications, risk descriptions and pipeline options for named operations."""
from dataclasses import dataclass, field

from ..box.stages import stage_for
from ..events.plan import EventPlan, MODES
from ..farm.team import check_grand

if __package__ and __package__.endswith(".modules.jobs"):
    from ...battle.core.tactics import fields, require
else:
    from battle.core.tactics import fields, require


KINDS = {
    "weekly": "国服终端读取周常并逐场复核、换本和配队。会另存作业、调整游戏队伍并消耗自然 AP，不领奖。",
    "farm_rotate": "从国服终端自动选关、编队和周回，满绊后按策略换人。通用挂机不做伤害模拟。会另存作业并消耗自然 AP，部分冠位关卡还需风暴罐。",
    "project": "按顺序执行本机项目任务或内置任务。核对 validation.steps、所需资源和风险后再启动。",
    "story": "国服当前主线地图或队伍页按 NEXT 推进，可跳过剧情，按关前满绊设置检查或修改当前队伍。只用自然 AP。",
    "strengthening": "国服强化列表、助战或队伍页起步，按关前满绊设置检查或修改当前队伍。只用自然 AP。",
    "battle": "从同关周回入口执行作业，消耗 AP，按作业额度补体、令咒和梦火。手动编队仍可能调整站位。",
    "formation": "从编队页按作业修改当前队伍，不进本。",
    "inventory": "数据导入从国服终端核验好友 ID 后按选定范围读取，会调整筛选和排序。常规库存与高级扫描保留原入口。不会出击或强化。",
    "tower": "从爬塔页自动编队和战斗，可能消耗 AP 和从者出战次数。",
    "ooku": "从大奥地图选路并战斗，可能消耗 AP，可选跳过剧情。",
    "chocolate": "从巧克力兑换页按批次消耗活动道具，十连一批。",
    "mine": "从挖矿页消耗工具，按挖掘或一键领取次数计数，可选探测和重置。",
}


def policy_info(policy):
    return {"refills": policy.apples, "refillReserves": policy.refill_reserves,
            "seals": policy.seals, "flames": policy.flame_targets,
            "flameLimits": policy.flame_limits, "drops": policy.drop_goals, "recovery": policy.recovery}


def configure_storm_budget(plan, stage, options):
    """Bound mandatory entry fees. Optional storm pod use stays disabled."""
    limit = options.get("maxStormPods", 0)
    require(type(limit) is int and 0 <= limit <= 999, "风暴罐上限须为 0～999 的整数")
    if not stage:
        require(limit == 0, "仅已验证的冠位钻研战和白纸化地球关卡可指定风暴罐额度")
        return
    total = stage["stormPods"] * plan.count
    plan.policy.update(maxStormPods=limit, stormPodsRequired=total, apRequired=stage["ap"] * plan.count)
    if total > limit:
        plan.blockers.append(f"本批需 {total} 个风暴罐，超过上限 {limit}，请核对 maxStormPods")


def preview_risks(kind, policy, options):
    """Describe potential effects using the effective, restricted policy, never a spending grant."""
    rows = []

    def add(code, label, **details):
        rows.append({"code": code, "label": label, **details})

    if kind in ("battle", "story", "strengthening", "tower", "ooku", "weekly", "farm_rotate"):
        if "apRequired" in policy:
            add("ap", f"本批出击最多消耗 {policy['apRequired']} AP", amount=policy["apRequired"])
        else:
            add("ap", "出击可能消耗 AP")
    if policy.get("stormPodsRequired"):
        add("storm", f"本批出击最多消耗 {policy['stormPodsRequired']} 个风暴罐",
            amount=policy["stormPodsRequired"], limit=policy["maxStormPods"])
    if policy.get("stormPodExchange"):
        add("mana_prisms", f"库存用完后分批兑换最多 {policy['stormPodExchange']} 个风暴罐，"
            f"每个 10 绿方块，合计最多 {policy['maxManaPrisms']} 绿方块。请从国服终端首页启动。",
            amount=policy["maxManaPrisms"], limit=policy["stormPodExchange"])
    if kind in ("formation", "battle", "tower", "weekly", "farm_rotate") or (
            kind in ("story", "strengthening") and options.get("bondHandling") != "check"):
        add("formation", "可能改变当前编队或站位")
    if kind == "inventory":
        add("inventory", "会调整筛选和排序，可能切换账号库存或更新本地记录")
    if kind == "tower":
        add("fatigue", "可能消耗从者出战次数")
    if kind == "story" or options.get("skip"):
        add("skip", "可能跳过剧情")
    if kind == "chocolate":
        add("exchange", "消耗活动道具", batches=options["limit"], ten=options.get("ten", False))
    if kind == "mine":
        add("mine", "可能消耗挖掘工具", operations=options["limit"])
        if options.get("resets") and not options.get("oneClick"):
            add("reset", "可能重置矿区", limit=options["resets"])
    for item, limit in policy.get("refills", {}).items():
        if limit:
            if item == "colorful":
                add("quartz", "彩苹果会消耗圣晶石", limit=limit)
            else:
                add("apples", "苹果补体", item=item, limit=limit, reserve=policy.get("refillReserves", {}).get(item))
    if policy.get("seals"):
        add("seals", "可能消耗令咒", limit=policy["seals"])
    flames = {str(slot): n for slot, n in policy.get("flameLimits", {}).items() if n}
    if flames and policy.get("flames"):
        add("flame", "可能消耗梦火", slotLimits=flames)
    if policy.get("recovery"):
        add("recovery", "异常时可能重启游戏")
    return rows


@dataclass
class JobSpec:
    kind: str
    fusion: dict
    name: str | None = None
    hash: str | None = None
    entry: str = ""
    action: str = ""
    override: dict = field(default_factory=dict)
    count: int = 1
    snapshot: dict | None = None
    policy: dict = field(default_factory=dict)
    validation: dict = field(default_factory=dict)
    blockers: list = field(default_factory=list)
    icons: set = field(default_factory=set)
    battle_options: dict = field(default_factory=dict)
    recovery_from: str | None = None
    request_id: str | None = None
    steps: list = field(default_factory=list)
    risks: list = field(default_factory=list)
    route: dict = field(default_factory=dict)

    def describe(self, options, *, configured, state, layer, device):
        if self.kind in ("story", "strengthening"):
            options = self.battle_options.copy()
        elif self.kind == "battle" and "stormPodsRequired" in self.policy:
            options = {**options, "stopOnBondMax": True, "maxStormPods": self.policy["maxStormPods"]}
        blocked = self.blockers.copy()
        if not configured:
            blocked.append("未绑定设备，当前只能预览")
        if state["status"] in ("starting", "running", "stopping"):
            blocked.append("已有原生任务正在运行")
        elif state.get("cleanupPending"):
            blocked.append("上一个原生任务仍在清理，请稍后重新预览")
        elif state.get("externalBusy") or state.get("lockUnavailable") or state["status"] in ("external_busy", "lock_unavailable"):
            blocked.append(state.get("busyReason") or "外部占用或无法核实原生任务锁")
        risks = self.risks if self.kind == "project" else preview_risks(self.kind, self.policy, options)
        if self.kind in ("weekly", "farm_rotate") and self.validation.get("boxOCR"):
            risks.append({"code": "inventory", "label": "快照有缺项，将调整筛选和排序并用双帧 OCR 补充本账号练度"})
        return {"kind": self.kind, "layer": layer, "device": device,
                "risks": risks, "riskLabels": [item["label"] for item in risks],
                "name": self.name, "hash": self.hash, "count": self.count, "options": options,
                "fusion": self.fusion, "policy": self.policy, "validation": self.validation,
                "requiredTemplates": sorted(self.icons),
                "canStart": not blocked, "blockers": blocked,
                "effects": ("从国服终端核对账号，先刷库存，再用绿方块分批兑换。商店售罄并用完库存或达到本次上限后停止。"
                            if self.policy.get("stormPodExchange") else KINDS[self.kind])}


def project_templates(kind, data, policy, layer, *, spell_error="令咒动作需要国服和本机正额度，仅同关周回可用"):
    """Derive template paths and spell blockers from a validated project and effective policy."""
    icons, blockers = set(), []

    def walk(node):
        if isinstance(node, list):
            for item in node:
                walk(item)
        elif isinstance(node, dict):
            if "code" in node:
                icons.add(f"codes/{node['code']}.png")
            for _, tag, _ in node.get("statuses", ()):
                icons.add(f"status/{tag}.png")
            if "spell" in node and (layer != "cn" or not policy.get("seals")):
                blockers.append(spell_error)
            for item in node.values():
                walk(item)

    if kind in ("battle", "tower", "ooku"):
        walk((data.get("delegate") or {}).get("maaTactics"))
    if kind in ("battle", "formation"):
        team = data.get("team") or {}
        members = (team.get("onFieldSvts") or []) + (team.get("backupSvts") or [])
        for member in filter(None, members):
            if kind == "battle":
                if member.get("maaFriendOnly"):
                    icons.add("support/friend.png")
                icons.update("support/" + tag for tag in member.get("maaTags") or [])
            if member.get("maaVerifyGrand"):
                for key in ("equip1", "equip2", "equip3"):
                    eid = (member.get(key) or {}).get("id")
                    if eid:
                        icons.add(f"grand/{eid}.png")
    if kind == "battle":
        icons.update(f"drops/{name}.png" for name in policy.get("drops", {}))
        recovery = policy.get("recovery") or {}
        for key, suffix in (("launcher", "launcher"), ("frozenSeconds", "frozen")):
            if recovery.get(key):
                icons.add(f"recovery/{recovery['layer']}-{suffix}.png")
    return icons, blockers


def _strict_farm(plan, data, layer, members):
    """Keep an offline, one-NP-chain-per-wave proof intact through the actual run."""
    farm = data["_maaFarm"]
    require(isinstance(farm, dict) and layer == "cn" and farm.get("region") == "CN",
            "自动配队作业仅支持国服，请核对实例区服")
    require(all(type(farm.get(k)) is int and farm[k] > 0 for k in ("questId", "phase")),
            "自动配队作业缺少关卡编号或小节")
    require(plan.battle_options["automatic"] is True, "自动配队作业必须开启自动编队")
    require(len(members) == 6 and all(m and m.get("svtId") for m in members)
            and sum(m.get("supportType") == "friend" for m in members) == 1
            and all(m.get("supportType", "none") in ("friend", "none") for m in members),
            "自动配队作业需要六名指定从者和唯一指定助战")
    grand = "grand" in farm or "grandStage" in farm
    if grand:
        check_grand(data)
    else:
        require(not any(m.get("grandSvt") for m in members), "自动配队缺少已核验的冠位预设")
    require(not any((m.get("equip1") or {}).get("candidates") for m in members),
            "自动配队作业不能随意替换已核验的礼装")
    attacks = [a for a in data.get("actions", []) if a.get("type") == "attack"]
    require(1 <= len(attacks) <= 3 and data["actions"][-1]["type"] == "attack"
            and all(a.get("attacks") and not a.get("maaExtraTurns") and all(
                c.get("isTD") is True and type(c.get("svt")) is int for c in a["attacks"]
            ) for a in attacks) and not (data.get("delegate") or {}).get("maaTactics"),
            "自动配队仅支持每波一回合且指定宝具的固定作业")

    require(not grand or len(attacks) == 1, "冠位自动出击仅支持已验证的一回合宝具链")
    _verified_formation(plan, grand=grand)
    if grand and farm["grandStage"]["stormPods"] == 1:
        # 入场固定扣罐的冠位关卡，队伍确认页可能只有茶壶开关。
        plan.override["原生战斗-风暴罐配置"]["attach"]["grand_entry_pod"] = True
    plan.override[plan.entry]["action"]["param"]["custom_action_param"]["farm_strict"] = True


def _verified_formation(plan, *, weekly=False, grand=False):
    # Starting on a preselected formation would bypass checks on the support's
    # skills, NP, CE and level. Re-entry must use the same support filter.
    nodes = plan.override
    nodes["点击关卡"] = {"enabled": False}
    nodes["原生自动战斗_首场已在战斗"] = {"enabled": False}
    nodes["进本流程"] = {"next": ["Chaldea助战action"], "on_error": []}
    nodes["连续出击-进本轮询"] = {"next": ["[JumpBack]全局-战前吃体力", "连续出击-助战界面"]}
    nodes["进本-编队限制配置"] = {"attach": {"auto_handle_restrictions": False}}
    nodes["进本-队伍确认"] = {"next": ["进本-编队处理"]}
    nodes["Chaldea助战action"]["attach"].update(farm_strict=True, fallback_after_refresh=False)
    nodes["Chaldea助战action"]["next"] = [
        "全局-支援不存在", "[JumpBack]进本-关闭告知弹窗", "[JumpBack]进本-攻略提示关闭",
        "进本-队伍确认", "进本-战斗主界面已出现",
    ]
    formation = nodes["执行自动编队"]
    formation["attach"].update(farm_strict=True, auto_equip=True, use_support_substitution=False)
    formation["next"] = ["自动编队完成"]
    nodes["执行羁绊补齐自动编队"]["attach"]["bond_completion_enabled"] = False
    nodes[plan.entry]["attach"].update(bond_rotation_mode="off", bond_flame_enabled=False)
    if grand:
        # Only the first, manually selected support page proves the fixed route.
        # Re-entering via "last quest" would bypass the exact stage check.
        nodes[plan.entry]["attach"]["verify_party_each_battle"] = False
        for node in ("Chaldea助战action", "执行自动编队"):
            nodes[node]["attach"]["farm_grand"] = True
    if weekly:
        nodes[plan.entry]["action"]["param"]["custom_action_param"]["weekly_native"] = True
        for node in ("Chaldea助战action", "执行自动编队"):
            nodes[node]["attach"]["weekly_native"] = True
    nodes["原生战斗-风暴罐配置"] = {"attach": {"use_storm_pod": False}}
    nodes["原生战斗-茶壶配置"] = {"attach": {"use_teapot": False}}


def _spectrum_alpha(plan):
    """Only enter a previously confirmed 40 AP M-Spectrum row. Never try another quest."""
    plan.battle_options["spectrumAlpha"] = True
    plan.override[plan.entry]["attach"].update(raid_qp_guard=True, bond_flame_enabled=False)
    plan.icons.add("support/friend.png")
    plan.override["Chaldea助战action"]["attach"].update(
        cn_grand_friend_only=True, fallback_after_refresh=False, max_swipes_before_refresh=15)
    plan.override["点击关卡"] = {"next": ["进本-点击上一次关卡"], "timeout": 12000, "on_error": []}
    plan.override["连续出击-进本轮询"] = {"next": [
        "[JumpBack]全局-战前吃体力", "连续出击-助战界面",
        "[JumpBack]进本-点击上一次关卡", "[JumpBack]进本-关闭告知弹窗"], "on_error": []}
    plan.override["进本-点击上一次关卡"] = {
        "recognition": {"type": "And", "param": {"box_index": 0, "all_of": [
            {"recognition": {"type": "TemplateMatch", "param": {
                "template": "battle/上次执行.png", "roi": [590, 128, 153, 113], "threshold": .90}}},
            {"recognition": {"type": "OCR", "param": {
                "roi": [728, 158, 358, 69], "expected": "光谱.*追忆战", "threshold": .84}}},
            {"recognition": {"type": "OCR", "param": {
                "roi": [769, 232, 127, 64], "expected": "40", "threshold": .85}}},
        ]}},
        "action": {"type": "Click", "param": {"target": [895, 224, 6, 6]}},
        "next": ["[JumpBack]全局-战前吃体力", "增强-光谱等待助战"], "on_error": [], "post_delay": 700,
    }
    plan.override["增强-光谱等待助战"] = {
        "recognition": {"type": "Or", "param": {
            "any_of": ["助战刷新-技能显示按钮", "助战选择-界面标题锚点"]}},
        "next": [], "on_error": [], "timeout": 18000}


def _guarded_quest(plan, layer, opts):
    fields(opts, "count bondHandling")
    require(layer == "cn", "自然体力主线和强化本仅支持国服")
    count = opts.get("count", 1)
    mode = opts.get("bondHandling", "box")
    require(type(count) is int and 1 <= count <= 999, "推进上限必须为 1～999")
    require(mode in ("check", "reserve", "box"), "关前满绊处理必须为 check、reserve 或 box")
    plan.count = count
    plan.entry, plan.action = (("自动推主线调度", "auto_main_story") if plan.kind == "story"
                               else ("挑战强化本调度", "challenge_strengthening"))
    plan.battle_options = {"count": count, "bondHandling": mode}
    plan.policy = {"refills": {}, "seals": 0, "flameLimits": {}, "recovery": {}}
    settings = {"quest_limit": count, "battle_mode": "native", "auto_handle_restrictions": False,
                "bond_preflight": mode}
    plan.override = {
        "主线-配置": {"attach": {**settings, "use_spirit_stone": False, "retry_without_spirit_stone": False}},
        "强化-配置": {"attach": settings},
        "全局-战前吃体力": {"next": ["全局-体力不足"], "on_error": []},
        "原生战斗-茶壶配置": {"attach": {"use_teapot": False}},
        "原生战斗-风暴罐配置": {"attach": {"use_storm_pod": False}},
    }


def configure_task(plan, layer, opts, members, *, has_project, import_task):
    """Apply a named non-battle job without reading files or running the pipeline."""
    kind = plan.kind
    if kind == "inventory" and isinstance(opts, dict) and "importScope" in opts:
        fields(opts, "importScope")
        require(layer == "cn", "数据导入仅支持国服")
        plan.entry, plan.action = import_task, "scan_cn_box"
        plan.override = {plan.entry: {"attach": {"stage": stage_for(opts["importScope"])}}}
    elif kind == "inventory" and isinstance(opts, dict) and "boxStage" in opts:
        fields(opts, "boxStage pageLimit detailLimit")
        stage = opts["boxStage"]
        require(layer == "cn" and stage in ("bind", "bind_legacy", "full", "resume", "repair", "levels", "skills", "append", "np", "mystic",
                                                     "equips", "details", "rank", "interlude"), "需指定国服 Box 页面")
        page, limit = opts.get("pageLimit", 0), opts.get("detailLimit", 0)
        require(type(page) is int and 0 <= page <= 400 and type(limit) is int and 0 <= limit <= 1000
                and (not limit or stage in ("details", "full", "repair", "resume"))
                and (not page or stage not in ("levels", "equips", "details", "full", "repair", "resume", "bind", "bind_legacy")),
                "Box 分页或详情上限无效")
        plan.entry, plan.action = "国服Box练度扫描", "scan_cn_box"
        plan.override = {plan.entry: {"attach": {"stage": stage, "page_limit": page, "detail_limit": limit}}}
    elif kind == "inventory":
        fields(opts, "scope bondOnly")
        scope, bond = opts.get("scope", "both"), opts.get("bondOnly", False)
        require(scope in ("both", "servants", "equips") and type(bond) is bool and not (bond and scope == "servants"),
                "库存范围或羁绊礼装选项无效")
        plan.entry, plan.action = "构建个人从者礼装库", "build_player_inventory"
        plan.override = {"个人库存-执行构建": {"attach": {
            "scan_servants": scope != "equips", "scan_equips": scope != "servants", "bond_equips_only": bond}}}
    elif kind == "formation":
        require(any(members), "自动编队需要指定队伍")
        fields(opts, "autoEquip substituteSupport")
        require(all(type(v) is bool for v in opts.values()), "自动编队开关无效")
        plan.entry, plan.action = "自动编队", "auto_formation_from_chaldea"
        plan.override = {"执行自动编队": {"attach": {"chaldea_import_source": plan.name,
                         "auto_equip": opts.get("autoEquip", True),
                         "use_support_substitution": opts.get("substituteSupport", False)}, "next": [], "on_error": []}}
    else:
        require(kind in MODES.values(), "未知活动")
        require("project" not in opts, "请在顶层提供作业 name 和 hash")
        settings = dict(opts)
        if kind == "mine":
            settings.setdefault("oneClick", False)  # replace the pipeline default even in filtered mode
        if has_project:
            settings["project"] = plan.name
        event = EventPlan(kind, settings)
        plan.entry = next(node for node, mode in MODES.items() if mode == kind)
        plan.action, plan.count = "native_event", event.limit
        plan.override = {plan.entry: {"attach": settings}}
        plan.icons.update(f"events/{kind}/{name}.png" for name in event.required_icons())
