"""活动商店的限次识别、交易对象复查和分页决策。"""
from dataclasses import dataclass
from enum import Enum, auto
import re


DIRECT = "直接交换"
QUANTITY = "数量交换"
TOP = 263
BOTTOM = 574


class ExchangeError(Exception):
    pass


class ExchangeStep(Enum):
    EXCHANGE = auto()
    DONE = auto()
    SCROLL = auto()


def next_step(has_offer, position, scrolls, max_scrolls):
    if has_offer:
        return ExchangeStep.EXCHANGE
    if position >= BOTTOM - 1:
        return ExchangeStep.DONE
    if scrolls >= max_scrolls:
        raise ExchangeError("多次下滑后仍未确认列表到底。请检查游戏是否停留在活动道具兑换列表，然后重试。")
    return ExchangeStep.SCROLL


def button_enabled(left, right):
    # 置灰时文字仍可命中，先以同帧取消按钮排除整个弹窗尚在淡入。
    if left >= 185:
        if right >= 185:
            return True
        if 75 <= right <= 145:
            return False
    return None


def parse_remaining(text):
    match = re.fullmatch(r"([0-9０-９]+) *[回次]", text.strip())
    return int(match[1]) if match else None


class OfferStatus(Enum):
    UNREADABLE = auto()
    AWAIT_UPDATE = auto()
    EMPTY = auto()


@dataclass
class PageScan:
    """单次翻页或兑换完成后的确认。遇到不明确的行停止读取后续目标。"""
    top: bool = False
    after_scroll: int | None = None
    last_layout: tuple | None = None
    unreadable: bool = False

    def valid_position(self, position):
        return (position is not None and (not self.top or position <= TOP + 1)
                and (self.after_scroll is None or position > self.after_scroll))

    def stable(self, position, rows):
        layout = position, rows
        if (self.top or self.after_scroll is not None) and self.last_layout != layout:
            self.last_layout = layout
            return False
        return True

    def first_offer(self, rows, remaining, item_at, *, purchased, skipped):
        """按画面顺序惰性读数。旧次数未变化时等新帧，禁止重复提交。"""
        for y in rows:
            count = remaining(y)
            if count is None:
                self.unreadable = True
                return OfferStatus.UNREADABLE
            if not count:
                continue
            item = item_at(y, count)
            if purchased and count == purchased.count and item.same_item(purchased):
                return OfferStatus.AWAIT_UPDATE
            if not any(item.same_item(old) for old in skipped):
                return item
        return OfferStatus.EMPTY


def dialog_kind(direct, quantity):
    if bool(direct) == bool(quantity):
        return None
    return DIRECT if direct else QUANTITY


def verified_offer(kind, *, matches_name, unlimited):
    # 同名不限次项目不可付款。灰显项在执行层直接取消，不进入此判断。
    return matches_name() and not (kind == QUANTITY and unlimited())


def maximum_confirmed(enabled, recognize):
    if enabled is False and recognize(QUANTITY):
        return False
    if enabled and recognize("已选最大"):
        return True
    return None
