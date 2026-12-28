"""Synthetic NEXT scenes shared by unit and native memory-controller tests."""
import cv2
import numpy as np

from main_story_recognition import load_templates


def next_scene(server, scale=1.0, panel=False):
    templ, mask = load_templates(server)
    factor = 2 / 3 * scale
    size = tuple(round(v * factor) for v in templ.shape[1::-1])
    t = cv2.resize(templ, size, interpolation=cv2.INTER_AREA)
    m = cv2.resize(mask, size, interpolation=cv2.INTER_NEAREST)
    image = np.full((720, 1280, 3), [40, 70, 110], np.uint8)
    x, y = (800 if panel else 350), 150
    view = image[y:y+size[1], x:x+size[0]]
    view[m > 0] = t[m > 0]
    return image, templ, mask, (x, y, *size)
