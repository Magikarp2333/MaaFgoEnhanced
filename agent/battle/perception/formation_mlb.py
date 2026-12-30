"""国服 720p 编队页的礼装满破星。仅验证星标，礼装身份须另行匹配。"""
from __future__ import annotations

import numpy as np


# 前后排之间有额外间距，不能按等距六列计算。
_STAR_X = (214, 414, 614, 829, 1029, 1229)


def has_mlb_star(image: np.ndarray, slot_index: int) -> bool:
    """只接受清晰的四尖满破星。遮挡、过渡帧和未校准尺寸均不作证明。"""
    if (not isinstance(image, np.ndarray) or image.shape != (720, 1280, 3)
            or image.dtype != np.uint8 or type(slot_index) is not int
            or not 0 <= slot_index < len(_STAR_X)):
        return False
    x = _STAR_X[slot_index]
    # 星标中心基本不受礼装底图影响。分别校验金色上尖、浅黄横臂、
    # 暗色腰部及青色下尖；仅有金色或亮色卡面不足以确认满破。
    def matches(pixels, bgr):
        return np.all(np.abs(pixels.astype(np.int16) - bgr) <= 28)

    return bool(
        matches(image[498:500, x], (25, 250, 250))
        and matches(image[503:505, x-4:x+5], (165, 250, 250))
        and matches(image[506, x-2:x+3], (125, 185, 185))
        and matches(image[510, x], (235, 235, 170))
        # 上尖两侧应收窄，排除与星标同色的横条或渐变。
        and not matches(image[498, x-5], (25, 250, 250))
        and not matches(image[498, x+5], (25, 250, 250))
    )
