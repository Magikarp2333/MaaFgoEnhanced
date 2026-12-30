"""MFW Custom Action 入口：原生自动战斗（V1b）。

与 bbc_action 并列，作为可选战斗后端；不与 bbc_* 相互 import。
默认不改变现有 pipeline，需在节点显式使用 custom_action="auto_battle"。

节点参数（custom_action_param，JSON）示例：
  {"strategy_profile":"farm-safe-v1","max_turns":20,"save_evidence":true}
  {"chaldea_import_source":"<链接/ID/压缩数据>", "max_turns":20}
"""
import copy
import os
import sys
from dataclasses import replace

# 让 agent/battle 可作为顶层包导入（main.py 只把 custom 目录加进了 path）
_AGENT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _AGENT_DIR not in sys.path:
    sys.path.insert(0, _AGENT_DIR)

from maa.agent.agent_server import AgentServer
from maa.context import Context
from maa.custom_action import CustomAction
from maa.custom_recognition import CustomRecognition
from maa.event_sink import NotificationType
from maa.tasker import TaskerEventSink

import mfaalog
import battle_share
from modules.battle import settings
from modules.battle.settings import (
    manual_strategy as _manual_advanced_strategy_param,
    without_formation_strategy as _without_formation_strategy,
)
from battle_share import TeamFetchError, warn_ignored_rotation as _warn_ignored_rotation
from battle.core.decider import RuleDecider
from battle.core.advanced_strategy import advanced_strategy_to_param
from battle.core.models import (BattlePlan, CONTINUOUS_FORMATION_SOURCE, DEFERRED_FORMATION_SLOT_REASON,
                                OrderChangeAction, RetireAction, UNCONFIGURED_RESERVE_REASON)
from battle.core.special_skills import SpecialSkillChoiceError
from battle.core.plan_parser import (_load_action_param, _parse_battle_policy,
                                    _parse_native_card_strategy, _parse_plan,
                                    _parse_strategy_profile)
from battle.data.chaldea_converter import convert_chaldea_actions_to_battle_plan
from battle.data.chaldea_roster import (PlannedBondFormation, is_empty_member,
                                         laplace_replay_slots, rotation_enabled)
from battle.data.servant_identity import canonical_servant_id
from battle.runtime.runtime import (AutoBattleRuntime, BattleResult, STARTUP_FRONTLINE_PLAN_MISMATCH,
                                    STARTUP_FRONTLINE_UNCONFIRMED)
from battle.runtime.preset_fallback import recover_for_default_battle
from battle.runtime.hellish_trial import (HellishTrialDecider, HellishTrialRuntime,
                                         trial_config_from_source)
from battle.runtime.formation_session import (context_session, restriction_settings,
                                               session_override, sessions)
from battle.runtime.bond_stop_state import bond_stops
from battle.runtime.skill_confirmation_reminder import skill_confirmation_reminders
from bond_stop_action import (CONFIG_NODE as BOND_STOP_CONFIG_NODE, inspect_victory_settlement,
                              save_visible_bond_max, skip_bond_check_for_restricted_formation)
from chaldea import fetch_share_data, try_read_cached_share


@AgentServer.tasker_sink()
class FormationTaskLifecycle(TaskerEventSink):
    """与 BBC 停止监听并列，维护编队和任务提醒内存，不控制游戏/进程。"""

    def on_tasker_task(self, tasker, noti_type, detail):
        if detail.entry == "MaaTaskerPostStop":
            sessions.stop_owner(detail.uuid)
            skill_confirmation_reminders.stop_owner(detail.uuid)
        elif noti_type == NotificationType.Starting:
            sessions.task_started(detail.task_id, detail.uuid)
            skill_confirmation_reminders.task_started(detail.task_id, detail.uuid)
        elif noti_type in (NotificationType.Succeeded, NotificationType.Failed):
            sessions.finish(detail.task_id)
            skill_confirmation_reminders.finish(detail.task_id)


@AgentServer.custom_action("begin_native_formation_session")
class BeginNativeFormationSession(CustomAction):
    def run(self, context: Context, argv: CustomAction.RunArg):
        root, token = context_session(context)
        # repeat(count=1) 也走单场调度，必须继续使用外层显式创建的会话。
        if not sessions.valid(root, token, repeat=True):
            token = sessions.begin(root)
        try:
            if context.tasker.stopping or not context.override_pipeline(session_override(token, context)):
                raise ValueError("cannot install native formation session")
            return CustomAction.RunResult(success=True)
        except Exception as exc:
            sessions.finish(root, token)
            mfaalog.error(f"[初始编队] 会话初始化失败: {exc}")
            return CustomAction.RunResult(success=False)


@AgentServer.custom_action("remember_continuous_formation")
class RememberContinuousFormation(CustomAction):
    def run(self, context: Context, argv: CustomAction.RunArg):
        root, token = context_session(context)
        if context.tasker.stopping:
            return CustomAction.RunResult(success=False)
        if sessions.valid(root, token, repeat=True):
            retained = sessions.prepare_continuation(root, token)
            mfaalog.info(f"[初始编队] 连续出击初始编队已保留={retained}；等待本次助战选择")
        return CustomAction.RunResult(success=True)


@AgentServer.custom_action("confirm_continuous_first_support")
class ConfirmContinuousFirstSupport(CustomAction):
    def run(self, context: Context, argv: CustomAction.RunArg):
        if context.tasker.stopping:
            return CustomAction.RunResult(success=False)
        root, token = context_session(context)
        if sessions.confirm_continuous_first_support(root, token) is not None:
            mfaalog.info("[羁绊结算] 连续出击已选首个助战并进入战斗，已沿用自有从者号位")
        return CustomAction.RunResult(success=True)


@AgentServer.custom_recognition("formation_restriction_enabled")
class FormationRestrictionEnabled(CustomRecognition):
    def analyze(self, context: Context, argv: CustomRecognition.AnalyzeArg):
        if restriction_settings(context).get("auto_handle_restrictions") is True:
            return CustomRecognition.AnalyzeResult(box=(0, 0, 1, 1), detail="restriction_enabled")
        return None


@AgentServer.custom_recognition("formation_unclassified_notice_allowed")
class FormationUnclassifiedNoticeAllowed(CustomRecognition):
    def analyze(self, context: Context, argv: CustomRecognition.AnalyzeArg):
        settings = restriction_settings(context)
        if (settings.get("managed_formation_restrictions") is not True
                or settings.get("auto_handle_restrictions") is True):
            return CustomRecognition.AnalyzeResult(box=(0, 0, 1, 1), detail="notice_allowed")
        return None


@AgentServer.custom_recognition("formation_restriction_marked")
class FormationRestrictionMarked(CustomRecognition):
    def analyze(self, context: Context, argv: CustomRecognition.AnalyzeArg):
        if restriction_settings(context).get("auto_handle_restrictions") is not True:
            return None
        root, token = context_session(context)
        if sessions.valid(root, token) and sessions.restricted(root, token):
            return CustomRecognition.AnalyzeResult(box=(0, 0, 1, 1), detail="restriction_marked")
        return None


@AgentServer.custom_action("mark_native_formation_restricted")
class MarkNativeFormationRestricted(CustomAction):
    def run(self, context: Context, argv: CustomAction.RunArg) -> CustomAction.RunResult:
        if context.tasker.stopping:
            return CustomAction.RunResult(success=False)
        root, token = context_session(context)
        if sessions.valid(root, token):
            if not sessions.restricted(root, token):
                mfaalog.warning("[编队限制] 本场将采用游戏当前阵容和默认战斗逻辑。")
            sessions.mark_restricted(root, token)
            skip_bond_check_for_restricted_formation(context)
        return CustomAction.RunResult(success=True)


def warn_skipped_rotation(root, raw_param):
    battle_share.warn_skipped_rotation(root, raw_param, read_cached=try_read_cached_share)


def _remember_skipped_bond_formation(context, root, token, share):
    """复用已经解析的方案和进本节点命中记录，不补拍编队或识别助战。"""
    if not sessions.valid(root, token, repeat=True):
        return
    settings = (context.get_node_data(BOND_STOP_CONFIG_NODE) or {}).get("attach") or {}
    mode = settings.get("native_bond_stop_mode")
    if mode not in ("slot", "slots") or (mode == "slots" and all(
            settings.get(f"native_bond_stop_slot_{i}") is True for i in range(1, 7))):
        return
    # 从战斗中途接管、进入过编队页但采集失败，都不能据方案推断出战位置。
    support_nodes = ("助战action", "Chaldea助战action", "进本-选择助战")
    if (context.get_hit_count("原生自动战斗_首场已在战斗") != 0
            or context.get_hit_count("进本-队伍确认") != 0
            or not any(context.get_hit_count(node) > 0 for node in support_nodes)):
        return
    plan = PlannedBondFormation.from_share(share)
    if plan and sessions.set_bond_plan(root, token, plan):
        mfaalog.diagnostic(f"[羁绊结算] 首场选择助战后直达战斗，保留方案号位供羁绊检查：{plan}")


@AgentServer.custom_action("auto_battle")
class AutoBattleAction(CustomAction):
    def run(self, context: Context, argv: CustomAction.RunArg) -> CustomAction.RunResult:
        root, token = context_session(context)
        victory_signal = bond_stops.victory_signal(root)
        initial_formation, formation_battle, restricted = None, 1, False
        if token:
            try:
                if context.tasker.stopping:
                    raise ValueError("task stopping")
                initial_formation, formation_battle = sessions.read(root, token)
                restricted = sessions.restricted(root, token)
            except ValueError as exc:
                mfaalog.error(f"[auto_battle] 初始编队会话无效: {exc}")
                return CustomAction.RunResult(success=False)
        param = _load_action_param(argv.custom_action_param)
        strict = param.get("farm_strict") is True
        weekly = param.get("weekly_native") is True
        rotation = bond_stops.rotation(root)
        if rotation is not None:
            if rotation.pending:
                mfaalog.error("本场未能在编队页完成羁绊处理，无法确认队伍。请手动接管当前战斗，核对编队后重试。")
                return CustomAction.RunResult(success=False)
            # 仅喂梦火时保留原战斗参数，不能用为识别当前队伍构造的空编队替代它。
            if rotation.completed or rotation_enabled(rotation.plan.get("maaBondRotation")):
                param = {**param, "chaldea_share": rotation.plan}
        node_name = getattr(argv, "node_name", "")
        battle_node = (context.get_node_data(node_name) or {}) if node_name else {}
        battle_attach = battle_node.get("attach") or {}
        rotation_overridden = battle_attach.get("native_bond_rotation_overridden") is True
        support_fallback = bool(token and sessions.support_fallback(root, token))
        restricted = restricted or battle_attach.get("native_battle_formation_restricted") is True
        if restricted:
            skip_bond_check_for_restricted_formation(context)
        formation_reset = restricted or param.get("native_battle_formation_reset") is True
        if (strict or weekly) and (support_fallback or formation_reset or initial_formation is None):
            mfaalog.error("[自动配队] 未能核验原阵容或检测到助战替代，停止本场。")
            return CustomAction.RunResult(success=False)
        continued_formation_reset = (formation_reset and initial_formation is not None
                                     and getattr(initial_formation, "source", "") == CONTINUOUS_FORMATION_SOURCE)
        if support_fallback or formation_reset:
            # 使用实际采集或确认可继承的编队，舍弃绑定原助战的方案。
            if not rotation_overridden:
                warn_skipped_rotation(root, param)
            param = {}
            if continued_formation_reset or (token and sessions.bond_plan(root, token) is not None):
                initial_formation = None
                sessions.skip_capture(root, token)
            mfaalog.warning("[auto_battle] 本场阵容有变动，使用高级策略及当前已确认的编队记录")
        chaldea_roster = None
        try:
            plan = _parse_plan(param)
            strategy_attach = _attached_strategy_settings(context, node_name)
            source_mode = strategy_attach.get("native_battle_strategy_source")
            trial_requested = (battle_attach.get("native_battle_trial_profile")
                               == "hellish_202611" and not (support_fallback or formation_reset))
            share = (_share_data_from_param(param) if plan is None or source_mode == "editor" or trial_requested
                     else None)
            trial_config = trial_config_from_source(battle_node, share) if trial_requested else None
            if share is not None:
                if not rotation_overridden:
                    _warn_ignored_rotation(root, share)
                if plan is None:
                    plan, chaldea_roster = _build_plan_and_roster_from_share(share)
                else:
                    chaldea_roster = _roster_from_share(share)
            if trial_config is not None and plan and plan.tactics:
                raise ValueError("试炼阶段策略与 maaTactics 不能同时启用")
            if trial_config is not None and plan and any(turn.extra_turns for turn in plan.turns):
                raise ValueError("地狱的试炼专用策略按敌人阶段执行，无法同时按战斗轮次执行额外回合。"
                                 "请在编队编辑器的「回合逻辑」中删除额外回合，另存为试炼方案后重新导入。")
            param = _battle_param_with_attached_config(context, node_name, param, share)
            # Direct Custom invocations without an MXU pointer use the same
            # defaults as all native tasks. Old explicit strategy nodes remain
            # compatible for external integrations.
            if not strategy_attach:
                param = {**param, **advanced_strategy_to_param()}
            if support_fallback or formation_reset:
                param = _without_formation_strategy(param)
            param = _canonical_native_strategy_param(param)
            if strict:
                # Planned skills are independent of the generic skill policy.
                # Even an editor preset must never add an unplanned charge.
                param = {**param, "skill_policy": {"auto_servant_skills": False}}
            profile = _parse_strategy_profile(param)
            battle_policy = _parse_battle_policy(param)
            if (battle_policy.card.native_strategy.opening_hand.enabled
                    and (plan is None or plan.active_turn(0) is None)):
                mfaalog.warning("[高级策略] 未设置有效首回合方案，跳过开局等待")
                param = copy.deepcopy(param)
                param["card_policy"]["native_strategy"]["opening_hand"]["enabled"] = False
                battle_policy = _parse_battle_policy(param)
        except (TeamFetchError, SpecialSkillChoiceError, ValueError) as e:
            # 队伍下载失败: 明确失败并提示, 由 pipeline on_error 走终止分支
            mfaalog.error(f"[auto_battle] {e}")
            if token:
                sessions.invalidate(root, token, "chaldea_plan_failed")
            return CustomAction.RunResult(success=False)
        roster_servant_ids = _merge_rosters(initial_formation, chaldea_roster)
        if (token and formation_battle == 1 and initial_formation is None and share is not None
                and not battle_attach.get("native_battle_trial_profile")
                and not support_fallback and not formation_reset and not context.tasker.stopping):
            try:
                _remember_skipped_bond_formation(context, root, token, share)
            except (AttributeError, TypeError, ValueError, RuntimeError) as exc:
                # 只在结算确实需要号位时提示，不能中断已经开始的战斗。
                mfaalog.diagnostic(f"[羁绊结算] 无法建立备用编队：{exc}")
        if strict or weekly:
            proof = "_maaFarm" if strict else "_maaWeekly"
            if not (share or {}).get(proof) or (strict and not plan) or not chaldea_roster:
                mfaalog.error("[自动配队] 未能读取完整的已验证作业，停止本场。")
                return CustomAction.RunResult(success=False)
            members = share["team"]["onFieldSvts"] + share["team"]["backupSvts"]
            if len(initial_formation.slots) != 6 or len(members) != 6 or any(
                    slot.status != "identified" or canonical_servant_id(slot.servant_id) != expected
                    or slot.is_support != (member.get("supportType") == "friend")
                    for slot, expected, member in zip(initial_formation.slots, chaldea_roster, members)):
                mfaalog.error("[自动配队] 实际从者与核验过的作业不一致或无法确认，停止本场。")
                return CustomAction.RunResult(success=False)
        preferred = strategy_attach.get("native_battle_preferred_attacker")
        frontline_preferred_servant_id = (
            canonical_servant_id(preferred)
            if restricted and source_mode == "manual" and isinstance(preferred, str)
            else None
        )
        decider = RuleDecider(battle_policy, plan=plan,
                              frontline_preferred_servant_id=frontline_preferred_servant_id)
        runtime_class = AutoBattleRuntime
        if trial_config is not None:
            decider = HellishTrialDecider(decider, trial_config)
            runtime_class = HellishTrialRuntime
            mfaalog.info("[试炼策略] 已由本任务标记与导入方案共同启用202611专用策略")

        if not context.tasker.stopping and skill_confirmation_reminders.claim(root):
            mfaalog.warning(
                "[原生战斗] 每次任务首次进入国服战斗时尝试关闭「技能使用确认」、"
                "开启「缩短敌人消失时间」，首次选卡时检查二倍速。"
                "字幕可能干扰识别，建议在个人空间 → 游戏设置关闭「战斗中宝具语音字幕显示」和「战斗中语音字幕显示」。"
            )

        # Agent 控制器代理仅在当前回调内复用；重复获取会使旧代理失效，
        # 回调结束后也不能交给后续结算回调，因此只获取一次并显式传递。
        controller = context.tasker.controller

        plan_status = "loaded" if plan is not None else "none"
        plan_turns = len(plan.turns) if plan is not None else 0
        mfaalog.info(
            f"[auto_battle] start profile={profile.id} "
            f"max_turns={profile.max_turns} plan={plan_status} plan_turns={plan_turns}"
        )
        try:
            runtime = runtime_class(
                context, controller, decider, profile, battle_policy,
                initial_formation=initial_formation, formation_battle=formation_battle,
                roster_servant_ids=roster_servant_ids,
            )
            runtime.bond_result_observer = save_visible_bond_max
            runtime.battle_settings = skill_confirmation_reminders.settings(root)
            if strict:
                runtime.farm_strict = True
            elif plan is None and trial_config is None and not (formation_reset or support_fallback):
                from battle.runtime.easy_free import for_battle
                runtime.easy_free = for_battle(param, share, context)
            result = runtime.run()
            preset_active = (trial_config is not None or (
                isinstance(plan, BattlePlan) and bool(plan.turns) and runtime._has_active_plan()))
            result = _continue_without_preset(
                context, controller, runtime, result, profile,
                enabled=not strict and battle_attach.get("native_battle_preset_fallback") is True,
                preset_active=preset_active,
                trial_mode=trial_config is not None,
            )
        except Exception:
            if token and sessions.valid(root, token):
                sessions.invalidate(root, token, "battle_runtime_exception")
            raise
        if not result.ok and token and sessions.valid(root, token):
            sessions.invalidate(root, token, "battle_runtime_failed")
        mfaalog.info(f"[auto_battle] end ok={result.ok} reason={result.reason} turns={result.turns}")
        if result.reason == STARTUP_FRONTLINE_PLAN_MISMATCH and not context.tasker.stopping:
            mfaalog.error("[自动战斗] 直接进入战斗后识别到的前排与导入方案不同，无法执行方案中的技能和出卡。"
                          "请核对关卡出战限制，并换用与实际前排一致的方案后重试。")
        elif result.reason == STARTUP_FRONTLINE_UNCONFIRMED and not context.tasker.stopping:
            mfaalog.error("[自动战斗] 多次识别仍未能确认全部前排从者，无法执行导入方案。"
                          "请手动处理当前战斗。若要反馈，请保留战斗截图并使用客户端“导出日志”。")
        elif result.reason == "max_turns_exceeded" and not context.tasker.stopping:
            mfaalog.error(f"[自动战斗] 已达到本场回合上限，尚未确认战斗结束，已停止自动战斗。"
                          f"本次已完成 {result.turns} 回合，开局等牌和额外回合也计入上限。"
                          "请手动完成本场战斗，下次挑战前可在使用的高级策略中调高「最大战斗回合」。")
        elif not result.ok and not context.tasker.stopping:
            mfaalog.error(
                f"自动战斗未能完成，已停止本场自动战斗（已完成{result.turns}回合）。"
                "请保留当前游戏画面截图，并使用客户端“导出日志”反馈。"
                f"停止原因：{result.reason}"
            )
        elif result.reason == "defeat":
            mfaalog.warning("本场战斗失败，将按现有流程处理撤退和结算。")

        # 已确认胜利后立即交接结算，避免Pipeline默认延迟错过短暂羁绊页。
        if result.ok and result.reason == "victory":
            if (battle_attach.get("formation_review_enabled") is True
                    and not (strict or formation_reset or support_fallback or rotation)
                    and token and not context.tasker.stopping and runtime.formation_review_ids):
                pending = sessions.request_review(root, token, formation_battle, runtime.formation_review_ids)
                if pending:
                    mfaalog.info(f"[自动编队] 战斗中出现异常，下场复核自有从者 {sorted(pending)}")
            if victory_signal is not None and not context.tasker.stopping:
                victory_signal.set()
            inspect_victory_settlement(context, result, controller)

        # TODO(save_evidence)：失败时保存截图/状态证据
        return CustomAction.RunResult(success=result.ok)


_PRESET_RECOVERABLE_ERRORS = frozenset({
    "skill_execution_failed", "card_actor_identity_mismatch",
    "unexpected_dialog", "unexpected_order_change_scene",
    "open_cards_failed", "open_cards_confirm_failed",
    "selection_confirm_failed", "card_selection_not_submitted",
    "stuck_unknown_scene",
})


def _continue_without_preset(context, controller, runtime, result, profile, *,
                             enabled: bool, preset_active: bool, trial_mode: bool = False):
    """Only explicitly opted-in story/trial battles may discard a broken plan.

    No recursive fallback: a failure of the fresh default runtime is final.
    Configuration, controller exceptions, stop requests and terminal results keep
    their existing paths. An uncertain card submission reserves one turn of the
    existing budget without claiming that it was a confirmed completed turn.
    """
    # 额外回合仍在等待换轮。此时丢弃方案会提前消耗后续主回合的技能和宝具。
    if (enabled is not True or not preset_active or result.ok or context.tasker.stopping
            or getattr(runtime, "playing_extra_turn", False) is True
            or not isinstance(result.reason, str)):
        return result
    reason = result.reason
    startup_fallback = reason in (STARTUP_FRONTLINE_PLAN_MISMATCH, STARTUP_FRONTLINE_UNCONFIRMED)
    if (not startup_fallback and reason not in _PRESET_RECOVERABLE_ERRORS and not reason.startswith((
            "trial_", "opening_hand_", "invalid_main_action:", "invalid_card_action:"))):
        return result

    default_param = advanced_strategy_to_param()
    default_profile = _parse_strategy_profile(default_param)
    reserved = int(getattr(runtime, "_selection_in_flight", False) is True)
    remaining = min(profile.max_turns - result.turns - reserved, default_profile.max_turns)
    if remaining <= 0:
        mfaalog.error("[战斗回退] 本场已用完战斗回合预算，无法再启动默认战斗。请检查战斗方案，或调整“最大战斗回合”后重新挑战。")
        return BattleResult.fail("max_turns_exceeded", result.turns)

    if reason == STARTUP_FRONTLINE_UNCONFIRMED:
        mfaalog.warning("[战斗回退] 多次识别仍未能确认全部前排从者。"
                        "本场使用默认战斗策略，下一场恢复原方案。")
    elif startup_fallback:
        mfaalog.warning("[战斗回退] 直接进入战斗后，识别到的前排与导入方案不同。"
                        "本场按实际前排使用默认战斗策略，下一场恢复原方案。")
    else:
        mfaalog.warning(
            "[战斗回退] 预设技能或出卡流程无法继续，正在关闭误开的战斗弹窗。"
            "确认返回战斗后，本场将清除预设方案，改为自动释放可用从者技能、优先使用可用宝具；下一场恢复原方案。"
        )
    if trial_mode:
        mfaalog.warning("[试炼战斗回退] 本场优先继续战斗，不再按原方案保证颜色、击破职阶或无焦热等附加任务条件；请在战后核对任务进度。")
    mfaalog.info(f"[战斗回退] reason={reason} confirmed_turns={result.turns} "
                 f"reserved_unconfirmed_turns={reserved} remaining_budget={remaining}")
    if not startup_fallback and not recover_for_default_battle(runtime):
        mfaalog.error(
            "[战斗回退] 未能确认返回可操作的战斗界面，无法切换默认战斗，已保留现场停止。"
            "请手动关闭游戏内弹窗并检查当前画面后重试。"
        )
        return BattleResult.fail("preset_fallback_recovery_failed", result.turns)
    if context.tasker.stopping:
        return result

    policy = _parse_battle_policy(default_param)
    fallback = AutoBattleRuntime(
        context, controller, RuleDecider(policy),
        replace(default_profile, max_turns=remaining), policy,
        initial_formation=None, roster_servant_ids=(None,) * 6,
    )
    fallback.bond_result_observer = save_visible_bond_max
    fallback.battle_settings = getattr(runtime, "battle_settings", None)
    # Old IDs are unordered visual candidates only. No original frontline slots,
    # retired instances, actor bindings or special-choice queues survive.
    # 延后识别的候补可能已经上场，回退时保持候选为空以全量识别当前前排。
    initial = getattr(runtime, "initial_formation", None)
    if reason == STARTUP_FRONTLINE_UNCONFIRMED:
        fallback.enable_frontline_position_fallback(runtime.roster_servant_ids[:3])
    elif startup_fallback:
        # 全库识别已确认实际前排，重新截图只复核这批身份。
        fallback.candidate_servant_ids = tuple(sid for sid in runtime.roster_servant_ids[:3] if sid)
    elif initial is None or not any(slot.reason == DEFERRED_FORMATION_SLOT_REASON for slot in initial.slots):
        candidates = set()
        for name in ("candidate_servant_ids", "roster_servant_ids", "_initial_servant_ids"):
            values = getattr(runtime, name, ())
            if isinstance(values, (tuple, list)):
                for value in values:
                    sid = canonical_servant_id(value)
                    if sid:
                        candidates.add(sid)
        fallback.candidate_servant_ids = tuple(sorted(candidates))
    resumed = fallback.run()
    return BattleResult(resumed.ok, resumed.reason, result.turns + resumed.turns)


def _canonical_native_strategy_param(param: dict) -> dict:
    return settings.canonical_strategy(param, parse_strategy=_parse_native_card_strategy, canonical=canonical_servant_id)


def _attached_strategy_settings(context, node_name: str) -> dict:
    return settings.attached_settings(context.get_node_data, node_name) if node_name else {}


def _battle_param_with_attached_config(context, node_name: str, param: dict,
                                       share_data: dict | None = None) -> dict:
    return settings.battle_params(context.get_node_data, node_name, param, share_data) if node_name else param


@AgentServer.custom_recognition("support_fallback_active")
class SupportFallbackActive(CustomRecognition):
    def analyze(self, context: Context, argv: CustomRecognition.AnalyzeArg):
        root, token = context_session(context)
        if token and sessions.valid(root, token) and sessions.support_fallback(root, token):
            return CustomRecognition.AnalyzeResult(box=(0, 0, 1, 1), detail="support_fallback")
        return None


def _battle_setup_from_chaldea_share(
    param: dict,
) -> tuple[BattlePlan | None, tuple[str | None, ...] | None]:
    """从参数解析出 Chaldea 来源并转成 BattlePlan。

    支持两种形态（显式 ``plan`` 优先级更高，由调用方保证已在此前解析）：
    1. ``chaldea_share``：已解码的 BattleShareData dict（离线注入用）。
    2. ``chaldea_import_source``：链接/ID/压缩串或本地文件路径（MXU 文件
       选择框，路径与手填输入已合并为同一字段），复用 agent/chaldea 的
       fetch_share_data 下载/解码/本地加载。
    """
    share = _share_data_from_param(param)
    if share is not None:
        return _build_plan_and_roster_from_share(share)
    return None, None


def _share_data_from_param(param: dict, *, cached_only: bool = False) -> dict | None:
    return battle_share.resolve_share(param, read_cached=try_read_cached_share,
                                      fetch=None if cached_only else fetch_share_data)


def can_defer_unconfigured_reserves(context, snapshot) -> bool:
    """只略过本场固定方案不会用到、编队已核验为自有的未指定候补。"""
    unknown = tuple(slot for slot in snapshot.slots if slot.status == "unknown")
    if (not unknown or any(slot.status != "identified" for slot in snapshot.slots[:3])
            or any(slot.reason != UNCONFIGURED_RESERVE_REASON or slot.is_support is not False for slot in unknown)
            or restriction_settings(context).get("auto_handle_restrictions") is not False):
        return False
    # 结算后重进时必须能比对喂梦火目标的身份，不能把这些候补留到战斗中再辨认。
    rotation = bond_stops.rotation(snapshot.task_id)
    if rotation and any(slot.slot in rotation.flame_slots for slot in unknown):
        return False
    completion = (context.get_node_data("执行羁绊补齐自动编队") or {}).get("attach") or {}
    bond_stop = (context.get_node_data(BOND_STOP_CONFIG_NODE) or {}).get("attach") or {}
    if (completion.get("bond_completion_enabled") not in (None, False)
            or bond_stop.get("native_bond_stop_mode", "off") != "off"):
        return False

    node_name = "原生自动战斗入口"
    node = context.get_node_data(node_name) or {}
    attach = node.get("attach") or {}
    action = (node.get("action") or {}).get("param") or {}
    param = _load_action_param(action.get("custom_action_param"))
    if (node.get("enabled") is False or action.get("custom_action") != "auto_battle"
            or attach.get("native_battle_trial_profile")
            or attach.get("native_battle_formation_restricted") is True
            or param.get("native_battle_formation_reset") is True):
        return False

    # 编队已解析过导入数据。有本地缓存时复用，缓存缺失时保留原视觉流程。
    try:
        share = _share_data_from_param(param, cached_only=True)
        if share is None and (param.get("chaldea_import_source") or param.get("chaldea_import_source_file")):
            return False
        plan = _parse_plan(param)
        if share is not None:
            roster = _roster_from_share(share)
            if (roster is None or not all(roster[:3]) or any(
                    sid is not None and sid != canonical_servant_id(slot.servant_id)
                    for sid, slot in zip(roster, snapshot.slots))):
                return False
            backup = share["team"].get("backupSvts") or []
            if any(slot.slot - 4 < len(backup) and not is_empty_member(backup[slot.slot - 4])
                   for slot in unknown):
                return False
            if plan is None:
                plan = _build_plan_from_share(share)
        if not plan:
            return False
        planned_turns = [turn for parent in plan.turns for turn in (parent, *parent.extra_turns)]
        if not any(
                turn.skill_sequence or turn.servant_skills or turn.master_skills or turn.order_change
                or turn.card_sequence or turn.np_order or turn.target_enemy is not None
                for turn in planned_turns):
            return False
        policy_param = _battle_param_with_attached_config(context, node_name, param, share)
        if _parse_battle_policy(policy_param).card.native_strategy.opening_hand.enabled:
            return False
    except (ValueError, TypeError, KeyError, AttributeError, OSError):
        return False

    # 自然退场按实际候补顺序递补。显式换人仍可使用已确认的候补位置。
    reserves = {slot.slot for slot in snapshot.slots[3:] if slot.status == "identified"}
    for turn in planned_turns:
        for step in (*turn.skill_sequence, turn.order_change, *turn.card_sequence):
            if isinstance(step, RetireAction):
                return False
            if isinstance(step, OrderChangeAction) and step.sub_member_idx not in reserves:
                return False
            actor = getattr(step, "actor", None)
            if actor is not None and snapshot.slots[actor.initial_slot].status != "identified":
                return False
    return True


def _build_plan_from_share(share: dict) -> BattlePlan | None:
    return _build_plan_and_roster_from_share(share)[0]


def _build_plan_and_roster_from_share(
    share: dict,
) -> tuple[BattlePlan | None, tuple[str | None, ...] | None]:
    """在同一套战斗槽位中解析 Laplace 的动作与从者身份。"""
    actions = share.get("actions")
    team = share.get("team") or {}
    mystic_code_id = (team.get("mysticCode") or {}).get("mysticCodeId")
    if mystic_code_id is None:
        mystic_code_id = (share.get("mysticCode") or {}).get("id")
    delegate = share.get("delegate")
    laplace_slots, roster = laplace_replay_slots(share, _roster_from_share(share))
    mfaalog.info(f"[auto_battle] 构建 BattlePlan: actions={len(actions) if actions else 0}条 mysticCode={mystic_code_id} delegate={'有' if delegate else '无'}")
    plan = convert_chaldea_actions_to_battle_plan(
        actions,
        delegate=delegate,
        mystic_code_id=mystic_code_id,
        initial_servant_ids=roster,
        laplace_slots=laplace_slots,
    )
    mfaalog.info(f"[auto_battle] chaldea_share -> plan turns={len(plan.turns) if plan is not None else 0}")
    return plan, roster


def _roster_from_share(share: dict) -> tuple[str | None, ...] | None:
    return settings.roster_from_share(share, canonical=canonical_servant_id)


def _merge_rosters(initial_formation, chaldea_roster):
    return settings.merge_rosters(initial_formation, chaldea_roster,
                                  canonical=canonical_servant_id, warn=mfaalog.warning)
