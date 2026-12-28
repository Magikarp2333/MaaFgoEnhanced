"""虚数大海战的点数复核和大奥主线寻路。只根据本次传入的证据作决定。"""
from dataclasses import dataclass
import re

from .policy import StoryStopped


def voyage_points(text):
    number = re.search(r"\d[\d,，.．]*", text)
    return int(re.sub(r"\D", "", number[0])) if number else None


def voyage_goal(goal, points, shadow_locked):
    if shadow_locked:
        # 第四海域还要求扫完一处敌影。已达点数目标时再扫描一次，然后复查 NEXT。
        if points is None:
            raise StoryStopped("第四海域的下一关仍锁定，但未能读取当前探查点数。请确认左上角点数可见，再重新启动【自动主线物语】。")
        return max(113000, points + 1), "第四幕第 3 节要求达到 113,000 点并探查完整一处第四海域敌影，继续探查海域"
    if points is not None and points >= goal:
        raise StoryStopped(f"当前探查点数已达到 {goal}，但下一关仍显示锁定。请确认副本卡片上的解锁条件，处理后重新启动【自动主线物语】。")
    return goal, f"下一个关卡需要 {goal} 点虚数探查点数，继续探查海域"


@dataclass
class PointIncrease:
    before: int
    previous: int | None = None

    def confirmed(self, current):
        """须在两次相邻读数中确认同一数值，并且严格高于操作前。"""
        stable = current is not None and current == self.previous and current > self.before
        self.previous = current
        return stable


# 蝶之间必得一张。第八幕结束后按顺序补齐第九幕所缺的花牌。
# 滑动只定位到附近，仍须逐个检查入口和列表地名。
FLOWER_PATHS = (
    ("第二层", ("查找下",), ("有宝物的房间",)),
    ("第二层", ("远移下", "远移下", "远移下", "查找上"), ("普通的房间",)),
    ("第四层", (), ("门锁坏掉的走廊", "门扉众多的走廊")),
    ("第四层", ("远移右", "远移右", "远移下", "远移下", "查找上", "查找上"), ("牢房的走廊", "牢房的房间")),
)
# 只保留通往主线的房间与走廊。分岔路的不同地点可能同时标有“下一个”。
OOKU_ROUTE = frozenset((
    "御铃走廊 鼠之间 温暖的走廊 狸之间 喧嚷的走廊 猪之间 热闹的走廊 狐之间 芬芳的走廊 "
    "鹿之间 漂亮的走廊 羊之间 豪华的走廊 牛之间 大房间前 "
    "犬之间 风雅的走廊 蝶之间 软绵绵的走廊 蛋之间 鸡之间 炫目的走廊 金鱼之间 崭新的走廊 "
    "鲤之间 心情激动的走廊 兔之间 熟睡的走廊 猫之间 通往第二层的楼梯 "
    "虚假的房间 门户紧闭的房间 狭小的房间 只有墙壁的房间 禁止通行的房间 祛除猫的房间 "
    "生人免进的房间 "
    "欺瞒之间 闷热的房间 满是屏风的房间 满是橱柜的房间 危险的房间 可疑的房间 谎言之间 "
    "没有把手的的房间 移动榻榻米的房间 奸计的房间 诡计之间 通往第三层的楼梯 "
    "慌慌张张的走廊 传来古怪气味的走廊 充斥着甜香的走廊 晕乎乎的走廊 黄昏之间 暖洋洋的走廊 "
    "心情舒畅的走廊 薄暮之间 心情愉快的走廊 步履蹒跚的走廊 脚步踉跄的走廊 "
    "晓之间 变开朗的走廊 想要跳舞的走廊 语速变快的走廊 想教训人的走廊 拂晓之间 "
    "忍不住发笑的走廊 想缠人唠叨的走廊 想要哭泣的走廊 曙之间 通往第四层的楼梯 "
    "被门扉围住的房间 被重重封锁的走廊 被重重封锁的房间 安置着时钟的走廊 安置着时钟的房间 "
    "布满机关的走廊 放有书架的走廊 放有书架的房间 小薄本的走廊 小薄本的房间 贴着图画的走廊 "
    "鸟之间 满是钥匙孔的走廊 满是钥匙孔的房间 木棒的走廊 紧紧束缚的走廊 神社风的走廊 "
    "神社风的房间 鹰之间 分岔的走廊 崩塌的走廊 崩塌的房间 自动贩卖机的走廊 鹫之间 "
    "通往第五层的楼梯 "
    "糜烂的走廊 魅惑的走廊 馨香四溢的走廊 樱之间 娇艳的走廊 妖艳的走廊 诱惑的房间 "
    "甜美的走廊 甜美的房间 心痒难耐的走廊 心荡神驰的走廊 心荡神驰的房间 "
    "葵之间 半梦半醒的走廊 半梦半醒的房间 宛若梦中的回廊 通往最底层的楼梯 "
    "大奥最深处 大奥外部 颜色奇怪的墙壁 堕落的宇宙 爱的摇篮 春日局的大奥 玄关 "
).split())


def flower_count(text):
    amount = int(text) if text.isdecimal() else 0
    if not 1 <= amount <= 25:
        raise StoryStopped("未读出大奥地图右上角的花牌数量，无法判断第九幕是否已开放。请确认持有至少5张花牌后，打开第四层“颜色奇怪的墙壁”的关卡列表重试。")
    return amount


def flower_route(amount, current, paths=FLOWER_PATHS):
    if amount >= 5:
        return None, ("第四层", ("远移上", "远移上", "远移上", "查找左"), ("颜色奇怪的墙壁",))
    index = 0 if current is None else current + 1
    if index >= len(paths):
        raise StoryStopped("已检查花牌路线，仍未集齐第九幕需要的5张大奥花牌。请补齐后打开第四层“颜色奇怪的墙壁”的关卡列表重试。")
    return index, paths[index]


def ooku_candidates(positions, rejected, recent):
    """返回可见入口的原始索引和最近的遮挡位置，不因地图自动居中排除同坐标的新入口。"""
    def seen(point, previous):
        x, y = point
        return any(abs(x - u) < 15 and abs(y - v) < 15 for u, v in previous)

    candidates = []
    obscured = None
    for index, (x, y) in enumerate(positions):
        if seen((x, y), rejected):
            continue
        if (x < 240 and y >= 431) or (480 <= x <= 620 and y >= 490):
            obscured = (x, y)
            continue
        candidates.append(index)
    fresh = [index for index in candidates if not seen(positions[index], recent)]
    ranked = sorted(fresh or candidates, key=lambda i: (positions[i][0] - 651) ** 2 + (positions[i][1] - 300) ** 2)
    return ranked, obscured


def ooku_search_path(last_marker):
    x, y = last_marker or (651, 300)
    if x < 321 or x > 980:
        near, far = ("左", "右") if x < 321 else ("右", "左")
        # 靠近角落时相邻房间可能同时越过两条边，先沿该角的两个方向查找。
        corner = "下" if y > 360 else "上" if y < 150 else ""
        back = {"下": "上", "上": "下", "": ""}[corner]
        path = near + corner + back + far + far + near + "上下下上"
    else:
        path = "下上上下左右右左" if y > 360 else "上下下上左右右左"
    return list(path)
