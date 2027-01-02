"""MFW Custom Action：原生自动战斗 — 多次循环（连续出击模式）。

利用 FGO 连续出击机制，在战斗结算时点「继续」直接进入下一场，
而非每场都回主界面重新进本。

流程：
  第 1 场: 执行进本 → auto_battle → 结束战斗 → 作战成功(点下一步)
           → 连续出击_继续(点继续按钮) → 下一场进本轮询
  第 2 场: 进本轮询 → auto_battle → 结束战斗 → 作战成功(点下一步)
           → 连续出击_继续(点继续按钮) → 下一场进本轮询
  ...
 最后 1 场: 进本轮询 → auto_battle → 结束战斗 → 作战成功(点下一步)
           → 战斗结束关闭_不回主界面 → 战斗完成-回主界面

节点参数（custom_action_param，JSON）示例：
  {"battle_count": 5}
  {"battle_count": 3, "chaldea_import_source": "https://chaldea.center/team?id=17300", "max_turns": 20}

参数说明：
  battle_count (int): 战斗次数，默认 1，范围 1~999。可通过 custom_action_param
    或当前次数入口节点的 attach.battle_count 注入，前者优先。
  reset_hit_nodes (list[str], 可选): 每场战斗前需要重置命中计数的节点列表。
    默认值包含跨场复用的有界节点，确保每场战斗重新获得命中预算。
  battle_entry_node (str, 可选): 每场均重新调用的完整单场入口。用于地狱的试炼等
    不提供连续出击、须结算返回活动页再进本的关卡；省略时保持普通连续出击流程。
  其余参数（chaldea_import_source / max_turns / strategy_profile / card_policy / skill_policy）
  会透传给 auto_battle custom action。
"""
import json
import html
import time
import os
import sys

_AGENT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _AGENT_DIR not in sys.path:
    sys.path.insert(0, _AGENT_DIR)

from maa.agent.agent_server import AgentServer
from maa.context import Context
from maa.custom_action import CustomAction
from maa.custom_recognition import CustomRecognition

import mfaalog
import finale_inventory
from resource_package import resolve_resource_package
from battle.runtime.formation_session import session_override, sessions
from battle.runtime import run_policy
from battle.runtime.progress import publish
from battle.runtime.bond_stop_state import BOND_GOAL_REASONS, bond_stops
from bond_stop_action import save_bond_stop, stop_unresolved_upgrade
from battle.data.chaldea_roster import rotation_enabled

from core.device import is_android
from core.paths import instance_root
from modules.battle import repeat
from modules.battle.repeat import (
    _NODE_REPEAT, _NODE_TRIAL, _NODE_FIRST_BATTLE, _NODE_NEXT_BATTLE, _NODE_LAST_BATTLE,
    _NODE_CONTINUOUS_ENTRY, _INVENTORY_CLOSE, _INVENTORY_STOP,
    _REFRESH_BEFORE_SUPPORT, _REFRESH_COMPLETE, _REFILL_STOPS, _DEFAULT_RESET_HIT_NODES,
    rotation_settlement_override as _rotation_settlement_override,
    support_refresh_interval as _support_refresh_interval,
    load_param as _load_param, parse_battle_count as _parse_battle_count,
    build_battle_override as _build_battle_override,
)

_SUPPORT_UNAVAILABLE = "全局-支援不存在"
_BATTLE_STARTED = {
    "原生自动战斗_首场已在战斗", "进本-战斗主界面已出现", "连续出击-首个助战后进入战斗",
    "执行原生自动战斗", "原生自动战斗入口", "执行战斗结束_连续出击继续",
    "执行战斗结束_不回主界面", "连续出击_继续",
}


def _support_rejected(context, detail, entry, hits_before):
    """失败出口本身被禁用。末节点必须是本场成功点击的支援错误弹窗。"""
    try:
        if (detail.entry != entry or type(hits_before) is not int
                or context.get_hit_count(_SUPPORT_UNAVAILABLE) != hits_before + 1):
            return False
        # 仅在弹窗新命中时通过 IPC 读取本次 run_task 的节点，排除已进入战斗的任务。
        nodes = detail.nodes
        return bool(nodes and nodes[-1].name == _SUPPORT_UNAVAILABLE and nodes[-1].completed is True
                    and not any(node.name in _BATTLE_STARTED for node in nodes))
    except (AttributeError, RuntimeError, TypeError, ValueError):
        # 框架未保留本次节点明细时，仍按普通失败停止。
        return False


@AgentServer.custom_recognition("inventory_full_text")
class InventoryFullText(CustomRecognition):
    text_node = "通用-仓满提示文字"

    def analyze(self, context, argv):
        # And 先匹配关闭按钮。把 OCR 留在此处按需执行，避免批量 OCR 在每帧预取。
        result = context.run_recognition(self.text_node, argv.image)
        if result and result.hit:
            return CustomRecognition.AnalyzeResult(box=result.box, detail=argv.custom_recognition_name)
        return None


@AgentServer.custom_recognition("servant_inventory_full")
class ServantInventoryFull(InventoryFullText):
    # 终章可能接着强化或贩卖，只接受从者仓满。
    text_node = "终章-从者仓满提示文字"


@AgentServer.custom_action("auto_battle_repeat")
class AutoBattleRepeatAction(CustomAction):
    """多次原生自动战斗循环控制器（连续出击模式）。"""

    def run(self, context: Context, argv: CustomAction.RunArg) -> CustomAction.RunResult:
        root = context.get_task_job().job_id
        bond_stops.begin(root)
        token = sessions.begin(root, repeat=True)
        try:
            if context.tasker.stopping or not context.override_pipeline(session_override(token, context)):
                raise ValueError("cannot install repeat formation session")
            installation = instance_root()
            if (not is_android() and not os.environ.get("MAAFGO_PROGRESS_DIR") and
                    getattr(argv, "node_name", None) == _NODE_REPEAT):
                # A standalone MXU queue has no parent NativeRunner to own the
                # leases. Match its installation only against the local manifest.
                from battle_editor.instance_lock import acquire, standalone_binding
                device, window = standalone_binding(installation, None)
                if device or window is not None:
                    with acquire(installation, device, window, desktop_task=True):
                        return self._run_session(context, argv, root, token)
                if ((context.get_node_data(_NODE_REPEAT) or {}).get("attach") or {}).get("lock_local_instance") is True:
                    raise ValueError("未能核对本机工程和设备，停止周回")
            return self._run_session(context, argv, root, token)
        except Exception as exc:
            mfaalog.error(f"[auto_battle_repeat] 会话中断: {exc}")
            return CustomAction.RunResult(success=False)
        finally:
            run_policy.ACTIVE.pop(root, None)
            rotation = bond_stops.rotation(root)
            if rotation is not None and sessions.valid(root, token):
                bond_stops.finish_rotation(root, rotation)
            sessions.finish(root, token)

    def _run_session(self, context, argv, root, token):
        param = _load_param(argv.custom_action_param).copy()
        entry_node = getattr(argv, "node_name", None)
        same_quest = entry_node == _NODE_REPEAT and param.get("battle_entry_node") is None

        # 次数 option 通过当前入口的 attach 注入 battle_count（attach 与 action
        # 是不同字段, 不会被 "Chaldea导入" 等 option 对 action 的 override 覆盖）。
        # 优先级: custom_action_param > 节点 attach。
        attach = {}
        # 即使调用方已给出次数，也需要读取本任务的换人设置。
        if "battle_count" not in param or entry_node == _NODE_TRIAL or same_quest:
            try:
                node_data = context.get_node_data(entry_node or _NODE_REPEAT) or {}
                attach = node_data.get("attach") or {}
                if "battle_count" in attach and "battle_count" not in param:
                    param["battle_count"] = attach["battle_count"]
                    mfaalog.info(f"[auto_battle_repeat] battle_count 来自节点 attach: {attach['battle_count']}")
            except Exception as e:
                if entry_node == _NODE_TRIAL:
                    raise ValueError("未能读取试炼方案和挑战次数，无法开始挑战。请重新选择「关卡」和方案后重试。") from e
                if same_quest:
                    raise ValueError("无法读取本次周回的配置。请重新确认挑战次数和「满羁绊自动换人」设置后重试。") from e
                mfaalog.warning(f"[auto_battle_repeat] 读取节点 attach 失败: {e}")

        battle_count = _parse_battle_count(param)
        current_quest_only = same_quest and attach.get("current_quest_only") is True
        # Direct repeats in FGO can skip the party screen. A per-battle
        # preflight must route through confirmation again, in the same native
        # session and under the original, cumulative spending budget.
        check_party = same_quest and attach.get("verify_party_each_battle") is True
        refresh_interval = _support_refresh_interval(attach) if same_quest else 0
        presets = []
        if entry_node == _NODE_TRIAL and "trial_presets" in attach:
            presets = _trial_presets(attach["trial_presets"], battle_count)
        reset_hit_nodes = _parse_reset_hit_nodes(param)
        battle_entry = param.get("battle_entry_node")
        if battle_entry is not None and (not isinstance(battle_entry, str) or not battle_entry.strip()):
            mfaalog.error("[auto_battle_repeat] 重复挑战的单场入口未设置，无法开始下一场。请更新资源包后重试。")
            return CustomAction.RunResult(success=False)

        # 只透传内层战斗参数，次数、入口和命中预算由外层循环消费。
        inner_param = {k: v for k, v in param.items()
                       if k not in ("battle_count", "reset_hit_nodes", "battle_entry_node")}
        battle_override = _build_battle_override(inner_param, same_quest=same_quest)
        policy = run_policy.load_policy(inner_param) if same_quest else None
        exchange_requested = "storm_exchange" in attach or bool(getattr(policy, "storm_exchange", None))
        mobile_stage = None
        if is_android() and inner_param.get("weekly_native") is True:
            from core.android_session import verify_repeat
            if (exchange_requested or battle_count != 1 or not policy or policy.apples
                    or "grandClass" in verify_repeat(root, policy, battle_count, None)):
                raise ValueError("全自动周回任务和本批次核验不一致")
        elif is_android() and (exchange_requested or inner_param.get("farm_strict") is True):
            from core.android_session import verify_repeat
            mobile_stage = verify_repeat(root, policy, battle_count, attach.get("storm_exchange"))
        raid_guard = same_quest and attach.get("raid_qp_guard") is True
        if raid_guard:
            run_policy.verify_raid_policy(policy)
            if attach.get("bond_flame_enabled") or attach.get("finale_inventory_check"):
                raise ValueError("七柱周回禁止自动梦火和通用仓库清理")
        if policy:
            from battle.perception.tactical import template
            for name in policy.drop_goals:
                template("drops", name)
            run_policy.ACTIVE[root] = policy
            if mobile_stage is not None:
                from modules.rewards.android_refills import limited_policy
                limited_policy(context)

        mfaalog.info(
            f"[auto_battle_repeat] start battle_count={battle_count} "
            f"has_override={bool(battle_override)} reset_nodes={len(reset_hit_nodes)}"
        )
        if inner_param:
            mfaalog.info(f"[auto_battle_repeat] inner_param: {json.dumps(inner_param, ensure_ascii=False)[:200]}")

        check_inventory = same_quest and attach.get("finale_inventory_check") is True
        inventory_routes = _finale_inventory_routes(context, raid_guard=raid_guard) if check_inventory or raid_guard else {}
        cleanup = check_inventory and finale_inventory.mode(context) != "off"
        if cleanup:
            battle_override.update(finale_inventory.interrupt_override())

        if same_quest:
            if _configure_rotation(root, inner_param, battle_count, attach):
                battle_override["羁绊换人-调整编队"] = {"attach": {"use_current_formation": True}}
            if attach.get("bond_rotation_mode") in ("custom", "off"):
                # 单场仍需加载原方案中的动作和策略，不能把任务显式覆盖误报为入口不支持。
                battle_override.setdefault("原生自动战斗入口", {})["attach"] = {
                    "native_bond_rotation_overridden": True,
                }
            # 仅在普通刷本的单场子任务禁用这两个顶层候选，避免每轮结算预取其 OCR。
            # 礼装详情、奖励展示和羁绊仍沿用原顺序，主线、幕间等共享流程不受影响。
            battle_override.update({
                "剧情奖励-从者加入详情关闭": {"enabled": False},
                "结算-已返回幕间列表": {"enabled": False},
                # 单场和末场的“下一步”也沿用连续出击的延时，再识别具体结算页。
                # 按钮区域的动效会让原来的静止检测一直等到 20 秒超时。
                "作战成功_结束战斗": {"post_wait_freezes": 0, "post_delay": 500},
            })

        if policy:
            for name, values in run_policy.overrides(policy).items():
                battle_override.setdefault(name, {}).update(values)
        if same_quest:
            # StopTask 会提前结束外层任务。把所有补体停止出口交回周回统计。
            for name in _REFILL_STOPS:
                battle_override[name] = {
                    "action": {"type": "DoNothing"}, "next": ["原生自动战斗-失败出口"],
                    "on_error": [], "post_delay": 0, "timeout": 1}
        if raid_guard:
            import raid_loot_guard
            # StopTask 在 5.16.1 可能将根任务标为成功，导致 MCP 显示已完成。
            # 保留弹窗，沿原生失败出口退出所有 JumpBack，由外层记录仓满和胜场。
            battle_override[_INVENTORY_CLOSE] = {
                "action": {"type": "DoNothing"}, "next": ["原生自动战斗-失败出口"],
                "on_error": [], "post_delay": 0, "timeout": 1,
                "focus": {"Node.NextList.Failed": "从者仓满，已停止周回并保留弹窗。请手动腾出仓位。"}}
            # 保留结算现场，把终态交给外层。StopTask 会把“未核实”也上报成成功。
            for exit_node in ("结算-羁绊停止出口", "结算-羁绊停止异常出口"):
                battle_override[exit_node] = {
                    "action": {"type": "DoNothing"}, "next": ["原生自动战斗-失败出口"],
                    "on_error": [], "post_delay": 0, "timeout": 1}
            for name, values in raid_loot_guard.overrides().items():
                battle_override.setdefault(name, {}).update(values)
        review_enabled = (same_quest and battle_count > 1 and not (check_party or raid_guard or check_inventory)
                          and bool(inner_param.get("chaldea_import_source")) and not inner_param.get("farm_strict")
                          and bond_stops.rotation(root) is None and repeat.automatic_formation(context.get_node_data)
                          and resolve_resource_package(context, caller="战后个体复核") == "cn")
        started = time.monotonic()
        success_count = 0
        last_refresh_at = 0
        last_error = ""
        support_rejected = False

        resumed = False
        retry_entry = False
        storm = None
        batch_start, batch_end = 0, battle_count
        if exchange_requested:
            if (not same_quest or check_party or raid_guard or check_inventory or not policy
                    or inner_param.get("farm_strict") is not True or bond_stops.rotation(root) is not None):
                raise ValueError("自动清罐需要已核验的固定冠位周回")
            from storm_exchange import start_exchange
            storm = start_exchange(context, inner_param, policy, attach.get("storm_exchange"), battle_count)
            batch_end = 0
        elif mobile_stage is not None:
            from android_grand_action import enter_fixed
            enter_fixed(context, policy, mobile_stage, battle_count)
        while success_count < battle_count:
            i = success_count
            if policy:
                policy.verify()
                policy.battle = i + 1
            current = i + 1
            if context.tasker.stopping:
                last_error = "任务已停止"
                break
            if storm and i == batch_end:
                if i:
                    sessions.leave_quest(root, token)
                amount = storm.next_batch(i)
                if not amount:
                    return CustomAction.RunResult(success=True)
                batch_start, batch_end = i, i + amount
            publish(battle=i+1, requested=battle_count, completed=i, state=None, wave=None,
                    npPercent={}, readiness={}, statuses={}, settledTurns=0, planIndex=None,
                    stopReason=None, stopMessage=None)
            if not retry_entry:
                sessions.battle_started(root, token, current)
                bond_stops.battle_started(root, current, keep_formation=True,
                                          another_battle_planned=current < batch_end)
            is_first = (i == batch_start)
            is_last = (i == batch_end - 1)
            mfaalog.info(f"[auto_battle_repeat] === Battle {current}/{battle_count} ===")

            # 选择对应的 pipeline 入口节点
            if battle_entry is not None:
                # 试炼等结算返回活动页的关卡：完整重走单场入口，不点击连续出击。
                entry = battle_entry
            elif check_party or (is_first and is_last):
                # 只有 1 场：走原始完整流程（进本 → 战斗 → 结算 → 回主界面）
                entry = "原生自动战斗调度"
            elif is_first:
                # 第一场（非最后一场）：进本 → 战斗 → 结算 → 连续出击继续
                entry = _NODE_FIRST_BATTLE
            elif is_last:
                # 最后一场（非第一场）：战斗 → 结算 → 关闭连续出击 → 回主界面
                entry = _NODE_LAST_BATTLE
            else:
                # 中间场：战斗 → 结算 → 连续出击继续
                entry = _NODE_NEXT_BATTLE

            # 在每场战斗前重置节点命中计数（修复 bug：Context.task_state_ 是共享的）
            _reset_hit_counts(context, reset_hit_nodes)
            if cleanup:
                _reset_hit_counts(context, [_INVENTORY_CLOSE, finale_inventory.HANDOFF,
                                            "执行战斗结束_连续出击继续", "执行战斗结束_不回主界面"])

            # 复用当前场次，在单场入口输出客户端可见提示，不受普通日志开关影响。
            round_override = {
                **battle_override,
                entry: {
                    **battle_override.get(entry, {}),
                    "focus": {"Node.Action.Starting": f"当前第{current}场战斗。"},
                },
            }
            if check_party and not is_first:
                round_override["点击关卡"] = {
                    "enabled": True, "next": ["进本-点击上一次关卡"],
                    "timeout": 12000, "on_error": [],
                }
            if same_quest and not (raid_guard or check_inventory or inner_param.get("farm_strict")):
                repeat.repeat_pacing(round_override, reenter=check_party and not is_first)
            if presets:
                preset = presets[i]
                source = {"chaldea_import_source": str(preset)}
                round_override.update(_build_battle_override(source))
                for name in ("Chaldea助战action", "执行自动编队", "执行手动编队检查", "执行羁绊补齐自动编队"):
                    round_override[name] = {"attach": source}
                round_override[entry]["focus"]["Node.Action.Starting"] = (
                    f"试炼第 {current}/{battle_count} 场，使用内置方案「{preset.stem}」。"
                )
            try:
                rotation = bond_stops.rotation(root)
                support_entry = "进本流程" if storm and is_first else _NODE_CONTINUOUS_ENTRY
                review_ids = sessions.copy_review(root, token, consume=True) if review_enabled else ()
                if review_enabled and not is_last:
                    node = "原生自动战斗入口"
                    original = round_override[node]
                    round_override[node] = {**original, "attach": {
                        **original.get("attach", {}), "formation_review_enabled": True,
                    }}
                    round_override["羁绊换人-退出连续出击"] = {"enabled": True}
                if rotation is not None and not is_last:
                    round_override.update(_rotation_settlement_override())
                if rotation is not None and rotation.pending:
                    support_entry = "羁绊换人-等待助战"
                    round_override.update(_rotation_entry_override(context))
                    if resumed:
                        round_override["执行进本"]["next"] = [support_entry]
                elif review_ids:
                    support_entry = "羁绊换人-等待助战"
                    round_override.update(_rotation_entry_override(context, review_ids=review_ids))
                    mfaalog.info(f"[自动编队] 第{current}场重进原关卡，按需复核 {sorted(review_ids)}")
                elif entry in (_NODE_NEXT_BATTLE, _NODE_LAST_BATTLE):
                    if resumed:
                        # 从主界面返回后已在助战页，选好助战还要经过编队确认。
                        support_entry = "进本流程"
                        round_override["执行进本"] = {"next": [support_entry]}
                    else:
                        round_override.update(_continuous_entry_override(context, check_inventory=check_inventory))
                    if rotation is not None and rotation.completed:
                        # 偶尔连续出击也会落到编队页，只核对本次周回已保存的阵容。
                        round_override["进本-编队处理"] = {"next": ["执行手动编队检查"]}
                        round_override["手动编队检查完成"] = {"next": ["进本-点击队伍确认"]}
                # 仅覆盖本场的 next，保留连续出击和羁绊换人按场次设置的助战锚点。
                for name, following in inventory_routes.items():
                    round_override[name] = {**round_override.get(name, {}), "next": following}
                refresh_due = 0 < refresh_interval <= success_count - last_refresh_at
                if refresh_due:
                    _schedule_support_refresh(context, round_override, support_entry)
                continued = context.get_hit_count("连续出击_继续")
                rejected_before = context.get_hit_count(_SUPPORT_UNAVAILABLE) if same_quest else None
                refreshes_before = context.get_hit_count(_REFRESH_COMPLETE) if refresh_interval else 0
                detail = context.run_task(entry, pipeline_override=round_override)
                if raid_guard:
                    # Remote AgentServer may report a successful Maa job after
                    # post_stop(). Only the guard knows why it stopped.
                    receipt = raid_loot_guard.pop_stop(root)
                    if receipt is not None:
                        confirmed = current if receipt.get("raidQP") is not None else success_count
                        publish(completed=confirmed, drops=dict(policy.drops), spent=dict(policy.spent), **receipt)
                        mfaalog.warning(f"[auto_battle_repeat] 第{current}场结算检查停止 {receipt['stopReason']}")
                        return CustomAction.RunResult(success=receipt["stopReason"] == "drop_goal")
                    if context.get_hit_count(_INVENTORY_CLOSE):
                        done = current if context.get_hit_count("连续出击_继续") > continued else success_count
                        publish(completed=done, spent=dict(policy.spent), stopReason="raid_inventory_full")
                        mfaalog.error("[auto_battle_repeat] 从者仓满，保留现场，未执行任何整理")
                        return CustomAction.RunResult(success=False)
            except Exception as e:
                last_error = f"异常: {e}"
                mfaalog.error(f"[auto_battle_repeat] Battle {current} {last_error}")
                break

            if policy:
                publish(drops=dict(policy.drops), spent=dict(policy.spent))
            if policy and policy.reached:
                publish(completed=current, stopReason="drop_goal",
                        meanSeconds=(time.monotonic()-started)/current)
                mfaalog.progress(f"第 {current} 场达到掉落目标，保留结算页。累计 {dict(policy.drops)}")
                return CustomAction.RunResult(success=True)
            stop_unresolved_upgrade(context)
            if bond_stops.get(root):
                break
            # 5.16.1 的 StopTask 可返回 succeeded 且 stopping 为假。
            # 点击连续出击后才补体力时，上场已结算。进本前补体力则不计场。
            refill_stop = next((node for node in _REFILL_STOPS
                                if context.get_hit_count(node) > 0), None)
            if refill_stop:
                if context.get_hit_count("连续出击_继续") > continued:
                    success_count += 1
                    if storm:
                        publish(stormPodsRemaining=batch_end - success_count)
                publish(completed=success_count, stopReason="refill_stopped", refillStopNode=refill_stop)
                last_error = refill_stop
                mfaalog.warning(f"[auto_battle_repeat] {refill_stop}，停止周回")
                break
            if context.tasker.stopping:
                last_error = "任务已停止"
                break

            if detail is None:
                last_error = "run_task 返回 None（入口节点不存在或启动失败）"
                mfaalog.error(f"[auto_battle_repeat] Battle {current} {last_error}")
                break

            if refresh_interval:
                # 主动刷新和查找未命中后的刷新共用成功出口。刷新发生在开战前，
                # 因此本场成功结算后才算刷新后的第一场，进本重试不增加场数。
                if context.get_hit_count(_REFRESH_COMPLETE) > refreshes_before:
                    last_refresh_at = success_count
                    mfaalog.info(f"[auto_battle_repeat] 第{current}场助战列表已更新，重新累计场数")
                elif refresh_due and context.get_hit_count(_REFRESH_BEFORE_SUPPORT):
                    last_error = ("未能确认助战列表已更新，已停止周回。请检查「助战选择」页的提示，"
                                  "等「列表更新」按钮可用后重新运行任务。")
                    mfaalog.error(last_error)
                    break

            full = cleanup and context.get_hit_count(finale_inventory.HANDOFF) == 1
            if detail.status.failed and not full:
                support_rejected = _support_rejected(context, detail, entry, rejected_before)
                if support_rejected:
                    last_error = "游戏提示「该支援角色不存在」，请返回关卡重新选择助战。"
                    publish(completed=success_count, stopReason="support_unavailable", stopMessage=last_error)
                    mfaalog.error(last_error)
                    break
                failure = f"pipeline 状态 failed (entry={detail.entry})"
                if rotation is not None and rotation.pending:
                    # 结算返回、重进关卡和调整编队都可能中断，具体原因由失败节点提示。
                    mfaalog.diagnostic(f"[auto_battle_repeat] Battle {current} 失败: {failure}")
                    last_error = f"第{current}场羁绊处理未完成，已停止周回。请按上方提示处理后重新启动任务。"
                    mfaalog.error(last_error)
                else:
                    last_error = failure
                    mfaalog.error(f"[auto_battle_repeat] Battle {current} 失败: {last_error}")
                break

            if not detail.status.succeeded and not full:
                last_error = "pipeline 状态异常"
                mfaalog.error(f"[auto_battle_repeat] Battle {current} {last_error}")
                break

            # StopTask 可能以成功返回。只认仓满关闭复核出口，不能把其他进本失败当作仓满。
            if check_inventory and not cleanup and context.get_hit_count(_INVENTORY_STOP) == 1:
                context.override_pipeline({"bbc弹窗信息输出": {"focus": {
                    "Node.Recognition.Starting": "从者背包已满，本次周回提前结束。"
                }}})
                return CustomAction.RunResult(success=True)

            # 点击「继续」后弹出仓满时本场已打完。下一场进本时弹出则尚未战斗，
            # 仍用当前场次和编队会话，不能重新累计战斗或重置苹果预算。
            settled = full and any(context.get_hit_count(name) for name in (
                "执行战斗结束_连续出击继续", "执行战斗结束_不回主界面"))
            if full and not settled and resumed:
                last_error = "整理后进本时从者背包仍满。请手动腾出从者栏位后重试。"
                mfaalog.error(last_error)
                break
            retry_entry = full and not settled
            resumed = full and (retry_entry or not is_last)
            if not retry_entry:
                if storm:
                    storm.screen.victory(current)
                    publish(stormPodsRemaining=batch_end - current)
                success_count += 1
                publish(completed=success_count, meanSeconds=(time.monotonic()-started)/success_count)
                mfaalog.info(
                    f"[auto_battle_repeat] Battle {current}/{battle_count} 成功 "
                    f"(累计 {success_count})"
                )
                # 从玩家选好的关卡接手时，结算回列表也可能返回 succeeded。
                # 必须是这一场点了连续出击，不能拿上场的命中或地图的「上次执行」猜关。
                if (current_quest_only or storm) and not is_last and context.get_hit_count("连续出击_继续") <= continued:
                    publish(stopReason="current_quest_ended")
                    mfaalog.progress(f"已完成 {success_count}/{battle_count} 场。未确认同关连续出击，已停止。"
                                      "请在游戏中重新进入目标副本后再启动。")
                    return CustomAction.RunResult(success=False)
            if resumed:
                if not finale_inventory.recover(context):
                    last_error = "仓满处理未完成，请按上方提示处理后重试。"
                    break
                mfaalog.progress(f"已回到终章助战选择，继续剩余 {battle_count - success_count} 场。")

        stopped = save_bond_stop(context) if bond_stops.get(root) else None
        if stopped:
            # A confirmed bond goal is observed on the victory rewards screen,
            # before the normal post-settlement increment. Count it once.
            confirmed = stopped.reason in BOND_GOAL_REASONS | {"bond_upgrade_unconfirmed", "bond_cap_review"}
            if confirmed and stopped.battle == success_count + 1:
                success_count += 1
                if storm:
                    publish(stormPodsRemaining=batch_end - success_count)
            evidence = {}
            if stopped.reason == "bond_max" and getattr(stopped, "formation_slots", ()):
                evidence = dict(bondSlots=list(stopped.formation_slots), bondColumns=list(stopped.result_columns))
            publish(completed=success_count, stopReason=stopped.reason, **evidence)
            prefix = "条件达成停止" if stopped.reason in BOND_GOAL_REASONS else "羁绊检查停止"
            display_text = html.escape(f"{prefix}：{stopped.display()}（累计完成{success_count}场）")
            context.override_pipeline({"bbc弹窗信息输出": {
                "focus": {"Node.Recognition.Starting": display_text}}})
            return CustomAction.RunResult(success=stopped.reason in BOND_GOAL_REASONS)
        ok = not last_error and success_count == battle_count
        if ok and storm:
            # Even when the initial stock was exactly nine, verify the last zero.
            storm.next_batch(success_count)
        mfaalog.info(
            f"[auto_battle_repeat] end ok={ok} "
            f"success_count={success_count}/{battle_count}"
        )

        # 通过 pipeline_override 输出结果信息到 GUI
        if (not ok and not support_rejected and last_error not in _REFILL_STOPS and policy
                and policy.recovery and not context.tasker.stopping):
            from battle.runtime.recovery import recover
            policy.verify()
            if recover(context, policy.recovery):
                publish(stopReason="restarted")
                mfaalog.progress("游戏已重新启动。本次任务停止，请核对进度后再继续。")
        if not ok:
            display_text = (
                f"战斗中断：已完成 {success_count}/{battle_count} 场"
                + (f"（{last_error}）" if last_error else "")
            )
            context.override_pipeline({
                "bbc弹窗信息输出": {
                    "focus": {
                        "Node.Recognition.Starting":
                            f'<span style="color: #FF0000;">{display_text}</span>'
                    }
                }
            })
        else:
            context.override_pipeline({
                "bbc弹窗信息输出": {
                    "focus": {
                        "Node.Recognition.Starting":
                            f'<span style="color: #008000;">'
                            f'原生自动战斗完成：共 {success_count} 场'
                            f'</span>'
                    }
                }
            })

        if (ok and is_android() and os.environ.get("PI_MAAFGO_BATCH_ID")
                and same_quest and not storm and not context.tasker.stopping
                and 1 <= success_count <= 999):
            from core.android_session import acknowledge_batch
            acknowledge_batch(instance_root(), success_count)
        return CustomAction.RunResult(success=ok)


def _configure_rotation(root, param, battle_count, attach) -> bool:
    """仅同关原生次数入口调用。返回本任务换人时是否需要从游戏识别整队。"""
    from auto_battle_action import _share_data_from_param
    from mxu_bond_rotation import flame_slots, resolve_rotation_plan, with_party

    flames = flame_slots(attach)
    policy = run_policy.ACTIVE.get(root)
    if policy:
        flames = policy.allowed_flame_slots(flames)
    original = _share_data_from_param(param)
    share = resolve_rotation_plan(attach, original)
    settings = share.get("maaBondRotation") if share else None
    rotate = rotation_enabled(settings)
    if not rotate:
        if attach.get("bond_rotation_mode") == "custom":
            reason = "编队方案中没有候选从者" if attach.get("bond_rotation_source") == "plan" else "本任务未选择候选从者"
            mfaalog.progress(f"{reason}，本次周回不换人。")
        if not flames:
            return False
    rotation = bond_stops.start_rotation(root, with_party(share), flame_slots=flames)
    if policy:
        rotation.flame_goals = policy.flame_targets
        rotation.flame_limits = policy.flame_limits
    actions = []
    priority = []
    if flames:
        actions.append("满羁绊自动喂梦火（" + "、".join(map(str, flames)) + "号位）")
        priority.append("喂梦火")
    if rotate:
        actions.append("满羁绊自动换人")
        priority.append("换人")
    message = "已启用" + "、".join(actions) + "。"
    skipped = "、".join("不" + action for action in priority)
    if battle_count == 1:
        message += f"本次只打 1 场，结算后不再进本，{skipped}。"
    else:
        order = " → ".join([*priority, "停止"])
        message += f"同一号位按「{order}」依次判断，只选第一项已开启且符合条件的操作。若有号位触发停止，整队本轮{skipped}。"
    mfaalog.progress(message)
    return not original or not original.get("team")


def _schedule_support_refresh(context, override, entry):
    repeat.schedule_support_refresh(context.get_node_data, override, entry)
    context.clear_hit_count(_REFRESH_BEFORE_SUPPORT)


def _rotation_entry_override(context, *, review_ids=()):
    override = repeat.rotation_entry_override(context.get_node_data, review_ids=review_ids)
    # 仅重置两个开始按钮的点击预算。苹果次数由原任务累计。
    _reset_hit_counts(context, ["进本-点击任务开始", "进本-编队提示-点击开始"])
    return override


def _finale_inventory_routes(context: Context, *, raid_guard=False) -> dict:
    return repeat.finale_inventory_routes(context.get_node_data, raid_guard=raid_guard)


def _continuous_entry_override(context: Context, *, check_inventory=False) -> dict:
    return repeat.continuous_entry_override(context.get_node_data, check_inventory=check_inventory)


def _parse_reset_hit_nodes(param: dict) -> list[str]:
    return repeat.parse_reset_hit_nodes(param, logger=mfaalog)


def _reset_hit_counts(context: Context, node_names: list[str]) -> None:
    """重置指定节点的命中计数。
    
    Args:
        context: MaaFramework Context 对象
        node_names: 节点名列表
    """
    if not node_names:
        return
    
    for node_name in node_names:
        context.clear_hit_count(node_name)
    
    mfaalog.debug(f"[auto_battle_repeat] 已重置 {len(node_names)} 个节点的命中计数")


def _trial_presets(names, battle_count):
    from chaldea import bundled_battle_preset_path
    return repeat.trial_presets(names, battle_count, bundled_battle_preset_path)


@AgentServer.custom_action("tactical_loot")
class TacticalLoot(CustomAction):
    """Replace only the result Next button when the current project has a loot target."""

    def run(self, context, argv):
        from battle.perception.tactical import template
        policy = run_policy.ACTIVE.get(context.get_task_job().job_id)
        if not policy or not policy.drop_goals or context.tasker.stopping:
            return CustomAction.RunResult(success=False)
        icons = {key: template("drops", key) for key in policy.drop_goals}
        controller = context.tasker.controller
        previous = None
        for _ in range(4):
            time.sleep(.25)
            image = controller.post_screencap().wait().get()
            if image is None or context.tasker.stopping:
                break
            check = context.run_recognition("战斗_战利品下一步", image)
            if not check or not check.hit:
                break
            counts = run_policy.count_icons(image, icons)
            if counts == previous:
                policy.observe(counts)
                if policy.reached:
                    # End this inner task without advancing into the next sortie.
                    return CustomAction.RunResult(success=False)
                x, y, w, h = check.box
                ok = not context.tasker.stopping and controller.post_click(x+w//2, y+h//2).wait().succeeded
                return CustomAction.RunResult(success=ok)
            previous = counts
        mfaalog.error("[掉落停止] 未确认稳定的战利品页，停止周回")
        return CustomAction.RunResult(success=False)
