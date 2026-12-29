"""Read-only, single-frame HUD for the agent. Never trust planned skill availability."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
import re
import unicodedata

import cv2
import numpy as np

from ..core.enums import Scene
from . import config, perception
from .tactical import ocr
from .wave import read_battle_wave


# Regions are measured on Maa's 1280 × 720 frame. Enemy keys always use native
# target slots, including the top row (4..6) and EX1's screen-right L horn (7).
_FRONTLINE_X = (0, 317, 635)
_SPECIAL_HP = {7: (549, 138, 174, 28), 8: (38, 138, 131, 28), 9: (514, 40, 186, 30)}
_HP = re.compile(r"(?:0|[1-9][0-9]{0,2}(?:,[0-9]{3}){0,3})")
_NP = re.compile(r"(?:0|[1-9][0-9]{0,2})%")
_TURN = re.compile(r"([1-9][0-9]{0,3})(?:回合|個合|ターン)")
_REMAINING = re.compile(r"(?:还剩|還剩|残り)(0|[1-9][0-9]{0,3})(?:名|体)")
_STARS = re.compile(r"(0|[1-9][0-9]?)")
_TURN_NUMBER = re.compile(r"([1-9][0-9]{0,3})")


def _read_digits(cache, image, area, read):
    """Remember one successful numeric reading per field, scene and battle, never a whole frame."""
    if cache is None:
        return read()
    x, y, w, h = area
    pixels = image[y:y+h, x:x+w].tobytes()
    last = cache.get(area)
    if last is not None and last[0] == pixels:
        return last[1]
    cache.pop(area, None)
    value = read()
    if value is not None and (not isinstance(value, tuple) or value[0] is not None):
        cache[area] = pixels, value
    return value


def _hp(ctx, image, roi, cache):
    x, y, w, h = roi
    # Include the alternate crop used for a dot between digits.
    return _read_digits(cache, image, (x, y-1, w, h+2), lambda: _number(ctx, image, roi))


def _line(ctx, image, roi):
    # Send only the crop through AgentServer for each OCR invocation.
    x, y, w, h = roi
    tile = image[y:y+h, x:x+w].copy()
    text = ocr(ctx, tile, (0, 0, w, h), ".+", line=True)
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text or ""))


def _counter(ctx, image, roi, pattern):
    match = pattern.fullmatch(_line(ctx, image, roi))
    return int(match[1]) if match else None


def _turn(ctx, image, region, wave):
    value = _counter(ctx, image, (876, 79, 98, 32), _TURN)
    if value is not None or region != "CN" or not wave:
        return value
    # In CN the number is right-aligned immediately before 回合. Its first
    # digit often merges with 回 on a one-turn encounter. Require agreement
    # between two numeric crops, both wide enough for a multi-digit counter.
    first = _counter(ctx, image, (866, 77, 56, 34), _TURN_NUMBER)
    if first and first == _counter(ctx, image, (865, 81, 56, 28), _TURN_NUMBER):
        return first
    return None


def _number(ctx, image, roi, pattern=_HP):
    """Known integer displays only. Require proper thousands separators or '%'."""
    def parse(text):
        if not pattern.fullmatch(text):
            return None
        value = int(text.rstrip("%").replace(",", ""))
        return value if pattern is _HP or value <= 300 else None

    text = _line(ctx, image, roi)
    value = parse(text)
    if value is not None or "." not in text:
        return value
    # The high-contrast text outline is sometimes decoded as dots between
    # digits (e.g. "2.1%" for 21%). Check another crop before accepting.
    value = parse(text.replace(".", ""))
    if value is None:
        return None
    x, y, w, h = roi
    alternate = (x+2, y-3, w-2, h+4) if pattern is _NP else (x+1, y-1, w-2, h+2)
    other = _line(ctx, image, alternate)
    return value if value == parse(other.replace(".", "")) else None


def _np_reading(ctx, image, roi):
    """同一帧的弱读数只允许用两个不同裁剪交叉核对，不能借用上一帧。"""
    x, y, w, h = roi
    strip = image[y:y+h, x:x+w]
    if strip.size == 0 or np.ptp(strip, axis=(0, 1)).max() < 25:
        return None, "not_visible"
    value = _number(ctx, image, roi, _NP)
    if value is not None:
        return value, None
    a = _number(ctx, image, (x-3, y-2, w+6, h+4), _NP)
    if a is None:
        return None, "ocr_unconfirmed"
    b = _number(ctx, image, (x-1, y-4, w+3, h+7), _NP)
    if a != b:
        return None, "ocr_disagreement"
    return a, None


def _secondary_remaining(ctx, image):
    """Some CN bosses have a second, explicitly labelled '剩余' counter."""
    text = _line(ctx, image, (515, 68, 186, 32))
    if text.startswith("剩余") and _HP.fullmatch(text[2:]):
        return int(text[2:].replace(",", ""))
    return None


@lru_cache(maxsize=2)
def _digits(region):
    """Use the same green-masked digits as the native CD pipeline."""
    root = Path(__file__).resolve().parents[3]
    layer = "cn" if region == "CN" else "base"
    for resources in (root / "assets/resource", root / "resource", root.parent / "resource"):
        folder = resources / layer / "image/battle/digits"
        if not folder.is_dir():
            continue
        templates = []
        for digit in range(10):
            path = folder / f"{digit}.png"
            if not path.is_file():
                return ()
            icon = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)
            if icon is None or icon.shape[0] > 41 or icon.shape[1] > 40:
                return ()
            mask = np.any(icon != (0, 255, 0), axis=2).astype(np.uint8)
            templates.append((digit, icon, mask))
        return tuple(templates)
    return ()


def _cooldown(tile, templates):
    return _cooldown_evidence(tile, templates)[:2]


def _cooldown_evidence(tile, templates):
    # Match both places independently. The existing yes/no node returns only
    # a box, which cannot disambiguate e.g. a 10-turn CD from a zero.
    digits = [[], []]
    for digit, icon, mask in templates:
        scores = cv2.matchTemplate(tile, icon, cv2.TM_CCOEFF_NORMED, mask=mask)
        scores[~np.isfinite(scores)] = -1
        centers = np.arange(scores.shape[1]) + icon.shape[1] // 2
        for candidates, low, high in ((digits[0], 12, 25), (digits[1], 30, 44)):
            region = scores[:, (centers >= low) & (centers <= high)]
            if region.size:
                candidates.append((float(region.max()), digit))

    def best(candidates):
        (score, digit), (runner_up, _) = sorted(candidates, reverse=True)[:2]
        if score < .73:
            return None
        return digit if score >= .80 and score - runner_up >= .05 else -1

    tens, units = map(best, digits)
    if units is None and tens is None:
        return None, None, False
    if units in (None, -1) or tens in (-1, 0) or (units == 0 and tens is None):
        return False if units is not None and units >= 0 else None, None, True
    return False, (tens or 0) * 10 + units, True


def _servant_ready_rim(frame):
    """Confirm an intact 720p servant button when the backdrop hides its outer contrast."""
    # On the idle button the lower two grey scanlines span the whole icon.
    # A cooldown label breaks them, even when its digits are unreadable.
    strip = frame[:, 14:66]
    lower = strip[70:72]
    # NP glow can lighten part of that rim together with its shadow. Require
    # a continuous drop in every column, not just a high average.
    drop = strip[71].astype(np.int16) - strip[72]
    idle = (np.all(strip[9] < 60) and 160 <= lower.min() <= 185
            and drop.min() >= 30 and drop.mean() >= 70)
    # The white pulse brightens both rims and moves the lower shadow down a pixel.
    pulse = (np.all(strip[9] >= 210) and np.all(lower >= 245) and np.all(strip[73] < 175))
    if not (idle or pulse) or not np.all(strip[7] >= 245):
        return False
    # Reject partial covers as well as an empty frame.
    quadrants = frame[15:65, 15:65].reshape(2, 25, 2, 25)
    return bool(np.all(quadrants.std(axis=(1, 3)) >= 12))


def _skill(image, x, y, templates):
    # The bright rectangular button frame is present for learned skills.
    # A closed master menu, empty position or hidden CD is not a ready skill.
    frame = cv2.cvtColor(image[y-40:y+40, x-40:x+40], cv2.COLOR_BGR2GRAY)
    rows = frame[:, 14:66].mean(axis=1)
    cols = frame[11:56, :].mean(axis=0)
    top = rows[4:11].max()
    top_gap = top - rows[9:15].min()
    bottom = rows[69:75].max()
    bottom_gap = bottom - rows[74:79].min()
    sides = min(cols[4:11].max(), cols[69:76].max())
    side_gap = min(cols[4:11].max() - cols[10:14].min(),
                   cols[69:76].max() - cols[66:71].min())
    # A white battle effect behind the top edge can reduce that one gap.
    # Require stronger independent evidence on every other edge in that case.
    bright = (top >= 240 and top_gap >= 30 and bottom >= 225 and bottom_gap >= 80
              and sides >= 235 and side_gap >= 70)
    if not bright and (top < 195 or sides < 140 or top_gap < 65):
        return None, None, "not_visible"
    available, cooldown, digits_seen = _cooldown_evidence(image[y+1:y+42, x-12:x+44], templates)
    if digits_seen:
        return available, cooldown, "cooldown_unconfirmed" if cooldown is None else None
    # A surviving rim alone is not a usable button (overlay or covered icon).
    if frame[15:65, 15:65].std() < 12:
        return None, None, "button_unconfirmed"
    # The lower edge is dimmed/overprinted on disabled buttons. Require a
    # positive bright frame with dark separation on all three sides.
    if bright or (bottom > 195 and bottom_gap > 65 and sides > 200 and side_gap > 70):
        return True, 0, None
    if y == 580 and side_gap >= 70 and _servant_ready_rim(frame):
        return True, 0, None
    return None, None, "button_unconfirmed"


def apply_skill_seals(hud, icons):
    """Only a positive, named status can veto a same-frame skill observation."""
    sealed = {actor["slot"] for actor in icons.get("servants", ())
              if any(item.get("source") == "status_template" and item.get("score", 0) >= .89
                     and item.get("name") in ("skill_seal", "技能封印", "スキル封印")
                     for item in actor.get("statuses") or ())}
    for actor in hud.get("servants", ()):
        if actor["slot"] not in sealed:
            continue
        for row in actor["skills"]:
            if row["available"] is True:
                row.update(available=False, blockedReason="skill_seal")


def _skills(image, centers, templates, reasons, prefix, skipped):
    result = []
    for index, (x, y) in enumerate(centers, 1):
        ready, cd, why = _skill(image, x, y, templates) if templates else (None, None, skipped)
        if ready is None:
            reasons[f"{prefix}[{index}].available"] = why
        if cd is None:
            reasons[f"{prefix}[{index}].cooldown"] = why
        result.append({"index": index, "available": ready, "cooldown": cd})
    return result


def _wide_frame(header):
    # A skill notification can obscure the cap but leaves the two long rims
    # across the second crest position intact. A flat backdrop has no rim.
    strip = cv2.cvtColor(header[35:56, 232:340], cv2.COLOR_BGR2GRAY)
    return bool(strip[[0, 1, 2, 3, 17, 18, 19, 20]].std(axis=1).max() < 8
                and strip[0].mean() - strip[3].mean() > 45
                and strip[19:21].mean() > strip[17].mean() + 5)


@lru_cache(maxsize=1)
def _single_gauge_template():
    root = Path(__file__).resolve().parents[3]
    for resources in (root / "assets/resource", root / "resource", root.parent / "resource"):
        path = resources / "base/image/battle/敌人血条右端.png"
        if path.is_file():
            try:
                cap = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)
                if cap is not None and cap.shape == (13, 7, 3):
                    return cv2.resize(cap, (8, 15), interpolation=cv2.INTER_CUBIC)
            except (OSError, cv2.error):
                pass
            break
    return None


def _single_gauges(header, remaining):
    """国服单排面板。逐槽确认右端和下边框，剩余数只用于否决，不推断连续站位。"""
    if remaining not in (1, 2, 3) or _wide_frame(header):
        return None
    template = _single_gauge_template()
    if template is None:
        return None
    slots = {}
    for slot in config.SINGLE_ROW_ENEMY_SLOTS:
        x = (slot - 1) * 250
        cap = header[36:51, x+227:x+235]
        score = float(cv2.matchTemplate(cap, template, cv2.TM_CCOEFF_NORMED)[0, 0])
        error = cv2.absdiff(cap, template).mean()
        rim = header[52:54, x+91:x+137]
        aligned = (rim.std(axis=1).max() <= 12
                   and np.abs(rim.mean(axis=1) - ((42, 49, 59), (53, 63, 74))).max() <= 12)
        if score >= .82 and error < 20 and aligned:
            slots[slot] = score
        elif aligned or score >= .55 or error < 22:
            return None
    return slots if len(slots) == remaining else None


def _enemies(ctx, image, *, remaining=None, cache=None):
    header = image[:190, :752].copy()
    gauges = _single_gauges(header, remaining)
    detected = perception._detect_enemies(ctx, header, single_gauges=gauges)
    selected = {e.slot: e.targeted for e in detected}
    double = any(e.double_row for e in detected)
    # A single full-width boss has a crest on the left and its HP at the
    # far right. The generic text detector can mistake the number for slot 3.
    wide = False
    if detected and not double and max(selected) <= 3:
        cap = ctx.run_recognition("战斗_奥尔加玛丽本体", header)
        wide = bool(cap and cap.hit) or _wide_frame(header)
        if wide:
            if 1 not in selected:
                crest = ctx.run_recognition(config.ENEMY_TARGET_NODE.format(slot=1), header)
                selected[1] = bool(crest and crest.hit)
            selected = {1: selected[1]}

    rows = []
    for slot in (range(1, 7) if double else selected):
        if double:
            x, y = config.DOUBLE_ROW_ENEMY_GAUGE_POINTS[slot-1]
            layout, roi = "double", (x-120, y+2, 115, 21)
        elif slot in _SPECIAL_HP:
            layout, roi = "olga", _SPECIAL_HP[slot]
        elif wide:
            layout, roi = "wide", _SPECIAL_HP[9]
        else:
            layout, roi = "single", (78 + 250*(slot-1), 39, 143, 25)
        hp = _hp(ctx, header, roi, cache)
        if slot not in selected:
            # Only after the native detector established a two-row layout.
            # On the command screen an NP may cover a gauge's right cap.
            target = ctx.run_recognition(config.DOUBLE_ROW_ENEMY_TARGET_NODE.format(slot=slot), header)
            selected[slot] = bool(target and target.hit)
            if not selected[slot]:
                if hp is None:
                    continue
                node = config.DOUBLE_ROW_ENEMY_GAUGE_NODES[int(slot > 3)]
                params = {"roi": [x-3, y-3, 13, 19], "threshold": .70}
                cap = ctx.run_recognition(node, header, {node: {"recognition": {"param": params}}})
                if not (cap and cap.hit):
                    continue
        rows.append({"slot": slot, "layout": layout, "doubleRow": double,
                     "targeted": selected[slot], "hp": hp})
        if wide:
            rows[-1]["secondaryRemaining"] = _secondary_remaining(ctx, header)
    targets = [row["slot"] for row in rows if row["targeted"]]
    target = targets[0] if len(targets) == 1 else None
    if target is None:
        for row in rows:
            row["targeted"] = None
    return rows, target


def easy_free_wave(ctx, image, cache, *, max_wave=3, include_target=False):
    """Verify only this CN main frame. Reuse exact-pixel digit hits, never a saved HUD."""
    if hasattr(image, "to_numpy"):
        image = image.to_numpy()
    if (not isinstance(image, np.ndarray) or image.shape != (720, 1280, 3)
            or image.dtype != np.uint8 or ctx.tasker.stopping or config.card_region(ctx) != "CN"):
        return None
    cache = cache.setdefault(("CN", Scene.MAIN_BATTLE), {}) if cache is not None else None
    wave = _read_digits(cache, image, (875, 8, 66, 32), lambda: read_battle_wave(ctx, image))
    if not wave or wave[1] != 3 or wave[0] not in (1, 2, 3) or wave[0] > max_wave:
        return None
    area = (876, 43, 100, 34)
    remaining = _read_digits(cache, image, area, lambda: _counter(ctx, image, area, _REMAINING))
    if remaining not in (1, 2, 3):
        return None
    rows, target = _enemies(ctx, image, remaining=remaining, cache=cache)
    if (target is None or len(rows) != remaining
            or any(row["layout"] != "single" or not row["hp"] for row in rows)):
        return None
    health = {row["slot"]: row["hp"] for row in rows}
    return (wave[0], health, target) if include_target else (wave[0], health)


def easy_free_charge(ctx, image, cache, slot):
    """Read one gauge on a verified CN main frame, sharing the progress HUD cache."""
    if hasattr(image, "to_numpy"):
        image = image.to_numpy()
    if (type(slot) is not int or slot not in (1, 2, 3) or ctx.tasker.stopping
            or not isinstance(image, np.ndarray) or image.shape != (720, 1280, 3)):
        return None
    cache = cache.setdefault(("CN", Scene.MAIN_BATTLE), {}) if cache is not None else None
    return _charge(ctx, image, cache, _FRONTLINE_X[slot-1])[0]


def _charge(ctx, image, cache, x):
    return _read_digits(cache, image, (222+x, 647, 75, 39),
                        lambda: _np_reading(ctx, image, (225+x, 654, 69, 28)))


def easy_free_party_health(ctx, image, cache):
    if hasattr(image, "to_numpy"):
        image = image.to_numpy()
    cache = cache.setdefault(("CN", Scene.MAIN_BATTLE), {}) if cache is not None else None
    return tuple(_hp(ctx, image, (198+x, 618, 96, 29), cache) for x in _FRONTLINE_X)


def _unknown(row, path=""):
    """Paths use stable one-based slot/skill IDs, not positions in sparse lists."""
    if isinstance(row, dict):
        for key, value in row.items():
            yield from _unknown(value, f"{path}.{key}" if path else key)
    elif isinstance(row, list):
        for item in row:
            yield from _unknown(item, f"{path}[{item.get('slot', item.get('index'))}]")
    elif row is None:
        yield path


def read_hud(ctx, image, state, *, cache=None):
    """One observation only. Never click, switch menus, capture or change a plan."""
    result = dict(wave=None, totalWaves=None, turn=None, remainingEnemies=None,
                  criticalStars=None, targetSlot=None, servants=[], enemies=[], masterSkills=[])
    if (state.scene not in (Scene.MAIN_BATTLE, Scene.COMMAND_SELECTION)
            or not isinstance(image, np.ndarray) or image.shape != (720, 1280, 3)
            or image.dtype != np.uint8 or ctx.tasker.stopping):
        reason = "not_sampled" if state.scene not in (Scene.MAIN_BATTLE, Scene.COMMAND_SELECTION) or ctx.tasker.stopping else "frame_unavailable"
        return {**result, "available": False, "sources": {}, "unknownFields": list(result),
                "unknownReasons": dict.fromkeys(result, reason)}

    region = config.card_region(ctx)
    cache = cache.setdefault((region, state.scene), {}) if cache is not None and region in ("CN", "JP") else None
    # Wave and turn keys include every retry crop, not only the first read.
    wave = _read_digits(cache, image, (875, 8, 66, 32), lambda: read_battle_wave(ctx, image))
    if wave:
        result["wave"], result["totalWaves"] = wave
    result["turn"] = _read_digits(cache if wave else None, image, (865, 77, 109, 34),
                                  lambda: _turn(ctx, image, region, wave))
    for key, area, pattern in (("remainingEnemies", (876, 43, 100, 34), _REMAINING),
                               ("criticalStars", (1011, 665, 53, 33), _STARS)):
        result[key] = _read_digits(cache, image, area, lambda: _counter(ctx, image, area, pattern))
    result["enemies"], result["targetSlot"] = _enemies(
        ctx, image, remaining=result["remainingEnemies"] if region == "CN" else None, cache=cache)

    templates = _digits(region) if state.scene is Scene.MAIN_BATTLE and region in ("CN", "JP") else ()
    reasons = {}
    skipped = "not_sampled" if state.scene is Scene.COMMAND_SELECTION else "templates_unavailable"
    result["masterSkills"] = _skills(image, ((902, 311), (991, 311), (1079, 311)), templates,
                                     reasons, "masterSkills", skipped)
    for slot in perception.occupied_frontline_slots(ctx, image):
        x = _FRONTLINE_X[slot-1]
        skills = _skills(image, ((x+cx, 580) for cx in (74, 162, 250)), templates,
                         reasons, f"servants[{slot}].skills", skipped)
        # Both confirmation windows and all punctuation retries must still be identical.
        np_value, reason = _charge(ctx, image, cache, x)
        if reason:
            reasons[f"servants[{slot}].npPercent"] = reason
        result["servants"].append({
            "slot": slot, "hp": _hp(ctx, image, (198+x, 618, 96, 29), cache),
            "npPercent": np_value, "skills": skills,
        })

    unknown = list(_unknown(result))
    unknown.extend(key for key in ("servants", "enemies") if not result[key])
    return {**result, "available": True, "unknownFields": unknown,
            "unknownReasons": {key: reasons.get(key, "unconfirmed") for key in unknown}, "sources": {
        "wave": "wave_ocr", "totalWaves": "wave_ocr", "turn": "ocr",
        "remainingEnemies": "ocr", "criticalStars": "ocr", "targetSlot": "target_outline",
        "enemies[].slot": "enemy_hud", "enemies[].targeted": "target_outline", "enemies[].hp": "ocr",
        "enemies[].secondaryRemaining": "labelled_ocr",
        "servants[].slot": "hp_frame", "servants[].hp": "ocr", "servants[].npPercent": "ocr",
        "servants[].skills": "button_frame_cd_digits", "masterSkills": "button_frame_cd_digits",
    }}
