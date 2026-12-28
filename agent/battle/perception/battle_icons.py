"""Read visible effects and enemy meters on the same frame as the battle HUD.

These are positive observations only. Locked/hidden effects, timers and a
missing gauge must never be interpreted as absent effects or zero charge.
No screenshots, action dispatch, or retained battle state.
"""
from __future__ import annotations

from functools import lru_cache

import cv2
import numpy as np

from ..core.enums import Scene
from . import status_values, tactical


@lru_cache(maxsize=2)
def _chevron(small):
    """Synthetic gauge cell in 720p coordinates, including its dark outline."""
    scale = .8 if small else 1.
    y, x = np.mgrid[:round(16 * scale), :round(18 * scale)] / scale
    mask = (np.abs(y - 8) < 6.5) & (np.abs(x - 10 + .7 * np.abs(y - 8)) <= 6)
    inner = cv2.erode(mask.astype(np.uint8), np.ones((3, 3), np.uint8))
    return cv2.GaussianBlur(mask.astype(np.float32), (3, 3), .7), inner.astype(bool)


def _cell(image, x, y, small):
    shape, mask = _chevron(small)
    h, w = shape.shape
    area = image[y-3:y+h+3, x-3:x+w+3]
    gray = cv2.cvtColor(area, cv2.COLOR_BGR2GRAY).astype(np.float32)
    # Clamp highlights behind the outline, then classify the original colours.
    clamped = np.minimum(gray, 115)
    response = cv2.matchTemplate(clamped, shape, cv2.TM_CCOEFF_NORMED)
    _, score, _, (dx, dy) = cv2.minMaxLoc(response)
    if .40 < score < .68:
        # A bright background outside the final chevron can lower correlation.
        # Require a stronger inner match at the same position before retaining it.
        response = cv2.matchTemplate(clamped, shape, cv2.TM_CCOEFF_NORMED,
                                     mask=(shape > .03).astype(np.uint8))
        response[~np.isfinite(response)] = 0
        _, refined, _, (mx, my) = cv2.minMaxLoc(response)
        if .82 <= refined <= 1 and abs(mx - dx) <= 1 and abs(my - dy) <= 1:
            score, dx, dy = refined, mx, my
    b, g, r = np.median(area[dy:dy+h, dx:dx+w][mask], axis=0)
    color = None
    if 70 <= min(b, g, r) <= max(b, g, r) <= 142 and max(b, g, r) - min(b, g, r) < 38:
        color = "gray"
    elif r > 170 and g > 130 and b < 90:
        color = "yellow"
    elif r > 190 and 50 <= g < 145 and abs(b - g) < 38:
        color = "red"
    tip = gray[dy+h//2-1:dy+h//2+2, dx+w-1:dx+w+2]
    return score, color, dx, dy, np.median(tip.min(axis=1))


def _charge(image, x, y, small=False):
    # Reject broken rows, low-contrast terminal cells and inconsistent fills.
    # A red meter is full. Partial yellow fills always precede empty gray cells.
    cells = [_cell(image, round(x + i * (13.05 if small else 16.35)), y, small)
             for i in range(6)]
    length = next((i for i, cell in enumerate(cells) if cell[0] < .68), len(cells))
    if (not 3 <= length <= 5 or cells[length][0] >= .60
            or any(c[0] >= .70 for c in cells[length+1:])):
        return None
    scores, colors, dx, dy, edges = zip(*cells[:length])
    if edges[-1] > 40:  # The last cell must still have its dark right border.
        return None
    if min(scores[:2]) < .76 or max(dx) - min(dx) > 2 or max(dy) - min(dy) > 1:
        return None
    filled = colors.count("yellow")
    if colors == ("red",) * length:
        filled = length
    elif filled == length or colors != ("yellow",) * filled + ("gray",) * (length - filled):
        return None
    return {"current": filled, "maximum": length, "score": round(min(scores), 3),
            "source": "charge_chevrons"}


def _break_markers(image, left):
    # On the regular HUD these small diamonds sit immediately below the HP
    # bar. Do not count large status diamonds, spent markers or the current bar.
    visible = []
    yy, xx = np.ogrid[-7:8, -7:8]
    diamond = np.abs(xx) + np.abs(yy) <= 6
    for index, color in enumerate(("purple", "blue")):
        x = left + 17 * index
        b, g, r = cv2.split(image[54:69, x-7:x+8].astype(np.int16))
        purple = (b > 125) & (r > 100) & (b - g > 85) & (r - g > 55)
        blue = (b > 155) & (b - g > 72) & (g - r > 40)
        pixels = purple if index == 0 else blue
        if pixels[5:10, 5:10].sum() < 20 or pixels[diamond].sum() < 32 or pixels[~diamond].sum() > 8:
            break
        visible.append(color)
    if visible:
        return {"visible": len(visible), "colors": visible, "source": "hp_diamonds"}
    return None


@lru_cache(maxsize=4)
def _symbols(size):
    # Synthetic silhouettes for an orange sword, up and down arrows.
    y, x = np.mgrid[:25, :25]
    tip = (y >= 13) & (y <= 19) & (np.abs(x - 20) <= ((y-13)*.62 + .5))
    arrow = tip | ((np.abs(x - 20) <= 1.5) & (y >= 19) & (y < 24))
    blade = (np.abs(x + y - 23) <= 2.3) & (x > 2) & (y < 21)
    guard = (np.abs(x - y + 8) <= 1.5) & (x >= 4) & (x <= 11)

    def shrink(mask):
        return cv2.resize(mask.astype(np.float32), (size, size), interpolation=cv2.INTER_AREA)

    up = shrink(arrow)[round(size*.48):, round(size*.64):]
    minus = (np.abs(x - 19) <= 4) & (np.abs(y - 19) <= 1)
    plus = minus | ((np.abs(x - 19) <= 1) & (np.abs(y - 19) <= 4))
    return (shrink(arrow | blade | guard), up, cv2.flip(up, 0),
            shrink(blade | guard | plus), shrink(blade | guard | minus))


def _templates():
    """Bound work per sample and reuse the tactical loader's name/path checks."""
    known = []
    for path in sorted((tactical.TEMPLATES / "status").glob("*.png"))[:32]:
        try:
            icon = tactical.template("status", path.stem)
        except (ValueError, OSError, cv2.error):
            continue
        if 9 <= min(icon.shape[:2]) and max(icon.shape[:2]) <= 32:
            known.append((path.stem, icon))
    return known


def template_report():
    builtins = ["attack_up", "sword_minus", "up_arrow", "down_arrow"]
    known = {name for name, _ in _templates()}
    paths = sorted((tactical.TEMPLATES / "status").glob("*.png"))
    profiles, error = status_values.rules()
    return {"builtins": builtins, "templates": sorted(known), "limit": 32,
            "ignored": [p.name for p in paths[:32] if p.stem not in known],
            "overLimit": max(0, len(paths)-32), "valueProfileError": error,
            "profiles": [{"name": name, "size": size, "hasIcon": name in known or name in builtins,
                          "readings": {k: sorted(values) for k, (_, values) in fields.items()}}
                         for (name, size), fields in profiles.items()]}


def _statuses(image, x, y, size, pitch, templates, *, row_step=0):
    """Match the visible grid only. Do not infer duration, stacks or absence."""
    if templates is None:
        return None
    top, bottom = sorted((y, y + row_step))
    roi = image[top-4:bottom+size+4, x-4:x+round(pitch * 10)+4]
    candidates = {}

    def search(frame, pattern, name, threshold, ax=0, ay=0):
        h, w = pattern.shape[:2]
        if h > frame.shape[0] or w > frame.shape[1]:
            return
        result = cv2.matchTemplate(frame, pattern, cv2.TM_CCOEFF_NORMED)
        for dy, dx in np.argwhere(result >= threshold):
            left = dx - 4 - ax
            offset = top + dy - 4 - ay - y
            column = round(left / pitch)
            row = round(offset / row_step) if row_step else 0
            if (0 <= column < 10 and 0 <= row < 2
                    and abs(left - column * pitch) <= 3 and abs(offset - row * row_step) <= 3):
                hits = candidates.setdefault((row, column), {})
                hits[name] = max(hits.get(name, 0), float(result[dy, dx]))

    b, _, r = cv2.split(roi.astype(np.int16))
    warm = ((r > 145) & (r - b > 85)).astype(np.float32)
    cool = ((b > 145) & (b - r > 80)).astype(np.float32)
    sword, up, down, plus, minus = _symbols(size)
    search(warm, sword, "sword", .70)
    search(warm, plus, "sword_plus", .6)
    search(warm, minus, "sword_minus", .72)
    for plane, arrow, name in ((warm, up, "up_arrow"), (cool, down, "down_arrow")):
        threshold = .73 if size < 20 and name == "down_arrow" else .65
        search(plane, arrow, name, threshold, size - arrow.shape[1], size - arrow.shape[0])
    # Custom icon crops can name a specific effect. Keep duplicate names at
    # different positions, but withhold conflicting labels for the same icon.
    for name, icon in templates:
        height, width = icon.shape[:2]
        search(roi, icon, ("template", name), .89, (size - width) / 2, (size - height) / 2)

    observations = []
    for (row, column), hits in sorted(candidates.items()):
        named = sorted(((score, key[1]) for key, score in hits.items() if isinstance(key, tuple)),
                       reverse=True)
        if named and (len(named) == 1 or named[0][0] - named[1][0] >= .05):
            score, name = named[0]
            source = "status_template"
        elif ("up_arrow" in hits) != ("down_arrow" in hits):
            name = "up_arrow" if "up_arrow" in hits else "down_arrow"
            score = hits[name]
            if name == "up_arrow" and "sword" in hits:
                name, score = "attack_up", min(score, hits["sword"])
            source = "icon_geometry"
        elif "sword_minus" in hits and hits["sword_minus"] - hits.get("sword_plus", 0) >= .03:
            name, score, source = "sword_minus", hits["sword_minus"], "icon_geometry"
        else:
            continue
        observations.append({"row": row + 1, "column": column + 1, "name": name,
                             "score": round(score, 3), "source": source})
    status_values.annotate(observations, image, x, y, size, pitch, row_step)
    return observations or None


def _enemy(image, slot, layout, templates):
    charge = markers = statuses = None
    if layout == "single" and 1 <= slot <= 3:
        offset = (slot - 1) * 250
        charge = _charge(image, offset + 164, 69)
        markers = _break_markers(image, offset + 87)
        statuses = _statuses(image, offset + 9, 104, 22, 23.4, templates, row_step=22)
    elif layout == "double" and 1 <= slot <= 6:
        upper = slot > 3
        offset = (slot - 1) % 3 * 200 + (99 if upper else 0)
        charge = _charge(image, offset + 138, 53 if upper else 152, small=True)
        statuses = _statuses(image, offset + 13, 79 if upper else 178, 18, 18.8, templates)
    elif (layout == "wide" and slot == 1) or (layout == "olga" and slot == 9):
        y = 84 if layout == "wide" else 80
        charge = _charge(image, 143, y)
        statuses = _statuses(image, 266, 85 if layout == "wide" else 58, 22, 23.4, templates, row_step=22)
    return {"slot": slot, "charge": charge, "breakBars": markers, "statuses": statuses}


def read_icons(ctx, image, state, *, enemies=None):
    """Accept the HUD's detected enemies, or use the current BattleState alone."""
    result = {"available": False, "statusScope": "visible_only", "templateCount": 0,
              "servants": [], "enemies": []}
    if (state.scene not in (Scene.MAIN_BATTLE, Scene.COMMAND_SELECTION)
            or not isinstance(image, np.ndarray) or image.shape != (720, 1280, 3)
            or image.dtype != np.uint8):
        return result
    if enemies is None:
        enemies = [{"slot": e.slot, "doubleRow": e.double_row} for e in state.enemies if e.alive]
    # NP cards can cover enemy rows and imitate servant status icons.
    templates = _templates() if state.scene is Scene.MAIN_BATTLE else None
    result.update(available=True, templateCount=len(templates or ()))
    if templates is not None:
        profiles, error = status_values.rules()
        result["valueProfileCount"] = len(profiles)
        if error:
            result["valueProfileError"] = error
    for enemy in enemies:
        slot = enemy["slot"]
        layout = "olga" if slot > 6 else "double" if enemy.get("doubleRow") else "single"
        result["enemies"].append(_enemy(image, slot, enemy.get("layout", layout), templates))
    for slot in range(1, 4):
        x = round(33 + (slot - 1) * 317.5)
        statuses = _statuses(image, x, 518, 25, 26.4, templates, row_step=-23)
        result["servants"].append({"slot": slot, "statuses": statuses})
    return result
