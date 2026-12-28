"""呼符召唤次数与完成状态；界面识别、点击和重试由 Pipeline 承载。"""
from maa.agent.agent_server import AgentServer
from maa.custom_action import CustomAction

if __package__ and __package__.endswith(".custom"):
    from ..modules.rewards import tickets
    from . import mfaalog
else:
    import sys
    from pathlib import Path

    _agent = str(Path(__file__).resolve().parents[1])
    if _agent not in sys.path:
        sys.path.insert(0, _agent)
    from modules.rewards import tickets
    import mfaalog


PREFIX = "自动抽护符-"
ENTRY = PREFIX + "单次入口"
DONE = PREFIX + "单次完成"


@AgentServer.custom_action("ticket_summon")
class TicketSummonAction(CustomAction):
    def run(self, context, argv):
        batch = None
        try:
            data = context.get_node_data(argv.node_name) or {}
            count = tickets.summon_count((data.get("attach") or {}).get("ticket_count", 1))
            if count is None:
                mfaalog.error("[自动抽呼符] 抽取次数不是 1～9999 的整数，无法开始召唤。请在‘抽取次数’中填写要消耗的呼符张数后重试。")
                return CustomAction.RunResult(success=False)
            batch = tickets.TicketBatch(count)
            # run_task 共用命中计数；只重置本流程，每张呼符重新获得单次提交和有界重试预算。
            nodes = data["attach"]["reset_hit_nodes"]
            for index in range(count):
                if context.tasker.stopping:
                    return CustomAction.RunResult(success=False)
                for name in nodes:
                    context.clear_hit_count(name)
                mfaalog.info(f"[自动抽呼符] 准备使用第 {index + 1}/{count} 张呼符（2回召唤也只消耗1张）。")
                detail = context.run_task(ENTRY)
                if context.tasker.stopping:
                    return CustomAction.RunResult(success=False)
                succeeded = bool(detail and detail.status.succeeded)
                if not batch.confirm(succeeded, context.get_hit_count(DONE) if succeeded else 0):
                    mfaalog.error(f"[自动抽呼符] 流程已停止，已确认完成 {batch.completed}/{count} 次。若已点击‘决定’但未看到结果，请先查看游戏内‘召唤履历’确认本次是否已消耗呼符，再填写剩余次数重试。")
                    return CustomAction.RunResult(success=False)
                mfaalog.info(f"[自动抽呼符] 已完成 {batch.completed}/{count} 次，已返回当前卡池。")
            return CustomAction.RunResult(success=True)
        except Exception as exc:
            mfaalog.error(f"[自动抽呼符] 执行中断，已确认完成 {batch.completed if batch else 0} 次：{exc}。请先查看游戏内‘召唤履历’确认已消耗的呼符，再填写剩余次数重试。")
            return CustomAction.RunResult(success=False)
