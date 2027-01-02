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


def bond_icon_mask(icon):
    """助战和本人冠位的效果图标共用绿幕遮罩。"""
    import numpy as np
    b, g, r = np.moveaxis(icon[:, :, :3].astype(np.int16), 2, 0)
    return (~((g > 100) & (g > b + 30) & (g > r + 30))).astype(np.uint8) * 255


def grand_effect_templates(load, mode):
    # 用户裁片应含已选状态，可用于同时显示两种效果的界面。
    modes = {"np50": "50np.png", "bond": "羁绊.png"}
    custom = {key: template("grand", key) for key in modes
              if (TEMPLATES / "grand" / f"{key}.png").is_file()}
    if mode in custom:
        return {key: (icon, None) for key, icon in custom.items()}
    result = {}
    for key, filename in modes.items():
        icon = load("skill/" + filename)
        if icon is None:
            raise ValueError(f"缺少冠位羁绊效果图标 skill/{filename}")
        result[key] = icon, bond_icon_mask(icon)
    return result


def verify_grand_effect(image, icons, mode):
    """仅使用 720p 弹窗的羁绊槽区域，不能以识别不到另一状态推断已选效果。"""
    import cv2
    import numpy as np
    crop = image[218:552, 525:785]
    matches = []
    for key, (icon, mask) in icons.items():
        height, width = icon.shape[:2]
        if height > crop.shape[0] or width > crop.shape[1]:
            raise ValueError("冠位羁绊效果模板超出弹窗第二槽")
        variants = [(crop, icon, mask)]
        if mask is not None and (height, width) == (24, 24):
            # CN uses a 29 px badge at the top left of the owner's bond CE.
            # The support templates are 24 px. Interpolated green-screen
            # pixels have to be removed from the resized mask as well.
            badge = cv2.resize(icon, (29, 29), interpolation=cv2.INTER_CUBIC)
            opaque = cv2.resize(mask, (29, 29), interpolation=cv2.INTER_LINEAR) == 255
            if key == "np50":
                # The support crop includes a sliver of the original CE on
                # both sides and at the base. On the owner's card those
                # pixels belong to a different illustration.
                opaque[:, :2] = opaque[:, -2:] = False
                opaque[-1, :] = False
            variants.append((image[256:316, 533:604], badge, opaque.astype(np.uint8)))
        for region, pattern, alpha in variants:
            scores = cv2.matchTemplate(region, pattern, cv2.TM_CCOEFF_NORMED, mask=alpha)
            valid = scores[np.isfinite(scores) & (scores <= 1.001)]
            if valid.size and valid.max() >= (.92 if mask is None else .80):
                matches.append(key)
                break
    if matches != [mode]:
        raise ValueError(f"未能唯一确认本人冠位羁绊效果 {mode}，请核对开关或提供已选状态模板 config/Tactics/grand/{mode}.png")
