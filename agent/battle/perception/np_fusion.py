"""CN NP cards. Localize on the title, verify the masked card, keep the original matcher for doubts."""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path

import cv2
import numpy as np

from .config import fusion_default


def enabled(root: Path) -> bool:
    if "MAAFGO_JOB_NP" in os.environ:
        return os.environ["MAAFGO_JOB_NP"] == "1"
    return fusion_default(root, "np")


def _cross():
    stamp = np.zeros((39, 39), np.uint8)
    for x in (2, 36):
        cv2.line(stamp, (x, 2), (38 - x, 36), 255, 6)
    return stamp


_CROSSES = tuple(cv2.resize(_cross(), (n, n)) for n in (35, 39, 43))


def seal_mark(frame, slot):
    """An extra veto only. The official seal / unable-to-act nodes remain active."""
    center = 410 + 230 * (slot - 1)
    roi = frame[157:270, center - 132 : center - 30]
    b, g, r = cv2.split(roi.astype(np.int16))
    red = ((r > 125) & (r - g > 50) & (r - b > 60)).astype(np.uint8) * 255
    return any(
        cv2.minMaxLoc(cv2.matchTemplate(red, cross, cv2.TM_CCOEFF_NORMED))[1] >= 0.55
        for cross in _CROSSES
    )


def _corr(a, b, mask):
    # CCOEFF_NORMED for exactly one translation. The binary mask is shared by all
    # channels. The squared distance identity avoids allocating a sliding NCC map.
    n = cv2.countNonZero(mask)
    if n < 100:
        return -1.0
    ma, sa = cv2.meanStdDev(a, mask=mask)
    mb, sb = cv2.meanStdDev(b, mask=mask)
    aa, bb = float(sa.ravel() @ sa.ravel()), float(sb.ravel() @ sb.ravel())
    delta = (ma - mb).ravel()
    sse = cv2.norm(a, b, cv2.NORM_L2SQR, mask) / n
    if aa * bb < 1e-6:
        return -1.0
    return min(1.0, (aa + bb + float(delta @ delta) - sse) / (2 * (aa * bb) ** 0.5))


def _contrast(bgr):
    y = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY).astype(np.float32)
    high = y - cv2.GaussianBlur(y, (13, 13), 3.0)
    return high / np.sqrt(cv2.GaussianBlur(high * high, (13, 13), 3.0) + 64.0)


@dataclass(frozen=True)
class Match:
    score: float
    lead: float
    template: object
    detail: str


def _refine(full, x, y, template, minimum):
    # The 640x360 search loses half-pixel translations. Re-sample a 3x3 grid
    # at native resolution; verify text and rays without the seal band.
    h, w = template.mask.shape
    art = template.pixels
    title_mask = cv2.erode(template.mask[70:], np.ones((3, 3), np.uint8))
    target = _contrast(art)[70:]
    best = 0.0
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            region = full[y + dy : y + dy + 2 * h, x + dx : x + dx + 2 * w]
            sample = cv2.resize(region, (w, h), interpolation=cv2.INTER_AREA)
            full_score = _corr(sample, art, template.mask)
            if full_score >= minimum:
                best = max(best, full_score)
            elif full_score >= 0.70 and _corr(sample[70:], art[70:], template.mask[70:]) >= 0.70:
                local = _corr(_contrast(sample)[70:], target, title_mask)
                if local >= max(minimum, 0.82):
                    best = max(best, local)
    return best


def _slot(crop, source, x, bank, minimum, gap):
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    bright = cv2.countNonZero(cv2.inRange(gray, 201, 255)) / gray.size
    lower = gray[64:127, 20:125]
    density = cv2.countNonZero(cv2.Canny(lower, 80, 160)) / lower.size
    if bright < 0.03 and density < 0.23:
        return False
    # Do not use density to *accept* a card. Bursts, enemies and selected-card
    # overlays can all have sharp edges and high brightness.
    if bright < 0.06 or density < 0.16:
        return None
    groups = {}
    for t in bank.templates:
        h, w = t.mask.shape
        if h < 110 or w < 80 or h > 150 or w > crop.shape[1]:
            return None
        left = w // 2 - 40
        title = cv2.cvtColor(t.pixels[72:110, left : left + 80], cv2.COLOR_BGR2GRAY)
        roi = gray[72 : 150 - h + 110, left : crop.shape[1] - w + left + 80]
        _, q, _, (u, v) = cv2.minMaxLoc(cv2.matchTemplate(roi, title, cv2.TM_CCOEFF_NORMED))
        groups.setdefault(t.color, []).append((q, t, u, v))
    if len(groups) != 3 or max(q for g in groups.values() for q, *_ in g) < 0.55:
        return None
    scored = []
    for group in groups.values():
        group.sort(key=lambda a: a[0], reverse=True)
        for q, t, u, v in group[:3]:
            h, w = t.mask.shape
            patch = crop[v : v + h, u : u + w]
            scored.append((_corr(patch, t.pixels, t.mask), q, t, u, v))
    scored.sort(key=lambda a: a[0], reverse=True)
    score, q, t, u, v = scored[0]
    lead = score - next(r[0] for r in scored if r[2].color != t.color)
    if q < 0.55 or lead < max(gap, 0.07):
        return None
    if score >= minimum:
        return Match(score, lead, t, "aligned")
    if score >= 0.70 and q >= 0.62 and lead >= max(gap, 0.09):
        fine = _refine(source, 2 * (x + u), 2 * (35 + v), t, minimum)
        if fine >= minimum:
            return Match(fine, lead, t, "refined")
    return None


def detect(source, small, roster, candidates, reader, make):
    """Return only resolved slots. The caller scans all remaining slots as usual."""
    if (
        not all(roster)
        or not isinstance(source, np.ndarray)
        or source.dtype != np.uint8
        or source.shape != (720, 1280, 3)
    ):
        return {}
    resolved = {}
    for slot, sid in enumerate(roster, 1):
        bank = candidates[sid]
        if not bank.complete:
            continue
        x = round((410 + 230 * (slot - 1) - 145) * 0.5)
        # Compute the two rounded bounds separately as in the stock matcher.
        right = round((410 + 230 * (slot - 1) + 145) * 0.5)
        crop = small[35:185, x:right]
        result = _slot(crop, source, x, bank, reader.min_np_score, reader.min_margin)
        if result is False:
            resolved[slot] = make(slot, reason="np_dark_empty", authoritative=True)
        elif result is not None:
            t = result.template
            resolved[slot] = make(
                slot,
                slot,
                sid,
                t.color,
                result.score,
                result.lead,
                t.name,
                "identified",
                True,
                True,
                np_cross=seal_mark(source, slot),
                np_method=result.detail,
            )
    return resolved
