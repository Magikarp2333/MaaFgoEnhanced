"""终章从者仓满处理。只在确认关闭仓满弹窗后进入，不重启顶层战斗任务。"""

from maa.agent.agent_server import AgentServer
from maa.custom_action import CustomAction

import mfaalog


from modules.events import inventory
from modules.events.inventory import CLOSE, STOP, HANDOFF, RECOVER, SUPPORT, _HOME, _NAVIGATION, interrupt_override


def mode(context):
    return inventory.mode(context.get_node_data)


def _reset(context, *names):
    for name in names:
        if context.get_hit_count(name) and not context.clear_hit_count(name):
            raise RuntimeError(f"无法重置「{name}」的使用次数")


def _run(context, entry, end, override=None):
    if context.tasker.stopping:
        return False
    _reset(context, end)
    detail = context.run_task(entry, pipeline_override=override or {})
    return bool(not context.tasker.stopping and detail and detail.status.succeeded
                and context.get_hit_count(end))


def _clean(context, step):
    entry, end, params, label = inventory.cleanup_options(step, context.get_node_data)
    if step == "enhance":
        _reset(context, "强化从者-删除活动筛选点击", "强化从者-已在强化从者-点击缩放按钮")
    _reset(context, *_HOME)
    if not _run(context, "回主界面", "无弹窗"):
        raise RuntimeError("仓满后未能回到主界面，无法整理。请关闭遮挡的弹窗，回到主界面后重试。")
    mfaalog.progress(f"从者背包已满，正在{label}。")
    if not _run(context, entry, end, {entry: {"attach": params, "on_error": []}}):
        raise RuntimeError(f"未能完成「{label}」，已停止周回。请按上方提示处理后重试。")


def recover(context):
    """每个已选操作至多一次。以重新到达原关卡助战页确认腾出了空间。"""
    try:
        steps = inventory.recovery_steps(mode(context))
        ctx = context.clone()
        if not ctx.override_pipeline({
            "主界面判断-返回": {"max_hit": 12}, "有弹窗返回": {"max_hit": 6},
            "回主界面": {"on_error": []}, "回主界面-继续返回": {"on_error": []}, "其他异常": {"next": []},
        }):
            raise RuntimeError("未能准备仓满处理流程。请更新资源包后重试。")
        for step in steps:
            _clean(ctx, step)
            _reset(ctx, *_HOME, *_NAVIGATION, CLOSE, HANDOFF)
            mfaalog.progress("正在返回终章原地点，优先进入「上次执行」的副本，未找到时按配置选关。")
            restore = {**interrupt_override(), "终章-重进上次执行": {"enabled": True}}
            if _run(ctx, "地图导航", SUPPORT, restore):
                return True
            if not ctx.get_hit_count(HANDOFF):
                raise RuntimeError("整理后未能回到原关卡的助战选择。请检查体力、关卡开放状态和游戏提示后重试。")
        raise RuntimeError("整理后从者背包仍满，已停止周回。请检查强化目标等级或可贩卖的狗粮星级，腾出栏位后重试。")
    except Exception as exc:
        if not context.tasker.stopping:
            mfaalog.error(f"[终章] {exc}")
        return False


@AgentServer.custom_action("finale_inventory_recover")
class FinaleInventoryRecover(CustomAction):
    def run(self, context, argv):
        return CustomAction.RunResult(success=recover(context))
