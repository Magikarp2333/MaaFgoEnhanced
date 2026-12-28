"""Identify the local player from the CN Friends -> Search panel only."""
import time

import cv2
import numpy as np

from core.accounts import bind, current, identity, normalize_code
from modules.box.readings import agreed_code
from box_tour import Tour
from box_vision import compact


def read_code(image, recognize):
    # Fixed local crops. Never send the ID to the framework OCR log or clipboard.
    if image is None or image.shape[:2] != (720, 1280):
        return None
    first = cv2.cvtColor(image[496:548, 488:800], cv2.COLOR_BGR2GRAY)
    second = np.min(image[495:546, 495:790], axis=2)
    third = cv2.threshold(first, 150, 255, cv2.THRESH_BINARY)[1]
    codes = [normalize_code(recognize(plane)) for plane in (first, second, third)]
    return agreed_code(codes)


class FriendCheck(Tour):
    def _has(self, im, roi, label):
        return any(compact(line).upper() == label for line in self.s._text(im, roi))

    def friends(self, im):
        return self.s._marker("主线-列表后退", im) and self._has(im, (1120, 0, 159, 84), "好友")

    def own(self, im):
        return (self.friends(im) and self._has(im, (506, 407, 266, 75), "你的用户ID")
                and self._has(im, (543, 556, 189, 86), "复制"))

    def menu_open(self, im):
        return (self.s._marker("个人库存-打开编队菜单", im)
                and self._has(im, (898, 587, 146, 101), "好友"))

    def menu_available(self, im):
        return (not self.menu_open(im) and self.s._marker("个人库存-打开菜单", im)
                and self._has(im, (1083, 583, 196, 136), "菜单"))

    def read(self):
        from box_scan_action import _recognize
        results = []
        for _ in range(3):
            self.s._check()
            frame = self.s._frame()
            if not self.own(frame):
                raise RuntimeError("未确认好友搜索中的「你的用户ID」，未切换 Box")
            value = read_code(frame, _recognize)
            if not value or (results and value != results[0]):
                raise RuntimeError("好友 ID 读数不稳定，保留原账号。请在好友搜索页重试")
            results.append(value)
            time.sleep(.24)
        return results[0]

    def identify(self, *, adopt=False, home_only=False, verify_only=False):
        if home_only:
            self.wait(self.at_home, "请从国服终端首页启动账号核验", 12)
        start = self.s._frame()
        already = self.friends(start)
        if home_only and not self.at_home(start):
            raise RuntimeError("请从国服终端首页启动账号核验")
        if not already:
            if not self.menu_open(start):
                self.guarded(self.menu_available, (1176, 650), "游戏菜单")
            self.guarded(self.menu_open, (971, 594), "好友入口")
            self.wait(self.friends, "未进入好友页面", 12)
        if not self.own(self.s._frame()):
            # This is the tab at the top, never the player search or request buttons.
            self.guarded(self.friends, (306, 130), "好友搜索页签")
        self.wait(self.own, "无法定位自己的用户 ID")
        value = self.read()
        if not already:
            self.guarded(self.own, (90, 40), "好友页面关闭按钮")
            self.wait(self.at_home if home_only else self.menu_available, "未返回游戏菜单所在页面", 12)
        self.s._check()
        if verify_only:
            home, info = current(self.root)
            if not info or identity(value) != home.name:
                raise RuntimeError("游戏内好友 ID 与已绑定 BOX 不一致，未切换账号")
            return home, info
        home, info = bind(self.root, value, adopt=adopt)
        self.s._focus(f"Box 已核验 {info['label']}", "green")
        return home, info


def identify(scanner, root, *, adopt=False, home_only=False):
    return FriendCheck(scanner, root, "identify").identify(adopt=adopt, home_only=home_only)
