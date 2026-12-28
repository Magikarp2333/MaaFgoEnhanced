from enum import Enum, auto
from time import monotonic, sleep

if __package__ and __package__.endswith(".custom"):
    from . import mfaalog
    from .platform_waits import platform_timeout
    from ..modules.events import lottery
else:
    # 旧的独立回放入口只添加 agent/custom，平台等待和活动模块位于 agent/。
    import sys
    from pathlib import Path

    _agent = str(Path(__file__).resolve().parents[1])
    if _agent not in sys.path:
        sys.path.insert(0, _agent)
    import mfaalog
    from platform_waits import platform_timeout
    from modules.events import lottery


class LotteryResult(Enum):
    BOX_FULL = auto()
    EXHAUSTED = auto()
    FAILED = auto()


_RETRY_RESULT_BACK = "无限池-重试返回抽取结果"
_REWARD_PICKER = "无限池-等待确认活动"
_PICK_REWARD_BANNER = "无限池-点击奖池候选横幅"


def _hit(context, image, node):
    detail = context.run_recognition(node, image)
    return detail is not None and detail.hit


def _run(context, entry, pipeline_override=None):
    if context.tasker.stopping:
        return False
    try:
        detail = context.run_task(entry, pipeline_override=pipeline_override or {})
    except Exception as error:
        mfaalog.warning(f"[无限池] {entry}执行异常：{error}")
        return False
    return not context.tasker.stopping and detail is not None and detail.status.succeeded


def _frame(controller):
    return controller.post_screencap().wait().get()


def _recover_notices(context):
    """状态确认超时后复检换箱公告与百抽教学。"""
    return _run(context, "无限池-超时处理换箱提示")


def _choose_unique_reward(context, controller):
    image = _frame(controller)
    if image is None or context.tasker.stopping:
        return False
    recognized = context.run_recognition("无限池-活动奖池候选文字", image)
    hits = recognized.filtered_results if recognized is not None and recognized.hit else ()
    if len(hits) != 1:
        return False
    overrides = {_PICK_REWARD_BANNER: {"action": {"param": {"target": list(hits[0].box)}}}}
    return _run(context, "无限池-选择唯一奖池候选", overrides)


def _ticket_count(context, image):
    if image is None:
        return None
    recognized = context.run_recognition("无限池-抽奖券读数", image)
    if not recognized or not recognized.hit:
        return None
    return lottery.parse_tickets(getattr(recognized.best_result, "text", ""))


def _draw_confirmed(context, controller, before):
    """抽取后等待票数减少、结算或明确的停止状态，期间不提交第二次抽取。"""
    deadline = monotonic() + platform_timeout(14.0, 24.0)
    while monotonic() < deadline and not context.tasker.stopping:
        image = _frame(controller)
        if image is not None and lottery.draw_confirmed(
                before, lambda node: _hit(context, image, node), lambda: _ticket_count(context, image)):
            return True
        sleep(0.25)
    return False


def _wait_after_result(context, controller):
    """等待结算返回。演出中持续显示「返回」时，先等转场再确认是否重试。"""
    retry_wait = platform_timeout(4.0, 7.0)
    wait_after_last_try = platform_timeout(12.0, 18.0)
    waits = (retry_wait,) * lottery.RETURN_RETRIES + (wait_after_last_try,)
    for attempt, wait in enumerate(waits):
        deadline = monotonic() + wait
        last_frame = None
        while monotonic() < deadline and not context.tasker.stopping:
            last_frame = _frame(controller)
            if last_frame is not None and lottery.result_closed(lambda node: _hit(context, last_frame, node)):
                return True
            sleep(0.25)

        if attempt == lottery.RETURN_RETRIES or context.tasker.stopping:
            break
        if last_frame is None:
            continue
        # Pipeline 会在最新画面重新识别「返回」。若已在过渡中，不能补点旧坐标。
        if _hit(context, last_frame, lottery.RESULT):
            _run(context, _RETRY_RESULT_BACK)
    return False


def run_lottery(context, controller):
    """运行一段连续抽奖，在礼物盒满或抽奖券不足时停留于已确认的页面。"""
    for node in (lottery.BOX_FULL, _REWARD_PICKER):
        context.clear_hit_count(node)
    entered = _run(context, "无限池-进入")
    if not entered and _recover_notices(context):
        entered = _run(context, "无限池-进入")
    if entered and context.get_hit_count(_REWARD_PICKER):
        entered = _choose_unique_reward(context, controller)
    if not entered:
        if not context.tasker.stopping:
            mfaalog.error(
                "[无限池] 未能确认已进入奖池，无法开始抽奖。"
                "请核对「无限池」下的「活动名」，或手动打开有抽取按钮的奖池页面后重试。"
            )
        return LotteryResult.FAILED
    if context.get_hit_count(lottery.BOX_FULL):
        return LotteryResult.BOX_FULL

    while not context.tasker.stopping:
        image = _frame(controller)
        before = _ticket_count(context, image)
        if lottery.insufficient_tickets(before, lambda node: _hit(context, image, node)):
            mfaalog.info(f"[无限池] 剩余抽奖道具 {before} 个，不足单次抽取所需的 {lottery.TICKETS_PER_DRAW} 个")
            return LotteryResult.EXHAUSTED
        for node in lottery.STEP_NODES:
            context.clear_hit_count(node)
        if not _run(context, "无限池-连续抽取"):
            if _recover_notices(context):
                continue
            break
        hits = {node for node in lottery.STEP_NODES if context.get_hit_count(node)}
        step = lottery.next_step(hits)
        if step is lottery.LotteryStep.BOX_FULL:
            return LotteryResult.BOX_FULL
        if step is lottery.LotteryStep.EXHAUSTED:
            return LotteryResult.EXHAUSTED
        if step is lottery.LotteryStep.WAIT_RETURN:
            if _wait_after_result(context, controller) or _recover_notices(context):
                continue
            if not context.tasker.stopping:
                mfaalog.error(
                    "[无限池] 抽取结果已出现，但未能确认返回奖池，已停止抽奖。"
                    "请等演出结束，点击左上角的「返回」后重试。"
                )
            return LotteryResult.FAILED
        if step is lottery.LotteryStep.CONTINUE:
            continue
        if step is lottery.LotteryStep.VERIFY_DRAW:
            if _draw_confirmed(context, controller, before) or _recover_notices(context):
                continue
            if not context.tasker.stopping:
                mfaalog.error(
                    "[无限池] 点击抽取后未识别到抽奖券减少或抽取结果，已停止抽奖。"
                    "请检查奖池页面和网络状态，再重试任务。"
                )
            return LotteryResult.FAILED
        break

    if not context.tasker.stopping:
        mfaalog.error(
            "[无限池] 未能确认抽取结果或奖池状态，已停止连续抽奖。"
            "请查看当前是否仍在无限池，处理画面上的提示后重试。"
        )
    return LotteryResult.FAILED


def enter_giftbox_from_lottery(context):
    """从无限池的礼物盒满提示进入礼物盒。"""
    if _run(context, "无限池-转入礼物盒"):
        return True
    if not context.tasker.stopping:
        mfaalog.error(
            "[无限池] 游戏提示礼物盒容量不足，未能打开礼物盒继续整理。"
            "请点击游戏内的「移动至礼物盒」，到达礼物盒后重试。"
        )
    return False


def leave_lottery_for_main(context):
    """关闭无限池并确认返回游戏主界面。"""
    if _run(context, "无限池-返回主界面"):
        return True
    if not context.tasker.stopping:
        mfaalog.error(
            "[无限池] 未能确认返回游戏主界面，无法开始后续操作。"
            "请关闭当前弹窗并返回游戏主界面后重试。"
        )
    return False
