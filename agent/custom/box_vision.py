"""Local CN Box readers. All coordinates in this module use a 1280x720 image."""
from __future__ import annotations

import cv2
import numpy as np

if __package__ and __package__.endswith(".custom"):
    from ..modules.box import readings as _readings
else:
    from modules.box import readings as _readings

compact = _readings.compact
level = _readings.level
skills = _readings.skills
single = _readings.single
np_card = _readings.np_card
detail = _readings.detail
fou = _readings.fou
shows_level = _readings.shows_level


# Normalized 12x20 binary masks from database/numbers/{0..9,slash}.png
# https://github.com/ajz34/FGO_Skill_from_Screenshot/tree/e01f6f44/database/numbers
# MIT License
#
# Copyright (c) 2018 Zhenyu Zhu ajz34
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.
_MASKS = (
    "0700701fc3fe38ef07f07f07f07f07f07f07f07f07f0738e38e3fe1fc070",
    "00f00f03f0fffffffffff03f03f03f03f03f03f03f03f03f03f03f03f03f",
    "0f80f81fc3fef8ef8ef0ef0e00e00e01e07c0f00f01e03c0f80f80ffffff",
    "1fc1fc3fef8ef07f07f0700e07c07c07e00f007007e07f07ffffff3fe1f8",
    "03c03c03c07c07c0fc1dc1dc19c39cf1cf1ce1cfffffffff01c01c01c01c",
    "1fe1fe1fe1803803803983fe3fe3fe38f007007007f07f8f3fe3fe1fc078",
    "0fc0fc3fe38ff07f07f00ffcffeffef8ff07f07f07f07f07f8ff8f3fe0f8",
    "ffffffffffff00e00e03c03c0780780780f00f00f00f01c01c01c01c01c0",
    "0f80f81fc38e30630630638e1fc1fc3fe38ef07f07f07f07f8ff8f3fe1fc",
    "0f80f83fef8ff07f07f37f07f07f07f8f3ff1ff1ff007f07f8ef8e3fe1fc",
    "00700701e01e01e0380380380380e00e00e03e03e03c0fc0fc0f00f00f00",
)
_FONT = np.stack([np.unpackbits(np.frombuffer(bytes.fromhex(x), np.uint8)) for x in _MASKS])


def glyph_line(mask):
    """Read separated white glyphs; never turn a blank slot into a locked skill."""
    count, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=4)
    parts = []
    for i in range(1, count):
        x, y, w, h, area = map(int, stats[i])
        if h <= 5 and 5 <= w <= 15 and area >= 7 and abs(y + h / 2 - mask.shape[0] / 2) < 5:
            parts.append((x, "-"))
        elif 11 <= h <= 21 and 3 <= w <= 14:
            digit = (labels[y:y+h, x:x+w] == i).astype(np.uint8)
            norm = cv2.resize(digit, (12, 20), interpolation=cv2.INTER_NEAREST)
            diff = (_FONT != norm.reshape(-1)).mean(axis=1)
            best, runner = np.argsort(diff)[:2]
            if diff[best] < .27 and diff[runner] - diff[best] >= .018:
                if best in (0, 6, 8, 9):
                    bg = np.pad(1 - digit, 1, constant_values=1)
                    _, _, areas, centers = cv2.connectedComponentsWithStats(bg, connectivity=8)
                    holes = [cy-1 for (_, cy), stat in zip(centers[2:], areas[2:]) if stat[4] >= 3]
                    if len(holes) == 2:
                        best = 8
                    elif len(holes) == 1:
                        best = 6 if holes[0] > h * .58 else 9 if holes[0] < h * .34 else 0
                    else:
                        continue
                parts.append((x, "0123456789/"[best]))
    return "".join(p for _, p in sorted(parts))


def lines(image, recognize):
    grey = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    white = np.min(image, axis=2)
    yield recognize(grey)
    yield recognize(np.clip(white.astype(np.float32) * 1.65 - 160, 0, 255).astype(np.uint8))


def skill_row(image, count, recognize):
    candidates = [skills(s, count) for s in lines(image, recognize)]
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    for threshold in (104, 120, 155):
        candidates.append(skills(glyph_line((gray > threshold).astype(np.uint8)), count))
    return single(candidates)


def read_level(image, recognize, maximum=120):
    return single([level(t, maximum) for t in lines(image, recognize)]) or {}


def mystic_level(roi, recognize):
    return _readings.mystic_level(lines(roi, recognize))


def _portrait(card):
    # Avoid the centre banner, padlock, level and class overlay.
    eye = cv2.resize(card[34:64, 41:148], (36, 11))
    sides = cv2.resize(np.hstack([card[65:104, 10:26], card[65:104, 134:146]]), (18, 6))

    def norm(region):
        vec = region.astype(np.float32).ravel()
        vec -= vec.mean()
        return vec / max(1, np.linalg.norm(vec))

    return np.concatenate([norm(eye) * .93, norm(sides) * .3675])


def portrait_index(catalog, load_image):
    variants, vectors = [], []
    for row in catalog:
        for name in row.get("images", []):
            raw = load_image(name)
            if raw is None:
                continue
            face = cv2.resize(raw, (158, 158))
            vectors.append(_portrait(face))
            variants.append(str(row["id"]))
    if not vectors:
        raise ValueError("未加载从者头像")
    return np.stack(vectors), variants


def find_faces(frame, matrix, variants, columns):
    """Find the 200 px grid phase even when a whole row has a MAX banner."""
    from formation_action import _visible_servant_list_features
    _, centers = _visible_servant_list_features(frame)
    xs = [round((79 if columns == 5 else 97) + x * 187.5) for x in range(columns)]
    # Running a dense comparison only on a subset of the portrait makes an
    # independent vertical search cheap enough to repeat after every swipe.
    ys = list(range(171, 566, 3))
    samples = np.stack([_portrait(frame[y:y+158, x:x+158]) for x in xs[:3] for y in ys])
    reduced = np.ascontiguousarray(matrix[:, ::5])
    scores = np.ascontiguousarray(samples[:, ::5]) @ reduced.T * 5
    peaks = np.max(scores, axis=1).reshape(3, -1).mean(axis=0)
    origins = []
    for idx in np.argsort(-peaks):
        if len(origins) >= 2 or peaks[idx] < .48:
            break
        origin = ys[idx]
        if all(abs(origin-prev) > 166 for prev in origins):
            origins.append(origin)
    if origins:
        anchor = origins[0]
        origins = [anchor + dy for dy in (-200, 0, 200) if 166 <= anchor+dy <= 565]
    else:
        origins = sorted({y-79 for _, y in centers})
    if not origins:
        return []
    pairs = [(x+dx, y+dy) for y in origins for x in xs
             for dx in ((0, 7, 18) if columns == 5 else (0, -1, 1)) for dy in range(-3, 4)]
    features = np.stack([_portrait(frame[y:y+158, x:x+158]) for x, y in pairs])
    scores = features @ matrix.T
    result = []
    for start in range(0, len(pairs), 21):
        block = scores[start:start+21]
        peak = block.max(axis=0)
        first = int(peak.argmax())
        sid = variants[first]
        if _readings.distinct_face(peak, variants, first, np.argsort(-peak)):
            result.append((sid, *pairs[start + int(block[:, first].argmax())]))
    return result


def current_skills(card, count, recognize):
    # The CN client uses yellow for some ranks. The green channel preserves
    # those strokes while suppressing most of the coloured portrait.
    found = []
    for dy in (0, -2, 2):
        roi = card[106+dy:130+dy, 9 if count == 5 else 45:156]
        for plane in (np.min(roi, axis=2), roi[:, :, 1]):
            for threshold in (156, 175):
                value = skills(glyph_line((plane > threshold).astype(np.uint8)), count)
                if value:
                    found.append(value)
        if len(found) >= 2:
            break
    if count == 3 or len(found) < 2:
        roi = card[106:131, 9 if count == 5 else 45:156]
        found.extend(val for s in lines(roi, recognize) if (val := skills(s, count)))
    counts = {tuple(v): found.count(v) for v in found}
    best = sorted(counts, key=counts.get, reverse=True)
    if best and (len(best) == 1 or counts[best[0]] >= counts[best[1]] + 2):
        return list(best[0])
    return None


def counter(roi, recognize):
    return single([fou(s) for s in lines(roi, recognize)])


def inventory_field(image, x, y, stage, recognize):
    if stage in ("atkFou", "hpFou", "np_list"):
        roi = image[y-55:y-33, x-25:x+58]
        if stage == "np_list":
            return {"tdLv": np_card(list(lines(roi, recognize)))}
        return {stage: counter(roi, recognize)}
    top = y - (45 if stage == "equips" else 62)
    for dx, dy in ((-22, 3), (-7, 5), (-22, 1)):
        result = read_level(image[top+dy:top+dy+23, x+dx:x+59], recognize, 100 if stage == "equips" else 120)
        if result:
            return result
    return {"lv": None, "cap": None}


def skill_cards(image, matrix, variants, count, recognize, *, read_levels=False):
    result = {}
    for sid, x, y in find_faces(image, matrix, variants, 5 if count == 3 else 6):
        # Outlined levels are just above the bottom rarity strip. Account for
        # the minor baseline shifts between clients, different icon frames and scroll positions.
        readings = []
        current = current_skills(image[y:y+158, x:x+158], count, recognize)
        for dy in (() if current else (0, -2, 2, -6, 6, 11)):
            a = y + 134 + dy
            if a + 22 > 704:
                continue
            roi = image[a:a+22, x+(48 if count == 3 else 7):x+156]
            line = skill_row(roi, count, recognize)
            if line is not None:
                readings.append(line)
                if len(readings) == 2:
                    break
        value = current or single(readings)
        field = "skillLvs" if count == 3 else "appendLvs"
        if sid in result:
            result[sid] = {field: None}
            continue
        base = {}
        if read_levels:
            base = single([read_level(image[y+dy:y+dy+23, x+dx:x+157], recognize)
                           for dx, dy in ((58, 5), (84, 7))]) or {}
        result[sid] = {**base, field: value}
    return result
