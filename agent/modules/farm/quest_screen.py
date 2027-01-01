"""Read the selected CN quest from a fresh local frame without interacting with the game."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
import re

from .screen_limits import read_current_ap, read_formation_cost, read_limits, read_master_level

if __package__ and __package__.endswith(".modules.farm"):
    from ...core.storage import ProjectError
    from ...utils.line_ocr import load_reader
else:
    from core.storage import ProjectError
    from utils.line_ocr import load_reader


GUIDE = "请在游戏中点开目标副本，停在「任务开始」确认框或仅显示一个副本的关卡详情页。"


@lru_cache(maxsize=4)
def _template(root, name):
    import cv2
    import numpy as np

    base = root / "assets/resource" if (root / "assets/resource/base").is_dir() else root / "resource"
    try:
        image = cv2.imdecode(np.fromfile(base / name, np.uint8), cv2.IMREAD_COLOR)
    except (OSError, cv2.error):
        image = None
    if image is None:
        raise ProjectError("quest_screen_assets", "关卡识别模板缺失，请检查本机游戏资源。")
    return image


def _locations(region, template, confidence):
    import cv2
    import numpy as np

    scores = cv2.matchTemplate(region, template, cv2.TM_CCOEFF_NORMED)
    rows, cols = np.where((scores >= confidence) & (scores == cv2.dilate(scores, np.ones((13, 13), np.uint8))))
    return [(int(x) + template.shape[1] // 2, int(y) + template.shape[0] // 2)
            for x, y in zip(cols[:3], rows[:3])]


def _read(reader, image, threshold=.90):
    text, score = reader.read(image)
    return "".join(text.split()) if score >= threshold else ""


def _result(screen, lines=(), message=GUIDE):
    return {"screen": screen, "lines": list(lines), "message": "" if lines else message}


def _title(reader, image):
    """Read two slightly different crops. An ambiguous glyph can change the quest difficulty."""
    text = _read(reader, image, .88)
    if len(text) < 2 or text != _read(reader, image[1:-1, 1:-1], .86):
        return ""
    return text if len(text) <= 80 and re.search(r"[一-龥ぁ-ヿA-Za-z]", text) else ""


def _confirm_title(reader, image, button_y):
    import cv2
    import numpy as np

    # The first blue strip is centered above the question. Its height is
    # independent of the number of currencies listed in the confirmation.
    center = 682 - button_y
    y = max(12, center - 55)
    strip = image[y:center + 66, 200:1080]
    blue, green, red = cv2.split(strip)
    header = ((blue > 130) & (green > 76) & (red < 90)).mean(axis=1) > .60
    white = (strip.min(axis=2) > 175) & header[:, None]
    # On Ordeal Call a glowing map node or emulator touch indicator can
    # overlap the left of the blue band. Only a single centered run of
    # glyphs is eligible. Retain roman numeral suffixes and word spacing.
    columns = np.flatnonzero(white.any(axis=0))
    clusters = np.split(columns, np.flatnonzero(np.diff(columns) > 56) + 1)
    centered = [part for part in clusters if len(part) and abs(part[0] + part[-1] - 879) <= 80]
    if len(centered) != 1:
        return ""
    white[:, :centered[0][0]] = False
    white[:, centered[0][-1]+1:] = False
    yy, xx = np.where(white)
    if not len(xx):
        return ""
    left, right, top, bottom = int(xx.min()), int(xx.max()) + 1, int(yy.min()), int(yy.max()) + 1
    if abs(left + right - 880) > 80 or not 15 <= bottom - top <= 52:
        return ""
    # The Chinese OCR model often drops the separated Roman I / II / III
    # in Grand Duel. Only count distinct, full-height strokes after a gap.
    cols = np.flatnonzero(white.any(axis=0))
    gaps = np.flatnonzero(np.diff(cols) >= 26)
    if len(gaps):
        end = int(cols[gaps[-1]]) + 1
        bars = np.split(cols[gaps[-1] + 1:], np.where(np.diff(cols[gaps[-1] + 1:]) > 1)[0] + 1)
        if 1 <= len(bars) <= 3 and all(len(bar) <= 5 and white[:, bar].any(axis=1).sum() >= 20 for bar in bars):
            title = _title(reader, image[y + top - 6:y + bottom + 6, 200 + left - 4:200 + end + 4])
            if title.startswith(("冠位钻研战", "冠位研钻战")):
                return title + "ⅠⅡⅢ"[len(bars) - 1]
    return _title(reader, image[y + top - 6:y + bottom + 6, 200 + left - 4:200 + right + 4])


def _confirm(reader, image, button_y):
    # Only the foreground dialog identifies the selected card. Never fall
    # through to an unselected row behind it if any part is unreadable.
    question = _read(reader, image[button_y - 115:button_y - 45, 470:810])
    if "是否挑战该关卡" not in question:
        return _result("unknown")
    title = _confirm_title(reader, image, button_y)
    if not title:
        return _result("confirm", message="未能读清确认框中的副本名，请保持画面稳定后重试。")
    lines = [title]
    cost = _read(reader, image[255:303, 478:801])
    if ap := re.fullmatch(r"AP消耗[：:]([0-9]{1,3})", cost):
        lines.append("AP" + ap[1])
    if "风暴罐消耗" in _read(reader, image[346:395, 483:804], .80):
        lines.append("风暴罐")
    result = _result("confirm", lines)
    from .screen_limits import read_confirmation_limits
    limits = read_confirmation_limits(reader, image)
    if limits:
        if "apCost" in limits:
            previous = read_limits(lines).get("apCost")
            if previous is not None and previous != limits["apCost"]:
                return _result("confirm", message="AP 消耗识别不一致，请保持画面稳定后重试。")
            if previous is None:
                lines.append(f'AP{limits["apCost"]}')
        result.update(lines=lines, screenLimits=limits)
    return result


def _another_card(image, x, y):
    import cv2
    import numpy as np

    # Some story or interlude rows omit the round info icon. Check repeated
    # labels (消耗, 职阶倾向) across the same column even on those cards.
    for dx, dy, w, h in ((-424, -45, 39, 15), (-23, -116, 37, 30)):
        left, top = x + dx, y + dy
        patch = image[top:top+h, left:left+w]
        col = image[90:, left-6:left+w+6]
        hits = cv2.matchTemplate(col, patch, cv2.TM_CCOEFF_NORMED)
        if np.any(np.abs(np.nonzero(hits >= .72)[0] + 90 - top) > 110):
            return True
    return False


def _card(reader, image, icons):
    import numpy as np

    x, y = icons[0]
    x += 1110
    # A single complete card starts near the top. A scrolled list is
    # ambiguous even when only its last row has a readable icon.
    if len(icons) != 1 or not 188 <= y <= 290 or _another_card(image, x, y):
        return _result("detail", message="无法确认唯一副本，请点开目标关卡并停在「任务开始」确认框。")
    if _read(reader, image[y-46:y-22, x-426:x-361]) != "消耗":
        return _result("unknown")
    ap = _read(reader, image[y-27:y+13, x-426:x-319])
    title = _title(reader, image[y-102:y-66, x-430:x-85])
    if not title or not re.fullmatch(r"AP[0-9]{1,3}", ap):
        return _result("detail", message="关卡名或 AP 消耗未读清，请打开该关卡的「任务开始」确认框再试。")
    lines = [title, ap]
    # A chapter/event banner can disambiguate identically named maps.
    banner = image[:55, 510:]
    light = np.flatnonzero(((banner.min(axis=2) > 190).sum(axis=0) > 2))
    if len(light) and light[0] >= 3:
        name = _read(reader, banner[:, int(light[0])-3:], .94)
        if 2 <= len(name) <= 50:
            lines.append(name)
    return _result("detail", lines)


def inspect_quest_frame(image, *, project_root):
    """Only return quest evidence. Never expose a screenshot or OCR of the player's roster."""
    import cv2
    import numpy as np

    frame = np.asarray(image.to_numpy() if hasattr(image, "to_numpy") else image)
    if (frame.ndim != 3 or frame.shape[2] not in (3, 4) or frame.dtype != np.uint8 or
            frame.shape[0] < 360 or frame.shape[1] / frame.shape[0] < 1.55):
        return _result("unknown")
    # Desktop window captures may include a light emulator title bar. The
    # screen itself is at least 16:9. Never crop frames already in that ratio.
    h, w = frame.shape[:2]
    if 1.60 < w/h < 1.77:
        frame_top = frame[:h//10, :, :3]
        neutral = ((frame_top.min(axis=2) > 180) & (np.ptp(frame_top, axis=2) < 12)).mean(axis=1)
        end = next((i for i, ratio in enumerate(neutral) if ratio < .75), 0)
        if end >= h//60 and abs(w / (h-end) - 16/9) < .04:
            frame = frame[end:]
    width = max(1280, round(720 * frame.shape[1] / frame.shape[0]))
    if width > 2700:
        return _result("unknown")
    root = Path(project_root).resolve()
    try:
        reader = load_reader(str(root))
    except Exception as exc:
        raise ProjectError("quest_screen_ocr", "无法加载本机关卡识别模型，请检查游戏资源。") from exc
    frame = cv2.resize(frame[:, :, :3], (width, 720))
    offset = (width - 1280) // 2
    center = frame[:, offset:offset+1280]
    def with_hud(result):
        # Keep foreground AP values. The left HUD is separate from a card's
        # recommended level and a party member's level.
        hud = frame[:, :1280]
        limits = {**read_current_ap(reader, hud), **read_master_level(reader, hud),
                  **result.get("screenLimits", {})}
        if limits:
            result["screenLimits"] = limits
        return result

    enter = _template(root, "cn/image/dungeon_enter.png")
    buttons = _locations(center[420:680, 590:1120], enter, .84)
    if len(buttons) == 1:
        return with_hud(_confirm(reader, center, buttons[0][1] + 420))
    if buttons:
        return _result("unknown")
    info = _template(root, "base/image/battle/hellish_trial/quest_info.png")
    for image in (frame[:, -1280:], center) if offset else (center,):
        icons = _locations(image[:, 1110:], info, .85)
        if icons:
            return with_hud(_card(reader, image, icons))
        header = _read(reader, image[:64, 960:])
        if header in ("助战选择", "队伍确认", "队伍编成", "编队确认", "配置变更"):
            screen = "support" if header == "助战选择" else "formation"
            result = _result(screen, message=header + "页没有副本名称。普通周回可直接继续，配队识别请返回关卡详情。")
            if screen == "formation":
                cost = read_formation_cost(reader, image)
                if cost:
                    result.update(screenLimits=cost, message="已读到队伍 COST。请手动选关或切到关卡详情再识别。")
            return result
    home = with_hud(_result("terminal", message="已读取御主信息。请手动选关或打开目标关卡详情。"))
    if home.get("screenLimits"):
        return home
    return _result("unknown")
