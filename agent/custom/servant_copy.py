"""同名从者只按两次一致的详情选人。不同灵基的头像分数不用于择优。"""
from __future__ import annotations

from dataclasses import replace

import numpy as np
from maa.pipeline import JOCR

import bond_rotation_inspect as detail
import mfaalog

if __package__ and __package__.endswith(".custom"):
    from ..modules.formation import copies
else:
    from modules.formation import copies


CopyInfo = copies.CopyInfo
NoAvailableCopy = copies.NoAvailableCopy
validate_spec = copies.validate_spec
training_fields = copies.training_fields


def _ascension(image):
    # 720p 能力详情页，四枚再临星从左到右点亮。未知或不连续不能算零。
    flags = []
    for x in (789, 819, 849, 879):
        tile = image[288:294, x-3:x+3, :3].astype(np.int16)
        b, g, r = np.moveaxis(tile, 2, 0)
        if ((g > 150) & (r > 150) & (g - b > 35)).mean() >= .55:
            flags.append(True)
        # 国服未点亮的灰星上半部高光可达 156。要求灰色、上下明暗差及深色背景，
        # 避免把空白区域、蒙层或截断的金星算作未再临。
        elif (np.ptp(tile, axis=2).max() <= 18
              and 80 <= tile.mean() <= 165
              and tile[:3].mean() - tile[3:].mean() >= 12
              and tile.mean() - image[288:294, x+10:x+14, :3].mean() >= 30):
            flags.append(False)
        else:
            return None
    return sum(flags) if flags == sorted(flags, reverse=True) else None


def read_detail(context, image):
    if image is None or image.shape[:2] != (720, 1280):
        return None
    anchor = detail._detail_anchor(context, image)
    if anchor is None:
        return None
    x, y = anchor
    pair = detail.read_flame_pair(context, image, (x + 60, y - 26, 124, 56))
    stage = _ascension(image)
    if not pair or stage is None:
        return None
    result = context.run_recognition_direct(
        "OCR", JOCR(roi=(792, 218, 151, 54), only_rec=True, threshold=.90), image
    )
    if not result or not result.hit:
        return None
    return copies.parse_detail(result.best_result.text, stage, pair)


def _training(action, reference, required):
    """Only scroll a confirmed, unchanged detail. Require two readings at each stop."""
    ctx = action.context
    confirmed = {}
    for step in range(12):
        samples = []
        for _ in range(2):
            if ctx.tasker.stopping:
                raise ValueError("个体核对已取消")
            image = action._shot()
            if image is None or image.shape != reference.shape:
                raise ValueError("从者详情截图不可用")
            marker = ctx.run_recognition("Box-详情关闭标记", image)
            if (not marker or not marker.hit
                    or np.abs(image[5:92, 670:1260].astype(np.int16) - reference[5:92, 670:1260]).mean() > 8):
                raise ValueError("练度核验时从者详情已变化，停止滚动")
            ocr = ctx.run_recognition_direct("OCR", JOCR(roi=(510, 181, 715, 530), threshold=.90), image)
            samples.append(training_fields(ocr.all_results or []) if ocr else {})
        copies.merge_training(confirmed, samples, required)
        if required <= confirmed.keys():
            return confirmed
        if step < 11:
            detail._step(ctx, "同名个体-查看练度", "无法查看从者练度", {
                "action": {"type": "Swipe", "param": {
                    "begin": [1000, 502, 1, 1], "end": [1000, 224, 1, 1], "duration": 450}},
                "next": [], "post_delay": 600})
    raise ValueError("未能连续核实指定技能或宝具等级，未选择")


def inspect_at(action, point, *, required=frozenset()):
    ctx = action.context
    if (action.sx, action.sy) != (1.0, 1.0):
        raise ValueError("个体详情仅校准了 1280×720，未选择")
    detail._step(ctx, "羁绊补齐-打开从者详情", "未能打开指定个体详情",
                 {"action": detail.detail_press(action.controller, [*point, 1, 1])})
    previous = None
    for i in range(5):
        if i:
            detail._step(ctx, "羁绊换人-等待下一次读数", "无法等待详情稳定")
        if ctx.tasker.stopping:
            raise ValueError("个体核对已取消")
        image = action._shot()
        current = read_detail(ctx, image)
        if current and previous == current:
            if required:
                fields = _training(action, image, required)
                current = replace(current, np_level=fields.get("np"),
                                  skills=tuple(fields.get(k) for k in "123"))
                detail._step(ctx, "个人库存-详情返回列表", "无法退出练度详情", {"next": []})
            else:
                detail._step(ctx, "羁绊换人-详情左上关闭", "无法确认已关闭个体详情")
            return current
        previous = current
    raise ValueError("个体等级、再临或羁绊未能连续确认，保留现场")


def deployed_point(action, templates, rank, threshold, selected):
    """A tap on the current member's 卸除 button would empty the slot."""
    def locate():
        if action.context.tasker.stopping or not action._in_servant_select():
            raise ValueError("未确认从者选择页")
        image = action._shot()
        points = []
        rows = copies.candidates(rank(image, templates, action.sx, action.sy), threshold)
        for (x, y), _ in rows:
            hit = action.context.run_recognition_direct(
                "OCR", JOCR(roi=(x-57, y+49, 114, 42), only_rec=True, threshold=.94), image)
            if hit and hit.hit and hit.best_result.text.strip() in ("卸除", "卸下", "外す"):
                points.append((x, y))
        return points, rows

    points, rows = locate()
    if (len(points) != 1 or selected not in {pos for pos, _ in rows}
            or locate() != (points, rows)):
        raise ValueError("未确认同名列表中唯一且稳定的在队标记，停止选择")
    return points[0]


def choose(action, templates, spec, rank, threshold, *, allow_single=False, require_unmaxed=True,
           np_level=None, skills=()):
    """Prefer level, ascension, NP and active skills, never a portrait score."""
    def page():
        if action.context.tasker.stopping or not action._in_servant_select():
            raise ValueError("从者列表已改变")
        rows = rank(action._shot(), templates, action.sx, action.sy)
        return copies.candidates(rows, threshold)

    def read(pos, required):
        info = inspect_at(action, pos, required=required) if required else inspect_at(action, pos)
        if not action._wait_for(action._in_servant_select, 5.0):
            raise ValueError("核对详情后列表位置或灵基发生变化")
        return info

    point, info, count = copies.choose(
        spec, page, read, allow_single=allow_single, require_unmaxed=require_unmaxed,
        np_level=np_level, skills=skills,
    )
    mfaalog.diagnostic(f"[自动编队] 同名候选={count} 选中等级={info.level} "
                       f"再临={info.ascension} 宝具={info.np_level} 主动技能={info.skills}")
    return point, info
