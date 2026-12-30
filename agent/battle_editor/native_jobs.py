"""Build only named MaaFgo jobs. MCP input never supplies a node, file path or override."""

from battle.core.tactics import fields, require
from battle.perception.config import fusion_default
from battle.runtime.run_policy import parse_policy, read_settings, restrict_policy, verify_raid_policy

from .data_import import TASK as IMPORT_TASK
from .local_runner import build_override
from .storage import within


if __package__ and __package__.endswith(".battle_editor"):
    from ..modules.jobs.native import (
        KINDS, JobSpec, policy_info, preview_risks, configure_task, _guarded_quest, _spectrum_alpha,
        _strict_farm, _tactical_checks, _verified_formation, configure_storm_budget
    )
else:
    from modules.jobs.native import (
        KINDS, JobSpec, policy_info, preview_risks, configure_task, _guarded_quest, _spectrum_alpha,
        _strict_farm, _tactical_checks, _verified_formation, configure_storm_budget
    )


def fusion_defaults(root, layer):
    return {"cards": layer == "cn" and fusion_default(root, "card"),
            "np": layer == "cn" and fusion_default(root, "np"),
            "equip": True}


class Job(JobSpec):
    def preview(self, runner, options):
        return self.describe(options, configured=runner.configured, state=runner.status(),
                             layer=runner.layer, device=runner.device or runner.window)

    def check_icons(self, root):
        if not self.icons:
            return
        from .tactics_settings import inspect_template
        for icon in sorted(self.icons):
            group, name = icon.rsplit("/", 1)
            check = inspect_template(root, group, name)
            if not check["ok"]:
                self.blockers.append(check["reason"] + " " + icon)


def _battle(plan, project, runner, opts, members):
    fields(opts, "count automatic limits useCurrentTeam stopOnBondMax supportRefreshInterval spectrumAlpha maxStormPods")
    farm = project["data"].get("_maaFarm")
    stage = farm.get("grandStage") if isinstance(farm, dict) else None
    if stage:
        require(not opts.get("spectrumAlpha"), "冠位钻研战不能使用光谱模式")
        opts = {**opts, "stopOnBondMax": True}
    plan.count = opts.get("count", 1)
    use_current = opts.get("useCurrentTeam", False)
    require(type(use_current) is bool and use_current == (not any(members)),
            "仅未指定编队的策略作业需显式设置 useCurrentTeam 为 true")
    require(not (use_current and opts.get("automatic")), "无编队作业不能自动编队")
    plan.battle_options = {"automatic": opts.get("automatic", False), "useCurrentTeam": use_current}
    support = any(m and m.get("supportType") == "friend" for m in members)
    plan.entry, plan.override = build_override(runner.root, plan.name, plan.count, opts.get("automatic", False), support)
    plan.action = "auto_battle_repeat"
    if "spectrumAlpha" in opts:
        require(type(opts["spectrumAlpha"]) is bool, "光谱追忆战模式无效")
        if opts["spectrumAlpha"]:
            friends = [m for m in members if m and m.get("supportType") == "friend"]
            require(runner.layer == "cn" and len(friends) == 1 and friends[0].get("grandSvt") is True
                    and opts.get("stopOnBondMax") is True and not opts.get("automatic"),
                    "光谱模式需要国服、指定冠位好友助战、已核对编队和满绊停止")
            _spectrum_alpha(plan)
    if "supportRefreshInterval" in opts:
        interval = opts["supportRefreshInterval"]
        require(support and type(interval) is int and 1 <= interval <= 999, "刷新间隔需要指定助战与 1～999 场")
        plan.battle_options["supportRefreshInterval"] = interval
        plan.override[plan.entry]["attach"].update(support_refresh_enabled=True, support_refresh_interval=interval)
    if use_current:
        # Retain the pipeline's own current-team route without installing a formation check.
        plan.override = {plan.entry: plan.override[plan.entry]}
    if "stopOnBondMax" in opts:
        require(type(opts["stopOnBondMax"]) is bool, "满绊停止开关无效")
        plan.battle_options["stopOnBondMax"] = opts["stopOnBondMax"]
        if opts["stopOnBondMax"]:
            plan.override["结算-羁绊满停止"] = {"enabled": True}
            plan.override["战斗_胜利"] = {"recognition": {"type": "Or", "param": {
                "any_of": ["战斗_战后RESULT", "羁绊结算-页面", "羁绊结算-升级展示", "战斗_战利品弹窗"]}}}
            plan.override["原生自动战斗-羁绊停止配置"] = {"attach": {
                "native_bond_stop_mode": "slots", "native_bond_stop_slot": 0, "review_obscured_bond_cap": True,
                **{f"native_bond_stop_slot_{i}": True for i in range(1, 7)}}}
    for m in filter(None, members):
        if m.get("maaFriendOnly"):
            plan.icons.add("support/friend.png")
        for tag in m.get("maaTags") or []:
            plan.icons.add("support/" + tag)
    raw = read_settings(within(runner.root / "config/Tactics/projects" / plan.name, runner.root))
    if raw is not None:
        parse_policy(raw, runner.root / "config/Battle" / plan.name)
    limits = opts.get("limits", {})
    if "_maaFarm" in project["data"]:
        _strict_farm(plan, project["data"], runner.layer, members)
    if "_maaWeekly" in project["data"]:
        require(runner.layer == "cn" and opts.get("automatic") is True and opts.get("stopOnBondMax") is True
                and plan.count == 1 and not project["data"].get("actions"), "周常原生编队仅支持逐场核验")
        _verified_formation(plan, weekly=True)
    if "_maaFarm" in project["data"] or "_maaWeekly" in project["data"]:
        # Bind even a new file with no prior policy to its digest. The agent
        # verifies it on each battle and explicitly disables AP replenishment.
        restrict_policy(raw, limits, plan.hash)
        limits = {**limits, "refills": {}, "flameLimits": {}, "seals": 0, "disableRecovery": True}
    if opts.get("spectrumAlpha"):
        require(isinstance(limits, dict), "需要本批次资源额度")
        limits = {"refills": {}, "flameLimits": {}, "seals": 0, "disableRecovery": True, **limits}
    effective = restrict_policy(raw, limits, plan.hash)
    plan.snapshot = {"name": plan.name, "hash": plan.hash, "policy": raw, "limits": limits}
    if effective is None:
        configure_storm_budget(plan, stage, opts)
        return
    policy = parse_policy(effective, runner.root / "config/Battle" / plan.name)
    if opts.get("spectrumAlpha"):
        verify_raid_policy(policy)
    plan.policy = policy_info(policy)
    configure_storm_budget(plan, stage, opts)
    if policy.flame_targets and any(policy.flame_limits.values()):
        attach = plan.override[plan.entry]["attach"]
        attach["bond_flame_enabled"] = True
        for slot in range(1, 7):
            attach[f"bond_flame_slot_{slot}"] = policy.flame_limits.get(slot, 0) > 0
    plan.icons.update(f"drops/{name}.png" for name in policy.drop_goals)
    if policy.recovery:
        require(runner.window is None and policy.recovery["layer"] == runner.layer, "重启设置与控制器或区服不符")
        for key, suffix in (("launcher", "launcher"), ("frozenSeconds", "frozen")):
            if policy.recovery.get(key):
                plan.icons.add(f"recovery/{runner.layer}-{suffix}.png")


def build_job(runner, args, project=None, *, weekly_native=False):
    kind = args["kind"]
    require(kind in KINDS, "未知原生任务")
    require(kind not in ("battle", "formation") or project, "此任务需要作业 name 和 hash")
    require(not project or kind in ("battle", "formation", "tower", "ooku"), "此任务不接收作业")
    opts, fusion = args.get("options", {}), args.get("fusion", {})
    fields(fusion, "cards np equip")
    require(all(type(v) is bool for v in fusion.values()), "融合开关必须为布尔值")
    plan = Job(kind, {**fusion_defaults(runner.root, runner.layer), **fusion})
    if kind == "project":
        from .project_tasks import build_project
        require(not (runner.layer != "cn" and (plan.fusion["cards"] or plan.fusion["np"])),
                "普通卡与宝具融合仅支持国服")
        return build_project(plan, runner, opts)
    members = []
    if project:
        plan.name, plan.hash = project["name"], project["hash"]
        if "_maaWeekly" in project["data"]:
            require(weekly_native and kind == "battle" and "_maaFarm" not in project["data"],
                    "自动周常的动态队伍仅支持周常调度")
        if "_maaFarm" in project["data"]:
            require(kind == "battle", "已验证的自动配队作业仅支持同关周回入口")
        team = project["data"].get("team")
        if team:
            members = team["onFieldSvts"] + team["backupSvts"]
    if kind in ("weekly", "farm_rotate"):
        from .farm.automation import configure
        configure(plan, runner, opts)
    elif kind == "battle":
        _battle(plan, project, runner, opts, members)
    elif kind in ("story", "strengthening"):
        _guarded_quest(plan, runner.layer, opts)
    else:
        configure_task(plan, runner.layer, opts, members, has_project=bool(project), import_task=IMPORT_TASK)
    if project and kind in ("battle", "formation"):
        for m in filter(None, members):
            if m.get("maaVerifyGrand"):
                for key in ("equip1", "equip2", "equip3"):
                    eid = (m.get(key) or {}).get("id")
                    if eid:
                        plan.icons.add(f"grand/{eid}.png")
    if kind in ("tower", "ooku", "battle", "story", "strengthening", "weekly", "farm_rotate"):
        if project:
            _tactical_checks(plan, (project["data"].get("delegate") or {}).get("maaTactics"), runner.layer)
        require(runner.layer == "cn" or not (plan.fusion["cards"] or plan.fusion["np"]), "普通卡与宝具融合仅支持国服")
        if plan.fusion["cards"]:
            from battle.perception.card_fusion import assets_ready
            if not assets_ready(runner.root):
                plan.blockers.append("普通卡融合不可用，请检查随包识别素材和 config/card_fusion.json，或本次设置 fusion.cards=false")
    plan.check_icons(runner.root)
    return plan
