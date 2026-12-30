"""Read the controls on a settled 1280×720 battle frame. None means do not toggle."""
import cv2
import numpy as np

from .frame import normalize_frame


def battle_frame(image):
    frame = normalize_frame(image)
    return frame if frame is not None and frame.shape == (720, 1280, 3) else None


def speed(frame):
    """One centered triangle or two separated triangles, never a sliding one-arrow match."""
    if frame is None:
        return None
    white = (frame[43:79, 1107:1165].min(axis=2) > 195).astype(np.uint8)
    _, labels, stats, _ = cv2.connectedComponentsWithStats(white)
    arrows = []
    for index, (x, y, w, h, area) in enumerate(stats[1:], 1):
        if area < 12:
            continue
        if not (15 <= w <= 23 and 20 <= h <= 29 and 170 <= area <= 340 and 2 <= y <= 10):
            return None
        mask = labels[y:y+h, x:x+w] == index
        if mask[:, :5].mean() < .68 or not .06 <= mask[:, -5:].mean() <= .30:
            return None
        arrows.append(x + w / 2)
    if len(arrows) == 1 and abs(arrows[0] - 29) <= 5:
        return 1
    if len(arrows) == 2 and abs(min(arrows) - 17) <= 3 and abs(max(arrows) - 42) <= 3:
        return 2
    return None


def menu_close(frame):
    """The dark X inside a white diamond is independent of the menu title OCR."""
    if frame is None:
        return False
    tile = frame[92:130, 1157:1195].mean(axis=2)
    y, x = np.indices(tile.shape)
    distance = np.minimum(abs(x-y), abs(x+y-37))
    return tile[distance <= 2].mean() < 108 and tile[distance >= 11].mean() > 165


def switch(frame, point):
    """Battle menu uses cyan for on, grey for off. Both have a white glyph."""
    if frame is None:
        return None
    x, y = point
    tile = frame[y-19:y+19, x-19:x+19]
    if not .035 < (tile.min(axis=2) > 178).mean() < .28:
        return None
    b, g, r = cv2.split(tile.astype(np.int16))
    blue = ((b > 140) & (b-r > 65) & (b-g > 15)).mean()
    grey = ((np.ptp(tile, axis=2) < 50) & (tile.min(axis=2) > 55) & (tile.max(axis=2) < 190)).mean()
    if blue > .45 and grey < .3:
        return True
    if blue < .05 and grey > .55:
        return False
    return None
