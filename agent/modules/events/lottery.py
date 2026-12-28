"""无限池的单步判断。只消费已识别的节点和同帧证据，不提交任务或点击。"""
from enum import Enum, auto
from typing import Callable


TICKETS_PER_DRAW = 2
RETURN_RETRIES = 2

BOX_FULL = "无限池-礼物盒已满"
INSUFFICIENT_TICKETS = "无限池-抽奖券不足"
INSUFFICIENT_DIALOG_DONE = "无限池-结束抽奖"
RESULT = "无限池-处理抽取结果"
RESULT_VISIBLE = "无限池-抽取结果返回文字"
CURRENT_RESULT = "无限池-当前抽取结果"
DRAW_NOTICE = "无限池-抽取中提示"
POOL_RESTORED = "无限池-结算后奖池已恢复"
RESET = "无限池-重置后恢复抽奖"
DRAW_NODES = (
    "无限池-长按百抽", "无限池-长按连续生成", "无限池-抽取百个", "无限池-抽取十个",
    "无限池-抽取剩余批量", "无限池-抽取一个",
)
STEP_NODES = (
    BOX_FULL, INSUFFICIENT_TICKETS, INSUFFICIENT_DIALOG_DONE,
    RESULT, RESET, DRAW_NOTICE, *DRAW_NODES,
)


class LotteryStep(Enum):
    BOX_FULL = auto()
    EXHAUSTED = auto()
    WAIT_RETURN = auto()
    CONTINUE = auto()
    VERIFY_DRAW = auto()
    STOP = auto()


def next_step(hits: set[str]) -> LotteryStep:
    """同轮命中多个节点时，优先处理满仓和票尽。没有可验证的进展时停止。"""
    if BOX_FULL in hits:
        return LotteryStep.BOX_FULL
    if hits & {INSUFFICIENT_TICKETS, INSUFFICIENT_DIALOG_DONE}:
        return LotteryStep.EXHAUSTED
    if RESULT in hits:
        return LotteryStep.WAIT_RETURN
    if RESET in hits or DRAW_NOTICE in hits:
        return LotteryStep.CONTINUE
    if hits.intersection(DRAW_NODES):
        return LotteryStep.VERIFY_DRAW
    return LotteryStep.STOP


def parse_tickets(text: str | None) -> int | None:
    digits = (text or "").replace(",", "").replace("，", "").strip()
    return int(digits) if digits.isdecimal() else None


Hit = Callable[[str], bool]


def insufficient_tickets(count: int | None, hit: Hit) -> bool:
    # 仅在同一帧可确认奖池主页时，才能将窄字形的单位读数判作票尽。
    return count is not None and count < TICKETS_PER_DRAW and hit(POOL_RESTORED)


def draw_confirmed(before: int | None, hit: Hit, read_tickets: Callable[[], int | None]) -> bool:
    """抽取后的同帧复核。先看停止或结算状态，再查票数，不能把奖励数字当作余额。"""
    if any(hit(node) for node in (BOX_FULL, CURRENT_RESULT, RESULT_VISIBLE, DRAW_NOTICE)):
        return True
    remaining = read_tickets()
    return before is not None and remaining is not None and remaining < before and hit(POOL_RESTORED)


def result_closed(hit: Hit) -> bool:
    return any(hit(node) for node in (POOL_RESTORED, BOX_FULL, DRAW_NOTICE))
