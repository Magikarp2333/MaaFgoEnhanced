"""实际换人时只在从者选择列表定位卡片。练度由编队编辑页复核。"""
from __future__ import annotations

from dataclasses import dataclass
import time

import mfaalog
from battle.perception.formation_training import list_level

if __package__ and __package__.endswith(".custom"):
    from ..modules.formation import copies
else:
    from modules.formation import copies


NoAvailableCopy = copies.NoAvailableCopy


@dataclass(frozen=True)
class SelectedCopy:
    level: int
    cap: int
    face: str


def choose(action, templates, spec, rank, threshold, *, allow_single=False, already=False,
           np_level=None, skills=()):
    """同屏读两次头像、等级和上限。只在能唯一定位所需卡片时返回点击位置。"""
    spec = spec or (None, None, None)
    copies.validate_spec(spec)
    level, _, face = spec
    if (action.sx, action.sy) != (1., 1.):
        raise ValueError("无法在当前分辨率区分同名个体")
    if np_level is not None and (type(np_level) is not int or not 1 <= np_level <= 5):
        raise ValueError("宝具等级必须为 1 至 5")
    if skills and (len(skills) != 3 or any(type(n) is not int or not 0 <= n <= 10 for n in skills)):
        raise ValueError("主动技能须给出三项 0 至 10 的等级")

    def page():
        if action.context.tasker.stopping:
            raise ValueError("换人已取消")
        image = action._shot()
        read = action._formation_ocr_line
        if (image is None or image.shape != (720, 1280, 3)
                or read(image, (1060, 0, 220, 76)) not in ("从者选择", "サーヴァント選択")):
            raise ValueError("未确认从者选择页")
        rows = copies.candidates(rank(image, templates, action.sx, action.sy), threshold)
        if len(rows) < (1 if allow_single else 2):
            raise ValueError("同名候选位置不稳定")
        choices, deployed = [], []
        for (x, y), name in rows:
            if read(image, (x-57, y+49, 114, 42)) in ("卸除", "卸下", "外す"):
                deployed.append((x, y))
            if face is not None and name != face:
                continue
            pair = list_level(image, (x, y), read)
            if pair is None:
                raise ValueError("同名候选等级或上限不清，未选择")
            if level is None or pair[0] == level:
                choices.append((pair, (x, y), name))
        return rows, choices, deployed

    first = page()
    time.sleep(.2)
    if first != page():
        raise ValueError("同名候选位置、等级或在队标记发生变化，未选择")
    rows, choices, deployed = first
    if not choices:
        raise ValueError("没有符合指定等级和头像的从者")
    best = max(pair for pair, _, _ in choices)
    matches = [(pos, name) for pair, pos, name in choices if pair == best]
    if len(matches) != 1:
        raise ValueError("同名个体等级及上限并列，无法区分，请指定头像或手动编队")
    point, name = matches[0]
    if (already and len(deployed) != 1) or point in deployed:
        raise ValueError("无法安全区分换入与卸下，未点击从者")
    mfaalog.diagnostic(f"[自动编队] 候选={len(rows)}，选中等级={best[0]}/{best[1]}，返回编队核对练度")
    return point, SelectedCopy(*best, name)
