"""礼物盒的星级选择、批次结束条件和无限池回转规则。"""
from dataclasses import dataclass
from enum import Enum, auto
import re


FILTER_GET_SCROLLS_PER_BATCH = 10
MAX_FILTER_GET_BATCH = 60
MAX_FILTER_GET_SCROLLS = 600
MAX_SELL_ROUND = 300


class GiftboxFilterResult(Enum):
    READY = auto()
    EMPTY = auto()
    FAILED = auto()


class SellResult(Enum):
    NO_TARGET = auto()
    SOLD = auto()
    QP_FULL = auto()
    FAILED = auto()


def gift_count_change(before, after):
    """只比较同一容量下的两次有效读数，未知时不推断领取成功。"""
    if before is None or after is None or before[1] != after[1]:
        return None
    return after[0] - before[0]


@dataclass(frozen=True)
class GiftSettings:
    collect: tuple[bool, ...]
    keep: tuple[bool, ...]
    thresholds: tuple[int, ...]

    @classmethod
    def from_attach(cls, attach):
        stars = (3, 4, 5)
        return cls(tuple(bool(attach.get(f"one_key{i}", True)) for i in stars),
                   tuple(bool(attach.get(f"keep{i}", False)) for i in stars),
                   tuple(int(attach.get(f"keep{i}_num", 5)) for i in stars))

    @property
    def enabled(self):
        return any(self.collect) or any(self.keep)

    def arguments(self):
        return self.collect + self.keep + self.thresholds


def sale_stars(attach):
    return tuple(bool(attach.get(f"sell{i}", False)) for i in (3, 4, 5))


def parse_stack(text):
    match = re.search(r"\d[\d,]*", text.strip())
    if match:
        digits = match.group().replace(",", "")
        if digits.isdigit():
            return int(digits)
    return None


def parse_capacity(text):
    match = re.fullmatch(r"\s*(\d+)\s*[/／]\s*(\d+)\s*件?\s*", text or "")
    if match:
        count, limit = map(int, match.groups())
        if 0 <= count <= limit and limit > 0:
            return count, limit
    return None


def claim_progress(before, after, submitted):
    """已提交的堆数不等于实际入包数。仅同一容量下的件数下降能确认腾出位置。"""
    change = gift_count_change(before, after)
    if change is None:
        return submitted, False
    return change < 0, change < 0


class CycleStep(Enum):
    RESUME_TIDY = auto()
    BLOCKED = auto()
    CHECK_CAPACITY = auto()
    RESUME_LOTTERY = auto()


def after_cleanup(*, bag_full, sold, confirmed_space, received_any, gift_count):
    # 变还只清背包。整理未确认腾出位置时，先回礼物盒补领。
    if bag_full and sold and not confirmed_space:
        return CycleStep.RESUME_TIDY
    if gift_count and gift_count[0] == gift_count[1]:
        return CycleStep.BLOCKED
    if not received_any or (bag_full and not sold):
        return CycleStep.CHECK_CAPACITY
    return CycleStep.RESUME_LOTTERY


class ScanStep(Enum):
    SCROLL = auto()
    SUBMIT = auto()
    DONE = auto()
    STALLED = auto()
    LIMIT = auto()


@dataclass
class GiftBatch:
    """每次领取后列表回顶，当前批从首次勾选的页面开始计算滑动次数。"""
    picked: int = 0
    first_page: int | None = None
    last_edge: int | None = None
    last_rows: tuple | None = None
    stalled: int = 0

    def record_pick(self, page):
        self.picked += 1
        if self.first_page is None:
            self.first_page = page

    def observe(self, page, edge, rows, *, remaining, batch_limit):
        current = tuple(sorted(rows))
        if page and edge == self.last_edge and current == self.last_rows:
            self.stalled += 1
        else:
            self.stalled = 0
        self.last_edge, self.last_rows = edge, current
        # 长列表要确认滚轮到底且行不再变化，短列表可能没有滚轮。
        if current and ((edge is not None and edge >= 674 and self.stalled) or
                        (edge is None and self.stalled >= 2)):
            return ScanStep.DONE if self.first_page is None else ScanStep.SUBMIT
        if self.stalled >= 3:
            return ScanStep.STALLED
        if self.first_page is not None and page - self.first_page >= batch_limit:
            return ScanStep.SUBMIT
        if page >= remaining:
            return ScanStep.LIMIT
        return ScanStep.SCROLL


def should_pick(count, threshold, already_selected):
    return count is not None and count < threshold and not already_selected()


def sale_confirmed(succeeded, closed_before, read_closed):
    """只承认本批新增的奖励弹窗关闭记录。"""
    return succeeded and read_closed() > closed_before
