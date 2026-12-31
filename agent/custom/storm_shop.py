"""CN mana-prism shop. Read-only probes never invoke a shop or material task."""
from dataclasses import dataclass
import re
import time
import unicodedata

import numpy as np
from maa.pipeline import JOCR

from battle.runtime.progress import wait_if_paused
from battle_editor.farm.routes import cn_day
from interlude_recognition import _ocr_items
from material_exchange_action import _button_enabled, _matches
from modules.farm.storm_pods import CAPACITY, Offer, PRICE

SHOP = "整理礼物盒-点商店到灵基变还"
BUTTONS = ("素材兑换-直接交换", "素材兑换-数量交换")
NAME = "风暴罐"
SOLD = {"售罄", "已售罄", "售完", "已售完", "已售空", "已换完", "兑换完毕", "交换完毕", "已兑换完毕", "已交换完毕"}


def clean(text):
    return "".join(unicodedata.normalize("NFKC", text).split())


def number(text):
    if re.fullmatch(r"(?:0|[1-9][0-9]{0,8}|[1-9][0-9]{0,2}(?:,[0-9]{3}){1,2})", text):
        return int(text.replace(",", ""))


def green(tile):
    """Require the saturated green facets of the prism, including on a sold-out row."""
    b, g, r = tile[:, :, :3].astype(np.int16).transpose(2, 0, 1)
    return ((g > 60) & (g > b + 14) & (g > r + 14)).sum() >= 140


@dataclass(frozen=True)
class Row:
    y: int
    offer: Offer
    owned: int


class PodShop:
    def __init__(self, tour):
        self.tour, self.s = tour, tour.s
        self.submitted = False
        self.selected = None

    def _stable(self, probe, label, seconds=8):
        until = time.monotonic() + seconds
        previous = None
        while time.monotonic() < until:
            if wait_if_paused(self.s.context.tasker):
                previous = None
                until = time.monotonic() + seconds
            value = probe(self.s._frame())
            if value is not None and value == previous:
                return value
            previous = value
            time.sleep(.18)
        raise RuntimeError("未能连续核实" + label + "，停止自动兑换")

    def _words(self, im, roi):
        rec = self.s.context.run_recognition_direct("OCR", JOCR(roi=roi, threshold=.65), im)
        return [(clean(item["text"]), *item["box"]) for item in _ocr_items(rec) if item["score"] >= .85]

    def _line(self, im, roi):
        rec = self.s.context.run_recognition_direct("OCR", JOCR(roi=roi, only_rec=True, threshold=.85), im)
        words = _ocr_items(rec)
        if len(words) == 1 and words[0]["score"] >= .90:
            return clean(words[0]["text"])
        return ""

    def _title(self, im):
        return any(re.fullmatch(r"达[·•.]?芬奇工房", t) for t, *_ in self._words(im, (816, 0, 464, 78)))

    def _menu(self, im):
        if not self.s._marker("个人库存-打开编队菜单", im):
            return None
        hit = self.s.context.run_recognition(SHOP, im)
        if hit and hit.hit and hit.box is not None:
            x, y, w, h = hit.box
            if 560 < x + w//2 < 900 and 509 < y + h//2 < 683:
                return x + w//2, y + h//2

    def _prisms(self, im):
        if not self._title(im):
            return None
        choices = [(x+w//2, y+h//2) for t, x, y, w, h in self._words(im, (825, 92, 399, 497))
                   if t in ("魔力棱镜交换", "魔力棱镜兑换") and w > 96]
        return choices[0] if len(choices) == 1 else None

    @staticmethod
    def _thumb(im):
        track = im[98:638, 1246:1264, :3].min(axis=(1, 2)) > 190
        white = np.flatnonzero(track)
        if len(white) >= 15 and white[-1] - white[0] <= 165:
            return int(white[0]), 98 + int(np.median(white))

    def _balance(self, im):
        # The top bar cycles through different currencies every few seconds.
        # Only the bottom-left panel belongs to the selected shop.
        if (not green(im[620:677, 180:244]) or self._line(im, (33, 570, 108, 43)) != "所持数"
                or not self._title(im) or any(self.s._marker(k, im) for k in BUTTONS)):
            return None
        value = self._line(im, (245, 637, 145, 35))
        if value == self._line(im, (253, 639, 134, 33)):
            return number(value)

    def _owned(self, im, y, dx=0):
        label = self._line(im, (571+dx, y+99, 158, 42))
        if re.fullmatch("持有[0-9]", label) and self._line(im, (681+dx, y+99, 48, 41)) == label[-1]:
            return int(label[-1])

    def _row(self, im):
        balance = self._balance(im)
        if balance is None:
            return None
        # Only a title on the right-hand list can define a row. Exclude the
        # lower edge hidden by MENU and never use a price from an adjacent row.
        found = [y+h//2 for t, x, y, w, h in self._words(im, (700, 89, 508, 516))
                 if t == NAME and 712 <= x <= 784 and 15 <= h <= 56 and 130 <= y+h//2 <= 463]
        if not found:
            return False
        if len(found) != 1:
            raise ValueError("同屏有多条风暴罐商品，停止兑换")
        y = found[0]
        owned = self._owned(im, y)
        if owned is None or self._line(im, (730, y+32, 212, 42)) != "兑换【执行关卡道具】":
            return None
        remaining = self._line(im, (898, y+92, 121, 40))
        sold = remaining in SOLD
        if not sold and not re.fullmatch(r"(?:0|[1-9][0-9]?)次", remaining):
            return None
        count = 0 if sold else int(remaining[:-1])
        price = number(self._line(im, (1094, y+92, 118, 40)))
        if price != PRICE or not green(im[y+75:y+135, 1025:1087]):
            return None
        return Row(y, Offer(count, balance, price), owned)

    def _locate(self):
        # Inspect the retained offset first. On a fresh list the pod is near
        # the top, before the permanent items. Scroll with one row of overlap.
        for step in range(26):
            row = self._stable(self._row, "魔力棱镜交换商品信息")
            if row:
                return row
            im = self.s._frame()
            if self._balance(im) is None:
                raise ValueError("未确认绿方块商店，停止滑动")
            if step == 0:
                # Snap the scrollbar to the top if an older offset is retained.
                thumb = self._thumb(im)
                if thumb and thumb[0] > 14:
                    self.s._move(1254, thumb[1], 1254, 95, 500)
                    continue
            self.s._move(913, 567, 913, 307, 680)
        raise ValueError("未能找到风暴罐，不能据此判断售罄")

    def open(self):
        self.selected = None
        self.submitted = False
        self.tour.guarded(self.tour.at_home, (1180, 650), "终端首页")
        self.tour.guarded(self._menu, None, "商店图标")
        # The bottom menu covers the fourth row on the initial shop page.
        for step in range(7):
            self.tour.wait(self._title, "未确认达·芬奇工房", 12)
            im = self.s._frame()
            if self._prisms(im):
                self.tour.guarded(self._prisms, None, "魔力棱镜交换")
                break
            thumb = self._thumb(im)
            if step == 0 and thumb and thumb[0] > 14:
                self.s._move(1254, thumb[1], 1254, 95, 500)
            else:
                self.s._move(950, 535, 950, 235, 620)
        else:
            raise ValueError("未确认普通魔力棱镜交换入口")
        self.row = self._locate()
        if self.row.owned != 0:
            raise ValueError("商店持有数与终端空库存不符")
        return self.row.offer

    def _dialog(self, im, offer, amount):
        direct, quantity = (self.s._marker(name, im) for name in BUTTONS)
        if direct == quantity:
            return None
        button = 488 if direct else 597
        if (_button_enabled(im, button) is not True
                or self._line(im, (350, button-31, 221, 57)) != "取消"
                or self._line(im, (695, button-27, 238, 57)) != "交换"):
            return None
        # The two CN exchange dialogs place the SAME item card at different heights.
        top = 188 if direct else 124
        if (self._line(im, (447, top-24, 152, 49)) != NAME or self._owned(im, top, -256) != 0
                or self._line(im, (474, top+32, 212, 42)) != "兑换【执行关卡道具】"
                or not _matches(im[top-26:top+26, 459:832], self.name, .83)
                or self._line(im, (644, top+92, 120, 40)) != f"{offer.remaining}次"
                or not green(im[top+75:top+135, 771:831])
                or number(self._line(im, (839, top+92, 116, 40))) != PRICE):
            return None
        if direct:
            # A single-copy offer has no slider. Verify currency and total in the prompt too.
            text = "".join(t for t, *_ in self._words(im, (238, 305, 810, 133)))
            if (amount != 1 or offer.remaining != 1 or "稀有" in text or "圣晶石" in text
                    or not re.search(r"(?<![0-9])10个?魔力棱镜|魔力棱镜[×x:]?10(?![0-9])", text)):
                return None
        else:
            # Isolate each label and numeral. Background item prices bleed
            # through the translucent middle of the quantity dialog.
            maximum = number(self._line(im, (983, 309, 39, 39)))
            if (self._line(im, (979, 265, 56, 40)) != "最大"
                    or maximum != min(CAPACITY, offer.remaining, offer.balance // PRICE)
                    or self._line(im, (324, 382, 212, 42)) != "需要魔力棱镜"
                    or self._line(im, (844, 382, 90, 42)) != f"{PRICE*amount}个"
                    or self._line(im, (324, 460, 212, 42)) != "交换风暴罐"
                    or self._line(im, (844, 460, 90, 42)) != f"{amount}个"):
                return None
        return button

    def prepare(self, offer, amount):
        offer.after(amount)
        if self.row.offer != offer or self.submitted or self.selected is not None:
            raise ValueError("商品与当前授权不一致")

        def row_check(im):
            if self._row(im) == self.row:
                y = self.row.y
                self.name = im[y-14:y+14, 736:1025].copy()
                return y
        y = self._stable(row_check, "风暴罐商品、价格和持有绿方块")
        self.tour.tap(859, y+48)
        # One tap per verified increment. Never drag to max or blindly retry.
        for n in range(1, amount+1):
            button = self._stable(lambda im: self._dialog(im, offer, n), f"风暴罐 ×{n} 和所需绿方块")
            if n < amount:
                if button != 597:
                    raise ValueError("未看到兑换数量选择框")
                self.tour.tap(909, 328, .35)
        self.selected = (offer, amount, button)

    def confirm(self, offer, amount, day, verify):
        if self.submitted or self.selected is None:
            raise ValueError("风暴罐兑换不可重试")
        button = self._stable(lambda im: self._dialog(im, offer, amount), "最终兑换内容")
        verify()
        if self.selected != (offer, amount, button) or day != cn_day():
            raise ValueError("风暴罐兑换内容或日期发生变化")
        self.submitted = True
        self.tour.tap(811, button)

        def receipt(im):
            if not self.s._marker("素材兑换-关闭结果", im):
                return None
            text = "".join(t for t, *_ in self._words(im, (191, 150, 898, 360)))
            if (any(t in text for t in ("交换完成", "兑换完成", "交换成功", "兑换成功"))
                    or NAME in text and any(t in text for t in ("获得", "交换", "兑换", "入手", "领取"))):
                return True

        self._stable(receipt, "风暴罐兑换结果", 16)
        self.tour.tap(640, 560)
        row = self._locate()
        if row.owned != amount:
            raise ValueError("商店持有风暴罐数与订单不符，未重试")
        return row.offer

    def leave(self):
        self.tour.guarded(lambda im: self._balance(im) is not None and self.s._marker("主线-列表后退", im),
                          (92, 40), "绿方块列表返回按钮")
        self.tour.guarded(lambda im: self._prisms(im) and self.s._marker("主线-列表后退", im),
                          (92, 40), "商店返回按钮")
        self.tour.wait(self.tour.at_home, "商店退出后未到终端首页", 12)
