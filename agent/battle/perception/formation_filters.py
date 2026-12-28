"""Optional filters on the native 1280x720 support list and team confirmation page."""
import re

from ..core.tactics import require
from .tactical import TEMPLATES, match, template


def support_filters(criteria, *, cn_grand_friend=False):
    tags = criteria.get("tags", [])
    require(isinstance(tags, list) and len(tags) <= 12, "助战标签数量无效")
    result = []
    if cn_grand_friend:
        require(criteria.get("support_type") == "grand", "国服冠位好友筛选需要冠位助战")
        result.append(((1073, 116, 70, 69), template("support", "friend"), .92))
    elif criteria.get("friend_only"):
        result.append(((934, 15, 145, 86), template("support", "friend"), .86))
    for name in tags:
        import cv2
        import numpy as np
        pattern = r"[\w\[\] .+-]*?W(\d+)H(\d+)DXL(\d+)DXR(\d+)DYT(\d+)DYB(\d+)CON(\d+)\.png"
        parsed = re.fullmatch(pattern, name) if isinstance(name, str) and len(name) < 200 else None
        require(parsed, "助战标签名缺少分辨率、相对坐标或置信度")
        width, height, left, right, top, bottom, confidence = map(int, parsed.groups())
        require(0 <= left < right <= width <= 8192 and 0 <= top < bottom <= height <= 8192
                and 1 <= confidence <= 100, "助战标签范围无效")
        directory = (TEMPLATES / "support").resolve()
        file = (directory / name).resolve()
        require(file.parent == directory and file.is_file() and file.stat().st_size <= 4_000_000, f"缺少助战标签 {name}")
        image = cv2.imdecode(np.fromfile(file, dtype=np.uint8), cv2.IMREAD_COLOR)
        require(image is not None and image.std(axis=(0, 1)).max() > 3, "助战标签无法读取或为纯色")
        scale = max(1280 / width, 720 / height)
        require(3 <= image.shape[0]*scale <= 720 and 3 <= image.shape[1]*scale <= 1280, "助战标签尺寸无效")
        icon = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        roi = (round(left*scale)-5, round(top*scale)-20, round((right-left)*scale)+10, round((bottom-top)*scale)+40)
        result.append((roi, icon, confidence/100))
    return result


def eligible(image, bx, by, filters):
    return all(match(image, (bx+x, by+y, w, h), icon, threshold) is True
               for (x, y, w, h), icon, threshold in filters)


def matches_cells(targets, anchors, allow_swap, matches):
    # Swap the entire assignment, never allow the same visible cell to satisfy both groups.
    def attempt(swap):
        for options, anchor in targets:
            actual = anchors[1-anchors.index(anchor)] if swap else anchor
            if not any(matches(name, actual, status) for name, status in options):
                return False
        return True
    return attempt(False) or (allow_swap and attempt(True))


def verify_grand(image, members, regions):
    for member, (x, y, w, h) in zip(members, regions):
        for idx, equip_id in enumerate(member.get("verify_grand", ())):
            if equip_id:
                roi = (x, y + idx*h//3 - 6, w, h//3 + 12)
                require(match(image, roi, template("grand", str(equip_id))) is True,
                        f"自有冠位 {member['slot']+1} 号位第 {idx+1} 格礼装 {equip_id} 未确认")
