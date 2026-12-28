"""SE.RA.PH 解锁条件、补足樱纸币和同一商品的付款前复核。"""
from dataclasses import dataclass
import re

from .policy import StoryStopped


def map_nodes(bb_map):
    # BB 地图的唯一之心尚未开放时也显示 NEXT，只按可挑战数量定位。
    if bb_map:
        return ("深海电脑乐土-BB开放点",)
    return ("深海电脑乐土-居中箭头", "主线-地图NEXT", "深海电脑乐土-闭幕问号")


def normalize_text(text):
    return re.sub(r"\s", "", text).replace("（", "(").replace("）", ")")


def read_number(text, field):
    text = text.replace("，", ",")
    if not re.fullmatch(r"\d+|\d{1,3}(,\d{3})+", text):
        raise StoryStopped(f"未能读出{field}，已停止兑换。请在“交换道具”中核对价格和持有数量，返回地图后重试。")
    return int(text.replace(",", ""))


def required_keys(title, enabled, unlocked):
    match = re.fullmatch(r"拥有(.+)后开放", title)
    if not match:
        raise StoryStopped("未能确认深海电脑乐土的关卡标题或开放条件。请检查“下一个”所在的关卡，确认已开放后重试。")
    key = match[1].replace("＆", "&")
    if not enabled:
        raise StoryStopped(f"下一关需要“{key}”。请在“交换道具”中兑换，或开启“自动兑换主线钥匙”后重新启动【自动主线物语】。")
    keys = tuple(name for name in key.split("&") if name and name not in unlocked)
    if not keys:
        raise StoryStopped(f"已兑换“{key}”，但游戏仍提示需要该道具。请确认开放条件，返回地图后重试。")
    return keys


def require_price(key, price):
    if price not in range(200, 1001, 100):
        raise StoryStopped(f"“{key}”显示需要 {price} 樱纸币，未能核实价格。请手动核对并兑换，返回地图后重试。")


def require_currency(amount, received, qp):
    if received != amount or qp != amount * 1000:
        raise StoryStopped("樱纸币数量或所需QP与预计不符，已停止兑换。请核对当前数量和QP余额，返回地图后重试。")


@dataclass(frozen=True)
class KeyExchange:
    key: str
    price: int
    balance: int

    @property
    def top_up(self):
        """仅补足当前这一把钥匙的差额，按每份 100 纸币向上取整。"""
        return (max(0, self.price - self.balance) + 99) // 100 * 100

    def check_balance(self, current):
        if current != self.balance:
            raise StoryStopped("两次读取的樱纸币余额不一致，已停止兑换。请核对余额，返回地图后重试。")

    def check_receipt(self, current):
        if current != self.balance + self.top_up:
            raise StoryStopped("未确认樱纸币到账，已停止兑换。请在“交换道具”中核对余额，返回地图后重试。")

    def check_price(self, current):
        if current != self.price:
            raise StoryStopped(f"两次读取的“{self.key}”价格不一致。请手动核对并兑换，返回地图后重试。")

    def check_dialog(self, key, price):
        if key != self.key or price != self.price:
            raise StoryStopped(f"兑换确认框中的名称或价格与“{self.key}”不符，已停止兑换。请手动核对，返回地图后重试。")
