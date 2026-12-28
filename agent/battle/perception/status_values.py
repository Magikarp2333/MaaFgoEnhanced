"""Read an explicitly visible badge inside a known status cell. Never run a countdown."""
from collections import Counter
from functools import lru_cache
import json

import cv2
import numpy as np

from . import tactical
from ..core.tactics import label

FIELDS = ("stacks", "remainingTurns")


def _rule(size, item):
    if not isinstance(item, dict) or set(item) != {"box", "templates"}:
        raise ValueError("需要 box 和 templates")
    box, names = item["box"], item["templates"]
    if not isinstance(box, list) or len(box) != 4 or any(type(x) is not int for x in box):
        raise ValueError("box 需要整数 x、y、宽、高")
    x, y, w, h = box
    if min(x, y) < 0 or min(w, h) < 4 or x+w > size or y+h > size:
        raise ValueError("读数框超出单个状态格")
    if not isinstance(names, dict) or not 1 <= len(names) <= 20:
        raise ValueError("每个读数需要 1～20 个数字模板")
    templates = {}
    for text, name in names.items():
        if not text.isascii() or not text.isdigit() or len(text) > 2 or int(text) < 1:
            raise ValueError("读数必须在 1～99 之间")
        if str(int(text)) != text:
            raise ValueError("数字模板键不能包含前导零")
        icon = tactical.template("status-values", label(name))
        if icon.shape[:2] != (h, w):
            raise ValueError("读数模板尺寸和 box 不一致")
        templates[int(text)] = icon
    return box, templates


@lru_cache(maxsize=2)
def _load(path, modified):
    directory = path.parent / "status-values"
    if directory.resolve() != directory.absolute():
        raise ValueError("请使用本机独立数字模板目录")
    if path.stat().st_size > 65536:
        raise ValueError("配置超过 64 KiB")
    raw = json.loads(path.read_text("utf-8-sig"))
    if not isinstance(raw, dict) or len(raw) > 32:
        raise ValueError("最多配置 32 种状态")
    result = {}
    for name, spec in raw.items():
        label(name)
        if (not isinstance(spec, dict) or spec.keys() - {"size", *FIELDS} or
                type(spec.get("size")) is not int or spec["size"] not in (18, 22, 25)
                or not set(FIELDS).intersection(spec) or name in ("up_arrow", "down_arrow")):
            raise ValueError("请按具体效果配置格子尺寸、层数或回合数")
        size = spec["size"]
        result[name, size] = {key: _rule(size, spec[key]) for key in FIELDS if key in spec}
    return result


def rules():
    path = tactical.TEMPLATES / "status-values.json"
    try:
        if not path.is_file():
            return {}, None
        if path.is_symlink() or path.resolve() != path.absolute():
            raise ValueError("请使用本机独立状态配置")
        return _load(path, path.stat().st_mtime_ns), None
    except (ValueError, OSError, RecursionError, cv2.error) as exc:
        return {}, str(exc)[:200]


def _read(cell, box, templates):
    x, y, w, h = box
    crop = cell[y:y+h, x:x+w]
    if crop.shape[:2] != (h, w) or crop.std(axis=(0, 1)).max() < 8:
        return None
    scores = sorted(((float(cv2.matchTemplate(crop, icon, cv2.TM_CCOEFF_NORMED)[0, 0]), n)
                     for n, icon in templates.items()), reverse=True)
    score, number = scores[0]
    # Check absolute intensity as well as shape. Glare can preserve correlation.
    if (not .94 <= score <= 1 or (len(scores) > 1 and score-scores[1][0] < .05)
            or np.mean(cv2.absdiff(crop, templates[number])) > 18):
        return None
    return {"value": number, "score": round(score, 3), "source": "status_badge_template"}


def annotate(observations, image, x, y, size, pitch, row_step):
    if not observations:
        return
    profiles, _ = rules()
    counts = Counter(item["name"] for item in observations)
    for item in observations:
        name = item["name"]
        item.update(visibleIcons=counts[name], stacks=None, remainingTurns=None)
        profile = profiles.get((name, size))
        if not profile:
            continue
        left = x + round((item["column"]-1) * pitch)
        top = y + (item["row"]-1) * row_step
        cell = image[top:top+size, left:left+size]
        for key, (box, templates) in profile.items():
            match = _read(cell, box, templates)
            if match:
                item[key] = match["value"]
                item.setdefault("valueEvidence", {})[key] = match
