"""选卡动画探测和独立的普通卡文字核对，不判断归属或宝具可用性。"""
from functools import cache

import cv2
import numpy as np

import mfaalog
from ..card_composer import CommandCardComposer
from ..core.enums import CardColor
from .config import MIN_CARD_CONFIDENCE

# 国服 10 段 30 FPS、1 段 60 FPS 回放。五槽最低分在展开前 <= .18，
# 首个摆正帧 >= .67。日服沿用合成器的原生文字尺寸，低分时走原等待。
_LABEL_MIN = .50
# 先缩小抑制压缩噪点。任一通道变化超过 80 的像素占比，展开首帧
# 空槽最高 1.64%，有宝具最低 8.97%。中间取 5% 只用于要求进一步验证。
_CHANNEL_DELTA = 80
_CHANGED_FRACTION = .05


@cache
def _labels(region):
    composer = CommandCardComposer()
    size = (79, 41) if region == "CN" else (94, 46)  # 720p 合成尺寸的一半
    labels = []
    try:
        for color in (CardColor.ARTS, CardColor.BUSTER, CardColor.QUICK):
            source = composer.face_label(color.name.lower(), region)
            small = cv2.resize(source, size, interpolation=cv2.INTER_AREA)
            # 仅比较主体笔画，排除透明背景与半透明描边。
            labels.append((color, cv2.cvtColor(small, cv2.COLOR_BGRA2GRAY),
                           (small[:, :, 3] > 180).astype(np.uint8)))
    except (OSError, ValueError, cv2.error) as exc:
        mfaalog.warning(f"[AutoBattle] {region} 指令卡文字不可用，保留展开等待 {exc}")
        return ()
    return tuple(labels)


def supports_labels(region):
    return bool(_labels(region))


@cache
def _cn_face_labels():
    """国服 720p 实拍字框。与半分辨率的动画探测分开校准。"""
    composer = CommandCardComposer()
    labels = []
    try:
        for color, width, channel in ((CardColor.ARTS, 158, 0), (CardColor.BUSTER, 155, 2),
                                      (CardColor.QUICK, 158, 1)):
            source = composer.face_label(color.name.lower(), "CN")
            label = cv2.resize(source, (width, 88), interpolation=cv2.INTER_LINEAR)
            ink = (label[:, :, 3] > 220).astype(np.uint8)
            bgr = label[:, :, :3].copy()
            other = np.delete(bgr, channel, axis=2).max(axis=2)
            outline = (ink != 0) & (bgr[:, :, channel].astype(np.int16) - other > 40)
            if not outline.any():
                return ()
            labels.append((color, cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY), ink, bgr, channel, outline))
    except (OSError, ValueError, cv2.error):
        return ()
    return tuple(labels)


def face_label_color(image, region, slot):
    """仅在完整文字形状和对应的彩色描边都匹配时替代该槽的卡色 OCR。"""
    if region != "CN" or slot not in range(1, 6):
        return None
    if hasattr(image, "to_numpy"):
        image = image.to_numpy()
    if not isinstance(image, np.ndarray) or image.shape != (720, 1280, 3) or image.dtype != np.uint8:
        return None
    labels = _cn_face_labels()
    if not labels:
        return None
    center = 128 + (slot - 1) * 256
    area = image[510:638, center-88:center+98]
    gray = cv2.cvtColor(area, cv2.COLOR_BGR2GRAY)
    matches = []
    for index, (_, template, mask, *_) in enumerate(labels):
        scores = cv2.matchTemplate(gray, template, cv2.TM_CCOEFF_NORMED, mask=mask)
        if not np.isfinite(scores).all():
            return None
        _, score, _, location = cv2.minMaxLoc(scores)
        matches.append((score, index, location))
    matches.sort(reverse=True)
    score, index, (x, y) = matches[0]
    if not MIN_CARD_CONFIDENCE <= score <= 1.00001 or score - matches[1][0] < .25:
        return None
    color, _, mask, bgr, channel, outline = labels[index]
    patch = area[y:y+bgr.shape[0], x:x+bgr.shape[1]]
    if np.mean(cv2.mean(cv2.absdiff(patch, bgr), mask=mask)[:3]) > 30:
        return None
    pixels = patch[outline].astype(np.int16)
    dominance = pixels[:, channel] - np.delete(pixels, channel, axis=1).max(axis=1)
    if np.mean(dominance > 20) < .75:
        return None
    return color, min(score, 1.0)


def np_patches(image):
    if not isinstance(image, np.ndarray) or image.shape != (720, 1280, 3) or image.dtype != np.uint8:
        return None
    return np.stack([cv2.resize(image[115:325, x-90:x+90], (45, 53), interpolation=cv2.INTER_AREA)
                     for x in (410, 640, 870)])


def changed_slots(before, current):
    diff = np.abs(current.astype(np.int16) - before)
    ratios = (diff.max(axis=3) > _CHANNEL_DELTA).mean(axis=(1, 2))
    return {i for i, ratio in enumerate(ratios, 1) if ratio >= _CHANGED_FRACTION}


def expanded_colors(image, region):
    """仅匹配本帧五个固定卡位，未确认区服的旧资源包不提前放行。"""
    labels = _labels(region)
    if not labels:
        return ()
    gray = cv2.cvtColor(image[510:638], cv2.COLOR_BGR2GRAY)
    strip = cv2.resize(gray, (640, 64), interpolation=cv2.INTER_AREA)
    colors = []
    half_width = 44 if region == "CN" else 54
    for x in range(64, 640, 128):
        roi = strip[:, x-half_width:x+half_width+5]
        best, selected = _LABEL_MIN, None
        for color, template, mask in labels:
            scores = cv2.matchTemplate(roi, template, cv2.TM_CCOEFF_NORMED, mask=mask)
            score = cv2.minMaxLoc(scores)[1]
            if np.isfinite(score) and score >= best:
                best, selected = score, color
        if selected is None:
            return ()
        colors.append(selected)
    return tuple(colors)
