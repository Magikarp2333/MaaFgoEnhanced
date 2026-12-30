"""助战单行筛选及未命中时的下一步决策，无图像、会话或设备依赖。"""
from dataclasses import dataclass
from enum import Enum, auto
from typing import Callable

from .criteria import SupportCriteria

MAX_SWIPE_BEFORE_REFRESH = 15
MAX_SWIPE_BUDGET = 80
FALLBACK_REFRESH_LIMIT = 5


class SearchStep(Enum):
    SWIPE = auto()
    REFRESH = auto()
    FALLBACK = auto()
    STOP = auto()


def swipe_limit(attach, default=MAX_SWIPE_BEFORE_REFRESH, maximum=MAX_SWIPE_BUDGET):
    """允许特定任务查找更长的助战列表，其余任务保留原来的刷新频率。"""
    value = attach.get("max_swipes_before_refresh", default)
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= maximum:
        raise ValueError(
            f"助战列表的查找范围必须是 1～{maximum} 次滑动，当前设置无法开始筛选。"
            "请更新资源包后重试；也可先手动选好符合队伍要求的助战，再从编队界面启动。"
        )
    return value


@dataclass(frozen=True)
class SearchPolicy:
    strict: bool
    cn_friend: bool
    fallback_enabled: bool
    max_swipes: int
    refresh_limit: int

    @classmethod
    def from_options(cls, attach, source_mode=None, *, max_swipes=None, refresh_limit=FALLBACK_REFRESH_LIMIT):
        if max_swipes is None:
            max_swipes = swipe_limit(attach)
        strict = attach.get("farm_strict") is True
        if attach.get("farm_grand") is True and (not strict or attach.get("weekly_native") is True):
            raise ValueError("冠位自动配队必须使用严格的指定助战筛选")
        fallback = attach.get("fallback_after_refresh") is True
        if strict and (source_mode != "chaldea" or fallback):
            raise ValueError("自动配队只允许使用方案中的指定助战")
        cn_friend = attach.get("cn_grand_friend_only") is True
        if cn_friend and fallback:
            raise ValueError("国服冠位好友筛选禁止随机兜底")
        return cls(strict, cn_friend, fallback, max_swipes, refresh_limit)

    @property
    def requires_session(self):
        return self.strict or self.fallback_enabled

    @property
    def allow_npc_scan(self):
        return not self.strict and not self.cn_friend

    def after_miss(self, *, swipes, refreshes, normal_only):
        """仅在本轮到达滑动上限或双帧确认全为普通助战时检查刷新预算。"""
        if not normal_only and swipes < self.max_swipes:
            return SearchStep.SWIPE
        if refreshes >= self.refresh_limit:
            if self.strict:
                return SearchStep.STOP
            if self.fallback_enabled:
                return SearchStep.FALLBACK
        return SearchStep.REFRESH


RowCheck = Callable[[int, int], bool]


@dataclass(frozen=True)
class CandidateChecks:
    """绑定当前帧的识别函数。先过滤低成本条件，首个失败后不再读后续区域。"""
    servant: RowCheck
    level: RowCheck
    friend_and_tags: RowCheck
    equips: RowCheck
    bond: RowCheck
    star_map: RowCheck
    np: RowCheck
    form: RowCheck

    def rejection(self, criteria: SupportCriteria, x: int, y: int) -> str | None:
        if not criteria.skip_servant and not self.servant(x, y):
            return "头像不符"
        # 先按当前行的图标和礼装筛选，淘汰的候选无需加载或执行等级 OCR。
        if not self.friend_and_tags(x, y):
            return "好友或标签未通过"
        if not self.equips(x, y):
            return "礼装未通过"
        if criteria.support_type == "grand" and not self.bond(x, y):
            return "羁绊未通过"
        if not criteria.skip_servant and criteria.level > 0 and not self.level(x, y):
            return "等级未通过"
        if criteria.fen_expect is not None and not self.star_map(x, y):
            return "分值未通过"
        if not criteria.skip_servant and criteria.np_level > 0 and not self.np(x, y):
            return "宝具未通过"
        if criteria.support_form and not self.form(x, y):
            return "形态未通过"
        return None
